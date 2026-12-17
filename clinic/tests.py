# python manage.py check
# python manage.py test clinic -v 2
import datetime
from datetime import date, time, timedelta
from decimal import Decimal
from io import StringIO
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from appointments.models import Appointment
from billing.models import Invoice, Payment
from clinic.models import Employee, Service, WorkSchedule
from examinations.models import Examination
from patients.models import Patient

UserModel = get_user_model()


def _create_user(username, role=None, is_staff=False, is_superuser=False):
    if is_superuser:
        role = UserModel.Role.ADMIN

    if role is None:
        role = UserModel.Role.PATIENT

    role_job_title_map = {
        UserModel.Role.RECEPTIONIST: Employee.JobTitle.RECEPTIONIST,
        UserModel.Role.CASHIER: Employee.JobTitle.CASHIER,
        UserModel.Role.DOCTOR: Employee.JobTitle.DOCTOR,
        UserModel.Role.MANAGER: Employee.JobTitle.MANAGER,
        UserModel.Role.ADMIN: Employee.JobTitle.ADMIN,
    }

    employee = None

    if role != UserModel.Role.PATIENT:
        job_title = role_job_title_map.get(role)

        if job_title is None:
            raise ValueError(f"Vai trò không hợp lệ: {role}")

        employee = _make_employee(
            code=f"TEST-{username.upper()}",
            full_name=f"Nhan vien {username}",
            job_title=job_title,
            specialty=(
                "Nha khoa tong quat"
                if job_title == Employee.JobTitle.DOCTOR else ""
            ),
            license_no=(
                "CCHN-TEST"
                if job_title == Employee.JobTitle.DOCTOR else ""
            ),
        )

    user_data = {
        "email": f"{username}@thanhtich.vn",
        "role": role,
        "employee": employee,
    }

    if is_superuser:
        return UserModel.objects.create_superuser(
            login_id=username,
            password="TestPassword@123",
            **user_data,
        )

    return UserModel.objects.create_user(
        login_id=username,
        password="TestPassword@123",
        is_staff=is_staff,
        **user_data,
    )


def _make_employee(
    code="NV01",
    full_name="Nguyễn Văn A",
    job_title=Employee.JobTitle.RECEPTIONIST,
    status=Employee.Status.WORKING,
    specialty="",
    license_no="",
):
    return Employee.objects.create(
        code=code,
        full_name=full_name,
        dob=datetime.date(1992, 5, 10),
        gender=Employee.Gender.MALE,
        phone="0905123456",
        email=f"{code.lower()}@thanhtich.vn",
        address="Đà Nẵng",
        hire_date=datetime.date(2025, 1, 15),
        job_title=job_title,
        specialty=specialty,
        license_no=license_no,
        status=status,
    )


