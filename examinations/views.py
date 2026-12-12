from django.apps import apps
from django.contrib import messages
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db.models import F, Sum
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from . import services


def examination_queue(request):
    """EXM-01: Hiển thị màn hình hàng đợi bệnh nhân & danh sách lịch hẹn chờ check-in."""
    context = services.get_daily_queue_data()
    return render(request, "examinations/queue.html", context)


@require_POST
def checkin_appointment(request, appointment_id):
    """EXM-01: Thực hiện check-in từ Appointment hợp lệ và cấp số thứ tự trong ngày."""
    try:
        examination = services.checkin_appointment(appointment_id)
        messages.success(
            request,
            f"Check-in thành công! Số thứ tự hàng đợi: #{examination.queue_number}.",
        )
        return redirect("examinations:detail", pk=examination.pk)
    except ObjectDoesNotExist:
        messages.error(request, "Không tìm thấy lịch hẹn yêu cầu.")
    except ValidationError as exc:
        messages.error(request, exc.message)
    return redirect("examinations:queue")


def examination_detail(request, pk):
    """EXM-02 & EXM-04: Bác sĩ bắt đầu khám, xem và cập nhật hồ sơ khám lâm sàng."""
    Examination = apps.get_model("examinations", "Examination")
    Service = apps.get_model("clinic", "Service")

    try:
        examination = (
            Examination.objects.select_related(
                "appointment",
                "appointment__patient",
                "appointment__doctor",
            )
            .prefetch_related("services", "services__service")
            .get(pk=pk)
        )
    except ObjectDoesNotExist:
        messages.error(request, "Không tìm thấy phiếu khám.")
        return redirect("examinations:queue")

    if request.method == "POST":
        action = request.POST.get("action", "save")
        try:
            if action == "start":
                services.start_examination(examination.pk)
                messages.success(request, "Đã bắt đầu lượt khám.")
            else:
                clinical_data = {
                    "chief_complaint": request.POST.get("chief_complaint", ""),
                    "clinical_findings": request.POST.get("clinical_findings", ""),
                    "diagnosis": request.POST.get("diagnosis", ""),
                    "treatment_plan": request.POST.get("treatment_plan", ""),
                    "notes": request.POST.get("notes", ""),
                }
                services.update_examination_clinical_record(examination.pk, clinical_data)
                messages.success(request, "Đã lưu thông tin hồ sơ khám.")
        except ValidationError as exc:
            messages.error(request, exc.message)
        return redirect("examinations:detail", pk=examination.pk)

    available_services = Service.objects.all().order_by("id")
    if hasattr(Service, "is_active"):
        available_services = available_services.filter(is_active=True)

    total_amount = (
        examination.services.aggregate(total=Sum(F("quantity") * F("unit_price")))["total"]
        or 0
    )

    context = {
        "examination": examination,
        "examination_services": examination.services.all(),
        "available_services": available_services,
        "total_amount": total_amount,
        "is_locked": examination.status in ("COMPLETED", "CANCELLED"),
    }
    return render(request, "examinations/detail.html", context)


@require_POST
def add_examination_service(request, pk):
    """EXM-03: Thêm dịch vụ thực hiện khi lượt khám chưa hoàn tất."""
    service_id = request.POST.get("service_id")
    quantity = request.POST.get("quantity", 1)
    tooth_position = request.POST.get("tooth_position", "")
    notes = request.POST.get("notes", "")

    try:
        services.add_service_to_examination(
            examination_id=pk,
            service_id=service_id,
            quantity=quantity,
            tooth_position=tooth_position,
            notes=notes,
        )
        messages.success(request, "Đã thêm dịch vụ điều trị vào phiếu khám.")
    except ObjectDoesNotExist:
        messages.error(request, "Phiếu khám hoặc dịch vụ không tồn tại.")
    except (ValidationError, ValueError) as exc:
        msg = exc.message if isinstance(exc, ValidationError) else "Dữ liệu dịch vụ không hợp lệ."
        messages.error(request, msg)

    return redirect("examinations:detail", pk=pk)


@require_POST
def remove_examination_service(request, pk, item_id):
    """EXM-03: Xóa dịch vụ thực hiện khi lượt khám chưa hoàn tất."""
    try:
        services.remove_service_from_examination(examination_id=pk, item_id=item_id)
        messages.success(request, "Đã xóa dịch vụ khỏi phiếu khám.")
    except ObjectDoesNotExist:
        messages.error(request, "Không tìm thấy dịch vụ cần xóa.")
    except ValidationError as exc:
        messages.error(request, exc.message)

    return redirect("examinations:detail", pk=pk)


@require_POST
def complete_examination(request, pk):
    """EXM-06: Hoàn tất lượt khám và đồng bộ trạng thái Appointment cho N4 lập hóa đơn."""
    try:
        services.complete_examination(examination_id=pk)
        messages.success(
            request,
            "Đã hoàn tất lượt khám và chuyển dữ liệu sang bộ phận thu ngân lập hóa đơn.",
        )
    except ObjectDoesNotExist:
        messages.error(request, "Không tìm thấy phiếu khám.")
    except ValidationError as exc:
        messages.error(request, exc.message)

    return redirect("examinations:detail", pk=pk)