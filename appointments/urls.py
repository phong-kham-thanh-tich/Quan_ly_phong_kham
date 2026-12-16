from django.urls import path
from . import views

app_name = "appointments"
urlpatterns = [
	path("", views.index, name="index"),
	path("book/", views.create, name="create"),
	path("mine/", views.mine, name="mine"),
	path("manage/", views.staff_list, name="staff_list"),
	path("<int:pk>/", views.detail, name="detail"),
]
