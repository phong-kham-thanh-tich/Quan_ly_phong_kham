from decimal import Decimal
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from appointments.models import Appointment
from appointments.services import (
    check_in_appointment as n1_check_in_appointment,
    complete_appointment as n1_complete_appointment,
    start_appointment as n1_start_appointment,
)
from clinic.models import Employee, Service
from .models import Examination, ExaminationService


def _get_active_employee(user):
    """Lấy hồ sơ Employee đang làm việc của user hiện tại."""
    if user is None or not getattr(user, "is_authenticated", False):
        raise PermissionDenied("Bạn cần đăng nhập để thực hiện thao tác này.")

    employee = getattr(user, "employee", None)
    if employee is None and getattr(user, "employee_id", None):
        employee = Employee.objects.filter(pk=user.employee_id).first()

    if employee is None:
        raise PermissionDenied("Tài khoản chưa được liên kết với hồ sơ nhân viên.")

    if employee.status != Employee.Status.WORKING:
        raise PermissionDenied("Nhân viên hiện không ở trạng thái đang làm việc.")

    return employee


def _require_checkin_permission(user):
    """Chỉ lễ tân, quản lý hoặc admin được phép thực hiện check-in."""
    employee = _get_active_employee(user)
    allowed_titles = {
        Employee.JobTitle.RECEPTIONIST,
        Employee.JobTitle.MANAGER,
        Employee.JobTitle.ADMIN,
    }
    if employee.job_title not in allowed_titles:
        raise PermissionDenied(
            "Chỉ lễ tân, quản lý hoặc quản trị hệ thống mới có quyền check-in."
        )
    return employee


def _require_assigned_doctor(user, examination):
    """Chỉ bác sĩ được phân công trên lịch hẹn mới được bắt đầu khám, chỉnh sửa và hoàn thành."""
    employee = _get_active_employee(user)
    if employee.job_title != Employee.JobTitle.DOCTOR:
        raise PermissionDenied("Chỉ bác sĩ mới được phép thao tác trên phiếu khám.")

    if examination.appointment.doctor_id != employee.id:
        raise PermissionDenied(
            "Bạn không phải bác sĩ được phân công cho phiếu khám này."
        )
    return employee


@transaction.atomic
def checkin_appointment(appointment_id, user=None):
    """
    EXM-01 & EXM-02:
    - Kiểm tra quyền lễ tân / quản lý / admin.
    - Khóa Appointment, chỉ chấp nhận trạng thái CONFIRMED (không chấp nhận SCHEDULED/PENDING).
    - Gọi transition service dùng chung `check_in_appointment()` của N1 để chuyển sang CHECKED_IN.
    - Cấp số thứ tự tăng dần theo ngày khám và tạo Examination (WAITING) trong cùng transaction.
    """
    _require_checkin_permission(user)

    appointment = (
        Appointment.objects.select_for_update()
        .select_related("patient", "doctor")
        .get(pk=appointment_id)
    )

    if appointment.status != Appointment.Status.CONFIRMED:
        raise ValidationError(
            "Chỉ chấp nhận check-in các lịch hẹn ở trạng thái Đã xác nhận (CONFIRMED)."
        )

    if Examination.objects.filter(appointment=appointment).exists():
        raise ValidationError("Lịch hẹn này đã được check-in trước đó.")

    appointment = n1_check_in_appointment(appointment, actor=user)

    queue_day = (
        timezone.localdate(appointment.start_at)
        if timezone.is_aware(appointment.start_at)
        else appointment.start_at.date()
    )

    for _ in range(3):
        try:
            with transaction.atomic():
                last_number = (
                    Examination.objects.select_for_update()
                    .filter(queue_date=queue_day)
                    .aggregate(max_num=Max("queue_number"))["max_num"]
                    or 0
                )
                examination = Examination.objects.create(
                    appointment=appointment,
                    queue_date=queue_day,
                    queue_number=last_number + 1,
                    status=Examination.Status.WAITING,
                )
                return examination
        except IntegrityError:
            continue

    raise ValidationError("Xung đột cấp số thứ tự hàng đợi, vui lòng thử lại.")


def get_daily_queue(target_date=None):
    """EXM-03: Lấy hàng đợi theo ngày hẹn Appointment.start_at__date."""
    if target_date is None:
        target_date = timezone.localdate()

    return (
        Examination.objects.select_related(
            "appointment",
            "appointment__patient",
            "appointment__doctor",
        )
        .filter(appointment__start_at__date=target_date)
        .order_by("queue_number", "id")
    )


