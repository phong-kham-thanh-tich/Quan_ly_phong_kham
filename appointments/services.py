"""Business services for appointment booking and slot release."""

from datetime import datetime, timedelta
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import User
from clinic.models import Employee, Service, WorkSchedule
from patients.models import Patient, PatientAccountLink

from .models import Appointment, AppointmentSlot


SLOT_DURATION = timedelta(minutes=30)
SLOT_CONFLICT_MESSAGE = (
    "Khung giờ vừa được người khác đặt, vui lòng chọn giờ khác."
)
SLOT_CONFLICT_CONSTRAINTS = {
    "uniq_doc_slot_start",
    "uniq_appt_slot_start",
}
SLOT_RELEASE_STATUSES = {
    Appointment.Status.CANCELLED,
    Appointment.Status.NO_SHOW,
}
APPOINTMENT_STAFF_ROLES = {
    User.Role.RECEPTIONIST,
    User.Role.MANAGER,
    User.Role.ADMIN,
}


class AppointmentSlotUnavailable(ValidationError):
    """Raised when any requested doctor slot has already been reserved."""


def _validate_instance_reference(instance, model, field_name):
    """Reject wrong or unsaved model references before entering a transaction."""
    if not isinstance(instance, model) or instance.pk is None:
        raise ValidationError({field_name: "Đối tượng được chọn không hợp lệ."})
    return instance.pk


def _get_locked_instance(instance, model, field_name):
    """Fetch the latest saved instance while holding a row lock."""
    try:
        return model.objects.select_for_update().get(pk=instance.pk)
    except model.DoesNotExist as exc:
        raise ValidationError({field_name: "Đối tượng được chọn không còn tồn tại."}) from exc


def _normalize_datetime(value):
    """Make a datetime aware in Django's current time zone."""
    if timezone.is_aware(value):
        return timezone.localtime(value)
    return timezone.make_aware(value, timezone.get_current_timezone())


def _schedule_bounds(work_schedule):
    """Build aware local datetimes for a same-day, non-overnight schedule."""
    if work_schedule.end_time <= work_schedule.start_time:
        raise ValidationError({"work_schedule": "Không hỗ trợ lịch làm việc qua đêm."})

    current_tz = timezone.get_current_timezone()
    start = datetime.combine(work_schedule.work_date, work_schedule.start_time)
    end = datetime.combine(work_schedule.work_date, work_schedule.end_time)
    return (
        timezone.make_aware(start, current_tz),
        timezone.make_aware(end, current_tz),
    )


def _validate_patient_booking_account(patient, creator):
    """Authorize the creator and require active ownership for patient booking."""
    allowed_roles = {
        User.Role.PATIENT,
        User.Role.RECEPTIONIST,
        User.Role.MANAGER,
        User.Role.ADMIN,
    }
    if creator.role not in allowed_roles:
        raise ValidationError(
            {"created_by": "Vai trò tài khoản không được phép tạo lịch hẹn."}
        )
    if creator.status != User.Status.ACTIVE or not creator.is_active:
        raise ValidationError({"created_by": "Tài khoản không hoạt động."})

    if creator.role != User.Role.PATIENT:
        return

    active_link = PatientAccountLink.objects.select_for_update().filter(
        user=creator,
        patient=patient,
        status=PatientAccountLink.Status.ACTIVE,
    ).first()
    if active_link is None:
        raise ValidationError(
            {"patient": "Tài khoản hiện tại không có liên kết đang hoạt động với hồ sơ này."}
        )


def _slot_constraint_name(error):
    """Return the violated slot constraint name when exposed by the DB driver."""
    cause = error.__cause__
    diagnostics = getattr(cause, "diag", None)
    return getattr(diagnostics, "constraint_name", None)


