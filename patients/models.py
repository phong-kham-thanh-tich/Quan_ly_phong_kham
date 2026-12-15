from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone
from uuid import uuid4



phone_validator = RegexValidator(
    regex=r"^0\d{9}$",
    message="Số điện thoại phải gồm 10 chữ số và bắt đầu bằng 0.",
)


class Patient(models.Model):
    class RecordStatus(models.TextChoices):
        FOLLOWING = "following", "Đang theo dõi"
        NOT_FOLLOWING = "not_following", "Ngừng theo dõi"

    class MedicalAlertsStatus(models.TextChoices):
        PATIENT_REPORTED = "patient_reported", "Bệnh nhân tự khai báo"
        DOCTOR_CONFIRMED = "doctor_confirmed", "Bác sĩ đã xác nhận"

    code = models.CharField(
        max_length=20,
        unique=True,
        blank=True,
        verbose_name="Mã bệnh nhân",
    )
    full_name = models.CharField(max_length=255, verbose_name="Họ và tên")
    dob = models.DateField(verbose_name="Ngày sinh")
    gender = models.CharField(max_length=20, verbose_name="Giới tính")
    phone = models.CharField(
        max_length=10,
        validators=[phone_validator],
        db_index=True,
        verbose_name="Số điện thoại",
    )
    email = models.EmailField(blank=True, verbose_name="Email")
    address = models.CharField(max_length=255, blank=True, verbose_name="Địa chỉ")

    guardian_name = models.CharField(max_length=255, blank=True, verbose_name="Tên người giám hộ")
    guardian_relation = models.CharField(max_length=100, blank=True, verbose_name="Quan hệ với bệnh nhân")
    guardian_phone = models.CharField(
        max_length=10,
        blank=True,
        validators=[phone_validator],
        verbose_name="Số điện thoại người giám hộ",
    )
    emergency_contact = models.CharField(max_length=255, blank=True, verbose_name="Thông tin liên hệ khẩn cấp")
    referral_source = models.CharField(max_length=255, blank=True, verbose_name="Nguồn giới thiệu")

    medical_alerts = models.TextField(blank=True, verbose_name="Lưu ý y tế / dị ứng")
    medical_alerts_status = models.CharField(
        max_length=20,
        choices=MedicalAlertsStatus.choices,
        default=MedicalAlertsStatus.PATIENT_REPORTED,
        verbose_name="Trạng thái xác nhận lưu ý y tế",
    )
    medical_alerts_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="confirmed_patient_alerts",
        verbose_name="Bác sĩ xác nhận lưu ý y tế",
    )
    medical_alerts_confirmed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Thời điểm xác nhận lưu ý y tế",
    )

    record_status = models.CharField(
        max_length=20,
        choices=RecordStatus.choices,
        default=RecordStatus.FOLLOWING,
        verbose_name="Trạng thái hồ sơ",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_patient_profiles",
        verbose_name="Người tạo hồ sơ",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Thời điểm tạo")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="updated_patient_profiles",
        verbose_name="Người cập nhật hồ sơ",
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Thời điểm cập nhật")

    class Meta:
        db_table = "patients"
        verbose_name = "Hồ sơ bệnh nhân"
        verbose_name_plural = "Hồ sơ bệnh nhân"
        ordering = ["full_name", "dob"]
        indexes = [
            models.Index(fields=["phone", "full_name", "dob"], name="patient_match_idx"),
        ]

    def clean(self):
        super().clean()

        today = timezone.localdate()
        if self.dob and self.dob >= today:
            raise ValidationError({"dob": "Ngày sinh phải nhỏ hơn ngày hiện tại."})

        if self.dob:
            age = today.year - self.dob.year - ((today.month, today.day) < (self.dob.month, self.dob.day))
            if age < 18:
                required_guardian_fields = {
                    "guardian_name": self.guardian_name,
                    "guardian_relation": self.guardian_relation,
                    "guardian_phone": self.guardian_phone,
                }
                missing = [name for name, value in required_guardian_fields.items() if not value]
                if missing:
                    raise ValidationError({name: "Bệnh nhân dưới 18 tuổi phải có đầy đủ thông tin người giám hộ." for name in missing})

        if self.medical_alerts_status == self.MedicalAlertsStatus.DOCTOR_CONFIRMED:
            if not self.medical_alerts_confirmed_by_id or not self.medical_alerts_confirmed_at:
                raise ValidationError(
                    "Lưu ý y tế đã xác nhận phải có người xác nhận và thời điểm xác nhận."
                )
            if self.medical_alerts_confirmed_by.role != "doctor":
                raise ValidationError(
                    {"medical_alerts_confirmed_by": "Chỉ tài khoản Bác sĩ mới được xác nhận lưu ý y tế."}
                )

    def save(self, *args, **kwargs):
        using = kwargs.get("using")

        # Nếu đã có mã bệnh nhân thì lưu bình thường.
        if self.code:
            return super().save(*args, **kwargs)

        # Hồ sơ đã tồn tại nhưng chưa có mã.
        if self.pk is not None:
            self.code = f"BN-{self.pk:06d}"

            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {"code"}

            return super().save(*args, **kwargs)

        # Hồ sơ mới: tạo mã tạm duy nhất trước khi lưu.
        with transaction.atomic(using=using):
            self.code = f"TMP-{uuid4().hex[:12]}"
            kwargs.pop("update_fields", None)

            super().save(*args, **kwargs)

            # Sau khi có PK, đổi mã tạm thành mã chính thức.
            self.code = f"BN-{self.pk:06d}"
            super().save(using=using, update_fields=["code"])

    def __str__(self):
        return f"{self.code or 'Chưa cấp mã'} - {self.full_name}"


class PatientAccountLink(models.Model):
    """Liên kết một tài khoản bệnh nhân với một hồ sơ Patient được phép quản lý."""

    class Relationship(models.TextChoices):
        SELF = "self", "Bản thân"
        SPOUSE = "spouse", "Vợ / chồng"
        PARENT = "parent", "Cha / mẹ"
        CHILD = "child", "Con"
        GUARDIAN = "guardian", "Người giám hộ"
        OTHER = "other", "Khác"

    class Status(models.TextChoices):
        ACTIVE = "active", "Đang liên kết"
        REVOKED = "revoked", "Đã thu hồi"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="patient_profile_links",
        verbose_name="Tài khoản bệnh nhân",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="account_links",
        verbose_name="Hồ sơ bệnh nhân",
    )
    relationship = models.CharField(
        max_length=20,
        choices=Relationship.choices,
        default=Relationship.SELF,
        verbose_name="Quan hệ với bệnh nhân",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
        verbose_name="Trạng thái liên kết",
    )
    linked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_patient_account_links",
        verbose_name="Người thực hiện liên kết",
    )
    linked_at = models.DateTimeField(default=timezone.now, verbose_name="Thời điểm liên kết")
    revoked_at = models.DateTimeField(null=True, blank=True, verbose_name="Thời điểm thu hồi")

    class Meta:
        db_table = "user_patient_profiles"
        verbose_name = "Liên kết tài khoản - hồ sơ bệnh nhân"
        verbose_name_plural = "Liên kết tài khoản - hồ sơ bệnh nhân"
        ordering = ["-linked_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "patient"],
                condition=Q(status="active"),
                name="uniq_active_user_patient_pair",
            ),
            models.UniqueConstraint(
                fields=["patient"],
                condition=Q(status="active"),
                name="uniq_active_account_per_patient",
            ),
        ]

    def clean(self):
        super().clean()
        if self.user_id and self.user.role != "patient":
            raise ValidationError({"user": "Chỉ tài khoản có role patient mới được liên kết hồ sơ bệnh nhân."})

        if self.status == self.Status.REVOKED and self.revoked_at is None:
            self.revoked_at = timezone.now()
        elif self.status == self.Status.ACTIVE:
            self.revoked_at = None

    def save(self, *args, **kwargs):
        if self.status == self.Status.REVOKED and self.revoked_at is None:
            self.revoked_at = timezone.now()
        elif self.status == self.Status.ACTIVE:
            self.revoked_at = None

        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "status" in update_fields:
            kwargs["update_fields"] = set(update_fields) | {"revoked_at"}

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.user.login_id} ↔ {self.patient.code}"
