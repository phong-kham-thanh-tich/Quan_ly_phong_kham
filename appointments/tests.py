from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest.mock import Mock, patch
from uuid import uuid4

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.query import QuerySet
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from clinic.models import Employee, Service, WorkSchedule
from patients.models import Patient, PatientAccountLink

from .models import Appointment, AppointmentSlot
from .services import (
    AppointmentSlotUnavailable,
    cancel_appointment,
    check_in_appointment,
    complete_appointment,
    confirm_appointment,
    create_appointment,
    mark_appointment_no_show,
    release_appointment_slots,
    start_appointment,
)


class AppointmentServiceTestMixin:
    """Shared, database-backed fixtures for appointment service tests."""

    def setUp(self):
        self._employee_number = 0
        self._patient_number = 0
        self._service_number = 0
        self.work_date = timezone.localdate() + timedelta(days=7)
        self.doctor = self.make_employee(
            job_title=Employee.JobTitle.DOCTOR,
            specialty="Nha khoa tổng quát",
            license_no="CCHN-TEST-001",
        )
        self.schedule = self.make_schedule(self.doctor)
        self.service = self.make_service(duration_minutes=30)
        self.patient_user = self.make_patient_user()
        self.patient = self.make_patient()
        self.patient_link = self.link_patient(self.patient_user, self.patient)

    def make_employee(
        self,
        *,
        job_title=Employee.JobTitle.RECEPTIONIST,
        status=Employee.Status.WORKING,
        specialty="",
        license_no="",
    ):
        self._employee_number += 1
        suffix = self._employee_number
        return Employee.objects.create(
            code=f"APPT-EMP-{suffix:03d}",
            full_name=f"Nhân viên kiểm thử {suffix}",
            dob=date(1985, 1, 1),
            gender=Employee.Gender.MALE,
            phone=f"090{suffix:07d}",
            email=f"employee{suffix}@appointment.test",
            address="Đà Nẵng",
            hire_date=date(2020, 1, 1),
            job_title=job_title,
            status=status,
            specialty=specialty,
            license_no=license_no,
        )

    def make_staff_user(self, role, *, status=User.Status.ACTIVE):
        job_title_by_role = {
            User.Role.RECEPTIONIST: Employee.JobTitle.RECEPTIONIST,
            User.Role.CASHIER: Employee.JobTitle.CASHIER,
            User.Role.DOCTOR: Employee.JobTitle.DOCTOR,
            User.Role.MANAGER: Employee.JobTitle.MANAGER,
            User.Role.ADMIN: Employee.JobTitle.ADMIN,
        }
        job_title = job_title_by_role[role]
        employee = self.make_employee(
            job_title=job_title,
            specialty=("Nha khoa tổng quát" if job_title == Employee.JobTitle.DOCTOR else ""),
            license_no=("CCHN-STAFF-001" if job_title == Employee.JobTitle.DOCTOR else ""),
        )
        return User.objects.create_user(
            login_id=f"appt_{role}_{self._employee_number}",
            password="Test@12345",
            role=role,
            employee=employee,
            status=status,
        )

    def make_patient_user(self):
        self._patient_number += 1
        return User.objects.create_user(
            login_id=f"09{self._patient_number:08d}",
            password="Test@12345",
            role=User.Role.PATIENT,
        )

    def make_patient(self, *, record_status=Patient.RecordStatus.FOLLOWING):
        self._patient_number += 1
        number = self._patient_number
        return Patient.objects.create(
            full_name=f"Bệnh nhân kiểm thử {number}",
            dob=date(1990, 1, 1),
            gender="Nam",
            phone=f"08{number:08d}",
            record_status=record_status,
        )

    def link_patient(self, user, patient, *, status=PatientAccountLink.Status.ACTIVE):
        return PatientAccountLink.objects.create(
            user=user,
            patient=patient,
            relationship=PatientAccountLink.Relationship.SELF,
            status=status,
            linked_by=user,
        )

    def make_service(self, *, duration_minutes=30, status=Service.Status.ACTIVE):
        self._service_number += 1
        return Service.objects.create(
            code=f"APPT-SVC-{self._service_number:03d}",
            name=f"Dịch vụ kiểm thử {self._service_number}",
            duration_minutes=duration_minutes,
            price=Decimal("100000"),
            status=status,
        )

    def make_schedule(
        self,
        employee,
        *,
        work_date=None,
        start_time=time(8, 10),
        end_time=time(12, 10),
        status=WorkSchedule.Status.SCHEDULED,
    ):
        return WorkSchedule.objects.create(
            employee=employee,
            work_date=work_date or self.work_date,
            shift="Kiểm thử",
            start_time=start_time,
            end_time=end_time,
            status=status,
        )

    def scheduled_datetime(self, schedule=None, *, offset_minutes=0):
        schedule = schedule or self.schedule
        naive = datetime.combine(schedule.work_date, schedule.start_time)
        value = timezone.make_aware(naive, timezone.get_current_timezone())
        return value + timedelta(minutes=offset_minutes)

    def make_request(self, user):
        request = RequestFactory().post("/appointments/")
        request.user = user
        return request

    def book(
        self,
        *,
        patient=None,
        doctor=None,
        service=None,
        work_schedule=None,
        start_at=None,
        appointment_type=Appointment.AppointmentType.NEW,
        source=Appointment.Source.ONLINE,
        request=None,
        parent_appointment=None,
    ):
        patient = patient or self.patient
        doctor = doctor or self.doctor
        service = service or self.service
        work_schedule = work_schedule or self.schedule
        request = request or self.make_request(self.patient_user)
        if start_at is None:
            start_at = self.scheduled_datetime(work_schedule)
        return create_appointment(
            patient=patient,
            doctor=doctor,
            service=service,
            work_schedule=work_schedule,
            start_at=start_at,
            appointment_type=appointment_type,
            source=source,
            request=request,
            parent_appointment=parent_appointment,
        )

    def assert_no_appointments_or_slots(self):
        self.assertEqual(Appointment.objects.count(), 0)
        self.assertEqual(AppointmentSlot.objects.count(), 0)


