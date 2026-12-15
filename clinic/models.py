# python manage.py check
# python manage.py shell -c "import datetime; from django.core.exceptions import ValidationError; from clinic.models import Employee, Service, WorkSchedule; emp = Employee.objects.filter(job_title='doctor').first() or Employee.objects.create(code='BS_TEST', full_name='BS Test', dob=datetime.date(1990,1,1), gender='male', phone='0900000000', email='bs@test.vn', address='QN', hire_date=datetime.date(2024,1,1), job_title='doctor', specialty='Nha tong quat', license_no='CCHN-01'); s = Service(code='DV_TEST', name='Kham', duration_minutes=30, price=150000); s.full_clean(); w1 = WorkSchedule(employee=emp, work_date=datetime.date(2026,12,15), shift='Sang', start_time=datetime.time(8,0), end_time=datetime.time(10,0)); w1.full_clean(); print('OK_BASE')"
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class Employee(models.Model):
    """
    Hồ sơ nhân viên phòng khám nha khoa Thành Tích.
    Lưu thông tin nhân sự, chức danh, chuyên môn,
    giấy phép hành nghề và trạng thái làm việc.
    Không liên kết trực tiếp với User trong giai đoạn P1.
    """
    class Gender(models.TextChoices):
        MALE = "male", "Nam"
        FEMALE = "female", "Nữ"
        OTHER = "other", "Khác"

    class JobTitle(models.TextChoices):
        DOCTOR = "doctor", "Bác sĩ"
        RECEPTIONIST = "receptionist", "Lễ tân"
        CASHIER = "cashier", "Thu ngân"
        MANAGER = "manager", "Quản lý"
        ADMIN = "admin", "Quản trị hệ thống"
        ASSISTANT_NURSE = "assistant_nurse", "Phụ tá / Y tá"

    class Status(models.TextChoices):
        WORKING = "working", "Đang làm việc"
        TEMPORARY_LEAVE = "temporary_leave", "Tạm nghỉ"
        TERMINATED = "terminated", "Đã nghỉ việc"

    id = models.BigAutoField(primary_key=True)
    code = models.CharField(
        max_length=30,
        unique=True,
        verbose_name="Mã nhân viên",
    )
    full_name = models.CharField(
        max_length=255,
        verbose_name="Họ và tên",
    )
    dob = models.DateField(
        verbose_name="Ngày sinh",
    )
    gender = models.CharField(
        max_length=10,
        choices=Gender.choices,
        verbose_name="Giới tính",
    )
    phone = models.CharField(
        max_length=20,
        verbose_name="Số điện thoại",
    )
    email = models.EmailField(
        max_length=254,
        verbose_name="Email",
    )
    address = models.TextField(
        verbose_name="Địa chỉ",
    )
    hire_date = models.DateField(
        verbose_name="Ngày vào làm",
    )
    job_title = models.CharField(
        max_length=30,
        choices=JobTitle.choices,
        verbose_name="Chức danh",
    )
    specialty = models.CharField(
        max_length=150,
        blank=True,
        verbose_name="Chuyên môn",
    )
    license_no = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="Số giấy phép hành nghề",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.WORKING,
        verbose_name="Trạng thái làm việc",
    )
    photo = models.ImageField(
        upload_to="employees/",
        blank=True,
        null=True,
        verbose_name="Ảnh nhân viên",
    )

    def clean(self):
        """
        Kiểm tra các điều kiện nghiệp vụ của hồ sơ nhân viên.
        """
        super().clean()
        errors = {}
        if self.job_title == self.JobTitle.DOCTOR:
            if not self.specialty or not self.specialty.strip():
                errors["specialty"] = (
                    "Bác sĩ bắt buộc phải khai báo chuyên môn."
                )
            if not self.license_no or not self.license_no.strip():
                errors["license_no"] = (
                    "Bác sĩ bắt buộc phải có số giấy phép hành nghề."
                )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        # Lấy trạng thái trước khi cập nhật Employee.
        previous_status = None

        if self.pk:
            previous_status = (
                Employee.objects
                .filter(pk=self.pk)
                .values_list("status", flat=True)
                .first()
            )

        self.full_clean()

        result = super().save(*args, **kwargs)

        # Chỉ xử lý khi trường status thực sự được lưu.
        update_fields = kwargs.get("update_fields")
        status_was_saved = (
            update_fields is None or "status" in update_fields
        )

        # Khi nhân viên chuyển sang trạng thái đã nghỉ việc,
        # tự động khóa tất cả tài khoản liên kết.
        if (
            status_was_saved
            and self.status == self.Status.TERMINATED
            and previous_status != self.Status.TERMINATED
        ):
            from accounts.models import User

            User.objects.filter(employee_id=self.pk).update(
                status=User.Status.LOCKED,
                is_active=False,
            )

        return result

    def __str__(self):
        return f"{self.code} - {self.full_name}"

    class Meta:
        db_table = "employees"
        verbose_name = "Nhân viên"
        verbose_name_plural = "Danh sách nhân viên"
        ordering = ["code"]


