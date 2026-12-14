from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils.dateparse import parse_date

from billing.models import Invoice
from billing.services import require
from .services import get_financial_report


@login_required
def dashboard(request):
    require(request.user, "cashier", "manager", "admin")
    date_from_str = request.GET.get("date_from", "").strip()
    date_to_str = request.GET.get("date_to", "").strip()
    status = request.GET.get("status", "").strip()

    date_from = parse_date(date_from_str) if date_from_str else None
    date_to = parse_date(date_to_str) if date_to_str else None

    report = get_financial_report(date_from=date_from, date_to=date_to, status=status)
    return render(request, "reports/dashboard.html", {
        "report": report,
        "date_from": date_from_str,
        "date_to": date_to_str,
        "current_status": status,
        "status_choices": Invoice.Status.choices,
    })