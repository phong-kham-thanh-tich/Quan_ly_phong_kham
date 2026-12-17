from django.urls import path
from . import views

app_name = "core"
urlpatterns = [
    path("", views.home, name="home"),
    path(
        "dashboard/manager/",
        views.manager_dashboard,
        name="manager_dashboard",
    ),
    path(
        "dashboard/receptionist/",
        views.receptionist_dashboard,
        name="receptionist_dashboard",
    ),
]