def _is_slot_unique_conflict(error):
    """Recognize the two AppointmentSlot unique constraints across DB backends."""
    if _slot_constraint_name(error) in SLOT_CONFLICT_CONSTRAINTS:
        return True

    message = str(error).lower()
    if "unique" not in message:
        return False

    doctor_slot_columns = ("doctor_id", "slot_start")
    appointment_slot_columns = ("appointment_id", "slot_start")
    return any(
        all(column in message for column in columns)
        for columns in (doctor_slot_columns, appointment_slot_columns)
    )


def create_appointment(
    *,
    patient,
    doctor,
    service,
    work_schedule,
    start_at,
    appointment_type,
    source,
    request,
    booking_note="",
    parent_appointment=None,
):
    """Create an Appointment and all of its 30-minute slots atomically.

    `duration_minutes` is copied from the selected Service for this appointment;
    subsequent Service edits do not change the stored appointment duration.
    """
    _validate_instance_reference(patient, Patient, "patient")
    _validate_instance_reference(doctor, Employee, "doctor")
    _validate_instance_reference(service, Service, "service")
    _validate_instance_reference(work_schedule, WorkSchedule, "work_schedule")
    if not isinstance(start_at, datetime):
        raise ValidationError({"start_at": "Thời gian bắt đầu không hợp lệ."})

    request_user = getattr(request, "user", None)
    if not getattr(request_user, "is_authenticated", False):
        raise ValidationError({"created_by": "Bạn cần đăng nhập để đặt lịch."})
    _validate_instance_reference(request_user, User, "created_by")

    if parent_appointment is not None:
        _validate_instance_reference(
            parent_appointment,
            Appointment,
            "parent_appointment",
        )

    start_at = _normalize_datetime(start_at)

    slot_creation_started = False

    try:
        with transaction.atomic():
            try:
                locked_schedule = (
                    WorkSchedule.objects.select_for_update()
                    .get(pk=work_schedule.pk)
                )
            except WorkSchedule.DoesNotExist as exc:
                raise ValidationError(
                    {"work_schedule": "Lịch làm việc được chọn không còn tồn tại."}
                ) from exc

            # Refresh and lock mutable objects so authorization and booking checks
            # use current database state rather than stale caller instances.
            patient = _get_locked_instance(patient, Patient, "patient")
            doctor = _get_locked_instance(doctor, Employee, "doctor")
            service = _get_locked_instance(service, Service, "service")
            creator = _get_locked_instance(request_user, User, "created_by")
            if parent_appointment is not None:
                parent_appointment = _get_locked_instance(
                    parent_appointment,
                    Appointment,
                    "parent_appointment",
                )

            _validate_patient_booking_account(patient, creator)

            if creator.role == User.Role.PATIENT:
                if source != Appointment.Source.ONLINE:
                    raise ValidationError(
                        {"source": "Bệnh nhân chỉ được đặt lịch với nguồn trực tuyến."}
                    )
            elif source not in {
                Appointment.Source.PHONE,
                Appointment.Source.COUNTER,
            }:
                raise ValidationError(
                    {"source": "Nhân viên chỉ được đặt lịch qua điện thoại hoặc tại quầy."}
                )

            if start_at < timezone.now():
                raise ValidationError({"start_at": "Không thể đặt lịch trong quá khứ."})

            if doctor.job_title != Employee.JobTitle.DOCTOR:
                raise ValidationError(
                    {"doctor": "Nhân viên được chọn phải có chức danh bác sĩ."}
                )
            if doctor.status != Employee.Status.WORKING:
                raise ValidationError(
                    {"doctor": "Bác sĩ được chọn phải đang làm việc."}
                )
            if service.status != Service.Status.ACTIVE:
                raise ValidationError(
                    {"service": "Chỉ được đặt lịch với dịch vụ đang hoạt động."}
                )
            if service.duration_minutes <= 0:
                raise ValidationError(
                    {"service": "Thời lượng dịch vụ phải lớn hơn 0."}
                )

            slot_count = (service.duration_minutes + 29) // 30

            if locked_schedule.status != WorkSchedule.Status.SCHEDULED:
                raise ValidationError(
                    {"work_schedule": "Lịch làm việc phải ở trạng thái SCHEDULED."}
                )
            if locked_schedule.employee_id != doctor.pk:
                raise ValidationError(
                    {"work_schedule": "Lịch làm việc phải thuộc bác sĩ được chọn."}
                )

            schedule_start, schedule_end = _schedule_bounds(locked_schedule)
            if start_at.date() != locked_schedule.work_date:
                raise ValidationError(
                    {"start_at": "Ngày đặt lịch phải trùng ngày làm việc."}
                )

            elapsed = start_at - schedule_start
            if elapsed < timedelta(0) or elapsed % SLOT_DURATION:
                raise ValidationError(
                    {
                        "start_at": (
                            "Thời gian bắt đầu phải nằm trên mốc 30 phút tính từ "
                            "đầu lịch làm việc."
                        )
                    }
                )

            held_until = start_at + slot_count * SLOT_DURATION
            if held_until > schedule_end:
                raise ValidationError(
                    {"start_at": "Toàn bộ thời gian giữ chỗ phải nằm trong lịch làm việc."}
                )

            slot_starts = [
                start_at + index * SLOT_DURATION
                for index in range(slot_count)
            ]
            if AppointmentSlot.objects.filter(
                doctor=doctor,
                slot_start__in=slot_starts,
            ).exists():
                raise AppointmentSlotUnavailable(SLOT_CONFLICT_MESSAGE)

            appointment = Appointment(
                code=f"APT-{uuid4().hex[:26]}",
                patient=patient,
                doctor=doctor,
                service=service,
                work_schedule=locked_schedule,
                appointment_type=appointment_type,
                source=source,
                parent_appointment=parent_appointment,
                start_at=start_at,
                duration_minutes=service.duration_minutes,
                slot_count=slot_count,
                status=Appointment.Status.PENDING,
                booking_note=booking_note,
                created_by=creator,
            )
            appointment.full_clean()
            appointment.save(force_insert=True)

            slot_creation_started = True
            for slot_start in slot_starts:
                slot = AppointmentSlot(
                    appointment=appointment,
                    doctor=doctor,
                    slot_start=slot_start,
                )
                try:
                    slot.full_clean()
                except ValidationError as exc:
                    validation_errors = getattr(exc, "error_dict", {}).values()
                    if any(
                        error.code == "unique"
                        for field_errors in validation_errors
                        for error in field_errors
                    ):
                        raise AppointmentSlotUnavailable(SLOT_CONFLICT_MESSAGE) from exc
                    raise
                slot.save(force_insert=True)

        return appointment
    except IntegrityError as exc:
        # This handler is outside atomic(), so the failed transaction has rolled back.
        if slot_creation_started and _is_slot_unique_conflict(exc):
            raise AppointmentSlotUnavailable(SLOT_CONFLICT_MESSAGE) from exc
        raise


