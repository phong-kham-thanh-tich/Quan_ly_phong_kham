from datetime import date, datetime, time

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch
from django.shortcuts import render
from django.utils import timezone

from accounts.models import User
from clinic.models import Employee
from patients.models import Patient, PatientAccountLink


def home(request):
    """Project landing page showing the agreed main business flow."""
    return render(request, "core/home.html")


@login_required(login_url="accounts:staff_login")
def receptionist_dashboard(request):
    """Show the patient overview reserved for working receptionists."""

    if (
        request.user.role != User.Role.RECEPTIONIST
        or not request.user.employee_id
    ):
        raise PermissionDenied

    employee = request.user.employee
    if employee.status != Employee.Status.WORKING:
        raise PermissionDenied

    local_now = timezone.localtime()
    today = timezone.localdate()
    weekday_names = (
        "Thứ Hai",
        "Thứ Ba",
        "Thứ Tư",
        "Thứ Năm",
        "Thứ Sáu",
        "Thứ Bảy",
        "Chủ Nhật",
    )
    month_start = today.replace(day=1)
    if month_start.month == 12:
        next_month_start = date(month_start.year + 1, 1, 1)
    else:
        next_month_start = date(month_start.year, month_start.month + 1, 1)

    current_timezone = timezone.get_current_timezone()
    month_start_datetime = timezone.make_aware(
        datetime.combine(month_start, time.min),
        current_timezone,
    )
    next_month_start_datetime = timezone.make_aware(
        datetime.combine(next_month_start, time.min),
        current_timezone,
    )

    if local_now.hour < 12:
        greeting = "Chào buổi sáng"
    elif local_now.hour < 18:
        greeting = "Chào buổi chiều"
    else:
        greeting = "Chào buổi tối"

    active_links = PatientAccountLink.objects.filter(
        status=PatientAccountLink.Status.ACTIVE,
    )
    recent_patients = (
        Patient.objects.prefetch_related(
            Prefetch(
                "account_links",
                queryset=active_links,
                to_attr="active_account_links",
            )
        )
        .order_by("-created_at", "-pk")[:6]
    )

    return render(
        request,
        "core/receptionist_dashboard.html",
        {
            "employee": employee,
            "greeting": greeting,
            "current_date": today,
            "weekday_name": weekday_names[today.weekday()],
            "total_patients": Patient.objects.count(),
            "new_patients_this_month": Patient.objects.filter(
                created_at__gte=month_start_datetime,
                created_at__lt=next_month_start_datetime,
            ).count(),
            "following_patients": Patient.objects.filter(
                record_status=Patient.RecordStatus.FOLLOWING,
            ).count(),
            "recent_patients": recent_patients,
        },
    )
