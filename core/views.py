from datetime import date, datetime, time, timedelta

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch
from django.shortcuts import render
from django.utils import timezone

from accounts.models import User
from appointments.models import Appointment
from billing.models import Invoice
from clinic.models import Employee
from examinations.models import Examination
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


@login_required(login_url="accounts:staff_login")
def manager_dashboard(request):
    """Show aggregate clinic operations for active managers and admins."""

    role_job_titles = {
        User.Role.MANAGER: Employee.JobTitle.MANAGER,
        User.Role.ADMIN: Employee.JobTitle.ADMIN,
    }
    expected_job_title = role_job_titles.get(request.user.role)
    if (
        expected_job_title is None
        or not request.user.is_active
        or request.user.status != User.Status.ACTIVE
        or not request.user.employee_id
    ):
        raise PermissionDenied

    employee = request.user.employee
    if (
        employee.job_title != expected_job_title
        or employee.status != Employee.Status.WORKING
    ):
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
    current_timezone = timezone.get_current_timezone()
    day_start = timezone.make_aware(
        datetime.combine(today, time.min),
        current_timezone,
    )
    next_day_start = timezone.make_aware(
        datetime.combine(today + timedelta(days=1), time.min),
        current_timezone,
    )

    if local_now.hour < 12:
        greeting = "Chào buổi sáng"
    elif local_now.hour < 18:
        greeting = "Chào buổi chiều"
    else:
        greeting = "Chào buổi tối"

    return render(
        request,
        "core/manager_dashboard.html",
        {
            "employee": employee,
            "greeting": greeting,
            "current_date": today,
            "weekday_name": weekday_names[today.weekday()],
            "appointments_today": Appointment.objects.filter(
                start_at__gte=day_start,
                start_at__lt=next_day_start,
            ).exclude(
                status__in=(
                    Appointment.Status.CANCELLED,
                    Appointment.Status.NO_SHOW,
                ),
            ).count(),
            "examinations_today": Examination.objects.filter(
                queue_date=today,
            ).exclude(
                status=Examination.Status.CANCELLED,
            ).count(),
            "working_employees": Employee.objects.filter(
                status=Employee.Status.WORKING,
            ).count(),
            "unpaid_invoices": Invoice.objects.filter(
                status=Invoice.Status.UNPAID,
            ).count(),
        },
    )