class ClinicModelAndViewTests(TestCase):
    def setUp(self):
        self.client = Client()
        admin_role = getattr(getattr(UserModel, "Role", None), "ADMIN", "admin")
        staff_role = getattr(getattr(UserModel, "Role", None), "RECEPTIONIST", "receptionist")

        self.admin_user = _create_user("admin_n5", role=admin_role, is_staff=True)
        self.normal_user = _create_user("staff_n5", role=staff_role, is_staff=False)

        self.doctor = _make_employee(
            code="BS01",
            full_name="Trần Thị Bác Sĩ",
            job_title=Employee.JobTitle.DOCTOR,
            specialty="Nha khoa tổng quát",
            license_no="CCHN-001",
        )
        self.service = Service.objects.create(
            code="DV01",
            name="Cạo vôi răng",
            description="Lấy cao răng siêu âm",
            duration_minutes=30,
            price=Decimal("200000"),
            status=Service.Status.ACTIVE,
        )

    def test_access_control_requires_login_and_admin_or_manager(self):
        resp_anon = self.client.get(reverse("clinic:index"))
        self.assertEqual(resp_anon.status_code, 302)

        self.client.force_login(self.normal_user)
        resp_forbidden = self.client.get(reverse("clinic:index"))
        self.assertEqual(resp_forbidden.status_code, 403)

        self.client.force_login(self.admin_user)
        resp_ok = self.client.get(reverse("clinic:index"))
        self.assertEqual(resp_ok.status_code, 200)

    def test_service_crud_and_toggle_status(self):
        self.client.force_login(self.admin_user)

        resp_create = self.client.post(
            reverse("clinic:service_create"),
            data={
                "code": "DV02",
                "name": "Trám răng thẩm mỹ",
                "description": "Composite quang trùng hợp",
                "duration_minutes": 45,
                "price": "500000",
                "status": Service.Status.ACTIVE,
            },
        )
        created = Service.objects.get(code="DV02")
        self.assertRedirects(resp_create, reverse("clinic:service_detail", args=[created.pk]))

        resp_update = self.client.post(
            reverse("clinic:service_update", args=[created.pk]),
            data={
                "code": "DV02",
                "name": "Trám răng thẩm mỹ cao cấp",
                "description": "Cập nhật mô tả",
                "duration_minutes": 60,
                "price": "650000",
                "status": Service.Status.ACTIVE,
            },
        )
        self.assertRedirects(resp_update, reverse("clinic:service_detail", args=[created.pk]))
        created.refresh_from_db()
        self.assertEqual(created.duration_minutes, 60)
        self.assertEqual(created.price, Decimal("650000"))

        resp_toggle = self.client.post(reverse("clinic:service_toggle_status", args=[self.service.pk]))
        self.assertRedirects(resp_toggle, reverse("clinic:service_list"))
        self.service.refresh_from_db()
        self.assertEqual(self.service.status, Service.Status.INACTIVE)

    def test_employee_doctor_validation_and_termination_update(self):
        invalid_doctor = Employee(
            code="BS_ERR",
            full_name="Lỗi Bác Sĩ",
            dob=datetime.date(1990, 1, 1),
            gender=Employee.Gender.FEMALE,
            phone="0912345678",
            email="err@thanhtich.vn",
            address="Đà Nẵng",
            hire_date=datetime.date(2024, 1, 1),
            job_title=Employee.JobTitle.DOCTOR,
            specialty="",
            license_no="",
        )
        with self.assertRaises(ValidationError):
            invalid_doctor.full_clean()

        self.client.force_login(self.admin_user)
        resp_term = self.client.post(
            reverse("clinic:employee_update", args=[self.doctor.pk]),
            data={
                "code": self.doctor.code,
                "full_name": self.doctor.full_name,
                "dob": self.doctor.dob.isoformat(),
                "gender": self.doctor.gender,
                "phone": self.doctor.phone,
                "email": self.doctor.email,
                "address": self.doctor.address,
                "hire_date": self.doctor.hire_date.isoformat(),
                "job_title": self.doctor.job_title,
                "specialty": self.doctor.specialty,
                "license_no": self.doctor.license_no,
                "status": Employee.Status.TERMINATED,
            },
        )
        self.assertRedirects(resp_term, reverse("clinic:employee_detail", args=[self.doctor.pk]))
        self.doctor.refresh_from_db()
        self.assertEqual(self.doctor.status, Employee.Status.TERMINATED)

    def test_work_schedule_overlap_filter_complete_and_cancel(self):
        self.client.force_login(self.admin_user)
        work_date = datetime.date(2026, 12, 20)

        resp_ok = self.client.post(
            reverse("clinic:schedule_create"),
            data={
                "employee": self.doctor.pk,
                "work_date": work_date.isoformat(),
                "shift": "Sáng",
                "start_time": "08:00",
                "end_time": "10:00",
                "status": WorkSchedule.Status.SCHEDULED,
            },
        )
        self.assertRedirects(resp_ok, reverse("clinic:schedule_list"))
        self.assertEqual(WorkSchedule.objects.count(), 1)

        resp_overlap = self.client.post(
            reverse("clinic:schedule_create"),
            data={
                "employee": self.doctor.pk,
                "work_date": work_date.isoformat(),
                "shift": "Sáng",
                "start_time": "09:00",
                "end_time": "11:00",
                "status": WorkSchedule.Status.SCHEDULED,
            },
        )
        self.assertEqual(resp_overlap.status_code, 200)
        self.assertEqual(WorkSchedule.objects.count(), 1)

        schedule = WorkSchedule.objects.first()

        resp_filter = self.client.get(
            reverse("clinic:schedule_list"),
            data={"date": work_date.isoformat(), "employee": str(self.doctor.pk)},
        )
        self.assertEqual(resp_filter.status_code, 200)
        self.assertContains(resp_filter, self.doctor.full_name)

        resp_complete = self.client.post(
            reverse("clinic:schedule_set_status", args=[schedule.pk, "complete"]),
        )
        self.assertRedirects(resp_complete, reverse("clinic:schedule_list"))
        schedule.refresh_from_db()
        self.assertEqual(schedule.status, WorkSchedule.Status.COMPLETED)

        resp_cancel = self.client.post(
            reverse("clinic:schedule_set_status", args=[schedule.pk, "cancel"]),
        )
        self.assertRedirects(resp_cancel, reverse("clinic:schedule_list"))
        schedule.refresh_from_db()
        self.assertEqual(schedule.status, WorkSchedule.Status.CANCELLED)


