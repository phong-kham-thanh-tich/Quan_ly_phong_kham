from datetime import datetime
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render

from .forms import EmployeeForm, ServiceForm, WorkScheduleForm
from .models import Employee, Service, WorkSchedule

UserModel = get_user_model()
ADMIN_ROLES = {
    getattr(getattr(UserModel, "Role", None), "ADMIN", "admin"),
    getattr(getattr(UserModel, "Role", None), "MANAGER", "manager"),
}


def _require_config_access(user):
    if not user or not user.is_authenticated:
        raise PermissionDenied
    if user.is_superuser or user.is_staff:
        return
    role = getattr(user, "role", None)
    if role not in ADMIN_ROLES:
        raise PermissionDenied


@login_required
def index(request):
    """Trang tổng quan quản trị cấu hình phòng khám."""
    _require_config_access(request.user)
    return render(
        request,
        "clinic/config_index.html",
        {
            "service_count": Service.objects.count(),
            "active_service_count": Service.objects.filter(status=Service.Status.ACTIVE).count(),
            "employee_count": Employee.objects.count(),
            "working_employee_count": Employee.objects.filter(status=Employee.Status.WORKING).count(),
            "schedule_count": WorkSchedule.objects.count(),
        },
    )


# --- 1. Quản lý dịch vụ ---


@login_required
def service_list(request):
    _require_config_access(request.user)
    keyword = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "").strip()

    services = Service.objects.all()
    if keyword:
        services = services.filter(code__icontains=keyword) | Service.objects.filter(name__icontains=keyword)
        services = services.distinct()
    if status_filter in Service.Status.values:
        services = services.filter(status=status_filter)

    return render(
        request,
        "clinic/service_list.html",
        {"services": services, "keyword": keyword, "status_filter": status_filter},
    )


@login_required
def service_detail(request, pk):
    _require_config_access(request.user)
    service = get_object_or_404(Service, pk=pk)
    return render(request, "clinic/service_detail.html", {"service": service})


@login_required
def service_create(request):
    _require_config_access(request.user)
    form = ServiceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                service = form.save()
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Đã thêm dịch vụ mới.")
            return redirect("clinic:service_detail", pk=service.pk)
    return render(request, "clinic/service_form.html", {"form": form, "page_title": "Thêm dịch vụ"})


@login_required
def service_update(request, pk):
    _require_config_access(request.user)
    service = get_object_or_404(Service, pk=pk)
    form = ServiceForm(request.POST or None, instance=service)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                service = form.save()
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Đã cập nhật dịch vụ.")
            return redirect("clinic:service_detail", pk=service.pk)
    return render(
        request,
        "clinic/service_form.html",
        {"form": form, "service": service, "page_title": "Chỉnh sửa dịch vụ"},
    )


@login_required
def service_toggle_status(request, pk):
    """Kích hoạt hoặc ngừng cung cấp dịch vụ."""
    _require_config_access(request.user)
    if request.method != "POST":
        raise PermissionDenied
    service = get_object_or_404(Service, pk=pk)
    with transaction.atomic():
        service.status = (
            Service.Status.INACTIVE
            if service.status == Service.Status.ACTIVE
            else Service.Status.ACTIVE
        )
        service.save(update_fields=["status", "updated_at"])
    messages.success(request, f"Đã đổi trạng thái dịch vụ sang: {service.get_status_display()}.")
    return redirect("clinic:service_list")


# --- 2. Quản lý nhân viên ---


@login_required
def employee_list(request):
    _require_config_access(request.user)
    status_filter = request.GET.get("status", "").strip()
    employees = Employee.objects.all()
    if status_filter in Employee.Status.values:
        employees = employees.filter(status=status_filter)
    return render(
        request,
        "clinic/employee_list.html",
        {"employees": employees, "status_filter": status_filter},
    )


@login_required
def employee_detail(request, pk):
    _require_config_access(request.user)
    employee = get_object_or_404(Employee, pk=pk)
    return render(request, "clinic/employee_detail.html", {"employee": employee})


