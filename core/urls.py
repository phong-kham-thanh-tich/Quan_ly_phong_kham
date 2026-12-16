from django.urls import path
from . import views

app_name = "core"
urlpatterns = [
    path("", views.home, name="home"),
    path(
        "dashboard/receptionist/",
        views.receptionist_dashboard,
        name="receptionist_dashboard",
    ),
]