@transaction.atomic
def start_examination(examination_id, user=None):
    """
    EXM-04: Bác sĩ được phân công bắt đầu khám (WAITING -> IN_PROGRESS)
    và gọi `start_appointment()` của N1 trong cùng transaction.
    """
    examination = (
        Examination.objects.select_for_update()
        .select_related("appointment", "appointment__doctor")
        .get(pk=examination_id)
    )
    _require_assigned_doctor(user, examination)

    if examination.status != Examination.Status.WAITING:
        raise ValidationError("Chỉ có thể bắt đầu khám từ trạng thái Đang chờ (WAITING).")

    examination.status = Examination.Status.IN_PROGRESS
    examination.started_at = timezone.now()
    examination.save(update_fields=["status", "started_at", "updated_at"])

    n1_start_appointment(examination.appointment, actor=user)
    return examination


@transaction.atomic
def update_examination_notes(examination_id, symptoms="", diagnosis="", clinical_notes="", user=None):
    """EXM-04: Bác sĩ được phân công cập nhật nội dung khám lâm sàng."""
    examination = (
        Examination.objects.select_for_update()
        .select_related("appointment", "appointment__doctor")
        .get(pk=examination_id)
    )
    _require_assigned_doctor(user, examination)

    if examination.status != Examination.Status.IN_PROGRESS:
        raise ValidationError("Chỉ được chỉnh sửa phiếu khám khi đang khám (IN_PROGRESS).")

    examination.symptoms = symptoms
    examination.diagnosis = diagnosis
    examination.clinical_notes = clinical_notes
    examination.save(update_fields=["symptoms", "diagnosis", "clinical_notes", "updated_at"])
    return examination


@transaction.atomic
def add_service_to_examination(
    examination_id, service_id, quantity=1, tooth_position="", notes="", user=None
):
    """EXM-05: Chỉ định dịch vụ có Service.status == Service.Status.ACTIVE và lưu snapshot đơn giá."""
    examination = (
        Examination.objects.select_for_update()
        .select_related("appointment", "appointment__doctor")
        .get(pk=examination_id)
    )
    _require_assigned_doctor(user, examination)

    if examination.status != Examination.Status.IN_PROGRESS:
        raise ValidationError("Chỉ được thêm dịch vụ khi phiếu khám đang ở trạng thái IN_PROGRESS.")

    if quantity is None or int(quantity) <= 0:
        raise ValidationError("Số lượng dịch vụ phải lớn hơn 0.")

    service = Service.objects.get(pk=service_id)
    if service.status != Service.Status.ACTIVE:
        raise ValidationError("Dịch vụ này hiện ngừng sử dụng, không thể chỉ định.")

    return ExaminationService.objects.create(
        examination=examination,
        service=service,
        quantity=int(quantity),
        unit_price=Decimal(service.price),
        tooth_position=tooth_position or "",
        notes=notes or "",
    )


@transaction.atomic
def remove_service_from_examination(examination_id, item_id, user=None):
    """EXM-05: Xóa dịch vụ khỏi phiếu khám đang thực hiện."""
    examination = (
        Examination.objects.select_for_update()
        .select_related("appointment", "appointment__doctor")
        .get(pk=examination_id)
    )
    _require_assigned_doctor(user, examination)

    if examination.status != Examination.Status.IN_PROGRESS:
        raise ValidationError("Chỉ được xóa dịch vụ khi phiếu khám đang ở trạng thái IN_PROGRESS.")

    item = ExaminationService.objects.get(pk=item_id, examination=examination)
    item.delete()


@transaction.atomic
def complete_examination(examination_id, user=None):
    """
    EXM-06: Bác sĩ được phân công hoàn thành phiếu khám (IN_PROGRESS -> COMPLETED)
    và gọi `complete_appointment()` của N1 trong cùng transaction để giải phóng AppointmentSlot.
    """
    examination = (
        Examination.objects.select_for_update()
        .select_related("appointment", "appointment__doctor")
        .get(pk=examination_id)
    )
    _require_assigned_doctor(user, examination)

    if examination.status != Examination.Status.IN_PROGRESS:
        raise ValidationError("Chỉ có thể hoàn thành phiếu khám đang ở trạng thái IN_PROGRESS.")

    if not (examination.diagnosis and examination.diagnosis.strip()):
        raise ValidationError("Vui lòng nhập chẩn đoán lâm sàng trước khi hoàn thành phiếu khám.")

    examination.status = Examination.Status.COMPLETED
    examination.completed_at = timezone.now()
    examination.save(update_fields=["status", "completed_at", "updated_at"])

    n1_complete_appointment(examination.appointment, actor=user)
    return examination