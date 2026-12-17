from decimal import Decimal
from django.db.models import Case, Count, DecimalField, F, IntegerField, Q, Sum, Value, When
from django.db.models.functions import Coalesce, TruncDate, TruncMonth

from billing.models import Invoice, InvoiceItem, Payment


def get_financial_report(date_from=None, date_to=None, status=""):
    invoices_qs = Invoice.objects.all()
    payments_qs = Payment.objects.select_related("invoice")

    if date_from:
        invoices_qs = invoices_qs.filter(created_at__date__gte=date_from)
        payments_qs = payments_qs.filter(paid_at__date__gte=date_from)
    if date_to:
        invoices_qs = invoices_qs.filter(created_at__date__lte=date_to)
        payments_qs = payments_qs.filter(paid_at__date__lte=date_to)
    if status:
        invoices_qs = invoices_qs.filter(status=status)
        payments_qs = payments_qs.filter(invoice__status=status)

    # 1. Thống kê số hóa đơn theo trạng thái
    invoice_stats_raw = invoices_qs.values("status").annotate(
        count=Count("id"),
        total_amount=Coalesce(Sum("total"), Decimal("0")),
    )
    status_labels = dict(Invoice.Status.choices)
    invoice_stats = [
        {
            "status": row["status"],
            "label": status_labels.get(row["status"], row["status"]),
            "count": row["count"],
            "total_amount": row["total_amount"],
        }
        for row in invoice_stats_raw
    ]

    # 2. Thống kê thanh toán theo phương thức (Thu - Hoàn)
    q_pay = Q(type=Payment.Type.PAYMENT)
    q_ref = Q(type=Payment.Type.REFUND)
    method_labels = dict(Payment.Method.choices)
    payment_stats_raw = payments_qs.values("method").annotate(
        collect_count=Count("id", filter=q_pay),
        collected=Coalesce(Sum("amount", filter=q_pay), Decimal("0")),
        refunded=Coalesce(Sum("amount", filter=q_ref), Decimal("0")),
    )
    payment_stats = [
        {
            "method": row["method"],
            "label": method_labels.get(row["method"], row["method"]),
            "collect_count": row["collect_count"],
            "collected": row["collected"],
            "refunded": row["refunded"],
            "net": row["collected"] - row["refunded"],
        }
        for row in payment_stats_raw
    ]

    # 3. Doanh thu theo ngày & theo tháng (từ giao dịch thực tế)
    signed_amount = Case(
        When(type=Payment.Type.PAYMENT, then=F("amount")),
        When(type=Payment.Type.REFUND, then=-F("amount")),
        default=Value(Decimal("0")),
        output_field=DecimalField(max_digits=12, decimal_places=0),
    )
    daily_revenue = (
        payments_qs.annotate(period=TruncDate("paid_at"))
        .values("period")
        .annotate(
            tx_count=Count("id", filter=q_pay),
            collected=Coalesce(Sum("amount", filter=q_pay), Decimal("0")),
            refunded=Coalesce(Sum("amount", filter=q_ref), Decimal("0")),
            net_revenue=Coalesce(Sum(signed_amount), Decimal("0")),
        )
        .order_by("-period")
    )

    monthly_revenue = (
        payments_qs.annotate(period=TruncMonth("paid_at"))
        .values("period")
        .annotate(
            tx_count=Count("id", filter=q_pay),
            collected=Coalesce(Sum("amount", filter=q_pay), Decimal("0")),
            refunded=Coalesce(Sum("amount", filter=q_ref), Decimal("0")),
            net_revenue=Coalesce(Sum(signed_amount), Decimal("0")),
        )
        .order_by("-period")
    )

    # 4. Tổng hợp dịch vụ sử dụng (trên các hóa đơn đã thanh toán PAID)
    items_qs = InvoiceItem.objects.filter(invoice__status=Invoice.Status.PAID)
    if date_from:
        items_qs = items_qs.filter(invoice__created_at__date__gte=date_from)
    if date_to:
        items_qs = items_qs.filter(invoice__created_at__date__lte=date_to)
    if status:
        items_qs = items_qs.filter(invoice__status=status)

    service_summary = (
        items_qs.values("service__code", "service_name")
        .annotate(
            total_qty=Coalesce(Sum("quantity"), 0, output_field=IntegerField()),
            total_revenue=Coalesce(Sum("amount"), Decimal("0")),
        )
        .order_by("-total_revenue", "-total_qty")
    )

    total_collected = sum((x["collected"] for x in payment_stats), Decimal("0"))
    total_refunded = sum((x["refunded"] for x in payment_stats), Decimal("0"))

    return {
        "total_invoices": invoices_qs.count(),
        "total_collected": total_collected,
        "total_refunded": total_refunded,
        "net_revenue": total_collected - total_refunded,
        "invoice_stats": invoice_stats,
        "payment_stats": payment_stats,
        "daily_revenue": list(daily_revenue),
        "monthly_revenue": list(monthly_revenue),
        "service_summary": list(service_summary),
    }