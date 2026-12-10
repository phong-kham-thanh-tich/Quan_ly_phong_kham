from decimal import Decimal
from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone


# ==============================================================================
# QUY ƯỚC TRẠNG THÁI ĐỒNG BỘ VỚI N1 (appointments.Appointment)
# Chỉ sử dụng đúng các giá trị trạng thái đã thống nhất với N1, không tự đặt thêm.
# ==============================================================================
APPOINTMENT_CHECKIN_ALLOWED_STATUSES = ("CONFIRMED", "SCHEDULED")
APPOINTMENT_STATUS_ON_CHECKIN = "CHECKED_IN"
APPOINTMENT_STATUS_ON_IN_PROGRESS = "IN_PROGRESS"
APPOINTMENT_STATUS_ON_COMPLETED = "COMPLETED"


def _get_models():
    """Lấy động các model liên quan để tránh lỗi import cứng trước khi N1/N5 merge."""
    Examination = apps.get_model("examinations", "Examination")
    ExaminationService = apps.get_model("examinations", "ExaminationService")
    Appointment = apps.get_model("appointments", "Appointment")
    Service = apps.get_model("clinic", "Service")
    return Examination, ExaminationService, Appointment, Service


def _sync_appointment_status(appointment, target_status):
    """
    Đồng bộ trạng thái sang Appointment nếu giá trị target_status tồn tại
    trong danh sách choices của N1 (không tự ý ghi giá trị ngoài quy ước).
    """
    status_field = appointment._meta.get_field("status")
    valid_choices = {choice[0] for choice in (status_field.choices or [])}
    if not valid_choices or target_status in valid_choices:
        appointment.status = target_status
        appointment.save(update_fields=["status"])


def get_daily_queue_data(target_date=None):
    """
    EXM-01: Lấy dữ liệu màn hình hàng đợi trong ngày:
    - Danh sách lịch hẹn hợp lệ hôm nay chưa check-in (từ Appointment của N1).
    - Danh sách lượt khám đã check-in sắp xếp theo queue_number.
    """
    Examination, _, Appointment, _ = _get_models()
    today = target_date or timezone.localdate()

    # Lọc lịch hẹn trong ngày theo tên trường ngày hẹn của N1 (tương thích appointment_date / date / scheduled_at)
    apt_field_names = {f.name for f in Appointment._meta.get_fields()}
    date_filter = {}
    if "appointment_date" in apt_field_names:
        date_filter["appointment_date"] = today
    elif "date" in apt_field_names:
        date_filter["date"] = today
    elif "scheduled_at" in apt_field_names:
        date_filter["scheduled_at__date"] = today

    pending_appointments = (
        Appointment.objects.filter(
            **date_filter,
            status__in=APPOINTMENT_CHECKIN_ALLOWED_STATUSES,
            examination__isnull=True,
        )
        .select_related("patient", "doctor")
        .order_by("id")
    )

    examinations_today = (
        Examination.objects.filter(queue_date=today)
        .select_related("appointment", "appointment__patient", "appointment__doctor")
        .order_by("queue_number", "checked_in_at")
    )

    return {
        "queue_date": today,
        "pending_appointments": pending_appointments,
        "examinations_today": examinations_today,
    }


@transaction.atomic
def checkin_appointment(appointment_id):
    """
    EXM-01: Tiếp nhận (Check-in) từ Appointment hợp lệ:
    - Khóa dòng Appointment (select_for_update) để chống bấm trùng 2 lần tạo 2 phiếu.
    - Kiểm tra trạng thái Appointment đúng quy ước N1 và chưa có Examination.
    - Cấp số thứ tự queue_number tăng dần theo queue_date.
    - Đồng bộ trạng thái Appointment sang CHECKED_IN.
    """
    Examination, _, Appointment, _ = _get_models()
    today = timezone.localdate()

    appointment = Appointment.objects.select_for_update().get(pk=appointment_id)

    # 1. Không check-in trùng một lịch hẹn
    if Examination.objects.filter(appointment=appointment).exists():
        raise ValidationError("Lịch hẹn này đã được check-in trước đó.")

    # 2. Kiểm tra trạng thái Appointment theo quy ước với N1
    if appointment.status not in APPOINTMENT_CHECKIN_ALLOWED_STATUSES:
        raise ValidationError(
            f"Lịch hẹn đang ở trạng thái '{appointment.status}', không thể thực hiện check-in."
        )

    # 3. Cấp số thứ tự theo ngày (queue_date) và tạo Examination
    for _ in range(3):
        last_num = (
            Examination.objects.filter(queue_date=today).aggregate(max_num=Max("queue_number"))["max_num"]
            or 0
        )
        next_queue_number = last_num + 1
        try:
            with transaction.atomic():
                examination = Examination.objects.create(
                    appointment=appointment,
                    queue_date=today,
                    queue_number=next_queue_number,
                    checked_in_at=timezone.now(),
                    status=Examination.Status.WAITING,
                )
                break
        except IntegrityError:
            continue
    else:
        raise ValidationError("Hệ thống đang bận cấp số thứ tự, vui lòng thử lại.")

    # 4. Đồng bộ trạng thái Appointment theo quy ước N1
    _sync_appointment_status(appointment, APPOINTMENT_STATUS_ON_CHECKIN)
    return examination


