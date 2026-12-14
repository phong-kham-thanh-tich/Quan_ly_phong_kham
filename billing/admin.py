from django.contrib import admin

# Register invoice and payment models after N4 agrees on the workflow.
from django.contrib import admin
from .models import Invoice, InvoiceItem, Payment


class InvoiceItemInline(admin.TabularInline):
    model = InvoiceItem
    extra = 0
    readonly_fields = ("amount",)


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("code", "patient", "examination", "total", "status", "created_by", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("code", "patient__full_name", "patient__phone")
    inlines = [InvoiceItemInline]


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("invoice", "type", "amount", "method", "received_by", "paid_at")
    list_filter = ("type", "method", "paid_at")
    search_fields = ("invoice__code", "reference_no")