class CreateAppointmentPermissionTests(AppointmentServiceTestMixin, TestCase):
    def test_patient_with_active_link_can_book_and_is_recorded_as_creator(self):
        appointment = self.book()

        self.assertEqual(appointment.patient, self.patient)
        self.assertEqual(appointment.created_by, self.patient_user)
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(AppointmentSlot.objects.count(), 1)

    def test_patient_can_book_each_of_multiple_active_linked_profiles(self):
        second_patient = self.make_patient()
        self.link_patient(self.patient_user, second_patient)

        first = self.book(start_at=self.scheduled_datetime(offset_minutes=0))
        second = self.book(
            patient=second_patient,
            start_at=self.scheduled_datetime(offset_minutes=30),
        )

        self.assertEqual(first.patient, self.patient)
        self.assertEqual(second.patient, second_patient)
        self.assertEqual(Appointment.objects.count(), 2)
        self.assertEqual(AppointmentSlot.objects.count(), 2)

    def test_patient_without_active_link_cannot_book_profile(self):
        self.patient_link.delete()

        with self.assertRaises(ValidationError):
            self.book()

        self.assert_no_appointments_or_slots()

    def test_patient_with_revoked_link_cannot_book_profile(self):
        self.patient_link.status = PatientAccountLink.Status.REVOKED
        self.patient_link.save(update_fields=["status"])

        with self.assertRaises(ValidationError):
            self.book()

        self.assert_no_appointments_or_slots()

    def test_not_following_patient_can_book_without_status_change(self):
        patient = self.make_patient(record_status=Patient.RecordStatus.NOT_FOLLOWING)
        self.link_patient(self.patient_user, patient)

        appointment = self.book(patient=patient)
        patient.refresh_from_db()

        self.assertEqual(appointment.patient, patient)
        self.assertEqual(patient.record_status, Patient.RecordStatus.NOT_FOLLOWING)
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(AppointmentSlot.objects.count(), 1)

    def test_receptionist_manager_and_admin_can_book_for_existing_patient(self):
        allowed_roles = (
            User.Role.RECEPTIONIST,
            User.Role.MANAGER,
            User.Role.ADMIN,
        )
        for index, role in enumerate(allowed_roles):
            with self.subTest(role=role):
                user = self.make_staff_user(role)
                appointment = self.book(
                    request=self.make_request(user),
                    source=Appointment.Source.PHONE,
                    start_at=self.scheduled_datetime(offset_minutes=index * 30),
                )
                self.assertEqual(appointment.created_by, user)
                self.assertEqual(appointment.patient, self.patient)

        self.assertEqual(Appointment.objects.count(), 3)
        self.assertEqual(AppointmentSlot.objects.count(), 3)

    def test_doctor_and_cashier_cannot_create_appointments(self):
        for role in (User.Role.DOCTOR, User.Role.CASHIER):
            with self.subTest(role=role):
                user = self.make_staff_user(role)
                with self.assertRaises(ValidationError):
                    self.book(
                        request=self.make_request(user),
                        source=Appointment.Source.PHONE,
                    )
                self.assert_no_appointments_or_slots()

    def test_locked_patient_and_staff_accounts_are_rejected(self):
        patient_cases = (
            ("locked status", User.Status.LOCKED, True),
            ("inactive flag", User.Status.ACTIVE, False),
        )
        for label, status, is_active in patient_cases:
            with self.subTest(account="patient", condition=label):
                patient_user = self.make_patient_user()
                patient = self.make_patient()
                self.link_patient(patient_user, patient)
                User.objects.filter(pk=patient_user.pk).update(
                    status=status,
                    is_active=is_active,
                )
                with self.assertRaises(ValidationError):
                    self.book(
                        patient=patient,
                        request=self.make_request(patient_user),
                    )
                self.assert_no_appointments_or_slots()

        staff_cases = (
            ("locked status", User.Status.LOCKED, True),
            ("inactive flag", User.Status.ACTIVE, False),
        )
        for label, status, is_active in staff_cases:
            with self.subTest(account="staff", condition=label):
                user = self.make_staff_user(User.Role.RECEPTIONIST)
                User.objects.filter(pk=user.pk).update(
                    status=status,
                    is_active=is_active,
                )
                with self.assertRaises(ValidationError):
                    self.book(
                        request=self.make_request(user),
                        source=Appointment.Source.PHONE,
                    )
                self.assert_no_appointments_or_slots()

    def test_unauthenticated_request_is_rejected(self):
        request = RequestFactory().post("/appointments/")
        request.user = AnonymousUser()

        with self.assertRaises(ValidationError):
            self.book(request=request)

        self.assert_no_appointments_or_slots()


