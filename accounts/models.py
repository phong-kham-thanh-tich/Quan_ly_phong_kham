import re

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from .managers import UserManager


class User(AbstractUser):
    """Tài khoản đăng nhập dùng chung cho tất cả vai trò trong phòng khám."""

    class Role(models.TextChoices):
        PATIENT = "patient", "Bệnh nhân"
        RECEPTIONIST = "receptionist", "Lễ tân"
        CASHIER = "cashier", "Thu ngân"
        DOCTOR = "doctor", "Bác sĩ"
        MANAGER = "manager", "Quản lý"
        ADMIN = "admin", "Quản trị hệ thống"

    class Status(models.TextChoices):
        ACTIVE = "active", "Hoạt động"
        LOCKED = "locked", "Bị khóa"

    username = None

    login_id = models.CharField(
        max_length=50,
        unique=True,
        verbose_name="Tên đăng nhập / số điện thoại",
        help_text="Bệnh nhân dùng số điện thoại; nhân viên dùng username.",
    )
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.PATIENT,
        verbose_name="Vai trò",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
        verbose_name="Trạng thái tài khoản",
    )
    must_change_password = models.BooleanField(
        default=False,
        verbose_name="Bắt buộc đổi mật khẩu",
    )
    failed_attempts = models.PositiveSmallIntegerField(
        default=0,
        verbose_name="Số lần đăng nhập sai liên tiếp",
    )
    locked_until = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Thời điểm hết khóa tạm thời",
    )
    employee = models.ForeignKey(
        "clinic.Employee",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="user_accounts",
        verbose_name="Hồ sơ nhân viên",
        help_text="Bắt buộc với tài khoản nhân viên; để trống với tài khoản bệnh nhân.",
    )

    objects = UserManager()

    USERNAME_FIELD = "login_id"
    REQUIRED_FIELDS = []

    class Meta:
        db_table = "users"
        verbose_name = "Tài khoản"
        verbose_name_plural = "Tài khoản"
        ordering = ["login_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["employee"],
                condition=Q(employee__isnull=False),
                name="uniq_user_per_employee",
            ),
            models.CheckConstraint(
                condition=(
                    Q(role="patient", employee__isnull=True)
                    | (~Q(role="patient") & Q(employee__isnull=False))
                ),
                name="user_employee_required_by_role",
            ),
        ]

    def clean(self):
        super().clean()

        if self.role == self.Role.PATIENT:
            if self.employee_id is not None:
                raise ValidationError({
                    "employee": "Tài khoản bệnh nhân không liên kết Employee."
                })

            if not re.fullmatch(r"0\d{9}", self.login_id or ""):
                raise ValidationError({
                    "login_id": (
                        "Số điện thoại đăng nhập phải gồm 10 chữ số "
                        "và bắt đầu bằng 0."
                    )
                })

            return

        if self.employee_id is None:
            raise ValidationError({
                "employee": (
                    "Tài khoản nhân viên bắt buộc liên kết "
                    "hồ sơ Employee."
                )
            })

        # Mỗi vai trò đăng nhập phải khớp với chức danh Employee.
        role_job_title_map = {
            self.Role.RECEPTIONIST: "receptionist",
            self.Role.CASHIER: "cashier",
            self.Role.DOCTOR: "doctor",
            self.Role.MANAGER: "manager",
            self.Role.ADMIN: "admin",
        }

        expected_job_title = role_job_title_map.get(self.role)

        if expected_job_title is None:
            raise ValidationError({
                "role": "Vai trò đăng nhập không hợp lệ."
            })

        if self.employee.job_title != expected_job_title:
            raise ValidationError({
                "role": (
                    f"Vai trò {self.get_role_display()} không khớp "
                    f"với chức danh "
                    f"{self.employee.get_job_title_display()}."
                )
            })

        if not re.fullmatch(r"[a-z0-9._-]+", self.login_id or ""):
            raise ValidationError({
                "login_id": (
                    "Username nhân viên chỉ gồm chữ thường không dấu, "
                    "số, dấu chấm, gạch dưới hoặc gạch ngang."
                )
            })

    def save(self, *args, **kwargs):
        self.login_id = (self.login_id or "").strip()
        if self.role != self.Role.PATIENT:
            self.login_id = self.login_id.lower()

        # status là nguồn dữ liệu nghiệp vụ; is_active là cờ Django dùng khi xác thực.
        self.is_active = self.status == self.Status.ACTIVE

        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "status" in update_fields:
            kwargs["update_fields"] = set(update_fields) | {"is_active", "login_id"}

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.login_id} ({self.get_role_display()})"
