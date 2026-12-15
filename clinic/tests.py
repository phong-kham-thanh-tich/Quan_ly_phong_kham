# python manage.py check
# python manage.py test clinic -v 2
import datetime
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from clinic.models import Employee, Service, WorkSchedule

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