class Service(models.Model):
    """
    Model danh mục dịch vụ nha khoa và bảng giá của phòng khám.
    Lưu mã dịch vụ, tên dịch vụ, mô tả, thời lượng dự kiến (phút),
    đơn giá (VNĐ) và trạng thái sử dụng để phục vụ tra cứu, đặt lịch và lập hóa đơn.
    """
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Đang sử dụng"
        INACTIVE = "INACTIVE", "Ngừng sử dụng"

    code = models.CharField(
        max_length=20,
        unique=True,
        verbose_name="Mã dịch vụ",
    )
    name = models.CharField(
        max_length=255,
        verbose_name="Tên dịch vụ",
    )
    description = models.TextField(
        blank=True,
        null=True,
        verbose_name="Mô tả",
    )
    duration_minutes = models.PositiveIntegerField(
        default=30,
        verbose_name="Thời lượng dự kiến",
    )
    price = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        verbose_name="Đơn giá",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        verbose_name="Trạng thái",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Thời điểm tạo",
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name="Thời điểm cập nhật",
    )

    class Meta:
        db_table = "services"
        verbose_name = "Dịch vụ"
        verbose_name_plural = "Danh mục dịch vụ"
        ordering = ["code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(price__gte=0),
                name="service_price_gte_0",
            ),
            models.CheckConstraint(
                condition=Q(duration_minutes__gt=0),
                name="service_duration_minutes_gt_0",
            ),
        ]

    def clean(self):
        """
        Kiểm tra đơn giá không âm và thời lượng dự kiến lớn hơn 0.
        """
        super().clean()
        errors = {}

        if self.price is not None and self.price < Decimal("0"):
            errors["price"] = "Đơn giá không được nhỏ hơn 0 VNĐ."

        if self.duration_minutes is not None and self.duration_minutes <= 0:
            errors["duration_minutes"] = (
                "Thời lượng dự kiến phải lớn hơn 0 phút."
            )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.code} - {self.name} ({self.price:,} VNĐ)"


class WorkSchedule(models.Model):
    """
    Model lịch làm việc của nhân viên theo ngày, ca và khung giờ.

    Kiểm tra tính hợp lệ của khung giờ (giờ kết thúc sau giờ bắt đầu)
    và phát hiện trùng hoặc chồng lấn khung giờ của cùng nhân viên trong ngày.
    """
    class Status(models.TextChoices):
        SCHEDULED = "SCHEDULED", "Đã xếp lịch"
        CANCELLED = "CANCELLED", "Đã hủy"
        COMPLETED = "COMPLETED", "Hoàn thành"

    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        related_name="work_schedules",
        verbose_name="Nhân viên",
    )
    work_date = models.DateField(
        verbose_name="Ngày làm",
    )
    shift = models.CharField(
        max_length=50,
        verbose_name="Ca làm",
    )
    start_time = models.TimeField(
        verbose_name="Giờ bắt đầu",
    )
    end_time = models.TimeField(
        verbose_name="Giờ kết thúc",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.SCHEDULED,
        verbose_name="Trạng thái lịch làm việc",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Thời điểm tạo",
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name="Thời điểm cập nhật",
    )

    class Meta:
        db_table = "work_schedules"
        verbose_name = "Lịch làm việc"
        verbose_name_plural = "Lịch làm việc"
        ordering = ["-work_date", "start_time", "employee"]
        indexes = [
            models.Index(fields=["employee", "work_date", "status"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=models.F("start_time")),
                name="work_schedule_end_time_gt_start_time",
            ),
        ]

    def clean(self):
        """
        Kiểm tra khung giờ hợp lệ và kiểm tra trùng/chồng lấn lịch làm việc.
        """
        super().clean()
        errors = {}

        if self.start_time and self.end_time and self.end_time <= self.start_time:
            errors["end_time"] = "Giờ kết thúc phải lớn hơn giờ bắt đầu."

        if self.employee_id and self.work_date and self.start_time and self.end_time:
            if self.status != self.Status.CANCELLED:
                overlapping = WorkSchedule.objects.filter(
                    employee_id=self.employee_id,
                    work_date=self.work_date,
                ).exclude(status=self.Status.CANCELLED)

                if self.pk:
                    overlapping = overlapping.exclude(pk=self.pk)

                overlapping = overlapping.filter(
                    start_time__lt=self.end_time,
                    end_time__gt=self.start_time,
                )

                if overlapping.exists():
                    errors["__all__"] = (
                        "Nhân viên đã có lịch làm việc trùng hoặc chồng lấn khung giờ trong ngày này."
                    )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.employee} - {self.work_date} ({self.shift}: {self.start_time:%H:%M}-{self.end_time:%H:%M})"