from datetime import datetime
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from appointments.models import Appointment
from clinic.models import Service
from .models import Examination
from .services import (
    add_service_to_examination,
    checkin_appointment,
    complete_examination,
    get_daily_queue,
    remove_service_from_examination,
    start_examination,
    update_examination_notes,
)


@login_required
def queue_view(request):
    date_str = request.GET.get("date")
    if date_str:
        try:
            selected_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            selected_date = timezone.localdate()
    else:
        selected_date = timezone.localdate()

    examinations = get_daily_queue(selected_date)
    confirmed_appointments = (
        Appointment.objects.select_related("patient", "doctor")
        .filter(
            start_at__date=selected_date,
            status=Appointment.Status.CONFIRMED,
            examination__isnull=True,
        )
        .order_by("start_at")
    )

    return render(
        request,
        "examinations/queue.html",
        {
            "selected_date": selected_date,
            "examinations": examinations,
            "confirmed_appointments": confirmed_appointments,
        },
    )


@login_required
@require_POST
def checkin_view(request, appointment_id):
    try:
        exam = checkin_appointment(appointment_id, user=request.user)
        messages.success(
            request,
            f"Check-in thành công! Số thứ tự của bệnh nhân là {exam.queue_number}.",
        )
    except (ValidationError, PermissionDenied, ObjectDoesNotExist) as exc:
        msg = exc.messages[0] if isinstance(exc, ValidationError) and hasattr(exc, "messages") else str(exc)
        messages.error(request, msg)
    return redirect("examinations:queue")


@login_required
@require_POST
def start_examination_view(request, pk):
    try:
        start_examination(pk, user=request.user)
        messages.success(request, "Đã bắt đầu phiên khám.")
    except (ValidationError, PermissionDenied, ObjectDoesNotExist) as exc:
        msg = exc.messages[0] if isinstance(exc, ValidationError) and hasattr(exc, "messages") else str(exc)
        messages.error(request, msg)
    return redirect("examinations:detail", pk=pk)


@login_required
def examination_detail(request, pk):
    examination = get_object_or_404(
        Examination.objects.select_related(
            "appointment",
            "appointment__patient",
            "appointment__doctor",
        ).prefetch_related("services", "services__service"),
        pk=pk,
    )

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "save_notes":
                update_examination_notes(
                    pk,
                    symptoms=request.POST.get("symptoms", ""),
                    diagnosis=request.POST.get("diagnosis", ""),
                    clinical_notes=request.POST.get("clinical_notes", ""),
                    user=request.user,
                )
                messages.success(request, "Đã lưu thông tin lâm sàng.")
            elif action == "add_service":
                add_service_to_examination(
                    pk,
                    service_id=request.POST.get("service_id"),
                    quantity=int(request.POST.get("quantity") or 1),
                    tooth_position=request.POST.get("tooth_position", ""),
                    notes=request.POST.get("notes", ""),
                    user=request.user,
                )
                messages.success(request, "Đã thêm dịch vụ vào phiếu khám.")
        except (ValidationError, PermissionDenied, ObjectDoesNotExist, ValueError) as exc:
            msg = exc.messages[0] if isinstance(exc, ValidationError) and hasattr(exc, "messages") else str(exc)
            messages.error(request, msg)
        return redirect("examinations:detail", pk=pk)

    available_services = Service.objects.filter(
        status=Service.Status.ACTIVE
    ).order_by("code", "name")

    return render(
        request,
        "examinations/detail.html",
        {
            "examination": examination,
            "available_services": available_services,
        },
    )


@login_required
@require_POST
def remove_service_view(request, pk, item_id):
    try:
        remove_service_from_examination(pk, item_id, user=request.user)
        messages.success(request, "Đã xóa dịch vụ khỏi phiếu khám.")
    except (ValidationError, PermissionDenied, ObjectDoesNotExist) as exc:
        msg = exc.messages[0] if isinstance(exc, ValidationError) and hasattr(exc, "messages") else str(exc)
        messages.error(request, msg)
    return redirect("examinations:detail", pk=pk)


@login_required
@require_POST
def complete_examination_view(request, pk):
    try:
        complete_examination(pk, user=request.user)
        messages.success(request, "Đã hoàn thành phiếu khám và đồng bộ lịch hẹn.")
    except (ValidationError, PermissionDenied, ObjectDoesNotExist) as exc:
        msg = exc.messages[0] if isinstance(exc, ValidationError) and hasattr(exc, "messages") else str(exc)
        messages.error(request, msg)
    return redirect("examinations:detail", pk=pk)