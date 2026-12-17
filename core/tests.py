from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from clinic.models import Employee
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

    def test_other_staff_role_keeps_default_redirect(self):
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
            reverse("core:home"),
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