def release_appointment_slots(appointment):
    """Release slots only after an Appointment is already in a release status.

    This function deliberately does not change Appointment.status or permit a
    status transition; callers must apply the team's approved transition rules.
    Call it inside the same outer transaction as that status update when the
    update and slot release must be atomic together.
    """
    if not isinstance(appointment, Appointment) or appointment.pk is None:
        raise ValidationError({"appointment": "Lịch hẹn không hợp lệ."})

    with transaction.atomic():
        try:
            locked_appointment = (
                Appointment.objects.select_for_update().get(pk=appointment.pk)
            )
        except Appointment.DoesNotExist as exc:
            raise ValidationError({"appointment": "Lịch hẹn không còn tồn tại."}) from exc

        if locked_appointment.status not in SLOT_RELEASE_STATUSES:
            raise ValidationError(
                {"status": "Chỉ lịch đã hủy hoặc vắng mặt mới được giải phóng slot."}
            )
        if (
            locked_appointment.status == Appointment.Status.CANCELLED
            and not (locked_appointment.cancel_reason or "").strip()
        ):
            raise ValidationError({"cancel_reason": "Vui lòng nhập lý do hủy lịch."})

        deleted_count, _ = AppointmentSlot.objects.filter(
            appointment=locked_appointment
        ).delete()
        return deleted_count


