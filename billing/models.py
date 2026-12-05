from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


# ==============================================================================
# ĐỀ XUẤT CẤU TRÚC MODEL N4 (HÓA ĐƠN & THANH TOÁN - billing/models.py)
# - Bám sheet "Dữ liệu" (invoices, invoice_items, payments) và sheet "Trạng thái".
# - Đối chiếu trực tiếp với N3 (Examination, ExaminationService):
#   + Lập hóa đơn từ Examination có status = "COMPLETED" (tối đa 1 hóa đơn hiệu lực).
#   + Bệnh nhân lấy qua examination.appointment.patient (N2: patients.Patient).
#   + Chi tiết dịch vụ chép từ ExaminationService (related_name="services"):
#     service (clinic.Service), service.name, unit_price, quantity, tooth_position.
# - Chờ N2 (Patient) và N3 (Examination, ExaminationService) push lên main để mở
#   khóa comment và chạy migrate.
# ==============================================================================

"""
class Invoice(models.Model):
    class Status(models.TextChoices):
        # Đối chiếu đúng sheet "Trạng thái" của đặc tả (không tự thêm trạng thái lạ)
        PENDING = "pending", "Chờ thanh toán"
        PARTIAL = "partial", "Thanh toán một phần"  # P2 (PAY-05) - khai báo sẵn, P1 chưa dùng
        PAID = "paid", "Đã thanh toán"
        CANCELLED = "cancelled", "Đã hủy"

    code = models.CharField(
        max_length=20,
        unique=True,
        editable=False,
        verbose_name="Mã hóa đơn",  # Dạng HD-yyyymm-nnnn
    )
    # Liên kết lượt khám hoàn tất của N3 (BR-25: tối đa 1 hóa đơn còn hiệu lực / lượt khám)
    examination = models.ForeignKey(
        "examinations.Examination",
        on_delete=models.PROTECT,
        related_name="invoices",
        verbose_name="Lượt khám tương ứng",
    )
    # Bệnh nhân (lấy qua examination.appointment.patient)
    patient = models.ForeignKey(
        "patients.Patient",
        on_delete=models.PROTECT,
        related_name="invoices",
        verbose_name="Bệnh nhân",
    )

    # Thông tin tiền & giảm giá (BR-25, BR-26)
    subtotal = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        default=0,
        verbose_name="Tạm tính",
    )
    discount_amount = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        default=0,
        verbose_name="Giảm giá",
    )
    discount_reason = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Lý do giảm giá",  # Bắt buộc nhập nếu discount_amount > 0
    )
    total = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        default=0,
        verbose_name="Tổng tiền",  # = subtotal - discount_amount, không âm
    )

    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PENDING,
        verbose_name="Trạng thái hóa đơn",
    )
    note = models.CharField(max_length=255, blank=True, default="", verbose_name="Ghi chú")
    print_count = models.PositiveIntegerField(
        default=0,
        verbose_name="Số lần in phiếu",  # BR-34: từ lần in thứ 2 ghi "BẢN SAO"
    )

    # Thông tin lập & hủy hóa đơn (BR-23: không xóa cứng; BR-28: đã thanh toán không sửa/hủy)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_invoices",
        verbose_name="Người lập hóa đơn",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    cancel_reason = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Lý do hủy hóa đơn",  # Hủy hóa đơn theo quyền Quản lý (PAY-03)
    )
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cancelled_invoices",
        verbose_name="Người hủy hóa đơn",
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # BR-25: Mỗi lượt khám chỉ có tối đa 1 hóa đơn còn hiệu lực (không tính Đã hủy)
            models.UniqueConstraint(
                fields=["examination"],
                condition=~Q(status="cancelled"),
                name="uniq_active_invoice_per_examination",
            ),
        ]

    def __str__(self):
        return self.code


class InvoiceItem(models.Model):
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="Hóa đơn",
    )
    # Liên kết dòng dịch vụ đã thực hiện từ N3 (ExaminationService); null nếu phát sinh ở PAY-02
    examination_service = models.ForeignKey(
        "examinations.ExaminationService",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        verbose_name="Dịch vụ đã thực hiện (N3)",
    )
    # Giữ liên kết dịch vụ gốc của N5 để thống kê doanh thu theo dịch vụ (RPT-03)
    service = models.ForeignKey(
        "clinic.Service",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="Dịch vụ danh mục",
    )

    # Chụp lại tên và đơn giá tại thời điểm lập hóa đơn (BR-24: không đổi khi cập nhật bảng giá)
    service_name = models.CharField(max_length=255, verbose_name="Tên dịch vụ lúc lập hóa đơn")
    unit_price = models.DecimalField(max_digits=12, decimal_places=0, verbose_name="Đơn giá lúc lập hóa đơn")
    quantity = models.PositiveIntegerField(default=1, verbose_name="Số lượng")
    amount = models.DecimalField(max_digits=12, decimal_places=0, verbose_name="Thành tiền")
    tooth_codes = models.CharField(
        max_length=100,
        blank=True,
        default="",
        verbose_name="Vị trí răng",  # Lấy từ ExaminationService.tooth_position của N3
    )

    def save(self, *args, **kwargs):
        self.amount = self.unit_price * self.quantity
        super().save(*args, **kwargs)


class Payment(models.Model):
    class Method(models.TextChoices):
        # BR-27: Tiền mặt, Chuyển khoản, Thẻ POS
        CASH = "cash", "Tiền mặt"
        TRANSFER = "transfer", "Chuyển khoản"
        POS = "pos", "Thẻ POS"

    class Type(models.TextChoices):
        PAYMENT = "payment", "Thu tiền"  # Thực hiện bởi role cashier (PAY-04)
        REFUND = "refund", "Hoàn tiền"  # Thực hiện theo quyền Quản lý (P3 - PAY-06, số âm)

    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.PROTECT,
        related_name="payments",
        verbose_name="Hóa đơn",
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        verbose_name="Số tiền thanh toán",  # P1 thu đủ 1 lần bằng Invoice.total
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
        verbose_name="Mã tham chiếu",  # Bắt buộc với chuyển khoản / thẻ POS
    )
    paid_at = models.DateTimeField(
        default=timezone.now,
        verbose_name="Thời gian thanh toán",
    )
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="received_payments",
        verbose_name="Người thu tiền",  # Role cashier / lễ tân kiêm thu ngân
    )
    type = models.CharField(
        max_length=8,
        choices=Type.choices,
        default=Type.PAYMENT,
        verbose_name="Loại giao dịch",
    )
    note = models.CharField(max_length=255, blank=True, default="", verbose_name="Ghi chú")

    class Meta:
        ordering = ["-paid_at"]
"""


# ==============================================================================
# LOGIC NGHIỆP VỤ CHUẨN BỊ SẴN (TÍNH TỔNG HÓA ĐƠN & KIỂM TRA THANH TOÁN)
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
    if user_role not in ("cashier", "receptionist"):
        raise ValidationError("Chỉ thu ngân (cashier) mới có quyền ghi nhận thanh toán.")
    if invoice_status == "paid":
        raise ValidationError("Hóa đơn đã thanh toán, không được chỉnh sửa hoặc thu thêm.")
    if invoice_status == "cancelled":
        raise ValidationError("Hóa đơn đã hủy, không thể ghi nhận thanh toán.")
    if Decimal(str(payment_amount)) != Decimal(str(invoice_total)):
        raise ValidationError("Bản demo yêu cầu thanh toán đủ một lần đúng bằng tổng tiền hóa đơn.")
    return True