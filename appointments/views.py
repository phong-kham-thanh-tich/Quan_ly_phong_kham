
"""Views for appointment booking and appointment lists (N1)."""

from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render

from accounts.models import User
from clinic.models import Service
from patients.models import PatientAccountLink

from .forms import BOOKING_ROLES, STAFF_BOOKING_ROLES, AppointmentBookingForm
from .models import Appointment
from .services import (
    AppointmentSlotUnavailable,
    cancel_appointment,
    confirm_appointment,
    create_appointment,
    mark_appointment_no_show,
)


def _require_roles(user, allowed_roles):
    """Require an active authenticated user with an allowed role."""
    if (
        not user.is_authenticated
        or user.status != User.Status.ACTIVE
        or not user.is_active
        or user.role not in allowed_roles
    ):
        raise PermissionDenied


def index(request):
    """Show active clinic services as the entry point to appointment booking."""
    services = Service.objects.filter(
        status=Service.Status.ACTIVE
    ).order_by("name", "pk")

    can_book = (
        request.user.is_authenticated
        and request.user.status == User.Status.ACTIVE
        and request.user.is_active
        and request.user.role in BOOKING_ROLES
    )

    return render(
        request,
        "appointments/service_list.html",
        {
            "services": services,
            "can_book": can_book,
        },
    )


@login_required
def create(request):
    """Create an appointment through the booking form and service layer."""
    _require_roles(request.user, BOOKING_ROLES)

    # GET is used only to reload dependent choices.
    # It must never create an appointment.
    is_choice_reload = (
        request.method == "GET"
        and any(
            key in request.GET
            for key in ("load_patients", "load_schedules")
        )
    )

    # Preserve GET parameters as initial values, not bound form data.
    form_initial = request.GET.dict() if is_choice_reload else None

    form = AppointmentBookingForm(
        request.POST if request.method == "POST" else None,
        request=request,
        initial=form_initial,
    )

    is_staff_booking = request.user.role in STAFF_BOOKING_ROLES

    # Preserve the selected active service.
    if request.method == "GET":
        service_id = request.GET.get("service_id", "").strip()

        if service_id:
            try:
                service_pk = Service._meta.pk.to_python(service_id)
            except (TypeError, ValueError, ValidationError):
                service_pk = None

            service = None

            if service_pk is not None:
                service = Service.objects.filter(
                    pk=service_pk,
                    status=Service.Status.ACTIVE,
                ).first()

            if service is None:
                messages.warning(
                    request,
                    "Dịch vụ được chọn không tồn tại hoặc hiện không hoạt động.",
                )
            else:
                form.initial["service"] = service.pk

    # Only POST requests can create appointments.
    if request.method == "POST" and form.is_valid():
        try:
            appointment = create_appointment(
                patient=form.cleaned_data["patient"],
                doctor=form.cleaned_data["doctor"],
                service=form.cleaned_data["service"],
                work_schedule=form.cleaned_data["work_schedule"],
                start_at=form.cleaned_data["start_at"],
                appointment_type=form.cleaned_data["appointment_type"],
                source=form.cleaned_data["source"],
                request=request,
                booking_note=form.cleaned_data["booking_note"],
                parent_appointment=form.cleaned_data["parent_appointment"],
            )

        except AppointmentSlotUnavailable as exc:
            form.add_error(None, exc.messages[0])

        except ValidationError as exc:
            form.add_error(None, "; ".join(exc.messages))

        else:
            messages.success(request, "Đặt lịch thành công.")
            return redirect("appointments:detail", pk=appointment.pk)

    return render(
        request,
        "appointments/appointment_form.html",
        {
            "form": form,
            "is_staff_booking": is_staff_booking,
        },
    )


@login_required
def mine(request):
    """List appointments belonging to patients actively linked to the user."""
    _require_roles(request.user, {User.Role.PATIENT})

    appointments = (
        Appointment.objects.filter(
            patient__account_links__user=request.user,
            patient__account_links__status=PatientAccountLink.Status.ACTIVE,
        )
        .select_related(
            "patient",
            "doctor",
            "service",
            "work_schedule",
        )
        .distinct()
        .order_by("-start_at", "-pk")
    )

    return render(
        request,
        "appointments/appointment_list.html",
        {
            "appointments": appointments,
            "list_scope": "patient",
        },
    )


