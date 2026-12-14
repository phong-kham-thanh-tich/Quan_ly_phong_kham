from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


# ==============================================================================
# ĐỀ XUẤT CẤU TRÚC MODEL N4 - HÓA ĐƠN & THANH TOÁN (billing/models.py)
# - Phạm vi N4: PAY-01, PAY-04, PAY-08, RPT-02, RPT-03 (nhánh feature/n4-billing-reports).
# - Chờ N1, N2, N3, N5 thống nhất và merge model lên main trước khi migrate.
# ==============================================================================


class Invoice(models.Model):
    class Status(models.TextChoices):
        UNPAID = "UNPAID", "Chờ thanh toán"
        PAID = "PAID", "Đã thanh toán"
        CANCELLED = "CANCELLED", "Đã hủy"
        REFUNDED = "REFUNDED", "Đã hoàn tiền"

    code = models.CharField(
        max_length=20,
        unique=True,
        editable=False,
        verbose_name="Mã hóa đơn",  # Dạng HD-yyyymm-nnnn, tự sinh
    )
    # Liên kết lượt khám hoàn tất (COMPLETED) của N3; tối đa 1 hóa đơn hiệu lực / lượt khám
    examination = models.ForeignKey(
        "examinations.Examination",
        on_delete=models.PROTECT,
        related_name="invoices",
        verbose_name="Lượt khám tương ứng",
    )
    # Liên kết hồ sơ bệnh nhân của N2 (lấy qua examination.appointment.patient)
    patient = models.ForeignKey(
        "patients.Patient",
        on_delete=models.PROTECT,
        related_name="invoices",
        verbose_name="Bệnh nhân",
    )
    subtotal = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        default=0,
        verbose_name="Tạm tính",  # Tổng thành tiền dòng dịch vụ (VNĐ)
    )
    discount_amount = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        default=0,
        verbose_name="Giảm giá",  # >= 0 và <= subtotal (VNĐ)
    )
    discount_reason = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Lý do giảm giá",  # Bắt buộc khi discount_amount > 0
    )
    # Quản lý (manager) phê duyệt khoản giảm giá ngoại lệ
    discount_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="approved_discount_invoices",
        verbose_name="Quản lý duyệt giảm giá",
    )
    total = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        default=0,
        verbose_name="Tổng tiền",  # subtotal - discount_amount (VNĐ)
    )
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.UNPAID,
        verbose_name="Trạng thái hóa đơn",
    )
    # Nối hóa đơn lập lại với hóa đơn cũ để truy vết (không xóa hóa đơn cũ)
    reissue_of = models.OneToOneField(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reissued_invoice",
        verbose_name="Hóa đơn gốc lập lại",
    )
    note = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Ghi chú",
    )
    print_count = models.PositiveIntegerField(
        default=0,
        verbose_name="Số lần in phiếu",  # Từ lần 2 hiển thị BẢN SAO
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_invoices",
        verbose_name="Người lập hóa đơn",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Thời điểm tạo",
    )
    cancel_reason = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Lý do hủy hóa đơn",  # Không xóa cứng dữ liệu
    )
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cancelled_invoices",
        verbose_name="Người hủy hóa đơn",
    )
    cancelled_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Thời điểm hủy",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["examination"],
                condition=Q(status__in=["UNPAID", "PAID"]),
                name="uniq_active_invoice_per_examination",
            ),
        ]

    def __str__(self):
        return self.code
    
    def save(self, *args, **kwargs):
            if not self.code:
                prefix = f"HD-{timezone.localdate():%Y%m}-"
                last = Invoice.objects.filter(code__startswith=prefix).order_by("-code").first()
                number = int(last.code[-4:]) + 1 if last else 1
                self.code = f"{prefix}{number:04d}"
            super().save(*args, **kwargs)

