from django.urls import path
from . import views

app_name = "examinations"

urlpatterns = [
    # EXM-01: Danh sách chờ & Tiếp nhận (Check-in) ca khám
    path("queue/", views.examination_queue, name="queue"),
    path("checkin/<int:appointment_id>/", views.checkin_appointment, name="checkin"),

    # EXM-02 & EXM-04: Ghi nhận kết quả khám & Cập nhật hồ sơ khám
    path("<int:pk>/", views.examination_detail, name="detail"),

    # EXM-03: Ghi nhận dịch vụ điều trị đã thực hiện
    path("<int:pk>/services/add/", views.add_examination_service, name="add_service"),
    path("<int:pk>/services/<int:item_id>/remove/", views.remove_examination_service, name="remove_service"),

    # EXM-06: Hoàn tất lượt khám
    path("<int:pk>/complete/", views.complete_examination, name="complete"),
]