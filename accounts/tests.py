
from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.forms import PatientLoginForm, StaffLoginForm
from accounts.models import User
from clinic.models import Employee


class EmployeeAccountLockTests(TestCase):
    """Kiểm thử khóa tài khoản và phân quyền đăng nhập."""

    def setUp(self):
        self.employee = Employee.objects.create(
            code="EMP-TEST-001",
            full_name="Nhan vien kiem thu",
            dob=date(1985, 1, 1),
            gender=Employee.Gender.MALE,
            phone="0901111111",
            email="employee@test.local",
            address="Da Nang",
            hire_date=date(2020, 1, 1),
            job_title=Employee.JobTitle.RECEPTIONIST,
        )

        self.user = User.objects.create_user(
            login_id="receptionist_test",
            password="Test@12345",
            role=User.Role.RECEPTIONIST,
            employee=self.employee,
        )

    def make_login_form(self, form_class, path, login_id):
        request = RequestFactory().post(path)

        return form_class(
            request=request,
            data={
                "username": login_id,
                "password": "Test@12345",
            },
        )

    def test_terminated_employee_locks_linked_account(self):
        """Nhân viên nghỉ việc thì tài khoản liên kết phải bị khóa."""

        self.employee.status = Employee.Status.TERMINATED
        self.employee.save()

        self.user.refresh_from_db()

        self.assertEqual(self.user.status, User.Status.LOCKED)
        self.assertFalse(self.user.is_active)

    def test_temporary_leave_does_not_lock_account(self):
        """Nhân viên tạm nghỉ thì tài khoản không bị khóa."""

        self.employee.status = Employee.Status.TEMPORARY_LEAVE
        self.employee.save()

        self.user.refresh_from_db()

        self.assertEqual(self.user.status, User.Status.ACTIVE)
        self.assertTrue(self.user.is_active)

    def test_role_must_match_employee_job_title(self):
        """Vai trò tài khoản phải khớp chức danh nhân viên."""

        another_employee = Employee.objects.create(
            code="EMP-TEST-002",
            full_name="Nhan vien kiem thu 2",
            dob=date(1985, 1, 1),
            gender=Employee.Gender.MALE,
            phone="0902222222",
            email="employee2@test.local",
            address="Da Nang",
            hire_date=date(2020, 1, 1),
            job_title=Employee.JobTitle.RECEPTIONIST,
        )

        invalid_user = User(
            login_id="doctor_test",
            password="Test@12345",
            role=User.Role.DOCTOR,
            employee=another_employee,
        )

        with self.assertRaises(ValidationError):
            invalid_user.full_clean()

    def test_staff_cannot_login_during_temporary_lock(self):
        """Nhân viên không thể đăng nhập khi còn thời gian khóa."""

        self.user.locked_until = timezone.now() + timedelta(minutes=5)
        self.user.save(update_fields=["locked_until"])

        form = self.make_login_form(
            StaffLoginForm,
            "/accounts/staff-login/",
            "receptionist_test",
        )

        self.assertFalse(form.is_valid())
        self.assertIn("khóa tạm thời", str(form.errors))

    def test_patient_cannot_login_during_temporary_lock(self):
        """Bệnh nhân không thể đăng nhập khi còn thời gian khóa."""

        patient = User.objects.create_user(
            login_id="0903333333",
            password="Test@12345",
            role=User.Role.PATIENT,
        )

        patient.locked_until = timezone.now() + timedelta(minutes=5)
        patient.save(update_fields=["locked_until"])

        form = self.make_login_form(
            PatientLoginForm,
            "/accounts/login/",
            "0903333333",
        )

        self.assertFalse(form.is_valid())
        self.assertIn("khóa tạm thời", str(form.errors))

    def test_expired_temporary_lock_allows_staff_login(self):
        """Hết thời gian khóa thì nhân viên có thể đăng nhập."""

        self.user.locked_until = timezone.now() - timedelta(minutes=5)
        self.user.save(update_fields=["locked_until"])

        form = self.make_login_form(
            StaffLoginForm,
            "/accounts/staff-login/",
            "receptionist_test",
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_staff_login_rejects_terminated_employee(self):
        """Không cho đăng nhập nếu Employee đã nghỉ việc."""

        # Dùng update() để mô phỏng trường hợp trạng thái tài khoản
        # chưa được đồng bộ với trạng thái Employee.
        Employee.objects.filter(pk=self.employee.pk).update(
            status=Employee.Status.TERMINATED
        )

        form = self.make_login_form(
            StaffLoginForm,
            "/accounts/staff-login/",
            "receptionist_test",
        )

        self.assertFalse(form.is_valid())
        self.assertIn("nghỉ việc", str(form.errors))

    def test_authenticated_user_redirected_from_staff_login(self):
        """Người đã đăng nhập truy cập staff-login sẽ được chuyển hướng."""

        self.client.force_login(self.user)

        response = self.client.get(reverse("accounts:staff_login"))

        self.assertEqual(response.status_code, 302)

    def test_receptionist_login_redirects_to_dashboard(self):
        response = self.client.post(
            reverse("accounts:staff_login"),
            {
                "username": self.user.login_id,
                "password": "Test@12345",
                "next": "/",
            },
        )

        self.assertRedirects(
            response,
            reverse("core:receptionist_dashboard"),
            fetch_redirect_response=False,
        )

    def test_doctor_login_redirects_to_examination_queue(self):
        doctor_employee = Employee.objects.create(
            code="EMP-DOCTOR-LOGIN",
            full_name="Bac si kiem thu",
            dob=date(1980, 1, 1),
            gender=Employee.Gender.MALE,
            phone="0904444444",
            email="doctor.login@test.local",
            address="Da Nang",
            hire_date=date(2020, 1, 1),
            job_title=Employee.JobTitle.DOCTOR,
            specialty="Nha khoa tong quat",
            license_no="CCHN-DOCTOR-LOGIN",
        )
        doctor = User.objects.create_user(
            login_id="doctor_login",
            password="Test@12345",
            role=User.Role.DOCTOR,
            employee=doctor_employee,
        )

        response = self.client.post(
            reverse("accounts:staff_login"),
            {
                "username": doctor.login_id,
                "password": "Test@12345",
                "next": "/",
            },
        )

        self.assertRedirects(
            response,
            reverse("examinations:queue"),
            fetch_redirect_response=False,
        )

    def test_next_parameter_takes_precedence_over_role_redirect(self):
        next_url = reverse("patients:index")

        response = self.client.post(
            reverse("accounts:staff_login"),
            {
                "username": self.user.login_id,
                "password": "Test@12345",
                "next": next_url,
            },
        )

        self.assertRedirects(
            response,
            next_url,
            fetch_redirect_response=False,
        )

    def test_cashier_login_redirects_to_billing_dashboard(self):
        cashier_employee = Employee.objects.create(
            code="EMP-CASHIER-LOGIN",
            full_name="Thu ngan kiem thu",
            dob=date(1985, 1, 1),
            gender=Employee.Gender.FEMALE,
            phone="0905555555",
            email="cashier.login@test.local",
            address="Da Nang",
            hire_date=date(2020, 1, 1),
            job_title=Employee.JobTitle.CASHIER,
        )
        cashier = User.objects.create_user(
            login_id="cashier_login",
            password="Test@12345",
            role=User.Role.CASHIER,
            employee=cashier_employee,
        )

        response = self.client.post(
            reverse("accounts:staff_login"),
            {
                "username": cashier.login_id,
                "password": "Test@12345",
            },
        )

        self.assertRedirects(
            response,
            reverse("billing:dashboard"),
            fetch_redirect_response=False,
        )

    def create_management_user(self, role):
        employee = Employee.objects.create(
            code=f"EMP-{role.upper()}-LOGIN",
            full_name=f"Nhan vien {role}",
            dob=date(1985, 1, 1),
            gender=Employee.Gender.FEMALE,
            phone="0906666666",
            email=f"{role}.login@test.local",
            address="Da Nang",
            hire_date=date(2020, 1, 1),
            job_title=role,
        )
        return User.objects.create_user(
            login_id=f"{role}_login",
            password="Test@12345",
            role=role,
            employee=employee,
        )

    def test_manager_login_redirects_to_manager_dashboard(self):
        manager = self.create_management_user(User.Role.MANAGER)

        response = self.client.post(
            reverse("accounts:staff_login"),
            {"username": manager.login_id, "password": "Test@12345"},
        )

        self.assertRedirects(
            response,
            reverse("core:manager_dashboard"),
            fetch_redirect_response=False,
        )

    def test_admin_login_redirects_to_manager_dashboard(self):
        admin = self.create_management_user(User.Role.ADMIN)

        response = self.client.post(
            reverse("accounts:staff_login"),
            {"username": admin.login_id, "password": "Test@12345"},
        )

        self.assertRedirects(
            response,
            reverse("core:manager_dashboard"),
            fetch_redirect_response=False,
        )