def _get_active_actor(actor):
    """Return the latest actor row after checking authentication and account state."""
    if not getattr(actor, "is_authenticated", False):
        raise ValidationError({"actor": "Bạn cần đăng nhập để thực hiện thao tác này."})
    _validate_instance_reference(actor, User, "actor")
    locked_actor = _get_locked_instance(actor, User, "actor")
    if locked_actor.status != User.Status.ACTIVE or not locked_actor.is_active:
        raise ValidationError({"actor": "Tài khoản không hoạt động."})
    return locked_actor


def _require_appointment_staff(actor):
    if actor.role not in APPOINTMENT_STAFF_ROLES:
        raise ValidationError({"actor": "Vai trò tài khoản không được phép thực hiện thao tác này."})


def _authorize_cancellation(appointment, actor):
    if actor.role in APPOINTMENT_STAFF_ROLES:
        return
    if actor.role != User.Role.PATIENT:
        raise ValidationError({"actor": "Vai trò tài khoản không được phép hủy lịch hẹn."})

    active_link = PatientAccountLink.objects.select_for_update().filter(
        user=actor,
        patient=appointment.patient,
        status=PatientAccountLink.Status.ACTIVE,
    ).first()
    if active_link is None:
        raise ValidationError(
            {"patient": "Tài khoản hiện tại không có liên kết đang hoạt động với hồ sơ này."}
        )


def _authorize_assigned_doctor(appointment, actor):
    if (
        actor.role != User.Role.DOCTOR
        or actor.employee_id != appointment.doctor_id
    ):
        raise ValidationError(
            {"actor": "Chỉ bác sĩ được phân công mới được thực hiện thao tác này."}
        )


def _delete_locked_appointment_slots(appointment):
    """Delete slots for an already-locked appointment inside its transaction."""
    deleted_count, _ = AppointmentSlot.objects.filter(
        appointment=appointment
    ).delete()
    return deleted_count


def _transition_appointment(
    appointment,
    *,
    actor,
    expected_status,
    target_status,
    authorize,
    field_updates=None,
    actor_fields=(),
    timestamp_fields=(),
    release_slots=False,
):
    """Apply one approved transition while allowing an enclosing transaction."""
    _validate_instance_reference(appointment, Appointment, "appointment")

    with transaction.atomic():
        try:
            locked_appointment = (
                Appointment.objects.select_for_update().get(pk=appointment.pk)
            )
        except Appointment.DoesNotExist as exc:
            raise ValidationError(
                {"appointment": "Lịch hẹn không còn tồn tại."}
            ) from exc

        # Check the transition precondition immediately after acquiring the lock.
        if locked_appointment.status != expected_status:
            raise ValidationError(
                {"status": "Lịch hẹn không ở trạng thái cho phép thực hiện thao tác này."}
            )

        locked_actor = _get_active_actor(actor)
        authorize(locked_appointment, locked_actor)

        field_updates = field_updates or {}
        for field_name, value in field_updates.items():
            if field_name in actor_fields:
                value = locked_actor
            elif field_name in timestamp_fields:
                value = timezone.now()
            setattr(locked_appointment, field_name, value)
        locked_appointment.status = target_status
        update_fields = ["status", "updated_at", *field_updates.keys()]
        locked_appointment.save(update_fields=update_fields)

        if release_slots:
            _delete_locked_appointment_slots(locked_appointment)

    return locked_appointment


