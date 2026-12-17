from urllib.parse import urlsplit

from django.contrib import messages
from django.contrib.auth import login
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render

from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import LoginRequiredMixin
from django.urls import reverse, reverse_lazy
from .forms import PatientRegistrationForm, StaffLoginForm
from .models import User


def register(request):
    """Đăng ký tài khoản bệnh nhân."""

    if request.user.is_authenticated:
        return redirect("core:home")

    if request.method == "POST":
        form = PatientRegistrationForm(request.POST)

        if form.is_valid():
            try:
                with transaction.atomic():
                    user = form.save()

            except IntegrityError:
                form.add_error(
                    "login_id",
                    "Số điện thoại này đã được đăng ký."
                )

            else:
                login(request, user)

                messages.success(
                    request,
                    "Đăng ký tài khoản thành công. "
                    "Hãy hoàn thiện hồ sơ bệnh nhân."
                )

                return redirect("patients:create")

    else:
        form = PatientRegistrationForm()

    return render(
        request,
        "accounts/register.html",
        {"form": form},
    )


class StaffLoginView(auth_views.LoginView):
    """Route staff by role while honoring safe, non-home ``next`` URLs."""

    template_name = "registration/staff_login.html"
    authentication_form = StaffLoginForm
    redirect_authenticated_user = True

    def get_success_url(self):
        redirect_url = self.get_redirect_url()
        home_paths = {
            urlsplit("/").path,
            urlsplit(reverse("core:home")).path,
        }
        if redirect_url and urlsplit(redirect_url).path not in home_paths:
            return redirect_url

        if self.request.user.role == User.Role.RECEPTIONIST:
            return reverse("core:receptionist_dashboard")

        if self.request.user.role == User.Role.DOCTOR:
            return reverse("examinations:queue")

        if self.request.user.role == User.Role.CASHIER:
            return reverse("billing:dashboard")

        if self.request.user.role in (User.Role.MANAGER, User.Role.ADMIN):
            return reverse("core:manager_dashboard")

        return super().get_success_url()


class AccountPasswordChangeView(
    LoginRequiredMixin,
    auth_views.PasswordChangeView
):
    """Đổi mật khẩu cho tài khoản bệnh nhân và nhân viên."""

    template_name = "accounts/password_change.html"

    success_url = reverse_lazy(
        "accounts:password_change_done"
    )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        if self.request.user.role == User.Role.PATIENT:
            context["base_template"] = "public_base.html"
        else:
            context["base_template"] = "base.html"

        return context


class AccountPasswordChangeDoneView(
    LoginRequiredMixin,
    auth_views.PasswordChangeDoneView
):
    """Thông báo đổi mật khẩu thành công."""

    template_name = "accounts/password_change_done.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        if self.request.user.role == User.Role.PATIENT:
            context["base_template"] = "public_base.html"
        else:
            context["base_template"] = "base.html"

        return context