@override_settings(DEBUG=True)
class SeedDemoDataCommandTests(TestCase):
    def setUp(self):
        self.doctor_employee = Employee.objects.create(
            code="PRESERVE-DR-01",
            full_name="Bác sĩ giữ nguyên",
            dob=date(1985, 1, 1),
            gender=Employee.Gender.MALE,
            phone="0901000001",
            email="preserve.doctor@example.test",
            address="Đà Nẵng",
            hire_date=date(2020, 1, 1),
            job_title=Employee.JobTitle.DOCTOR,
            specialty="Nha khoa tổng quát",
            license_no="KEEP-CCHN-01",
        )
        cashier_employee = Employee.objects.create(
            code="PRESERVE-TN-01",
            full_name="Thu ngân giữ nguyên",
            dob=date(1988, 1, 1),
            gender=Employee.Gender.FEMALE,
            phone="0901000002",
            email="preserve.cashier@example.test",
            address="Đà Nẵng",
            hire_date=date(2020, 1, 1),
            job_title=Employee.JobTitle.CASHIER,
        )
        self.cashier = UserModel.objects.create_user(
            login_id="preserve.cashier",
            password="test-password",
            role=UserModel.Role.CASHIER,
            employee=cashier_employee,
        )
        patient = Patient.objects.create(
            full_name="Bệnh nhân dữ liệu có sẵn",
            dob=date(1990, 1, 1),
            gender="Nam",
            phone="0901000003",
        )
        service = Service.objects.create(
            code="PRESERVE-SVC-01",
            name="Dịch vụ dữ liệu có sẵn",
            duration_minutes=30,
            price=Decimal("100000"),
        )
        work_date = timezone.localdate() - timedelta(days=1)
        schedule = WorkSchedule.objects.create(
            employee=self.doctor_employee,
            work_date=work_date,
            shift="Dữ liệu có sẵn",
            start_time=time(8, 0),
            end_time=time(12, 0),
        )
        appointment = Appointment.objects.create(
            code="PRESERVE-APT-01",
            patient=patient,
            doctor=self.doctor_employee,
            service=service,
            work_schedule=schedule,
            appointment_type=Appointment.AppointmentType.NEW,
            source=Appointment.Source.COUNTER,
            start_at=timezone.make_aware(
                datetime.datetime.combine(work_date, time(9, 0)),
                timezone.get_current_timezone(),
            ),
            duration_minutes=30,
            slot_count=1,
            status=Appointment.Status.CHECKED_IN,
            created_by=self.cashier,
        )
        self.protected_exam = Examination.objects.create(
            appointment=appointment,
            queue_date=work_date,
            queue_number=1,
            status=Examination.Status.WAITING,
            symptoms="Ghi chú kiểm thử cần giữ nguyên.",
        )
        self.protected_invoice = Invoice.objects.create(
            code="HD-202612-0001",
            examination=self.protected_exam,
            patient=patient,
            subtotal=Decimal("100000"),
            total=Decimal("100000"),
            status=Invoice.Status.UNPAID,
            note="Hóa đơn kiểm thử cần giữ nguyên.",
            created_by=self.cashier,
        )

    def test_seed_is_linked_repeatable_and_preserves_existing_test_records(self):
        exam_before = Examination.objects.filter(pk=1).values().get()
        invoice_before = Invoice.objects.filter(code="HD-202612-0001").values().get()

        command_output = StringIO()
        call_command("seed_demo_data", stdout=command_output)
        self.assertIn("Slot lịch hẹn tạo: 60", command_output.getvalue())
        self.assertIn("Slot lịch hẹn còn giữ: 28", command_output.getvalue())

        demo_appointments = Appointment.objects.filter(code__startswith="DEMO-APT-")
        self.assertEqual(demo_appointments.count(), 40)
        demo_exams = Examination.objects.filter(appointment__in=demo_appointments)
        self.assertEqual(demo_exams.count(), 20)
        self.assertEqual(
            demo_exams.filter(status=Examination.Status.COMPLETED).count(),
            12,
        )
        demo_invoices = Invoice.objects.filter(
            examination__appointment__code__startswith="DEMO-APT-"
        )
        self.assertEqual(demo_invoices.count(), 12)
        self.assertEqual(demo_invoices.filter(status=Invoice.Status.PAID).count(), 6)
        self.assertEqual(demo_invoices.filter(status=Invoice.Status.UNPAID).count(), 6)
        self.assertEqual(Payment.objects.filter(invoice__in=demo_invoices).count(), 6)
        self.assertEqual(Patient.objects.filter(code__startswith="DEMO-BN-").count(), 25)
        self.assertEqual(Service.objects.filter(code__startswith="DEMO-SVC-").count(), 10)

        for examination in demo_exams.select_related("appointment"):
            appointment_day = timezone.localtime(examination.appointment.start_at).date()
            checkin_day = timezone.localtime(examination.checked_in_at).date()
            self.assertGreaterEqual(checkin_day, appointment_day)
            if examination.status in {
                Examination.Status.IN_PROGRESS,
                Examination.Status.COMPLETED,
            }:
                self.assertTrue(examination.diagnosis.startswith("DEMO - "))
                self.assertTrue(examination.clinical_notes.startswith("DEMO - "))
        for invoice in demo_invoices.select_related("examination__appointment"):
            self.assertEqual(invoice.patient_id, invoice.examination.appointment.patient_id)
            self.assertEqual(invoice.examination.status, Examination.Status.COMPLETED)

        self.assertEqual(Examination.objects.filter(pk=1).values().get(), exam_before)
        self.assertEqual(
            Invoice.objects.filter(code="HD-202612-0001").values().get(),
            invoice_before,
        )

        before_counts = (
            Patient.objects.filter(code__startswith="DEMO-BN-").count(),
            demo_appointments.count(),
            demo_exams.count(),
            demo_invoices.count(),
        )
        call_command("seed_demo_data", stdout=StringIO())
        after_counts = (
            Patient.objects.filter(code__startswith="DEMO-BN-").count(),
            Appointment.objects.filter(code__startswith="DEMO-APT-").count(),
            Examination.objects.filter(appointment__code__startswith="DEMO-APT-").count(),
            Invoice.objects.filter(
                examination__appointment__code__startswith="DEMO-APT-"
            ).count(),
        )
        self.assertEqual(after_counts, before_counts)
        self.assertEqual(Examination.objects.filter(pk=1).values().get(), exam_before)
        self.assertEqual(
            Invoice.objects.filter(code="HD-202612-0001").values().get(),
            invoice_before,
        )


@override_settings(DEBUG=True)
class SeedDemoDataCleanDatabaseTests(TestCase):
    def test_seed_succeeds_without_preexisting_protected_records(self):
        self.assertFalse(Examination.objects.filter(pk=1).exists())
        self.assertFalse(Invoice.objects.filter(code="HD-202612-0001").exists())

        call_command("seed_demo_data", stdout=StringIO())

        demo_appointments = Appointment.objects.filter(code__startswith="DEMO-APT-")
        self.assertEqual(demo_appointments.count(), 40)
        self.assertEqual(
            Examination.objects.filter(appointment__in=demo_appointments).count(),
            20,
        )
        self.assertEqual(
            Invoice.objects.filter(
                examination__appointment__code__startswith="DEMO-APT-"
            ).count(),
            12,
        )
