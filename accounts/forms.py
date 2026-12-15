
import re

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import User


class LoginForm(AuthenticationForm):
    """Form đăng nhập bằng số điện thoại hoặc username."""

    username = forms.CharField(
        label="Số điện thoại / Tên đăng nhập",
        widget=forms.TextInput(
            attrs={
                "autofocus": True,
                "autocomplete": "username",
                "placeholder": "Nhập số điện thoại hoặc tên đăng nhập",
            }
        ),
    )

    password = forms.CharField(
        label="Mật khẩu",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "current-password",
                "placeholder": "Nhập mật khẩu",
            }
        ),
    )

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)

        # Không cho đăng nhập khi vẫn còn thời gian khóa tạm thời.
        if user.locked_until and user.locked_until > timezone.now():
            raise ValidationError(
                "Tài khoản đang bị khóa tạm thời. "
                "Vui lòng thử lại sau."
            )


class PatientRegistrationForm(forms.Form):
    """Form đăng ký tài khoản dành riêng cho bệnh nhân."""

    login_id = forms.CharField(
        label="Số điện thoại",
        min_length=10,
        max_length=10,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "tel",
                "inputmode": "numeric",
                "placeholder": "Nhập số điện thoại 10 chữ số",
            }
        ),
    )

    password1 = forms.CharField(
        label="Mật khẩu",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "new-password",
                "placeholder": "Nhập mật khẩu",
            }
        ),
    )

    password2 = forms.CharField(
        label="Xác nhận mật khẩu",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "new-password",
                "placeholder": "Nhập lại mật khẩu",
            }
        ),
    )

    def clean_login_id(self):
        login_id = self.cleaned_data["login_id"].strip()

        if not re.fullmatch(r"0\d{9}", login_id):
            raise ValidationError(
                "Số điện thoại phải gồm 10 chữ số và bắt đầu bằng số 0."
            )

        if User.objects.filter(login_id=login_id).exists():
            raise ValidationError(
                "Số điện thoại này đã được đăng ký tài khoản."
            )

        return login_id

    def clean(self):
        cleaned_data = super().clean()

        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")

        if password1 and password2 and password1 != password2:
            self.add_error(
                "password2",
                "Mật khẩu xác nhận không khớp."
            )

        if password1:
            try:
                validate_password(
                    password1,
                    user=User(login_id=cleaned_data.get("login_id", ""))
                )
            except ValidationError as error:
                self.add_error("password1", error)

        return cleaned_data

    def save(self):
        """Tạo tài khoản bệnh nhân."""

        return User.objects.create_user(
            login_id=self.cleaned_data["login_id"],
            password=self.cleaned_data["password1"],
            role=User.Role.PATIENT,
        )


class PatientLoginForm(LoginForm):
    """Chỉ cho phép tài khoản bệnh nhân đăng nhập."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["username"].label = "Số điện thoại"
        self.fields["username"].widget.attrs.update({
            "placeholder": "Nhập số điện thoại",
            "autocomplete": "username",
        })

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)

        if user.role != User.Role.PATIENT:
            raise ValidationError(
                "Tài khoản này không thuộc cổng khách hàng."
            )


class StaffLoginForm(LoginForm):
    """Chỉ cho phép tài khoản nhân viên đăng nhập."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["username"].label = "Tên đăng nhập"
        self.fields["username"].widget.attrs.update({
            "placeholder": "Nhập tên đăng nhập nhân viên",
            "autocomplete": "username",
        })

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)

        if user.role == User.Role.PATIENT:
            raise ValidationError(
                "Đây là cổng dành cho nhân viên. "
                "Vui lòng sử dụng cổng đăng nhập khách hàng."
            )

        # Chặn đăng nhập nếu nhân viên đã nghỉ việc.
        if (
            user.employee_id
            and user.employee.status == "terminated"
        ):
            raise ValidationError(
                "Nhân viên đã nghỉ việc nên không thể đăng nhập."
            )
