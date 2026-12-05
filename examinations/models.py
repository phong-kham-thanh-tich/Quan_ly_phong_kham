from django.db import models
from django.utils import timezone


# ==============================================================================
# ĐỀ XUẤT CẤU TRÚC MODEL N3 (CHECK-IN & KHÁM BỆNH)
# - Đã xác nhận từ clinic/models.py (N5): Bác sĩ nằm ở clinic.Employee.
# - Chờ N1 push model Appointment (appointments/models.py) và N5 push model
#   Service (clinic/models.py) lên main để mở khóa comment và chạy migrate.
# ==============================================================================

"""
class Examination(models.Model):
    class Status(models.TextChoices):
        WAITING = "WAITING", "Chờ khám (Đã check-in)"
        IN_PROGRESS = "IN_PROGRESS", "Đang khám"
        COMPLETED = "COMPLETED", "Hoàn tất khám"
        CANCELLED = "CANCELLED", "Hủy lượt khám"

    # Liên kết 1-1 với Appointment của N1 (lấy thông tin patient, doctor từ đây)
    appointment = models.OneToOneField(
        "appointments.Appointment",
        on_delete=models.PROTECT,
        related_name="examination",
        verbose_name="Lịch hẹn tương ứng",
    )

    # Quản lý hàng đợi tiếp nhận (EXM-01)
    checked_in_at = models.DateTimeField(
        default=timezone.now,
        verbose_name="Thời điểm check-in",
    )
    queue_number = models.PositiveIntegerField(
        verbose_name="Số thứ tự hàng đợi trong ngày",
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
    chief_complaint = models.TextField(blank=True, default="", verbose_name="Lý do đến khám")
    clinical_findings = models.TextField(blank=True, default="", verbose_name="Kết quả thăm khám")
    diagnosis = models.TextField(blank=True, default="", verbose_name="Chẩn đoán")
    treatment_plan = models.TextField(blank=True, default="", verbose_name="Kế hoạch điều trị")
    notes = models.TextField(blank=True, default="", verbose_name="Ghi chú")

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.WAITING,
        verbose_name="Trạng thái khám",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["checked_in_at", "queue_number"]


class ExaminationService(models.Model):
    examination = models.ForeignKey(
        Examination,
        on_delete=models.CASCADE,
        related_name="services",
        verbose_name="Phiếu khám",
    )
    # Liên kết tới model Service của N5 trong app clinic
    service = models.ForeignKey(
        "clinic.Service",
        on_delete=models.PROTECT,
        related_name="examination_items",
        verbose_name="Dịch vụ thực hiện",
    )
    quantity = models.PositiveIntegerField(default=1, verbose_name="Số lượng")
    # Chụp lại đơn giá tại thời điểm khám để N4 lập hóa đơn chính xác
    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Đơn giá tại thời điểm thực hiện",
    )
    tooth_position = models.CharField(max_length=50, blank=True, default="", verbose_name="Vị trí răng")
    notes = models.CharField(max_length=255, blank=True, default="", verbose_name="Ghi chú dịch vụ")

    @property
    def subtotal(self):
        return self.quantity * self.unit_price
"""