@login_required
def employee_create(request):
    _require_config_access(request.user)
    form = EmployeeForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                employee = form.save()
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Đã thêm hồ sơ nhân viên. Phối hợp N2 nếu cần cấp tài khoản đăng nhập.")
            return redirect("clinic:employee_detail", pk=employee.pk)
    return render(request, "clinic/employee_form.html", {"form": form, "page_title": "Thêm nhân viên"})


@login_required
def employee_update(request, pk):
    _require_config_access(request.user)
    employee = get_object_or_404(Employee, pk=pk)
    form = EmployeeForm(request.POST or None, request.FILES or None, instance=employee)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                employee = form.save()
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            msg = "Đã cập nhật hồ sơ nhân viên."
            if employee.status == Employee.Status.TERMINATED:
                msg += " Nhân viên đã nghỉ việc: cần phối hợp N2 khóa tài khoản đăng nhập liên kết."
            messages.success(request, msg)
            return redirect("clinic:employee_detail", pk=employee.pk)
    return render(
        request,
        "clinic/employee_form.html",
        {"form": form, "employee": employee, "page_title": "Chỉnh sửa nhân viên"},
    )


# --- 3. Quản lý lịch làm việc ---


@login_required
def schedule_list(request):
    """Xem lịch làm việc theo ngày và/hoặc nhân viên."""
    _require_config_access(request.user)
    date_str = request.GET.get("date", "").strip()
    employee_id = request.GET.get("employee", "").strip()

    schedules = WorkSchedule.objects.select_related("employee").all()
    if date_str:
        try:
            selected_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            schedules = schedules.filter(work_date=selected_date)
        except ValueError:
            messages.warning(request, "Định dạng ngày lọc không hợp lệ (dùng YYYY-MM-DD).")

    if employee_id.isdigit():
        schedules = schedules.filter(employee_id=int(employee_id))

    return render(
        request,
        "clinic/schedule_list.html",
        {
            "schedules": schedules,
            "employees": Employee.objects.all(),
            "selected_date": date_str,
            "selected_employee": employee_id,
        },
    )


@login_required
def schedule_create(request):
    _require_config_access(request.user)
    form = WorkScheduleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                list(
                    WorkSchedule.objects.select_for_update().filter(
                        employee=form.cleaned_data["employee"],
                        work_date=form.cleaned_data["work_date"],
                    )
                )
                form.save()
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Đã lập lịch làm việc.")
            return redirect("clinic:schedule_list")
    return render(request, "clinic/schedule_form.html", {"form": form, "page_title": "Lập lịch làm việc"})


@login_required
def schedule_update(request, pk):
    _require_config_access(request.user)
    schedule = get_object_or_404(WorkSchedule, pk=pk)
    form = WorkScheduleForm(request.POST or None, instance=schedule)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                list(
                    WorkSchedule.objects.select_for_update().filter(
                        employee=form.cleaned_data["employee"],
                        work_date=form.cleaned_data["work_date"],
                    )
                )
                form.save()
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Đã cập nhật lịch làm việc.")
            return redirect("clinic:schedule_list")
    return render(
        request,
        "clinic/schedule_form.html",
        {"form": form, "schedule": schedule, "page_title": "Chỉnh sửa lịch làm việc"},
    )


@login_required
def schedule_set_status(request, pk, action):
    """Hủy lịch hoặc đánh dấu hoàn thành lịch làm việc."""
    _require_config_access(request.user)
    if request.method != "POST":
        raise PermissionDenied
    schedule = get_object_or_404(WorkSchedule, pk=pk)
    target_map = {
        "cancel": WorkSchedule.Status.CANCELLED,
        "complete": WorkSchedule.Status.COMPLETED,
    }
    if action not in target_map:
        raise PermissionDenied

    with transaction.atomic():
        locked = WorkSchedule.objects.select_for_update().get(pk=schedule.pk)
        locked.status = target_map[action]
        locked.save(update_fields=["status", "updated_at"])

    messages.success(request, f"Đã cập nhật trạng thái lịch sang: {locked.get_status_display()}.")
    return redirect("clinic:schedule_list")