
from django.contrib.auth import views as auth_views
from django.urls import path

from . import views
from .forms import PatientLoginForm, StaffLoginForm

app_name = "accounts"

urlpatterns = [
    path(
        "register/",
        views.register,
        name="register",
    ),

    path(
        "login/",
        auth_views.LoginView.as_view(
            template_name="registration/login.html",
            authentication_form=PatientLoginForm,
            redirect_authenticated_user=True,
        ),
        name="login",
    ),

    path(
        "staff-login/",
        auth_views.LoginView.as_view(
            template_name="registration/staff_login.html",
            authentication_form=StaffLoginForm,
            redirect_authenticated_user=True,
        ),
        name="staff_login",
    ),

    path(
        "logout/",
        auth_views.LogoutView.as_view(),
        name="logout",
    ),

    path(
        "password-change/",
        views.AccountPasswordChangeView.as_view(),
        name="password_change",
    ),

    path(
        "password-change/done/",
        views.AccountPasswordChangeDoneView.as_view(),
        name="password_change_done",
    ),
]