class InvoiceItem(models.Model):
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="Hóa đơn",
    )
    # Dịch vụ đã thực hiện bên N3 (null nếu thêm phát sinh lúc lập hóa đơn)
    examination_service = models.ForeignKey(
        "examinations.ExaminationService",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        verbose_name="Dịch vụ đã thực hiện (N3)",
    )
    # Danh mục dịch vụ của N5 để thống kê báo cáo RPT-03
    service = models.ForeignKey(
        "clinic.Service",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="Dịch vụ danh mục",
    )
    service_name = models.CharField(
        max_length=255,
        verbose_name="Tên dịch vụ lúc lập hóa đơn",  # Chụp cứng lúc lập hóa đơn
    )
    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        verbose_name="Đơn giá lúc lập hóa đơn",  # VNĐ nguyên, chuẩn hóa khi lấy từ N3
    )
    quantity = models.PositiveIntegerField(
        default=1,
        verbose_name="Số lượng",
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        verbose_name="Thành tiền",  # Tự tính unit_price * quantity trong save()
    )
    tooth_codes = models.CharField(
        max_length=100,
        blank=True,
        default="",
        verbose_name="Vị trí răng",  # Lấy từ ExaminationService.tooth_position
    )

    def save(self, *args, **kwargs):
        self.amount = self.unit_price * self.quantity
        super().save(*args, **kwargs)


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = "cash", "Tiền mặt"
        TRANSFER = "transfer", "Chuyển khoản"
        POS = "pos", "Thẻ POS"

    class Type(models.TextChoices):
        PAYMENT = "payment", "Thu tiền"    # Chỉ role cashier thực hiện (PAY-04)
        REFUND = "refund", "Hoàn tiền"    # Hoàn tiền toàn bộ theo phê duyệt Manager

    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.PROTECT,
        related_name="payments",
        verbose_name="Hóa đơn",
    )
    # Nối giao dịch hoàn tiền về giao dịch thu tiền gốc (không xóa bản ghi cũ)
    related_payment = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="refund_transactions",
        verbose_name="Giao dịch thu tiền gốc (nếu hoàn tiền)",
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        verbose_name="Số tiền thanh toán",  # VNĐ nguyên, thu đủ 1 lần ở P1
    )
    method = models.CharField(
        max_length=10,
        choices=Method.choices,
        verbose_name="Phương thức thanh toán",
    )
    reference_no = models.CharField(
        max_length=64,
        blank=True,
        default="",
        verbose_name="Mã tham chiếu",  # Mã giao dịch CK / POS
    )
    paid_at = models.DateTimeField(
        default=timezone.now,
        verbose_name="Thời gian thanh toán",
    )
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="received_payments",
        verbose_name="Người thu tiền",
    )
    type = models.CharField(
        max_length=8,
        choices=Type.choices,
        default=Type.PAYMENT,
        verbose_name="Loại giao dịch",
    )
    note = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Ghi chú",
    )

    class Meta:
        ordering = ["-paid_at"]



# ==============================================================================
# LOGIC NGHIỆP VỤ CHUẨN BỊ SẴN (TÍNH TỔNG HÓA ĐƠN & KIỂM TRA THANH TOÁN P1)
# ==============================================================================
def calculate_invoice_totals(line_amounts, discount_amount=Decimal("0"), discount_reason=""):
    subtotal = sum((Decimal(str(x)) for x in line_amounts), Decimal("0"))
    discount = Decimal(str(discount_amount or Decimal("0")))

    if discount < Decimal("0"):
        raise ValidationError("Số tiền giảm giá không được âm.")
    if discount > Decimal("0") and not (discount_reason or "").strip():
        raise ValidationError("Bắt buộc nhập lý do khi áp dụng giảm giá.")
    if discount > subtotal:
        raise ValidationError("Số tiền giảm giá không được vượt quá tổng tiền dịch vụ.")

    return {
        "subtotal": subtotal,
        "discount_amount": discount,
        "total": subtotal - discount,
    }


def validate_payment_p1(invoice_status, payment_amount, invoice_total, user_role):
    if user_role != "cashier":
        raise ValidationError("Chỉ thu ngân (cashier) mới có quyền ghi nhận thanh toán.")
    if invoice_status == "PAID":
        raise ValidationError("Hóa đơn đã thanh toán, không được chỉnh sửa hoặc thu thêm.")
    if invoice_status in ("CANCELLED", "REFUNDED"):
        raise ValidationError("Hóa đơn đã hủy hoặc đã hoàn tiền, không thể ghi nhận thanh toán.")
    if Decimal(str(payment_amount)) != Decimal(str(invoice_total)):
        raise ValidationError("Bản demo yêu cầu thanh toán đủ một lần đúng bằng tổng tiền hóa đơn.")
    return True