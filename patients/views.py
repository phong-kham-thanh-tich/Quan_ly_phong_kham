from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import User
from appointments.models import Appointment
from .forms import PatientForm, PatientAccountLinkForm
from .models import Patient, PatientAccountLink


def can_manage_patient_records(user):
    """Kiểm tra tài khoản có quyền quản lý hồ sơ bệnh nhân không."""

    return user.role in [
        User.Role.RECEPTIONIST,
        User.Role.MANAGER,
        User.Role.ADMIN,
    ]


def can_access_patient_module(user):
    """Bệnh nhân và nhân viên được phân quyền mới truy cập module."""

    return (
        user.role == User.Role.PATIENT
        or can_manage_patient_records(user)
    )


def get_accessible_patients(user):
    """Chỉ trả về những hồ sơ tài khoản được phép truy cập."""

    if user.role == User.Role.PATIENT:
        return Patient.objects.filter(
            account_links__user=user,
            account_links__status=PatientAccountLink.Status.ACTIVE,
        ).distinct()

    if can_manage_patient_records(user):
        return Patient.objects.all()

    return Patient.objects.none()


@login_required
def portal(request):
    """Show the patient portal using only profiles linked to this account."""

    if request.user.role != User.Role.PATIENT:
        raise PermissionDenied

    accessible_patients = get_accessible_patients(request.user)
    patient_profile = accessible_patients.order_by("full_name", "dob").first()
    accessible_patient_ids = accessible_patients.order_by().values("pk")

    upcoming_appointments = (
        Appointment.objects.filter(
            patient_id__in=accessible_patient_ids,
            start_at__gte=timezone.now(),
            status__in=(
                Appointment.Status.PENDING,
                Appointment.Status.CONFIRMED,
            ),
        )
        .select_related("patient", "doctor", "service")
        .order_by("start_at", "pk")
    )
    upcoming_appointment_count = upcoming_appointments.count()

    return render(
        request,
        "patients/patient_portal.html",
        {
            "patient_profile": patient_profile,
            "patient_profile_count": accessible_patients.count(),
            "upcoming_appointments": upcoming_appointments[:5],
            "upcoming_appointment_count": upcoming_appointment_count,
        },
    )


@login_required
def index(request):
    """Danh sách hồ sơ bệnh nhân."""

    if not can_access_patient_module(request.user):
        raise PermissionDenied

    patients = get_accessible_patients(request.user)
    patient_stats = {
        "total": patients.count(),
        "following": patients.filter(
            record_status=Patient.RecordStatus.FOLLOWING,
        ).count(),
        "not_following": patients.filter(
            record_status=Patient.RecordStatus.NOT_FOLLOWING,
        ).count(),
    }

    keyword = request.GET.get("q", "").strip()

    if keyword:
        patients = patients.filter(
            Q(code__icontains=keyword)
            | Q(full_name__icontains=keyword)
            | Q(phone__icontains=keyword)
        )

    patients = patients.order_by("full_name", "dob")

    return render(
        request,
        "patients/patient_list.html",
        {
            "patients": patients,
            "keyword": keyword,
            "patient_stats": patient_stats,
        },
    )


@login_required
def create(request):
    """Tạo hồ sơ bệnh nhân mới."""

    if not can_access_patient_module(request.user):
        raise PermissionDenied

    is_patient = request.user.role == User.Role.PATIENT

    form = PatientForm(
        request.POST or None,
        for_patient_account=is_patient,
    )

    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            patient = form.save(commit=False)
            patient.created_by = request.user
            patient.updated_by = request.user
            patient.save()

            if is_patient:
                PatientAccountLink.objects.create(
                    user=request.user,
                    patient=patient,
                    relationship=form.cleaned_data["relationship"],
                    linked_by=request.user,
                )

        messages.success(request, "Tạo hồ sơ bệnh nhân thành công.")

        return redirect("patients:detail", patient_id=patient.pk)

    return render(
        request,
        "patients/patient_form.html",
        {
            "form": form,
            "page_title": "Thêm hồ sơ bệnh nhân",
        },
    )


@login_required
def detail(request, patient_id):
    """Xem chi tiết hồ sơ bệnh nhân."""

    if not can_access_patient_module(request.user):
        raise PermissionDenied

    patient = get_object_or_404(
        get_accessible_patients(request.user),
        pk=patient_id,
    )

    has_active_link = patient.account_links.filter(
        status=PatientAccountLink.Status.ACTIVE
    ).exists()

    return render(
        request,
        "patients/patient_detail.html",
        {
            "patient": patient,
            "has_active_link": has_active_link,
        },
    )


@login_required
def update(request, patient_id):
    """Cập nhật hồ sơ bệnh nhân."""

    if not can_access_patient_module(request.user):
        raise PermissionDenied

    patient = get_object_or_404(
        get_accessible_patients(request.user),
        pk=patient_id,
    )

    # Lưu lại nội dung cũ trước khi ModelForm xử lý dữ liệu.
    original_medical_alerts = patient.medical_alerts

    form = PatientForm(
        request.POST or None,
        instance=patient,
    )

    if request.method == "POST" and form.is_valid():
        medical_alerts_changed = (
            form.cleaned_data["medical_alerts"]
            != original_medical_alerts
        )

        patient = form.save(commit=False)
        patient.updated_by = request.user

        # Nếu lưu ý y tế thay đổi, yêu cầu bác sĩ xác nhận lại.
        if medical_alerts_changed:
            patient.medical_alerts_status = (
                Patient.MedicalAlertsStatus.PATIENT_REPORTED
            )
            patient.medical_alerts_confirmed_by = None
            patient.medical_alerts_confirmed_at = None

        patient.save()

        messages.success(request, "Cập nhật hồ sơ thành công.")

        return redirect(
            "patients:detail",
            patient_id=patient.pk,
        )

    return render(
        request,
        "patients/patient_form.html",
        {
            "form": form,
            "patient": patient,
            "page_title": "Cập nhật hồ sơ bệnh nhân",
        },
    )


@login_required
def link_account(request, patient_id):
    """Liên kết tài khoản bệnh nhân với hồ sơ đã tồn tại."""

    if not can_manage_patient_records(request.user):
        raise PermissionDenied

    patient = get_object_or_404(Patient, pk=patient_id)

    active_link_exists = patient.account_links.filter(
        status=PatientAccountLink.Status.ACTIVE
    ).exists()

    if active_link_exists:
        messages.warning(
            request,
            "Hồ sơ này đã được liên kết với một tài khoản bệnh nhân.",
        )
        return redirect("patients:detail", patient_id=patient.pk)

    form = PatientAccountLinkForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                link = form.save(commit=False)
                link.patient = patient
                link.linked_by = request.user
                link.save()

        except IntegrityError:
            form.add_error(
                None,
                "Hồ sơ hoặc tài khoản đã có liên kết đang hoạt động.",
            )
        else:
            messages.success(request, "Liên kết tài khoản thành công.")
            return redirect("patients:detail", patient_id=patient.pk)

    return render(
        request,
        "patients/link_account.html",
        {
            "form": form,
            "patient": patient,
        },
    )