@login_required
def staff_list(request):
    """List appointments for authorized reception and management staff."""
    _require_roles(request.user, STAFF_BOOKING_ROLES)

    appointments = Appointment.objects.select_related(
        "patient",
        "doctor",
        "service",
        "work_schedule",
    )

    date_value = request.GET.get("date", "").strip()

    if date_value:
        try:
            selected_date = datetime.strptime(
                date_value,
                "%Y-%m-%d",
            ).date()
        except ValueError:
            messages.warning(
                request,
                "Định dạng ngày không hợp lệ (dùng YYYY-MM-DD).",
            )
        else:
            appointments = appointments.filter(
                start_at__date=selected_date,
            )

    status_filter = request.GET.get("status", "").strip()

    if status_filter in Appointment.Status.values:
        appointments = appointments.filter(status=status_filter)
    else:
        status_filter = ""

    appointments = appointments.order_by("start_at", "pk")

    return render(
        request,
        "appointments/appointment_list.html",
        {
            "appointments": appointments,
            "list_scope": "staff",
            "selected_date": date_value,
            "status_filter": status_filter,
            "status_choices": Appointment.Status.choices,
        },
    )


@login_required
def detail(request, pk):
    """Display an appointment only within the current user's access scope."""
    if request.user.role == User.Role.PATIENT:
        _require_roles(request.user, {User.Role.PATIENT})

        appointments = Appointment.objects.filter(
            patient__account_links__user=request.user,
            patient__account_links__status=PatientAccountLink.Status.ACTIVE,
        )

    elif request.user.role in STAFF_BOOKING_ROLES:
        _require_roles(request.user, STAFF_BOOKING_ROLES)
        appointments = Appointment.objects.all()

    else:
        raise PermissionDenied

    appointment = get_object_or_404(
        appointments.select_related(
            "patient",
            "doctor",
            "service",
            "work_schedule",
            "parent_appointment",
        ).distinct(),
        pk=pk,
    )

    return render(
        request,
        "appointments/appointment_detail.html",
        {
            "appointment": appointment,
            "can_manage_appointment": request.user.role in STAFF_BOOKING_ROLES,
            "can_cancel_appointment": (
                request.user.role in STAFF_BOOKING_ROLES
                or request.user.role == User.Role.PATIENT
            ),
        },
    )

@login_required
@require_POST
def confirm(request, pk):
    """Confirm a pending appointment. Staff only."""
    _require_roles(request.user, STAFF_BOOKING_ROLES)

    appointment = get_object_or_404(Appointment, pk=pk)

    try:
        confirm_appointment(appointment, actor=request.user)
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    else:
        messages.success(request, "Xác nhận lịch hẹn thành công.")

    return redirect("appointments:detail", pk=pk)


@login_required
@require_POST
def cancel(request, pk):
    """Cancel an appointment by its patient or authorized staff."""
    _require_roles(
        request.user,
        STAFF_BOOKING_ROLES | {User.Role.PATIENT},
    )

    appointment = get_object_or_404(Appointment, pk=pk)
    cancel_reason = request.POST.get("cancel_reason", "").strip()

    if not cancel_reason:
        messages.error(request, "Vui lòng nhập lý do hủy lịch.")
        return redirect("appointments:detail", pk=pk)

    try:
        cancel_appointment(
            appointment,
            actor=request.user,
            cancel_reason=cancel_reason,
        )
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    else:
        messages.success(request, "Hủy lịch hẹn thành công.")

    return redirect("appointments:detail", pk=pk)


@login_required
@require_POST
def no_show(request, pk):
    """Mark a confirmed appointment as no-show. Staff only."""
    _require_roles(request.user, STAFF_BOOKING_ROLES)

    appointment = get_object_or_404(Appointment, pk=pk)

    try:
        mark_appointment_no_show(appointment, actor=request.user)
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    else:
        messages.success(request, "Đã đánh dấu khách hàng vắng mặt.")

    return redirect("appointments:detail", pk=pk)
