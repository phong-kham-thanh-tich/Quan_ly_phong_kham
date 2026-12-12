from decimal import Decimal
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


# ==============================================================================
# CẤU TRÚC MODEL N3 (ĐÃ HOÀN THIỆN THEO QUY ƯỚC NHÓM)
# Chờ N1 merge Appointment và N5 merge Service vào main để mở khóa & migrate chung.
# ==============================================================================

"""
class Examination(models.Model):
    class Status(models.TextChoices):
        WAITING = "WAITING", "Chờ khám (Đã check-in)"
        IN_PROGRESS = "IN_PROGRESS", "Đang khám"
        COMPLETED = "COMPLETED", "Hoàn tất khám"
        CANCELLED = "CANCELLED", "Hủy lượt khám"

    # Liên kết 1-1 với Appointment của N1: đảm bảo tối đa 1 Examination cho 1 Appointment
    appointment = models.OneToOneField(
        "appointments.Appointment",
        on_delete=models.PROTECT,
        related_name="examination",
        verbose_name="Lịch hẹn tương ứng",
    )

    # Thông tin ngày check-in & hàng đợi tiếp nhận (EXM-01)
    queue_date = models.DateField(
        default=timezone.localdate,
        verbose_name="Ngày check-in (xếp hàng đợi)",
    )
    queue_number = models.PositiveIntegerField(
        verbose_name="Số thứ tự hàng đợi trong ngày",
    )
    checked_in_at = models.DateTimeField(
        default=timezone.now,
        verbose_name="Thời điểm check-in",
    )

    # Mốc thời gian khám (EXM-02, EXM-06)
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

    # Thông tin khám lâm sàng (EXM-02, EXM-04)
    chief_complaint = models.TextField(
        blank=True,
        default="",
        verbose_name="Lý do đến khám",
    )
    clinical_findings = models.TextField(
        blank=True,
        default="",
        verbose_name="Kết quả thăm khám",
    )
    diagnosis = models.TextField(
        blank=True,
        default="",
        verbose_name="Chẩn đoán",
    )
    treatment_plan = models.TextField(
        blank=True,
        default="",
        verbose_name="Kế hoạch điều trị",
    )
    notes = models.TextField(
        blank=True,
        default="",
        verbose_name="Ghi chú",
    )

    # Trạng thái lượt khám
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.WAITING,
        verbose_name="Trạng thái khám",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "examinations"
        verbose_name = "Lượt khám"
        verbose_name_plural = "Danh sách lượt khám"
        ordering = ["queue_date", "queue_number", "checked_in_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["queue_date", "queue_number"],
                name="unique_examination_queue_per_day",
            )
        ]

    def __str__(self):
        return f"STT {self.queue_number} ({self.queue_date}) - Lịch hẹn #{self.appointment_id}"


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
        related_name="examination_items",
        verbose_name="Dịch vụ thực hiện",
    )
    quantity = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        verbose_name="Số lượng",
    )
    # Chuẩn tiền VNĐ: chụp cứng đơn giá tại thời điểm thực hiện
    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        verbose_name="Đơn giá tại thời điểm thực hiện (VNĐ)",
    )
    tooth_position = models.CharField(
        max_length=50,
        blank=True,
        default="",
        verbose_name="Vị trí răng (nếu có)",
    )
    notes = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Ghi chú dịch vụ",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "examination_services"
        verbose_name = "Dịch vụ thực hiện trong ca khám"
        verbose_name_plural = "Danh sách dịch vụ ca khám"
        ordering = ["id"]

    def _snapshot_service_price(self):
        # Lấy đơn giá hiện hành từ clinic.Service (tương thích các tên trường price / unit_price / base_price)
        for attr in ("price", "unit_price", "base_price", "fee"):
            val = getattr(self.service, attr, None)
            if val is not None:
                return Decimal(val)
        raise ValueError("Model clinic.Service chưa có trường đơn giá hợp lệ để chụp giá.")

    def save(self, *args, **kwargs):
        # Chỉ chụp giá lúc tạo mới nếu chưa truyền unit_price; giữ nguyên giá cũ khi chỉnh sửa sau này
        if self.unit_price is None and self.service_id:
            self.unit_price = self._snapshot_service_price()
        super().save(*args, **kwargs)

    @property
    def subtotal(self):
        return (self.unit_price or Decimal("0")) * self.quantity

    def __str__(self):
        tooth = f" (Răng {self.tooth_position})" if self.tooth_position else ""
        return f"{self.service} x{self.quantity}{tooth} - {self.unit_price:,.0f} VNĐ"
"""