from django.urls import path
from . import views

app_name = "billing"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("index/", views.dashboard, name="index"),
    path("invoices/", views.invoice_list, name="invoice_list"),
    path("invoices/create/<int:examination_id>/", views.invoice_create, name="invoice_create"),
    path("invoices/<int:pk>/", views.invoice_detail, name="invoice_detail"),
    path("invoices/<int:pk>/print/", views.invoice_print, name="invoice_print"),
]