def confirm_appointment(appointment, *, actor):
    """Confirm a pending appointment as Receptionist, Manager, or Admin."""
    return _transition_appointment(
        appointment,
        actor=actor,
        expected_status=Appointment.Status.PENDING,
        target_status=Appointment.Status.CONFIRMED,
        authorize=lambda _appointment, locked_actor: _require_appointment_staff(
            locked_actor
        ),
        field_updates={
            "confirmed_by": None,
            "confirmed_at": None,
        },
        actor_fields=("confirmed_by",),
        timestamp_fields=("confirmed_at",),
    )


def cancel_appointment(appointment, *, actor, cancel_reason):
    """Cancel a pending/confirmed appointment and release slots atomically."""
    return _transition_cancellation(appointment, actor, cancel_reason)


def _transition_cancellation(appointment, actor, cancel_reason):
    """Run the cancellation-specific two-source status transition."""
    _validate_instance_reference(appointment, Appointment, "appointment")

    with transaction.atomic():
        try:
            locked_appointment = (
                Appointment.objects.select_for_update().get(pk=appointment.pk)
            )
        except Appointment.DoesNotExist as exc:
            raise ValidationError(
                {"appointment": "Lịch hẹn không còn tồn tại."}
            ) from exc

        if locked_appointment.status not in {
            Appointment.Status.PENDING,
            Appointment.Status.CONFIRMED,
        }:
            raise ValidationError(
                {"status": "Chỉ lịch chờ xác nhận hoặc đã xác nhận mới được hủy."}
            )

        locked_actor = _get_active_actor(actor)
        _authorize_cancellation(locked_appointment, locked_actor)
        reason = (cancel_reason or "").strip()
        if not reason:
            raise ValidationError(
                {"cancel_reason": "Vui lòng nhập lý do hủy lịch."}
            )

        locked_appointment.status = Appointment.Status.CANCELLED
        locked_appointment.cancel_reason = reason
        locked_appointment.cancelled_by = locked_actor
        locked_appointment.cancelled_at = timezone.now()
        locked_appointment.save(
            update_fields=[
                "status",
                "cancel_reason",
                "cancelled_by",
                "cancelled_at",
                "updated_at",
            ]
        )
        _delete_locked_appointment_slots(locked_appointment)

    return locked_appointment


def mark_appointment_no_show(appointment, *, actor):
    """Mark a confirmed appointment as a no-show and release its slots."""
    return _transition_appointment(
        appointment,
        actor=actor,
        expected_status=Appointment.Status.CONFIRMED,
        target_status=Appointment.Status.NO_SHOW,
        authorize=lambda _appointment, locked_actor: _require_appointment_staff(
            locked_actor
        ),
        field_updates={
            "no_show_by": None,
            "no_show_at": None,
        },
        actor_fields=("no_show_by",),
        timestamp_fields=("no_show_at",),
        release_slots=True,
    )


def check_in_appointment(appointment, *, actor):
    """Check in a confirmed appointment as Receptionist, Manager, or Admin."""
    return _transition_appointment(
        appointment,
        actor=actor,
        expected_status=Appointment.Status.CONFIRMED,
        target_status=Appointment.Status.CHECKED_IN,
        authorize=lambda _appointment, locked_actor: _require_appointment_staff(
            locked_actor
        ),
    )


def start_appointment(appointment, *, actor):
    """Move a checked-in appointment to in-progress for its assigned doctor."""
    return _transition_appointment(
        appointment,
        actor=actor,
        expected_status=Appointment.Status.CHECKED_IN,
        target_status=Appointment.Status.IN_PROGRESS,
        authorize=_authorize_assigned_doctor,
    )


def complete_appointment(appointment, *, actor):
    """Complete an in-progress appointment for its assigned doctor.

    Examination records are owned and created by N3, not by this service.
    Slots are intentionally retained on completion until the group defines
    whether and when that reservation should be released.
    """
    return _transition_appointment(
        appointment,
        actor=actor,
        expected_status=Appointment.Status.IN_PROGRESS,
        target_status=Appointment.Status.COMPLETED,
        authorize=_authorize_assigned_doctor,
    )
