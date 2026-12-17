from datetime import date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from appointments.models import Appointment
from accounts.models import User
from billing.models import Invoice
from clinic.models import Employee, Service, WorkSchedule
from examinations.models import Examination
from patients.models import Patient


class HomePageTests(TestCase):
    def test_home_page_loads(self):
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 200)


class ReceptionistDashboardTests(TestCase):
    password = "Test@12345"

    def setUp(self):
        self.receptionist, self.employee = self.create_staff_user(
            "receptionist_dashboard",
            User.Role.RECEPTIONIST,
        )

    def create_employee(self, code, job_title, status=Employee.Status.WORKING):
        employee_fields = {
            "code": code,
            "full_name": f"Nhan vien {code}",
            "dob": date(1985, 1, 1),
            "gender": Employee.Gender.FEMALE,
            "phone": "0901111111",
            "email": f"{code.lower()}@test.local",
            "address": "Da Nang",
            "hire_date": date(2020, 1, 1),
            "job_title": job_title,
            "status": status,
        }
        if job_title == Employee.JobTitle.DOCTOR:
            employee_fields.update(
                specialty="Nha khoa tong quat",
                license_no=f"CCHN-{code}",
            )
        return Employee.objects.create(**employee_fields)

    def create_staff_user(self, login_id, role, status=Employee.Status.WORKING):
        job_title = {
            User.Role.RECEPTIONIST: Employee.JobTitle.RECEPTIONIST,
            User.Role.DOCTOR: Employee.JobTitle.DOCTOR,
            User.Role.CASHIER: Employee.JobTitle.CASHIER,
            User.Role.MANAGER: Employee.JobTitle.MANAGER,
        }[role]
        employee = self.create_employee(
            f"EMP-{login_id.upper()}",
            job_title,
            status=status,
        )
        user = User.objects.create_user(
            login_id=login_id,
            password=self.password,
            role=role,
            employee=employee,
        )
        return user, employee

    def create_patient(self, phone, record_status=Patient.RecordStatus.FOLLOWING):
        return Patient.objects.create(
            full_name=f"Benh nhan {phone}",
            dob=date(1990, 5, 10),
            gender="Nu",
            phone=phone,
            record_status=record_status,
        )

    def test_working_receptionist_can_open_dashboard(self):
        self.client.force_login(self.receptionist)

        response = self.client.get(reverse("core:receptionist_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.employee.full_name)

    def test_patient_is_forbidden_from_dashboard(self):
        patient = User.objects.create_user(
            login_id="0901234567",
            password=self.password,
            role=User.Role.PATIENT,
        )
        self.client.force_login(patient)

        response = self.client.get(reverse("core:receptionist_dashboard"))

        self.assertEqual(response.status_code, 403)

    def test_doctor_is_forbidden_from_dashboard(self):
        doctor, _ = self.create_staff_user(
            "doctor_dashboard",
            User.Role.DOCTOR,
        )
        self.client.force_login(doctor)

        response = self.client.get(reverse("core:receptionist_dashboard"))

        self.assertEqual(response.status_code, 403)

    def test_receptionist_without_employee_is_forbidden(self):
        # The database constraint prevents persisting this invalid account, so
        # exercise the view's authorization boundary with a request user object.
        request = RequestFactory().get(reverse("core:receptionist_dashboard"))
        request.user = SimpleNamespace(
            is_authenticated=True,
            role=User.Role.RECEPTIONIST,
            employee_id=None,
        )

        with self.assertRaises(PermissionDenied):
            from core.views import receptionist_dashboard

            receptionist_dashboard(request)

    def test_receptionist_with_non_working_employee_is_forbidden(self):
        self.employee.status = Employee.Status.TEMPORARY_LEAVE
        self.employee.save()
        self.client.force_login(self.receptionist)

        response = self.client.get(reverse("core:receptionist_dashboard"))

        self.assertEqual(response.status_code, 403)

    def test_anonymous_user_is_sent_to_staff_login(self):
        response = self.client.get(reverse("core:receptionist_dashboard"))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse("accounts:staff_login")))

    def test_receptionist_login_redirects_to_dashboard(self):
        response = self.client.post(
            reverse("accounts:staff_login"),
            {"username": self.receptionist.login_id, "password": self.password},
        )

        self.assertRedirects(
            response,
            reverse("core:receptionist_dashboard"),
            fetch_redirect_response=False,
        )

    def test_valid_next_redirect_is_preserved_for_receptionist(self):
        next_url = reverse("patients:index")

        response = self.client.post(
            reverse("accounts:staff_login"),
            {
                "username": self.receptionist.login_id,
                "password": self.password,
                "next": next_url,
            },
        )

        self.assertRedirects(response, next_url, fetch_redirect_response=False)

    def test_manager_login_redirects_to_manager_dashboard(self):
        manager, manager_employee = self.create_staff_user(
            "manager_redirect",
            User.Role.MANAGER,
        )
        self.assertEqual(manager_employee.job_title, Employee.JobTitle.MANAGER)
        self.assertEqual(manager.role, User.Role.MANAGER)

        response = self.client.post(
            reverse("accounts:staff_login"),
            {"username": manager.login_id, "password": self.password},
        )

        self.assertRedirects(
            response,
            reverse("core:manager_dashboard"),
            fetch_redirect_response=False,
        )

    def test_authenticated_receptionist_redirects_from_staff_login_to_dashboard(self):
        self.client.force_login(self.receptionist)

        response = self.client.get(reverse("accounts:staff_login"))

        self.assertRedirects(
            response,
            reverse("core:receptionist_dashboard"),
            fetch_redirect_response=False,
        )

    def test_patient_login_flow_keeps_default_redirect(self):
        patient = User.objects.create_user(
            login_id="0901234568",
            password=self.password,
            role=User.Role.PATIENT,
        )

        response = self.client.post(
            reverse("accounts:login"),
            {"username": patient.login_id, "password": self.password},
        )

        self.assertRedirects(
            response,
            reverse("core:home"),
            fetch_redirect_response=False,
        )

    def test_dashboard_statistics_use_patient_records(self):
        current_month_patient = self.create_patient("0911111111")
        previous_month_patient = self.create_patient(
            "0922222222",
            record_status=Patient.RecordStatus.NOT_FOLLOWING,
        )
        first_day_of_month = timezone.localdate().replace(day=1)
        previous_month_day = first_day_of_month - timedelta(days=1)
        previous_month_datetime = timezone.make_aware(
            datetime.combine(previous_month_day, time(12, 0)),
            timezone.get_current_timezone(),
        )
        Patient.objects.filter(pk=previous_month_patient.pk).update(
            created_at=previous_month_datetime,
        )
        self.client.force_login(self.receptionist)

        response = self.client.get(reverse("core:receptionist_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_patients"], 2)
        self.assertEqual(response.context["new_patients_this_month"], 1)
        self.assertEqual(response.context["following_patients"], 1)
        self.assertEqual(
            [patient.pk for patient in response.context["recent_patients"]],
            [current_month_patient.pk, previous_month_patient.pk],
        )

    def test_dashboard_has_empty_state_without_patients(self):
        self.client.force_login(self.receptionist)

        response = self.client.get(reverse("core:receptionist_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Chưa có hồ sơ bệnh nhân")
        self.assertEqual(response.context["total_patients"], 0)

    def test_dashboard_date_is_vietnamese_and_uses_django_local_date(self):
        self.client.force_login(self.receptionist)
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

        response = self.client.get(reverse("core:receptionist_dashboard"))

        expected_date = (
            f"{weekday_names[today.weekday()]}, ngày {today:%d/%m/%Y}"
        )
        self.assertContains(response, expected_date)


class ManagerDashboardTests(TestCase):
    password = "Test@12345"

    def create_employee(self, code, job_title, status=Employee.Status.WORKING):
        employee_fields = {
            "code": code,
            "full_name": f"Nhan vien {code}",
            "dob": date(1985, 1, 1),
            "gender": Employee.Gender.FEMALE,
            "phone": "0901111111",
            "email": f"{code.lower()}@manager.test.local",
            "address": "Da Nang",
            "hire_date": date(2020, 1, 1),
            "job_title": job_title,
            "status": status,
        }
        if job_title == Employee.JobTitle.DOCTOR:
            employee_fields.update(
                specialty="Nha khoa tong quat",
                license_no=f"CCHN-{code}",
            )
        return Employee.objects.create(**employee_fields)

    def create_staff_user(self, login_id, role, status=Employee.Status.WORKING):
        employee = self.create_employee(
            f"EMP-{login_id.upper()[:26]}",
            role,
            status=status,
        )
        user = User.objects.create_user(
            login_id=login_id,
            password=self.password,
            role=role,
            employee=employee,
        )
        return user, employee

    def setUp(self):
        self.manager, self.manager_employee = self.create_staff_user(
            "manager_dashboard",
            User.Role.MANAGER,
        )

    def test_manager_and_admin_can_open_dashboard_with_existing_quick_links(self):
        admin, _ = self.create_staff_user("admin_dashboard", User.Role.ADMIN)
        dashboard_url = reverse("core:manager_dashboard")
        self.assertEqual(dashboard_url, "/dashboard/manager/")

        link_names = (
            "appointments:staff_list",
            "examinations:queue",
            "patients:index",
            "billing:dashboard",
            "reports:dashboard",
            "clinic:index",
        )
        for user in (self.manager, admin):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                response = self.client.get(dashboard_url)

                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, "core/manager_dashboard.html")
                self.assertContains(response, user.employee.full_name)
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
                self.assertContains(
                    response,
                    f"{weekday_names[today.weekday()]}, ngày {today:%d/%m/%Y}",
                )
                self.assertContains(response, "Tổng quan")
                self.assertContains(
                    response,
                    f'class="receptionist-dashboard__brand" href="{dashboard_url}"',
                )
                for url_name in link_names:
                    with self.subTest(url_name=url_name):
                        self.assertContains(
                            response,
                            f'href="{reverse(url_name)}"',
                        )

    def test_dashboard_statistics_use_database_counts_without_patient_details(self):
        doctor = self.create_employee("EMP-MANAGER-DOCTOR", Employee.JobTitle.DOCTOR)
        patient = Patient.objects.create(
            full_name="Thong tin benh nhan rieng tu",
            dob=date(1990, 5, 10),
            gender="Nu",
            phone="0901234567",
        )
        service = Service.objects.create(
            code="SVC-MANAGER-DASH",
            name="Kham tong quat",
            duration_minutes=30,
            price=Decimal("150000"),
        )
        today = timezone.localdate()
        schedule = WorkSchedule.objects.create(
            employee=doctor,
            work_date=today,
            shift="Sang",
            start_time=time(8, 0),
            end_time=time(12, 0),
        )
        appointment = Appointment.objects.create(
            code="APT-MANAGER-DASH",
            patient=patient,
            doctor=doctor,
            service=service,
            work_schedule=schedule,
            appointment_type=Appointment.AppointmentType.NEW,
            source=Appointment.Source.COUNTER,
            start_at=timezone.make_aware(
                datetime.combine(today, time(9, 0)),
                timezone.get_current_timezone(),
            ),
            duration_minutes=30,
            slot_count=1,
            status=Appointment.Status.CONFIRMED,
            created_by=self.manager,
        )
        examination = Examination.objects.create(
            appointment=appointment,
            queue_date=today,
            queue_number=1,
            status=Examination.Status.WAITING,
        )
        Invoice.objects.create(
            examination=examination,
            patient=patient,
            subtotal=Decimal("150000"),
            total=Decimal("150000"),
            status=Invoice.Status.UNPAID,
            created_by=self.manager,
        )
        self.client.force_login(self.manager)

        response = self.client.get(reverse("core:manager_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["appointments_today"], 1)
        self.assertEqual(response.context["examinations_today"], 1)
        self.assertEqual(response.context["working_employees"], 2)
        self.assertEqual(response.context["unpaid_invoices"], 1)
        self.assertNotContains(response, patient.full_name)
        self.assertNotContains(response, patient.phone)

    def test_patient_receptionist_doctor_and_cashier_are_forbidden(self):
        patient = User.objects.create_user(
            login_id="0907654321",
            password=self.password,
            role=User.Role.PATIENT,
        )
        receptionist, _ = self.create_staff_user(
            "receptionist_manager_denied",
            User.Role.RECEPTIONIST,
        )
        doctor, _ = self.create_staff_user(
            "doctor_manager_denied",
            User.Role.DOCTOR,
        )
        cashier, _ = self.create_staff_user(
            "cashier_manager_denied",
            User.Role.CASHIER,
        )

        for user in (patient, receptionist, doctor, cashier):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                response = self.client.get(reverse("core:manager_dashboard"))
                self.assertEqual(response.status_code, 403)

    def test_inactive_manager_and_invalid_employee_are_forbidden(self):
        self.manager.status = User.Status.LOCKED
        self.manager.save(update_fields=["status"])
        self.client.force_login(self.manager)
        response = self.client.get(reverse("core:manager_dashboard"))
        self.assertEqual(response.status_code, 302)

        self.manager.status = User.Status.ACTIVE
        self.manager.save(update_fields=["status"])
        Employee.objects.filter(pk=self.manager_employee.pk).update(
            status=Employee.Status.TEMPORARY_LEAVE,
        )
        self.client.force_login(self.manager)
        response = self.client.get(reverse("core:manager_dashboard"))
        self.assertEqual(response.status_code, 403)

        Employee.objects.filter(pk=self.manager_employee.pk).update(
            status=Employee.Status.WORKING,
            job_title=Employee.JobTitle.ADMIN,
        )
        self.client.force_login(self.manager)
        response = self.client.get(reverse("core:manager_dashboard"))
        self.assertEqual(response.status_code, 403)

    def test_manager_dashboard_link_is_available_from_base_template(self):
        self.client.force_login(self.manager)

        response = self.client.get(reverse("accounts:password_change"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'href="{reverse("core:manager_dashboard")}"',
        )