@transaction.atomic
def start_examination(examination_id):
    """
    EXM-02: Bác sĩ bắt đầu khám:
    - Chuyển trạng thái từ WAITING sang IN_PROGRESS và ghi nhận started_at.
    """
    Examination, _, _, _ = _get_models()
    examination = Examination.objects.select_for_update().select_related("appointment").get(pk=examination_id)

    if examination.status in (Examination.Status.COMPLETED, Examination.Status.CANCELLED):
        raise ValidationError("Lượt khám đã kết thúc hoặc đã hủy, không thể bắt đầu lại.")

    if examination.status == Examination.Status.WAITING:
        examination.status = Examination.Status.IN_PROGRESS
        if not examination.started_at:
            examination.started_at = timezone.now()
        examination.save(update_fields=["status", "started_at", "updated_at"])
        _sync_appointment_status(examination.appointment, APPOINTMENT_STATUS_ON_IN_PROGRESS)

    return examination


@transaction.atomic
def update_examination_clinical_record(examination_id, clinical_data):
    """
    EXM-02 & EXM-04: Bác sĩ cập nhật kết quả khám lâm sàng:
    - Tự động chuyển sang IN_PROGRESS nếu đang ở WAITING.
    - Chặn chỉnh sửa nếu lượt khám đã COMPLETED hoặc CANCELLED.
    """
    Examination, _, _, _ = _get_models()
    examination = Examination.objects.select_for_update().select_related("appointment").get(pk=examination_id)

    if examination.status in (Examination.Status.COMPLETED, Examination.Status.CANCELLED):
        raise ValidationError("Phiếu khám đã hoàn tất hoặc đã hủy, không thể chỉnh sửa hồ sơ.")

    if examination.status == Examination.Status.WAITING:
        examination.status = Examination.Status.IN_PROGRESS
        if not examination.started_at:
            examination.started_at = timezone.now()
        _sync_appointment_status(examination.appointment, APPOINTMENT_STATUS_ON_IN_PROGRESS)

    editable_fields = [
        "chief_complaint",
        "clinical_findings",
        "diagnosis",
        "treatment_plan",
        "notes",
    ]
    for field in editable_fields:
        if field in clinical_data:
            setattr(examination, field, clinical_data[field])

    examination.save()
    return examination


@transaction.atomic
def add_service_to_examination(examination_id, service_id, quantity=1, tooth_position="", notes=""):
    """
    EXM-03: Thêm dịch vụ thực hiện khi lượt khám chưa hoàn tất.
    - Chụp cứng đơn giá hiện tại của clinic.Service vào unit_price (chuẩn VNĐ decimal_places=0).
    """
    Examination, ExaminationService, _, Service = _get_models()
    examination = Examination.objects.select_for_update().get(pk=examination_id)

    if examination.status in (Examination.Status.COMPLETED, Examination.Status.CANCELLED):
        raise ValidationError("Lượt khám đã hoàn tất hoặc đã hủy, không thể thêm dịch vụ.")

    if quantity is None or int(quantity) < 1:
        raise ValidationError("Số lượng dịch vụ phải lớn hơn hoặc bằng 1.")

    service = Service.objects.get(pk=service_id)
    if hasattr(service, "is_active") and not service.is_active:
        raise ValidationError("Dịch vụ này hiện đang ngừng cung cấp.")

    # Chụp đơn giá hiện hành từ Service của N5
    snapshot_price = None
    for attr in ("price", "unit_price", "base_price", "fee"):
        val = getattr(service, attr, None)
        if val is not None:
            snapshot_price = Decimal(val)
            break
    if snapshot_price is None:
        raise ValidationError("Dịch vụ chưa được cấu hình đơn giá hợp lệ.")

    item = ExaminationService.objects.create(
        examination=examination,
        service=service,
        quantity=int(quantity),
        unit_price=snapshot_price,
        tooth_position=(tooth_position or "").strip(),
        notes=(notes or "").strip(),
    )
    return item


@transaction.atomic
def remove_service_from_examination(examination_id, item_id):
    """
    EXM-03: Xóa dịch vụ thực hiện khi lượt khám chưa hoàn tất.
    """
    Examination, ExaminationService, _, _ = _get_models()
    examination = Examination.objects.select_for_update().get(pk=examination_id)

    if examination.status in (Examination.Status.COMPLETED, Examination.Status.CANCELLED):
        raise ValidationError("Lượt khám đã hoàn tất hoặc đã hủy, không thể xóa dịch vụ.")

    item = ExaminationService.objects.get(pk=item_id, examination=examination)
    item.delete()


@transaction.atomic
def complete_examination(examination_id):
    """
    EXM-06: Hoàn tất lượt khám:
    - Kiểm tra điều kiện hoàn tất nghiệp vụ khám (phải có chẩn đoán diagnosis).
    - Chuyển Examination sang COMPLETED, ghi nhận completed_at.
    - Đồng bộ Appointment sang COMPLETED để N4 (billing) lập hóa đơn qua
      examination.appointment.patient và examination.services.
    """
    Examination, _, _, _ = _get_models()
    examination = Examination.objects.select_for_update().select_related("appointment").get(pk=examination_id)

    if examination.status == Examination.Status.CANCELLED:
        raise ValidationError("Lượt khám đã bị hủy, không thể hoàn tất.")

    if examination.status == Examination.Status.COMPLETED:
        return examination

    if not (examination.diagnosis or "").strip():
        raise ValidationError("Vui lòng nhập chẩn đoán (diagnosis) trước khi hoàn tất lượt khám.")

    now = timezone.now()
    if not examination.started_at:
        examination.started_at = now
    examination.completed_at = now
    examination.status = Examination.Status.COMPLETED
    examination.save(update_fields=["started_at", "completed_at", "status", "updated_at"])

    # Đồng bộ Appointment sang COMPLETED để N4 lập hóa đơn
    _sync_appointment_status(examination.appointment, APPOINTMENT_STATUS_ON_COMPLETED)
    return examination