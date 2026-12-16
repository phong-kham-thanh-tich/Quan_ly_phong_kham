from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class Examination(models.Model):
    class Status(models.TextChoices):
        WAITING = "WAITING", "Đang chờ khám"
        IN_PROGRESS = "IN_PROGRESS", "Đang khám"
        COMPLETED = "COMPLETED", "Đã hoàn thành"
        CANCELLED = "CANCELLED", "Đã hủy"

    appointment = models.OneToOneField(
        "appointments.Appointment",
        on_delete=models.PROTECT,
        related_name="examination",
        verbose_name="Lịch hẹn",
    )
    queue_date = models.DateField(
        verbose_name="Ngày khám",
    )
    queue_number = models.PositiveIntegerField(
        verbose_name="Số thứ tự hàng đợi",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.WAITING,
        verbose_name="Trạng thái khám",
    )
    symptoms = models.TextField(
        blank=True,
        default="",
        verbose_name="Triệu chứng / Lý do khám",
    )
    diagnosis = models.TextField(
        blank=True,
        default="",
        verbose_name="Chẩn đoán lâm sàng",
    )
    clinical_notes = models.TextField(
        blank=True,
        default="",
        verbose_name="Ghi chú điều trị / Hướng dẫn",
    )
    checked_in_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Thời điểm check-in",
    )
    started_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Thời điểm bắt đầu khám",
    )
    completed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Thời điểm hoàn thành",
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
        db_table = "examinations"
        verbose_name = "Phiếu khám"
        verbose_name_plural = "Danh sách phiếu khám"
        ordering = ["queue_date", "queue_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["queue_date", "queue_number"],
                name="unique_examination_queue_number_per_date",
            ),
            models.CheckConstraint(
                condition=Q(queue_number__gt=0),
                name="examination_queue_number_gt_0",
            ),
        ]

    @property
    def total_service_amount(self):
        return sum(
            (item.line_total for item in self.services.all()),
            Decimal("0"),
        )

    def __str__(self):
        return f"STT {self.queue_number} ({self.queue_date}) - {self.appointment}"


class ExaminationService(models.Model):
    examination = models.ForeignKey(
        Examination,
        on_delete=models.CASCADE,
        related_name="services",
        verbose_name="Phiếu khám",
    )
    service = models.ForeignKey(
        "clinic.Service",
        on_delete=models.PROTECT,
        related_name="examination_services",
        verbose_name="Dịch vụ",
    )
    quantity = models.PositiveIntegerField(
        default=1,
        verbose_name="Số lượng",
    )
    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        verbose_name="Đơn giá tại thời điểm chỉ định (VNĐ)",
    )
    tooth_position = models.CharField(
        max_length=100,
        blank=True,
        default="",
        verbose_name="Vị trí răng / Hàm",
    )
    notes = models.TextField(
        blank=True,
        default="",
        verbose_name="Ghi chú dịch vụ",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Thời điểm chỉ định",
    )

    class Meta:
        db_table = "examination_services"
        verbose_name = "Dịch vụ thực hiện"
        verbose_name_plural = "Danh sách dịch vụ thực hiện"
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="examination_service_quantity_gt_0",
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0),
                name="examination_service_unit_price_gte_0",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        if self.quantity is not None and self.quantity <= 0:
            errors["quantity"] = "Số lượng dịch vụ phải lớn hơn 0."
        if self.unit_price is not None and self.unit_price < Decimal("0"):
            errors["unit_price"] = "Đơn giá không được âm."
        if errors:
            raise ValidationError(errors)

    @property
    def line_total(self):
        return (self.unit_price or Decimal("0")) * (self.quantity or 0)

    def __str__(self):
        return f"{self.service.name} x{self.quantity} ({self.line_total:,} VNĐ)"