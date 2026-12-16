from decimal import Decimal
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import Invoice, Payment, calculate_invoice_totals, validate_payment_p1

ACTIVE = ["UNPAID", "PAID"]


def require(user, *roles):
    """Enforce authentication, active account status, and role at service level."""
    if not getattr(user, "is_authenticated", False):
        raise PermissionDenied("Bạn cần đăng nhập để thực hiện thao tác này.")
    if not getattr(user, "is_active", False) or getattr(user, "status", None) != "active":
        raise PermissionDenied("Tài khoản đã bị khóa hoặc không còn hoạt động.")
    if getattr(user, "role", None) not in roles:
        raise PermissionDenied("Bạn không có quyền thực hiện thao tác này.")


def recalc(invoice):
    totals = calculate_invoice_totals(
        [i.amount for i in invoice.items.all()],
        invoice.discount_amount,
        invoice.discount_reason,
    )
    for k, v in totals.items():
        setattr(invoice, k, v)
    invoice.save(update_fields=["subtotal", "discount_amount", "total"])


def _lock(invoice):
    return Invoice.objects.select_for_update().get(pk=invoice.pk)


@transaction.atomic
def create_invoice(examination, user, note=""):
    require(user, "receptionist", "cashier", "manager")
    exam = type(examination).objects.select_for_update().get(pk=examination.pk)
    if exam.status != "COMPLETED":
        raise ValidationError("Chỉ lập hóa đơn khi phiếu khám đã hoàn thành (COMPLETED).")
    if exam.invoices.filter(status__in=ACTIVE).exists():
        raise ValidationError("Phiếu khám này đã có hóa đơn đang hoạt động.")

    services = list(exam.services.select_related("service"))
    if not services:
        raise ValidationError("Phiếu khám chưa có dịch vụ điều trị nào.")

    reissue_of = exam.invoices.filter(
        status__in=["CANCELLED", "REFUNDED"],
        reissued_invoice__isnull=True,
    ).order_by("-pk").first()

    invoice = Invoice.objects.create(
        examination=exam,
        patient=exam.appointment.patient,
        created_by=user,
        reissue_of=reissue_of,
        note=note.strip(),
    )
    for s in services:
        invoice.items.create(
            examination_service=s,
            service=s.service,
            service_name=s.service.name,
            unit_price=s.unit_price,
            quantity=s.quantity,
            tooth_codes=s.tooth_position,
        )
    recalc(invoice)
    return invoice


@transaction.atomic
def add_item(invoice, service, quantity, user, tooth_codes=""):
    require(user, "receptionist", "cashier", "manager")
    invoice = _lock(invoice)
    if invoice.status != "UNPAID":
        raise ValidationError("Chỉ thêm dịch vụ được khi hóa đơn đang chờ thanh toán.")
    if service is None or getattr(service, "status", None) != "ACTIVE":
        raise ValidationError("Chỉ được thêm dịch vụ đang hoạt động (ACTIVE).")
    if int(quantity) <= 0:
        raise ValidationError("Số lượng dịch vụ phải lớn hơn 0.")
    if service.price is None or Decimal(str(service.price)) < 0:
        raise ValidationError("Đơn giá dịch vụ không hợp lệ.")

    invoice.items.create(
        service=service,
        service_name=service.name,
        unit_price=service.price,
        quantity=int(quantity),
        tooth_codes=(tooth_codes or "").strip(),
    )
    recalc(invoice)
    return invoice


@transaction.atomic
def apply_discount(invoice, discount_amount, discount_reason, user):
    require(user, "manager")
    invoice = _lock(invoice)
    if invoice.status != "UNPAID":
        raise ValidationError("Chỉ áp dụng giảm giá cho hóa đơn đang chờ thanh toán.")

    discount = Decimal(str(discount_amount or "0"))
    reason = (discount_reason or "").strip()
    totals = calculate_invoice_totals(
        [i.amount for i in invoice.items.all()],
        discount,
        reason,
    )
    invoice.subtotal = totals["subtotal"]
    invoice.discount_amount = totals["discount_amount"]
    invoice.total = totals["total"]
    invoice.discount_reason = reason if discount > 0 else ""
    invoice.discount_approved_by = user if discount > 0 else None
    invoice.save(update_fields=[
        "subtotal", "discount_amount", "total", "discount_reason", "discount_approved_by"
    ])
    return invoice


@transaction.atomic
def pay(invoice, method, user, reference_no="", note=""):
    require(user, "cashier")
    invoice = _lock(invoice)
    if method not in Payment.Method.values:
        raise ValidationError("Phương thức thanh toán không hợp lệ.")
    validate_payment_p1(invoice.status, invoice.total, invoice.total, user.role)

    payment = Payment.objects.create(
        invoice=invoice,
        amount=invoice.total,
        method=method,
        reference_no=(reference_no or "").strip(),
        received_by=user,
        paid_at=timezone.now(),
        type=Payment.Type.PAYMENT,
        note=(note or "").strip(),
    )
    invoice.status = Invoice.Status.PAID
    invoice.save(update_fields=["status"])
    return payment


@transaction.atomic
def cancel_or_refund(invoice, reason, user, reissue=False):
    require(user, "manager")
    invoice = _lock(invoice)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Bắt buộc nhập lý do hủy hoặc hoàn tiền.")

    if invoice.status == Invoice.Status.PAID:
        old_payment = invoice.payments.filter(type=Payment.Type.PAYMENT).first()
        if not old_payment:
            raise ValidationError("Hóa đơn đã thanh toán nhưng không có giao dịch thu tiền gốc, không thể hoàn tiền.")
        Payment.objects.create(
            invoice=invoice,
            related_payment=old_payment,
            amount=old_payment.amount,
            method=old_payment.method,
            type=Payment.Type.REFUND,
            received_by=user,
            paid_at=timezone.now(),
            note=reason,
        )
        invoice.status = Invoice.Status.REFUNDED
    elif invoice.status == Invoice.Status.UNPAID:
        invoice.status = Invoice.Status.CANCELLED
    else:
        raise ValidationError("Hóa đơn này đã bị hủy hoặc hoàn tiền trước đó.")

    invoice.cancel_reason = reason
    invoice.cancelled_by = user
    invoice.cancelled_at = timezone.now()
    invoice.save(update_fields=["status", "cancel_reason", "cancelled_by", "cancelled_at"])

    if reissue:
        return create_invoice(invoice.examination, user, note=f"Lập lại từ {invoice.code}")
    return invoice