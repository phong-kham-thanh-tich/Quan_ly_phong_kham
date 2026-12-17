from django.urls import path
from . import views

app_name = "examinations"

urlpatterns = [
    # EXM-01 & EXM-03: Hàng đợi khám bệnh trong ngày & Check-in
    path("", views.queue_view, name="queue"),
    path("queue/", views.queue_view, name="index"),
    path("checkin/<int:appointment_id>/", views.checkin_view, name="checkin"),

    # EXM-02, EXM-04, EXM-05: Chi tiết phiếu khám, cập nhật lâm sàng & chỉ định dịch vụ
    path("<int:pk>/", views.examination_detail, name="detail"),
    path("<int:pk>/services/add/", views.add_service_view, name="add_service"),
    path("<int:pk>/services/<int:item_id>/remove/", views.remove_service_view, name="remove_service"),

    # EXM-06: Hoàn tất phiếu khám
    path("<int:pk>/complete/", views.complete_examination_view, name="complete"),
]