class CreateAppointmentValidationTests(AppointmentServiceTestMixin, TestCase):
    def test_non_doctor_and_non_working_doctor_are_rejected(self):
        receptionist = self.make_employee()
        receptionist_schedule = self.make_schedule(receptionist)
        with self.assertRaises(ValidationError):
            self.book(doctor=receptionist, work_schedule=receptionist_schedule)
        self.assert_no_appointments_or_slots()

        Employee.objects.filter(pk=self.doctor.pk).update(
            status=Employee.Status.TEMPORARY_LEAVE
        )
        with self.assertRaises(ValidationError):
            self.book()
        self.assert_no_appointments_or_slots()

    def test_inactive_service_is_rejected(self):
        Service.objects.filter(pk=self.service.pk).update(
            status=Service.Status.INACTIVE
        )

        with self.assertRaises(ValidationError):
            self.book()

        self.assert_no_appointments_or_slots()

    def test_non_scheduled_work_schedule_is_rejected(self):
        WorkSchedule.objects.filter(pk=self.schedule.pk).update(
            status=WorkSchedule.Status.CANCELLED
        )

        with self.assertRaises(ValidationError):
            self.book()

        self.assert_no_appointments_or_slots()

    def test_work_schedule_for_another_doctor_is_rejected(self):
        another_doctor = self.make_employee(
            job_title=Employee.JobTitle.DOCTOR,
            specialty="Nha khoa tổng quát",
            license_no="CCHN-TEST-002",
        )
        other_schedule = self.make_schedule(another_doctor)

        with self.assertRaises(ValidationError):
            self.book(work_schedule=other_schedule)

        self.assert_no_appointments_or_slots()

    def test_past_start_and_wrong_work_date_are_rejected(self):
        past_date = timezone.localdate() - timedelta(days=1)
        past_schedule = self.make_schedule(self.doctor, work_date=past_date)
        with self.assertRaises(ValidationError):
            self.book(
                work_schedule=past_schedule,
                start_at=self.scheduled_datetime(past_schedule),
            )
        self.assert_no_appointments_or_slots()

        another_date_schedule = self.make_schedule(
            self.doctor,
            work_date=self.work_date + timedelta(days=1),
        )
        with self.assertRaises(ValidationError):
            self.book(
                work_schedule=another_date_schedule,
                start_at=self.scheduled_datetime(self.schedule),
            )
        self.assert_no_appointments_or_slots()

    def test_slots_are_anchored_to_schedule_start_not_wall_clock_half_hours(self):
        appointment = self.book(
            start_at=self.scheduled_datetime(offset_minutes=30)
        )

        slot = AppointmentSlot.objects.get(appointment=appointment)
        self.assertEqual(slot.slot_start, self.scheduled_datetime(offset_minutes=30))
        self.assertEqual(timezone.localtime(slot.slot_start).time(), time(8, 40))
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(AppointmentSlot.objects.count(), 1)

    def test_held_time_may_end_exactly_at_schedule_end_but_not_after(self):
        service = self.make_service(duration_minutes=60)
        fits_exactly = self.book(
            service=service,
            start_at=self.scheduled_datetime(offset_minutes=180),
        )
        self.assertEqual(fits_exactly.slot_count, 2)
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(AppointmentSlot.objects.count(), 2)

        with self.assertRaises(ValidationError):
            self.book(
                service=service,
                start_at=self.scheduled_datetime(offset_minutes=210),
            )
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(AppointmentSlot.objects.count(), 2)

    def test_duration_snapshot_and_slot_count_round_up(self):
        cases = (
            (1, 1, 0),
            (30, 1, 30),
            (31, 2, 60),
            (60, 2, 120),
        )
        appointments = []
        for duration, expected_slots, offset in cases:
            with self.subTest(duration=duration):
                service = self.make_service(duration_minutes=duration)
                appointment = self.book(
                    service=service,
                    start_at=self.scheduled_datetime(offset_minutes=offset),
                )
                service.duration_minutes = duration + 5
                service.save(update_fields=["duration_minutes"])
                appointment.refresh_from_db()

                self.assertEqual(appointment.duration_minutes, duration)
                self.assertEqual(appointment.slot_count, expected_slots)
                self.assertEqual(appointment.slots.count(), expected_slots)
                appointments.append(appointment)

        self.assertEqual(Appointment.objects.count(), len(cases))
        self.assertEqual(
            AppointmentSlot.objects.count(),
            sum(expected for _, expected, _ in cases),
        )

    def test_conflicting_slot_raises_business_error_without_new_records(self):
        first = self.book()
        before_appointments = Appointment.objects.count()
        before_slots = AppointmentSlot.objects.count()

        with self.assertRaises(AppointmentSlotUnavailable) as raised:
            self.book()

        self.assertIn("vui lòng chọn giờ khác", str(raised.exception))
        self.assertEqual(Appointment.objects.count(), before_appointments)
        self.assertEqual(AppointmentSlot.objects.count(), before_slots)
        self.assertTrue(Appointment.objects.filter(pk=first.pk).exists())

    def test_integrity_error_after_appointment_insert_rolls_back_all_rows(self):
        self.service.duration_minutes = 60
        self.service.save(update_fields=["duration_minutes"])
        original_save = AppointmentSlot.save
        calls = 0

        def fail_on_second_slot(slot, *args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.assertEqual(Appointment.objects.count(), 1)
                self.assertEqual(AppointmentSlot.objects.count(), 1)
                raise IntegrityError(
                    "UNIQUE constraint failed: "
                    "appointments_appointmentslot.doctor_id, "
                    "appointments_appointmentslot.slot_start"
                )
            return original_save(slot, *args, **kwargs)

        with patch.object(AppointmentSlot, "save", new=fail_on_second_slot):
            with self.assertRaises(AppointmentSlotUnavailable):
                self.book()

        self.assertEqual(calls, 2)
        self.assert_no_appointments_or_slots()

    def test_invalid_appointment_type_and_source_are_rejected(self):
        for field_values in (
            {"appointment_type": "unsupported_type"},
            {"source": "unsupported_source"},
        ):
            with self.subTest(field_values=field_values):
                with self.assertRaises(ValidationError):
                    self.book(**field_values)
                self.assert_no_appointments_or_slots()

    def make_parent_appointment(self, *, patient=None, status=Appointment.Status.COMPLETED):
        patient = patient or self.patient
        parent = Appointment(
            code=f"APPT-PARENT-{uuid4().hex[:12]}",
            patient=patient,
            doctor=self.doctor,
            service=self.service,
            work_schedule=self.schedule,
            appointment_type=Appointment.AppointmentType.NEW,
            source=Appointment.Source.COUNTER,
            start_at=self.scheduled_datetime(),
            duration_minutes=30,
            slot_count=1,
            status=status,
            created_by=self.patient_user,
        )
        parent.full_clean()
        parent.save()
        return parent

    def test_follow_up_requires_completed_parent_for_same_patient(self):
        with self.assertRaises(ValidationError):
            self.book(appointment_type=Appointment.AppointmentType.FOLLOW_UP)
        self.assert_no_appointments_or_slots()

        incomplete_parent = self.make_parent_appointment(status=Appointment.Status.PENDING)
        with self.assertRaises(ValidationError):
            self.book(
                appointment_type=Appointment.AppointmentType.FOLLOW_UP,
                parent_appointment=incomplete_parent,
            )
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(AppointmentSlot.objects.count(), 0)

        other_patient = self.make_patient()
        completed_parent = self.make_parent_appointment(patient=other_patient)
        with self.assertRaises(ValidationError):
            self.book(
                appointment_type=Appointment.AppointmentType.FOLLOW_UP,
                parent_appointment=completed_parent,
            )
        self.assertEqual(Appointment.objects.count(), 2)
        self.assertEqual(AppointmentSlot.objects.count(), 0)

    def test_completed_same_patient_parent_allows_follow_up_and_new_rejects_parent(self):
        parent = self.make_parent_appointment()
        follow_up = self.book(
            appointment_type=Appointment.AppointmentType.FOLLOW_UP,
            parent_appointment=parent,
        )
        self.assertEqual(follow_up.parent_appointment, parent)
        self.assertEqual(Appointment.objects.count(), 2)
        self.assertEqual(AppointmentSlot.objects.count(), 1)

        with self.assertRaises(ValidationError):
            self.book(
                start_at=self.scheduled_datetime(offset_minutes=30),
                appointment_type=Appointment.AppointmentType.NEW,
                parent_appointment=parent,
            )
        self.assertEqual(Appointment.objects.count(), 2)
        self.assertEqual(AppointmentSlot.objects.count(), 1)


class ReleaseAppointmentSlotsTests(AppointmentServiceTestMixin, TestCase):
    def make_booked_appointment(self, *, duration_minutes=30):
        service = self.make_service(duration_minutes=duration_minutes)
        return self.book(
            service=service,
            start_at=self.scheduled_datetime(
                offset_minutes=Appointment.objects.count() * 60
            ),
        )

    def test_cancelled_and_no_show_release_slots_and_keep_appointment_history(self):
        cases = (
            (Appointment.Status.CANCELLED, "Bệnh nhân yêu cầu hủy"),
            (Appointment.Status.NO_SHOW, ""),
        )
        for index, (status, reason) in enumerate(cases):
            with self.subTest(status=status):
                appointment = self.make_booked_appointment()
                Appointment.objects.filter(pk=appointment.pk).update(
                    status=status,
                    cancel_reason=reason,
                )

                deleted_count = release_appointment_slots(appointment)

                self.assertEqual(deleted_count, 1)
                self.assertTrue(Appointment.objects.filter(pk=appointment.pk).exists())
                self.assertEqual(AppointmentSlot.objects.filter(appointment=appointment).count(), 0)
                self.assertEqual(Appointment.objects.count(), index + 1)
                self.assertEqual(AppointmentSlot.objects.count(), 0)

    def test_completed_appointment_can_release_slots(self):
        appointment = self.make_booked_appointment()
        Appointment.objects.filter(pk=appointment.pk).update(
            status=Appointment.Status.COMPLETED,
        )

        deleted_count = release_appointment_slots(appointment)

        self.assertEqual(deleted_count, 1)
        self.assertTrue(Appointment.objects.filter(pk=appointment.pk).exists())
        self.assertEqual(
            AppointmentSlot.objects.filter(appointment=appointment).count(),
            0,
        )

    def test_cancelled_without_reason_is_rejected_and_slots_remain(self):
        appointment = self.make_booked_appointment()
        Appointment.objects.filter(pk=appointment.pk).update(
            status=Appointment.Status.CANCELLED,
            cancel_reason="",
        )

        with self.assertRaises(ValidationError):
            release_appointment_slots(appointment)

        self.assertTrue(Appointment.objects.filter(pk=appointment.pk).exists())
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(AppointmentSlot.objects.filter(appointment=appointment).count(), 1)

    def test_non_terminal_statuses_are_rejected_and_slots_remain(self):
        non_terminal_statuses = (
            Appointment.Status.PENDING,
            Appointment.Status.CONFIRMED,
            Appointment.Status.CHECKED_IN,
            Appointment.Status.IN_PROGRESS,
        )
        for index, status in enumerate(non_terminal_statuses):
            with self.subTest(status=status):
                appointment = self.make_booked_appointment()
                Appointment.objects.filter(pk=appointment.pk).update(status=status)

                with self.assertRaises(ValidationError):
                    release_appointment_slots(appointment)

                self.assertTrue(Appointment.objects.filter(pk=appointment.pk).exists())
                self.assertEqual(
                    AppointmentSlot.objects.filter(appointment=appointment).count(),
                    1,
                )
                self.assertEqual(Appointment.objects.count(), index + 1)
                self.assertEqual(AppointmentSlot.objects.count(), index + 1)

    def test_unsaved_and_nonexistent_appointments_are_rejected(self):
        unsaved = Appointment()
        with self.assertRaises(ValidationError):
            release_appointment_slots(unsaved)

        missing = Appointment(pk=987654321)
        with self.assertRaises(ValidationError):
            release_appointment_slots(missing)

        self.assertEqual(Appointment.objects.count(), 0)
        self.assertEqual(AppointmentSlot.objects.count(), 0)


class AppointmentTransitionServiceTests(AppointmentServiceTestMixin, TestCase):
    audit_fields = (
        "status",
        "confirmed_by_id",
        "confirmed_at",
        "cancel_reason",
        "cancelled_by_id",
        "cancelled_at",
        "no_show_by_id",
        "no_show_at",
    )

    def make_transition_appointment(
        self,
        *,
        offset_minutes=0,
        status=Appointment.Status.PENDING,
        patient=None,
    ):
        patient = patient or self.patient
        if patient.pk == self.patient.pk:
            appointment = self.book(
                patient=patient,
                start_at=self.scheduled_datetime(offset_minutes=offset_minutes),
            )
        else:
            booker = self.make_staff_user(User.Role.RECEPTIONIST)
            appointment = self.book(
                patient=patient,
                source=Appointment.Source.PHONE,
                request=self.make_request(booker),
                start_at=self.scheduled_datetime(offset_minutes=offset_minutes),
            )
        if status != Appointment.Status.PENDING:
            Appointment.objects.filter(pk=appointment.pk).update(status=status)
            appointment.status = status
        return appointment

    def make_assigned_doctor_user(self):
        return User.objects.create_user(
            login_id="appt_assigned_doctor",
            password="Test@12345",
            role=User.Role.DOCTOR,
            employee=self.doctor,
        )

    def set_account_inactive(self, user):
        User.objects.filter(pk=user.pk).update(
            status=User.Status.LOCKED,
            is_active=False,
        )

    def assert_rejected_without_changes(self, appointment, operation):
        before = Appointment.objects.filter(pk=appointment.pk).values(
            *self.audit_fields
        ).get()
        before_slots = list(
            AppointmentSlot.objects.filter(appointment=appointment)
            .order_by("pk")
            .values_list("pk", "doctor_id", "slot_start")
        )

        with self.assertRaises(ValidationError):
            operation()

        after = Appointment.objects.filter(pk=appointment.pk).values(
            *self.audit_fields
        ).get()
        after_slots = list(
            AppointmentSlot.objects.filter(appointment=appointment)
            .order_by("pk")
            .values_list("pk", "doctor_id", "slot_start")
        )
        self.assertEqual(after, before)
        self.assertEqual(after_slots, before_slots)

    def assert_status_and_slots(self, appointment, status, slot_count):
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, status)
        self.assertEqual(
            AppointmentSlot.objects.filter(appointment=appointment).count(),
            slot_count,
        )

    def test_confirm_allowed_staff_roles_record_actor_and_retain_slots(self):
        for index, role in enumerate(
            (User.Role.RECEPTIONIST, User.Role.MANAGER, User.Role.ADMIN)
        ):
            with self.subTest(role=role):
                appointment = self.make_transition_appointment(
                    offset_minutes=index * 30
                )
                actor = self.make_staff_user(role)

                result = confirm_appointment(appointment, actor=actor)

                self.assertEqual(result.status, Appointment.Status.CONFIRMED)
                self.assertEqual(result.confirmed_by_id, actor.pk)
                self.assertTrue(timezone.is_aware(result.confirmed_at))
                self.assertEqual(appointment.slots.count(), 1)

    def test_confirm_rejects_bad_status_roles_and_inactive_account_without_changes(self):
        invalid_status = self.make_transition_appointment()
        Appointment.objects.filter(pk=invalid_status.pk).update(
            status=Appointment.Status.COMPLETED
        )
        invalid_status.status = Appointment.Status.COMPLETED
        receptionist = self.make_staff_user(User.Role.RECEPTIONIST)
        self.assert_rejected_without_changes(
            invalid_status,
            lambda: confirm_appointment(invalid_status, actor=receptionist),
        )

        for index, role in enumerate(
            (User.Role.PATIENT, User.Role.DOCTOR, User.Role.CASHIER),
            start=1,
        ):
            with self.subTest(denied_role=role):
                appointment = self.make_transition_appointment(
                    offset_minutes=index * 30
                )
                actor = (
                    self.patient_user
                    if role == User.Role.PATIENT
                    else self.make_staff_user(role)
                )
                self.assert_rejected_without_changes(
                    appointment,
                    lambda: confirm_appointment(appointment, actor=actor),
                )

        inactive_appointment = self.make_transition_appointment(
            offset_minutes=4 * 30
        )
        inactive_actor = self.make_staff_user(User.Role.RECEPTIONIST)
        self.set_account_inactive(inactive_actor)
        self.assert_rejected_without_changes(
            inactive_appointment,
            lambda: confirm_appointment(inactive_appointment, actor=inactive_actor),
        )

    def test_cancel_patient_with_active_profile_link_and_staff_roles(self):
        patient_appointment = self.make_transition_appointment()
        patient_result = cancel_appointment(
            patient_appointment,
            actor=self.patient_user,
            cancel_reason="Bệnh nhân yêu cầu hủy",
        )
        self.assertEqual(patient_result.status, Appointment.Status.CANCELLED)
        self.assertEqual(patient_result.cancelled_by_id, self.patient_user.pk)
        self.assertEqual(patient_result.cancel_reason, "Bệnh nhân yêu cầu hủy")
        self.assertTrue(timezone.is_aware(patient_result.cancelled_at))
        self.assertEqual(patient_appointment.slots.count(), 0)

        for index, role in enumerate(
            (User.Role.RECEPTIONIST, User.Role.MANAGER, User.Role.ADMIN),
            start=1,
        ):
            with self.subTest(role=role):
                status = (
                    Appointment.Status.PENDING
                    if index % 2
                    else Appointment.Status.CONFIRMED
                )
                appointment = self.make_transition_appointment(
                    offset_minutes=index * 30,
                    status=status,
                )
                actor = self.make_staff_user(role)

                result = cancel_appointment(
                    appointment,
                    actor=actor,
                    cancel_reason="Lịch được hủy tại quầy",
                )

                self.assertEqual(result.status, Appointment.Status.CANCELLED)
                self.assertEqual(result.cancelled_by_id, actor.pk)
                self.assertTrue(timezone.is_aware(result.cancelled_at))
                self.assertEqual(appointment.slots.count(), 0)

    def test_patient_cannot_cancel_other_or_revoked_profile_without_changes(self):
        other_patient = self.make_patient()
        other_appointment = self.make_transition_appointment(
            offset_minutes=30,
            patient=other_patient,
        )
        self.assert_rejected_without_changes(
            other_appointment,
            lambda: cancel_appointment(
                other_appointment,
                actor=self.patient_user,
                cancel_reason="Yêu cầu hủy",
            ),
        )

        revoked_appointment = self.make_transition_appointment(offset_minutes=60)
        PatientAccountLink.objects.filter(pk=self.patient_link.pk).update(
            status=PatientAccountLink.Status.REVOKED
        )
        self.assert_rejected_without_changes(
            revoked_appointment,
            lambda: cancel_appointment(
                revoked_appointment,
                actor=self.patient_user,
                cancel_reason="Yêu cầu hủy",
            ),
        )

    def test_cancel_rejects_invalid_status_reason_roles_and_inactive_account(self):
        invalid_status = self.make_transition_appointment(
            status=Appointment.Status.COMPLETED
        )
        receptionist = self.make_staff_user(User.Role.RECEPTIONIST)
        self.assert_rejected_without_changes(
            invalid_status,
            lambda: cancel_appointment(
                invalid_status,
                actor=receptionist,
                cancel_reason="Lý do hợp lệ",
            ),
        )

        for index, role in enumerate((User.Role.DOCTOR, User.Role.CASHIER), start=1):
            with self.subTest(denied_role=role):
                appointment = self.make_transition_appointment(
                    offset_minutes=index * 30
                )
                actor = self.make_staff_user(role)
                self.assert_rejected_without_changes(
                    appointment,
                    lambda: cancel_appointment(
                        appointment,
                        actor=actor,
                        cancel_reason="Lý do hợp lệ",
                    ),
                )

        blank_reason_appointment = self.make_transition_appointment(
            offset_minutes=3 * 30
        )
        self.assert_rejected_without_changes(
            blank_reason_appointment,
            lambda: cancel_appointment(
                blank_reason_appointment,
                actor=receptionist,
                cancel_reason="  ",
            ),
        )

        inactive_appointment = self.make_transition_appointment(
            offset_minutes=4 * 30
        )
        inactive_actor = self.make_staff_user(User.Role.MANAGER)
        self.set_account_inactive(inactive_actor)
        self.assert_rejected_without_changes(
            inactive_appointment,
            lambda: cancel_appointment(
                inactive_appointment,
                actor=inactive_actor,
                cancel_reason="Lý do hợp lệ",
            ),
        )

    def test_no_show_allowed_staff_roles_record_actor_and_release_slots(self):
        for index, role in enumerate(
            (User.Role.RECEPTIONIST, User.Role.MANAGER, User.Role.ADMIN)
        ):
            with self.subTest(role=role):
                appointment = self.make_transition_appointment(
                    offset_minutes=index * 30,
                    status=Appointment.Status.CONFIRMED,
                )
                Appointment.objects.filter(pk=appointment.pk).update(
                    start_at=timezone.now() - timedelta(minutes=5),
                )
                actor = self.make_staff_user(role)

                result = mark_appointment_no_show(appointment, actor=actor)

                self.assertEqual(result.status, Appointment.Status.NO_SHOW)
                self.assertEqual(result.no_show_by_id, actor.pk)
                self.assertTrue(timezone.is_aware(result.no_show_at))
                self.assertEqual(appointment.slots.count(), 0)

    def test_no_show_rejects_future_appointment_without_changes(self):
        appointment = self.make_transition_appointment(
            status=Appointment.Status.CONFIRMED,
        )
        Appointment.objects.filter(pk=appointment.pk).update(
            start_at=timezone.now() + timedelta(minutes=30),
        )
        actor = self.make_staff_user(User.Role.RECEPTIONIST)

        self.assert_rejected_without_changes(
            appointment,
            lambda: mark_appointment_no_show(appointment, actor=actor),
        )

        self.assert_status_and_slots(
            appointment,
            Appointment.Status.CONFIRMED,
            1,
        )

    def test_no_show_rejects_bad_status_roles_and_inactive_account_without_changes(self):
        invalid_status = self.make_transition_appointment()
        receptionist = self.make_staff_user(User.Role.RECEPTIONIST)
        self.assert_rejected_without_changes(
            invalid_status,
            lambda: mark_appointment_no_show(invalid_status, actor=receptionist),
        )

        for index, role in enumerate(
            (User.Role.PATIENT, User.Role.DOCTOR, User.Role.CASHIER),
            start=1,
        ):
            with self.subTest(denied_role=role):
                appointment = self.make_transition_appointment(
                    offset_minutes=index * 30,
                    status=Appointment.Status.CONFIRMED,
                )
                actor = (
                    self.patient_user
                    if role == User.Role.PATIENT
                    else self.make_staff_user(role)
                )
                self.assert_rejected_without_changes(
                    appointment,
                    lambda: mark_appointment_no_show(appointment, actor=actor),
                )

        inactive_appointment = self.make_transition_appointment(
            offset_minutes=4 * 30,
            status=Appointment.Status.CONFIRMED,
        )
        inactive_actor = self.make_staff_user(User.Role.ADMIN)
        self.set_account_inactive(inactive_actor)
        self.assert_rejected_without_changes(
            inactive_appointment,
            lambda: mark_appointment_no_show(
                inactive_appointment,
                actor=inactive_actor,
            ),
        )

    def test_check_in_allowed_staff_roles_and_retains_slots(self):
        for index, role in enumerate(
            (User.Role.RECEPTIONIST, User.Role.MANAGER, User.Role.ADMIN)
        ):
            with self.subTest(role=role):
                appointment = self.make_transition_appointment(
                    offset_minutes=index * 30,
                    status=Appointment.Status.CONFIRMED,
                )
                actor = self.make_staff_user(role)

                result = check_in_appointment(appointment, actor=actor)

                self.assertEqual(result.status, Appointment.Status.CHECKED_IN)
                self.assertEqual(appointment.slots.count(), 1)

    def test_check_in_rejects_bad_status_roles_and_inactive_account_without_changes(self):
        invalid_status = self.make_transition_appointment()
        receptionist = self.make_staff_user(User.Role.RECEPTIONIST)
        self.assert_rejected_without_changes(
            invalid_status,
            lambda: check_in_appointment(invalid_status, actor=receptionist),
        )

        for index, role in enumerate(
            (User.Role.PATIENT, User.Role.DOCTOR, User.Role.CASHIER),
            start=1,
        ):
            with self.subTest(denied_role=role):
                appointment = self.make_transition_appointment(
                    offset_minutes=index * 30,
                    status=Appointment.Status.CONFIRMED,
                )
                actor = (
                    self.patient_user
                    if role == User.Role.PATIENT
                    else self.make_staff_user(role)
                )
                self.assert_rejected_without_changes(
                    appointment,
                    lambda: check_in_appointment(appointment, actor=actor),
                )

        inactive_appointment = self.make_transition_appointment(
            offset_minutes=4 * 30,
            status=Appointment.Status.CONFIRMED,
        )
        inactive_actor = self.make_staff_user(User.Role.RECEPTIONIST)
        self.set_account_inactive(inactive_actor)
        self.assert_rejected_without_changes(
            inactive_appointment,
            lambda: check_in_appointment(
                inactive_appointment,
                actor=inactive_actor,
            ),
        )

    def test_assigned_doctor_can_start_and_slots_remain_reserved(self):
        appointment = self.make_transition_appointment(
            status=Appointment.Status.CHECKED_IN
        )
        doctor_user = self.make_assigned_doctor_user()

        result = start_appointment(appointment, actor=doctor_user)

        self.assertEqual(result.status, Appointment.Status.IN_PROGRESS)
        self.assertEqual(appointment.slots.count(), 1)

    def test_start_rejects_bad_status_unassigned_doctor_cashier_and_inactive_doctor(self):
        invalid_status = self.make_transition_appointment(
            status=Appointment.Status.CONFIRMED
        )
        assigned_doctor = self.make_assigned_doctor_user()
        self.assert_rejected_without_changes(
            invalid_status,
            lambda: start_appointment(invalid_status, actor=assigned_doctor),
        )

        unassigned_appointment = self.make_transition_appointment(
            offset_minutes=30,
            status=Appointment.Status.CHECKED_IN,
        )
        unassigned_doctor = self.make_staff_user(User.Role.DOCTOR)
        self.assert_rejected_without_changes(
            unassigned_appointment,
            lambda: start_appointment(unassigned_appointment, actor=unassigned_doctor),
        )

        cashier_appointment = self.make_transition_appointment(
            offset_minutes=60,
            status=Appointment.Status.CHECKED_IN,
        )
        cashier = self.make_staff_user(User.Role.CASHIER)
        self.assert_rejected_without_changes(
            cashier_appointment,
            lambda: start_appointment(cashier_appointment, actor=cashier),
        )

        inactive_appointment = self.make_transition_appointment(
            offset_minutes=90,
            status=Appointment.Status.CHECKED_IN,
        )
        self.set_account_inactive(assigned_doctor)
        self.assert_rejected_without_changes(
            inactive_appointment,
            lambda: start_appointment(inactive_appointment, actor=assigned_doctor),
        )

    def test_assigned_doctor_can_complete_and_slots_are_released(self):
        appointment = self.make_transition_appointment(
            status=Appointment.Status.IN_PROGRESS
        )
        doctor_user = self.make_assigned_doctor_user()

        result = complete_appointment(appointment, actor=doctor_user)

        self.assertEqual(result.status, Appointment.Status.COMPLETED)
        self.assertEqual(appointment.slots.count(), 0)

    def test_complete_rejects_bad_status_unassigned_doctor_cashier_and_inactive_doctor(self):
        invalid_status = self.make_transition_appointment(
            status=Appointment.Status.CHECKED_IN
        )
        assigned_doctor = self.make_assigned_doctor_user()
        self.assert_rejected_without_changes(
            invalid_status,
            lambda: complete_appointment(invalid_status, actor=assigned_doctor),
        )

        unassigned_appointment = self.make_transition_appointment(
            offset_minutes=30,
            status=Appointment.Status.IN_PROGRESS,
        )
        unassigned_doctor = self.make_staff_user(User.Role.DOCTOR)
        self.assert_rejected_without_changes(
            unassigned_appointment,
            lambda: complete_appointment(
                unassigned_appointment,
                actor=unassigned_doctor,
            ),
        )

        cashier_appointment = self.make_transition_appointment(
            offset_minutes=60,
            status=Appointment.Status.IN_PROGRESS,
        )
        cashier = self.make_staff_user(User.Role.CASHIER)
        self.assert_rejected_without_changes(
            cashier_appointment,
            lambda: complete_appointment(cashier_appointment, actor=cashier),
        )

        inactive_appointment = self.make_transition_appointment(
            offset_minutes=90,
            status=Appointment.Status.IN_PROGRESS,
        )
        self.set_account_inactive(assigned_doctor)
        self.assert_rejected_without_changes(
            inactive_appointment,
            lambda: complete_appointment(inactive_appointment, actor=assigned_doctor),
        )

    def test_all_transitions_reject_anonymous_actor_without_changing_records(self):
        anonymous = AnonymousUser()
        cases = (
            (Appointment.Status.PENDING, confirm_appointment, {}),
            (
                Appointment.Status.PENDING,
                cancel_appointment,
                {"cancel_reason": "Lý do hủy"},
            ),
            (Appointment.Status.CONFIRMED, mark_appointment_no_show, {}),
            (Appointment.Status.CONFIRMED, check_in_appointment, {}),
            (Appointment.Status.CHECKED_IN, start_appointment, {}),
            (Appointment.Status.IN_PROGRESS, complete_appointment, {}),
        )
        for index, (status, transition, extra) in enumerate(cases):
            with self.subTest(transition=transition.__name__):
                appointment = self.make_transition_appointment(
                    offset_minutes=index * 30,
                    status=status,
                )



    def test_slot_delete_failure_rolls_back_cancellation_and_no_show(self):
        cases = (
            (
                Appointment.Status.PENDING,
                cancel_appointment,
                {"cancel_reason": "Lý do hủy"},
            ),
            (Appointment.Status.CONFIRMED, mark_appointment_no_show, {}),
        )
        original_delete = QuerySet.delete

        def fail_appointment_slot_delete(queryset):
            if queryset.model is AppointmentSlot:
                raise IntegrityError("Lỗi giả lập khi xóa slot")
            return original_delete(queryset)

        for index, (status, transition, extra) in enumerate(cases):
            with self.subTest(transition=transition.__name__):
                appointment = self.make_transition_appointment(
                    offset_minutes=index * 30,
                    status=status,
                )
                if transition is mark_appointment_no_show:
                    Appointment.objects.filter(pk=appointment.pk).update(
                        start_at=timezone.now() - timedelta(minutes=5),
                    )
                actor = self.make_staff_user(User.Role.RECEPTIONIST)
                with patch.object(QuerySet, 'delete', new=fail_appointment_slot_delete):
                    with self.assertRaises(IntegrityError):
                        transition(appointment, actor=actor, **extra)
                self.assert_status_and_slots(appointment, status, 1)
                appointment.refresh_from_db()
                self.assertIsNone(appointment.cancelled_at)
                self.assertIsNone(appointment.no_show_at)
    def test_status_update_failure_keeps_appointment_and_slots_unchanged(self):
        appointment = self.make_transition_appointment()
        actor = self.make_staff_user(User.Role.RECEPTIONIST)
        original_save = Appointment.save

        def fail_status_update(instance, *args, **kwargs):
            if (
                instance.pk == appointment.pk
                and "status" in (kwargs.get("update_fields") or ())
            ):
                raise IntegrityError("Lỗi giả lập khi cập nhật trạng thái")
            return original_save(instance, *args, **kwargs)

        with patch.object(Appointment, "save", new=fail_status_update):
            with self.assertRaises(IntegrityError):
                cancel_appointment(
                    appointment,
                    actor=actor,
                    cancel_reason="Lý do hủy",
                )

        self.assert_status_and_slots(
            appointment,
            Appointment.Status.PENDING,
            1,
        )

    def test_outer_n3_failure_rolls_back_n1_transition(self):
        appointment = self.make_transition_appointment()
        actor = self.make_staff_user(User.Role.RECEPTIONIST)
        examination_update = Mock(side_effect=RuntimeError("N3 update failed"))

        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                confirm_appointment(appointment, actor=actor)
                examination_update()

        examination_update.assert_called_once_with()
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.PENDING)
        self.assertIsNone(appointment.confirmed_by_id)
        self.assertIsNone(appointment.confirmed_at)
        self.assertEqual(appointment.slots.count(), 1)


