from django.urls import path

from . import views

app_name = "patients"

urlpatterns = [
    path("portal/", views.portal, name="portal"),
    path("", views.index, name="index"),
    path("them/", views.create, name="create"),
    path("<int:patient_id>/", views.detail, name="detail"),
    path("<int:patient_id>/sua/", views.update, name="update"),
    path(
        "<int:patient_id>/lien-ket/",
        views.link_account,
        name="link_account",
    ),
]
