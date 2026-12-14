from django import forms
from clinic.models import Service
from .models import Payment


class InvoiceCreateForm(forms.Form):
    note = forms.CharField(
        required=False,
        max_length=255,
        label="Ghi chú hóa đơn",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Ghi chú thêm (nếu có)"}),
    )


class AddInvoiceItemForm(forms.Form):
    service = forms.ModelChoiceField(
        queryset=Service.objects.filter(status="ACTIVE").order_by("code"),
        label="Dịch vụ phát sinh",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    quantity = forms.IntegerField(
        min_value=1,
        initial=1,
        label="Số lượng",
        widget=forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
    )
    tooth_codes = forms.CharField(
        required=False,
        max_length=100,
        label="Vị trí răng",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "VD: 18, 26"}),
    )


class DiscountForm(forms.Form):
    discount_amount = forms.DecimalField(
        min_value=0,
        decimal_places=0,
        label="Số tiền giảm giá (VNĐ)",
        widget=forms.NumberInput(attrs={"class": "form-control", "min": "0", "step": "1000"}),
    )
    discount_reason = forms.CharField(
        required=False,
        max_length=255,
        label="Lý do giảm giá",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Bắt buộc nếu giảm giá > 0"}),
    )


class PaymentForm(forms.Form):
    method = forms.ChoiceField(
        choices=Payment.Method.choices,
        label="Phương thức thanh toán",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    reference_no = forms.CharField(
        required=False,
        max_length=64,
        label="Mã tham chiếu (CK / POS)",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Nhập mã giao dịch ngân hàng/POS nếu có"}),
    )
    note = forms.CharField(
        required=False,
        max_length=255,
        label="Ghi chú thu tiền",
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )


class CancelRefundForm(forms.Form):
    reason = forms.CharField(
        max_length=255,
        label="Lý do hủy / hoàn tiền",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Nhập lý do cụ thể"}),
    )
    reissue = forms.BooleanField(
        required=False,
        label="Tự động lập hóa đơn thay thế mới ngay sau khi hủy/hoàn tiền",
    )