class AppointmentViewTests(AppointmentServiceTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.staff_roles = (
            User.Role.RECEPTIONIST,
            User.Role.MANAGER,
            User.Role.ADMIN,
        )

    def capture_render(self, request, template_name, context=None, **kwargs):
        self.rendered_template = template_name
        self.rendered_context = context or {}

        form = self.rendered_context.get("form")
        if form is not None:
            self.form_debug = {
                "is_bound": form.is_bound,
                "is_valid": form.is_valid(),
                "errors": str(form.errors),
                "non_field_errors": str(form.non_field_errors()),
                "cleaned_data": getattr(form, "cleaned_data", None),
            }

        return HttpResponse("rendered")

    def make_saved_appointment(
        self,
        *,
        patient=None,
        work_schedule=None,
        start_at=None,
        status=None,
    ):
        receptionist = self.make_staff_user(User.Role.RECEPTIONIST)
        appointment = self.book(
            patient=patient or self.patient,
            work_schedule=work_schedule or self.schedule,
            start_at=start_at or self.scheduled_datetime(
                offset_minutes=Appointment.objects.count() * 30
            ),
            source=Appointment.Source.PHONE,
            request=self.make_request(receptionist),
        )
        if status is not None:
            Appointment.objects.filter(pk=appointment.pk).update(status=status)
            appointment.status = status
        return appointment

    def valid_booking_data(self, *, staff_search="Bệnh nhân"):
        return {
            "patient_search": staff_search,
            "patient": str(self.patient.pk),
            "service": str(self.service.pk),
            "doctor": str(self.doctor.pk),
            "work_date": self.schedule.work_date.isoformat(),
            "work_schedule": str(self.schedule.pk),
            "start_at": self.scheduled_datetime().strftime("%H:%M"),
            "appointment_type": Appointment.AppointmentType.NEW,
            "source": Appointment.Source.ONLINE,
            "parent_appointment": "",
            "booking_note": "",
        }

    def test_index_is_public_and_contains_only_active_services(self):
        active_service = self.service
        inactive_service = self.make_service(status=Service.Status.INACTIVE)
        self.client.logout()

        with patch("appointments.views.render", side_effect=self.capture_render):
            response = self.client.get(reverse("appointments:index"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.rendered_template, "appointments/service_list.html")
        services = list(self.rendered_context["services"])
        self.assertEqual(services, [active_service])
        self.assertNotIn(inactive_service, services)
        self.assertFalse(self.rendered_context["can_book"])

    def test_create_redirects_anonymous_user_to_login(self):
        self.client.logout()

        response = self.client.get(reverse("appointments:create"))

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={reverse('appointments:create')}",
            fetch_redirect_response=False,
        )

    def test_create_rejects_doctor_and_cashier(self):
        for role in (User.Role.DOCTOR, User.Role.CASHIER):
            with self.subTest(role=role):
                user = self.make_staff_user(role)
                self.client.force_login(user)
                response = self.client.get(reverse("appointments:create"))
                self.assertEqual(response.status_code, 403)

    def test_create_get_allows_patient_and_booking_staff_roles(self):
        users = [self.patient_user]
        users.extend(self.make_staff_user(role) for role in self.staff_roles)

        for user in users:
            with self.subTest(role=user.role):
                self.client.force_login(user)
                with patch("appointments.views.render", side_effect=self.capture_render):
                    response = self.client.get(reverse("appointments:create"))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    self.rendered_template,
                    "appointments/appointment_form.html",
                )

    def test_create_valid_post_calls_service_and_redirects_to_detail(self):
        self.client.force_login(self.patient_user)
        appointment = self.make_saved_appointment()
        data = self.valid_booking_data()

        with patch(
            "appointments.views.create_appointment", return_value=appointment
        ) as create_mock:
            response = self.client.post(reverse("appointments:create"), data)

        self.assertRedirects(
            response,
            reverse("appointments:detail", args=[appointment.pk]),
            fetch_redirect_response=False,
        )
        create_mock.assert_called_once()
        self.assertEqual(create_mock.call_args.kwargs["request"].user, self.patient_user)
        self.assertEqual(create_mock.call_args.kwargs["patient"], self.patient)

    def test_create_slot_conflict_is_reported_on_form(self):
        self.client.force_login(self.patient_user)
        data = self.valid_booking_data()
        conflict = AppointmentSlotUnavailable(
            "Khung giờ vừa được người khác đặt, vui lòng chọn giờ khác."
        )

        with patch(
            "appointments.views.create_appointment", side_effect=conflict
        ):
            with patch("appointments.views.render", side_effect=self.capture_render):
                response = self.client.post(reverse("appointments:create"), data)

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Khung giờ vừa được người khác đặt",
            str(self.rendered_context["form"].non_field_errors()),
        )
        self.assertEqual(Appointment.objects.count(), 0)
        self.assertEqual(AppointmentSlot.objects.count(), 0)

    def test_create_validation_error_is_reported_on_form(self):
        self.client.force_login(self.patient_user)
        data = self.valid_booking_data()

        with patch(
            "appointments.views.create_appointment",
            side_effect=ValidationError("Lỗi nghiệp vụ kiểm thử."),
        ):
            with patch("appointments.views.render", side_effect=self.capture_render):
                response = self.client.post(reverse("appointments:create"), data)

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Lỗi nghiệp vụ kiểm thử.",
            str(self.rendered_context["form"].non_field_errors()),
        )
        self.assertEqual(Appointment.objects.count(), 0)
        self.assertEqual(AppointmentSlot.objects.count(), 0)

    def test_mine_is_patient_only(self):
        self.client.force_login(self.patient_user)
        with patch("appointments.views.render", side_effect=self.capture_render):
            response = self.client.get(reverse("appointments:mine"))
        self.assertEqual(response.status_code, 200)

        for role in self.staff_roles + (User.Role.DOCTOR, User.Role.CASHIER):
            with self.subTest(role=role):
                self.client.force_login(self.make_staff_user(role))
                response = self.client.get(reverse("appointments:mine"))
                self.assertEqual(response.status_code, 403)

    def test_mine_only_includes_appointments_of_active_linked_patients(self):
        appointment_for_linked_patient = self.make_saved_appointment()
        unlinked_patient = self.make_patient()
        appointment_for_unlinked_patient = self.make_saved_appointment(
            patient=unlinked_patient
        )
        revoked_patient = self.make_patient()
        revoked_link = self.link_patient(self.patient_user, revoked_patient)
        appointment_for_revoked_patient = self.make_saved_appointment(
            patient=revoked_patient
        )
        revoked_link.status = PatientAccountLink.Status.REVOKED
        revoked_link.save(update_fields=["status"])
        self.client.force_login(self.patient_user)

        with patch("appointments.views.render", side_effect=self.capture_render):
            response = self.client.get(reverse("appointments:mine"))

        self.assertEqual(response.status_code, 200)
        visible = list(self.rendered_context["appointments"])
        self.assertEqual(visible, [appointment_for_linked_patient])
        self.assertNotIn(appointment_for_unlinked_patient, visible)
        self.assertNotIn(appointment_for_revoked_patient, visible)

    def test_staff_list_is_restricted_to_booking_staff_roles(self):
        for role in self.staff_roles:
            with self.subTest(role=role):
                self.client.force_login(self.make_staff_user(role))
                with patch("appointments.views.render", side_effect=self.capture_render):
                    response = self.client.get(reverse("appointments:staff_list"))
                self.assertEqual(response.status_code, 200)

        for role in (User.Role.PATIENT, User.Role.DOCTOR, User.Role.CASHIER):
            with self.subTest(role=role):
                user = self.patient_user if role == User.Role.PATIENT else self.make_staff_user(role)
                self.client.force_login(user)
                response = self.client.get(reverse("appointments:staff_list"))
                self.assertEqual(response.status_code, 403)

    def test_staff_list_filters_by_date_and_status(self):
        date_one = self.schedule.work_date
        date_two = date_one + timedelta(days=1)
        first_schedule = self.schedule
        second_schedule = self.make_schedule(self.doctor, work_date=date_two)
        pending = self.make_saved_appointment(start_at=self.scheduled_datetime(first_schedule))
        confirmed = self.make_saved_appointment(
            work_schedule=second_schedule,
            start_at=self.scheduled_datetime(second_schedule),
            status=Appointment.Status.CONFIRMED,
        )
        user = self.make_staff_user(User.Role.RECEPTIONIST)
        self.client.force_login(user)

        with patch("appointments.views.render", side_effect=self.capture_render):
            response = self.client.get(
                reverse("appointments:staff_list"),
                {"date": date_one.isoformat(), "status": Appointment.Status.PENDING},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(self.rendered_context["appointments"]), [pending])
        self.assertNotIn(confirmed, self.rendered_context["appointments"])
        self.assertEqual(self.rendered_context["status_filter"], Appointment.Status.PENDING)

    def test_staff_list_ignores_invalid_filter_values(self):
        appointment = self.make_saved_appointment()
        self.client.force_login(self.make_staff_user(User.Role.MANAGER))

        with patch("appointments.views.render", side_effect=self.capture_render):
            response = self.client.get(
                reverse("appointments:staff_list"),
                {"date": "not-a-date", "status": "NOT_A_STATUS"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(self.rendered_context["appointments"]), [appointment])
        self.assertEqual(self.rendered_context["status_filter"], "")

    def test_patient_can_view_detail_for_active_linked_patient(self):
        appointment = self.make_saved_appointment()
        self.client.force_login(self.patient_user)

        with patch("appointments.views.render", side_effect=self.capture_render):
            response = self.client.get(
                reverse("appointments:detail", args=[appointment.pk])
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.rendered_context["appointment"], appointment)

    def test_patient_cannot_view_detail_for_unlinked_or_revoked_patient(self):
        unlinked_appointment = self.make_saved_appointment(
            patient=self.make_patient()
        )
        revoked_patient = self.make_patient()
        revoked_link = self.link_patient(self.patient_user, revoked_patient)
        revoked_appointment = self.make_saved_appointment(patient=revoked_patient)
        revoked_link.status = PatientAccountLink.Status.REVOKED
        revoked_link.save(update_fields=["status"])
        self.client.force_login(self.patient_user)

        for appointment in (unlinked_appointment, revoked_appointment):
            with self.subTest(appointment=appointment.pk):
                response = self.client.get(
                    reverse("appointments:detail", args=[appointment.pk])
                )
                self.assertEqual(response.status_code, 404)

    def test_staff_roles_can_view_detail_and_doctor_cashier_cannot(self):
        appointment = self.make_saved_appointment()
        for role in self.staff_roles:
            with self.subTest(role=role):
                self.client.force_login(self.make_staff_user(role))
                with patch("appointments.views.render", side_effect=self.capture_render):
                    response = self.client.get(
                        reverse("appointments:detail", args=[appointment.pk])
                    )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.rendered_context["appointment"], appointment)

        for role in (User.Role.DOCTOR, User.Role.CASHIER):
            with self.subTest(role=role):
                self.client.force_login(self.make_staff_user(role))
                response = self.client.get(
                    reverse("appointments:detail", args=[appointment.pk])
                )
                self.assertEqual(response.status_code, 403)


    # POST view permission and workflow tests

    def test_confirm_post_allows_staff_roles(self):
        for role in self.staff_roles:
            with self.subTest(role=role):
                appointment = self.make_saved_appointment()
                user = self.make_staff_user(role)
                self.client.force_login(user)

                response = self.client.post(
                    reverse("appointments:confirm", args=[appointment.pk])
                )

                self.assertEqual(response.status_code, 302)
                appointment.refresh_from_db()
                self.assertEqual(appointment.status, Appointment.Status.CONFIRMED)
                self.assertEqual(appointment.confirmed_by, user)
                self.assertIsNotNone(appointment.confirmed_at)

    def test_confirm_post_denies_patient_doctor_and_cashier(self):
        appointment = self.make_saved_appointment()
        users = (
            self.patient_user,
            self.make_staff_user(User.Role.DOCTOR),
            self.make_staff_user(User.Role.CASHIER),
        )

        for user in users:
            with self.subTest(role=user.role):
                self.client.force_login(user)
                response = self.client.post(
                    reverse("appointments:confirm", args=[appointment.pk])
                )
                self.assertEqual(response.status_code, 403)
                appointment.refresh_from_db()
                self.assertEqual(appointment.status, Appointment.Status.PENDING)

    def test_cancel_post_allows_linked_patient(self):
        appointment = self.make_saved_appointment()
        self.client.force_login(self.patient_user)

        response = self.client.post(
            reverse("appointments:cancel", args=[appointment.pk]),
            {"cancel_reason": "Bệnh nhân yêu cầu hủy"},
        )

        self.assertEqual(response.status_code, 302)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.CANCELLED)
        self.assertEqual(appointment.cancelled_by, self.patient_user)
        self.assertEqual(appointment.cancel_reason, "Bệnh nhân yêu cầu hủy")
        self.assertIsNotNone(appointment.cancelled_at)
        self.assertFalse(
            AppointmentSlot.objects.filter(appointment=appointment).exists()
        )

    def test_cancel_post_allows_staff_roles(self):
        for role in self.staff_roles:
            with self.subTest(role=role):
                appointment = self.make_saved_appointment()
                user = self.make_staff_user(role)
                self.client.force_login(user)

                response = self.client.post(
                    reverse("appointments:cancel", args=[appointment.pk]),
                    {"cancel_reason": "Nhân viên hỗ trợ hủy lịch"},
                )

                self.assertEqual(response.status_code, 302)
                appointment.refresh_from_db()
                self.assertEqual(appointment.status, Appointment.Status.CANCELLED)
                self.assertEqual(appointment.cancelled_by, user)
                self.assertFalse(
                    AppointmentSlot.objects.filter(appointment=appointment).exists()
                )

    def test_cancel_post_denies_unlinked_patient(self):
        appointment = self.make_saved_appointment(patient=self.make_patient())
        self.client.force_login(self.patient_user)

        response = self.client.post(
            reverse("appointments:cancel", args=[appointment.pk]),
            {"cancel_reason": "Yêu cầu hủy"},
        )

        self.assertEqual(response.status_code, 302)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.PENDING)
        self.assertTrue(
            AppointmentSlot.objects.filter(appointment=appointment).exists()
        )

    def test_cancel_post_denies_revoked_patient_link(self):
        appointment = self.make_saved_appointment()

        PatientAccountLink.objects.filter(
            user=self.patient_user,
            patient=self.patient,
        ).update(status=PatientAccountLink.Status.REVOKED)

        self.client.force_login(self.patient_user)
        response = self.client.post(
            reverse("appointments:cancel", args=[appointment.pk]),
            {"cancel_reason": "Yêu cầu hủy"},
        )

        self.assertEqual(response.status_code, 302)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.PENDING)
        self.assertTrue(
            AppointmentSlot.objects.filter(appointment=appointment).exists()
        )

    def test_cancel_post_denies_doctor_and_cashier(self):
        appointment = self.make_saved_appointment()

        for role in (User.Role.DOCTOR, User.Role.CASHIER):
            with self.subTest(role=role):
                user = self.make_staff_user(role)
                self.client.force_login(user)

                response = self.client.post(
                    reverse("appointments:cancel", args=[appointment.pk]),
                    {"cancel_reason": "Yêu cầu hủy"},
                )

                self.assertEqual(response.status_code, 403)
                appointment.refresh_from_db()
                self.assertEqual(appointment.status, Appointment.Status.PENDING)

    def test_no_show_post_allows_staff_roles_and_records_actor(self):
        for role in self.staff_roles:
            with self.subTest(role=role):
                appointment = self.make_saved_appointment(
                    status=Appointment.Status.CONFIRMED
                )
                Appointment.objects.filter(pk=appointment.pk).update(
                    start_at=timezone.now() - timedelta(minutes=5)
                )
                appointment.refresh_from_db()

                user = self.make_staff_user(role)
                self.client.force_login(user)

                response = self.client.post(
                    reverse("appointments:no_show", args=[appointment.pk])
                )

                self.assertEqual(response.status_code, 302)
                appointment.refresh_from_db()
                self.assertEqual(appointment.status, Appointment.Status.NO_SHOW)
                self.assertEqual(appointment.no_show_by, user)
                self.assertIsNotNone(appointment.no_show_at)
                self.assertFalse(
                    AppointmentSlot.objects.filter(appointment=appointment).exists()
                )

    def test_no_show_post_denies_patient_doctor_and_cashier(self):
        appointment = self.make_saved_appointment(
            status=Appointment.Status.CONFIRMED
        )
        users = (
            self.patient_user,
            self.make_staff_user(User.Role.DOCTOR),
            self.make_staff_user(User.Role.CASHIER),
        )

        for user in users:
            with self.subTest(role=user.role):
                self.client.force_login(user)
                response = self.client.post(
                    reverse("appointments:no_show", args=[appointment.pk])
                )
                self.assertEqual(response.status_code, 403)
                appointment.refresh_from_db()
                self.assertEqual(appointment.status, Appointment.Status.CONFIRMED)

    def test_no_show_post_rejects_future_appointment(self):
        appointment = self.make_saved_appointment(
            status=Appointment.Status.CONFIRMED
        )
        user = self.make_staff_user(User.Role.RECEPTIONIST)
        self.client.force_login(user)

        response = self.client.post(
            reverse("appointments:no_show", args=[appointment.pk])
        )

        self.assertEqual(response.status_code, 302)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.CONFIRMED)
        self.assertIsNone(appointment.no_show_by)
        self.assertIsNone(appointment.no_show_at)
        self.assertTrue(
            AppointmentSlot.objects.filter(appointment=appointment).exists()
        )

    def test_no_show_post_rejects_get_request(self):
        appointment = self.make_saved_appointment(
            status=Appointment.Status.CONFIRMED
        )
        user = self.make_staff_user(User.Role.RECEPTIONIST)
        self.client.force_login(user)

        response = self.client.get(
            reverse("appointments:no_show", args=[appointment.pk])
        )

        self.assertEqual(response.status_code, 405)