from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from examinations.models import Examination
from .forms import (
    AddInvoiceItemForm,
    CancelRefundForm,
    DiscountForm,
    InvoiceCreateForm,
    PaymentForm,
)
from .models import Invoice, Payment
from .services import (
    ACTIVE,
    add_item,
    apply_discount,
    cancel_or_refund,
    create_invoice,
    pay,
    require,
)

STAFF_ROLES = ("receptionist", "cashier", "manager", "admin")


@login_required
def dashboard(request):
    require(request.user, *STAFF_ROLES)
    today = timezone.localdate()

    pending_exams = (
        Examination.objects.filter(status="COMPLETED")
        .exclude(invoices__status__in=ACTIVE)
        .select_related("appointment__patient", "appointment__doctor")
        .order_by("-completed_at", "-id")
    )
    unpaid_invoices = (
        Invoice.objects.filter(status=Invoice.Status.UNPAID)
        .select_related("patient", "examination")
        .order_by("-created_at")
    )
    today_payments = Payment.objects.filter(paid_at__date=today)
    collected_today = (
        today_payments.filter(type=Payment.Type.PAYMENT).aggregate(s=Sum("amount"))["s"]
        or Decimal("0")
    )
    refunded_today = (
        today_payments.filter(type=Payment.Type.REFUND).aggregate(s=Sum("amount"))["s"]
        or Decimal("0")
    )

    context = {
        "employee": request.user.employee,
        "pending_exams": pending_exams,
        "unpaid_invoices": unpaid_invoices,
        "net_revenue_today": collected_today - refunded_today,
        "paid_count_today": today_payments.filter(type=Payment.Type.PAYMENT).count(),
    }
    return render(request, "billing/dashboard.html", context)


@login_required
def invoice_list(request):
    require(request.user, *STAFF_ROLES)
    status = request.GET.get("status", "").strip()
    q = request.GET.get("q", "").strip()

    invoices = Invoice.objects.select_related("patient", "examination", "created_by")
    if status:
        invoices = invoices.filter(status=status)
    if q:
        invoices = invoices.filter(
            Q(code__icontains=q)
            | Q(patient__full_name__icontains=q)
            | Q(patient__phone__icontains=q)
            | Q(patient__code__icontains=q)
        )

    return render(request, "billing/invoice_list.html", {
        "employee": request.user.employee,
        "invoices": invoices,
        "status_choices": Invoice.Status.choices,
        "current_status": status,
        "query": q,
    })


@login_required
def invoice_create(request, examination_id):
    require(request.user, "receptionist", "cashier", "manager")
    exam = get_object_or_404(
        Examination.objects.select_related("appointment__patient", "appointment__doctor"),
        pk=examination_id,
    )

    existing = exam.invoices.filter(status__in=ACTIVE).first()
    if existing:
        messages.info(request, f"Phiếu khám này đã có hóa đơn {existing.code}.")
        return redirect("billing:invoice_detail", pk=existing.pk)

    if request.method == "POST":
        form = InvoiceCreateForm(request.POST)
        if form.is_valid():
            try:
                invoice = create_invoice(exam, request.user, note=form.cleaned_data["note"])
                messages.success(request, f"Đã lập hóa đơn {invoice.code} thành công.")
                return redirect("billing:invoice_detail", pk=invoice.pk)
            except (ValidationError, PermissionDenied) as exc:
                messages.error(request, "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc))
    else:
        form = InvoiceCreateForm()

    exam_services = exam.services.select_related("service")
    estimated_total = sum((s.line_total for s in exam_services), Decimal("0"))

    return render(request, "billing/invoice_create.html", {
        "employee": request.user.employee,
        "exam": exam,
        "patient": exam.appointment.patient,
        "exam_services": exam_services,
        "estimated_total": estimated_total,
        "form": form,
    })


@login_required
def invoice_detail(request, pk):
    require(request.user, *STAFF_ROLES)
    invoice = get_object_or_404(
        Invoice.objects.select_related(
            "patient",
            "examination__appointment__doctor",
            "created_by",
            "cancelled_by",
            "discount_approved_by",
            "reissue_of",
        ),
        pk=pk,
    )

    item_form = AddInvoiceItemForm()
    discount_form = DiscountForm(initial={
        "discount_amount": invoice.discount_amount,
        "discount_reason": invoice.discount_reason,
    })
    payment_form = PaymentForm()
    cancel_form = CancelRefundForm()

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "add_item":
                item_form = AddInvoiceItemForm(request.POST)
                if item_form.is_valid():
                    add_item(
                        invoice,
                        item_form.cleaned_data["service"],
                        item_form.cleaned_data["quantity"],
                        request.user,
                        tooth_codes=item_form.cleaned_data["tooth_codes"],
                    )
                    messages.success(request, "Đã thêm dịch vụ vào hóa đơn.")
                    return redirect("billing:invoice_detail", pk=invoice.pk)

            elif action == "discount":
                discount_form = DiscountForm(request.POST)
                if discount_form.is_valid():
                    apply_discount(
                        invoice,
                        discount_form.cleaned_data["discount_amount"],
                        discount_form.cleaned_data["discount_reason"],
                        request.user,
                    )
                    messages.success(request, "Đã cập nhật giảm giá hóa đơn.")
                    return redirect("billing:invoice_detail", pk=invoice.pk)

            elif action == "pay":
                payment_form = PaymentForm(request.POST)
                if payment_form.is_valid():
                    pay(
                        invoice,
                        payment_form.cleaned_data["method"],
                        request.user,
                        reference_no=payment_form.cleaned_data["reference_no"],
                        note=payment_form.cleaned_data["note"],
                    )
                    messages.success(request, f"Đã thu tiền thành công cho hóa đơn {invoice.code}.")
                    return redirect("billing:invoice_detail", pk=invoice.pk)

            elif action == "cancel_refund":
                cancel_form = CancelRefundForm(request.POST)
                if cancel_form.is_valid():
                    result = cancel_or_refund(
                        invoice,
                        cancel_form.cleaned_data["reason"],
                        request.user,
                        reissue=cancel_form.cleaned_data["reissue"],
                    )
                    if result.pk != invoice.pk:
                        messages.success(request, f"Đã xử lý và lập hóa đơn thay thế {result.code}.")
                        return redirect("billing:invoice_detail", pk=result.pk)
                    messages.success(request, "Đã hủy/hoàn tiền hóa đơn và lưu lịch sử.")
                    return redirect("billing:invoice_detail", pk=invoice.pk)

        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc))

    return render(request, "billing/invoice_detail.html", {
        "employee": request.user.employee,
        "invoice": invoice,
        "items": invoice.items.select_related("service"),
        "payments": invoice.payments.select_related("received_by", "related_payment"),
        "item_form": item_form,
        "discount_form": discount_form,
        "payment_form": payment_form,
        "cancel_form": cancel_form,
    })


@login_required
def invoice_print(request, pk):
    require(request.user, *STAFF_ROLES)
    Invoice.objects.filter(pk=pk).update(print_count=F("print_count") + 1)
    invoice = get_object_or_404(
        Invoice.objects.select_related("patient", "examination__appointment__doctor", "created_by"),
        pk=pk,
    )
    return render(request, "billing/invoice_print.html", {
        "invoice": invoice,
        "items": invoice.items.all(),
        "payments": invoice.payments.select_related("received_by"),
        "is_copy": invoice.print_count > 1,
    })
