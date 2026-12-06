from django.shortcuts import render
from django.http import HttpResponse

# ==============================================================================
# KHUNG CHUẨN BỊ CÁC CHỨC NĂNG N3 (EXM-01, EXM-02, EXM-03, EXM-04, EXM-06)
# Chờ thống nhất & mở khóa model Examination, ExaminationService để nối ORM.
# ==============================================================================


def examination_queue(request):
    """
    EXM-01 (Màn hình hàng đợi):
    - Hiển thị danh sách lịch hẹn hợp lệ trong ngày chờ check-in (từ Appointment của N1).
    - Hiển thị danh sách bệnh nhân đã check-in sắp xếp theo queue_number (WAITING, IN_PROGRESS).
    """
    return HttpResponse("EXM-01: Danh sách hàng đợi tiếp nhận khám (Đang chờ model)")


def checkin_appointment(request, appointment_id):
    """
    EXM-01 (Thao tác tiếp nhận ca khám):
    - Kiểm tra appointment hợp lệ (đúng ngày khám, trạng thái cho phép check-in, chưa có Examination).
    - Cấp số thứ tự queue_number tiếp theo trong ngày.
    - Tạo bản ghi Examination (status=WAITING, checked_in_at=now) và đồng bộ trạng thái Appointment.
    """
    return HttpResponse(f"EXM-01: Check-in lịch hẹn #{appointment_id}")


def examination_detail(request, pk):
    """
    EXM-02 & EXM-04 (Ghi nhận kết quả khám & Cập nhật hồ sơ khám):
    - Khi bác sĩ bắt đầu mở khám lần đầu: cập nhật status=IN_PROGRESS, started_at=now.
    - Cho phép nhập/cập nhật: chief_complaint, clinical_findings, diagnosis, treatment_plan, notes.
    - Chặn chỉnh sửa nếu phiếu khám đã COMPLETED hoặc CANCELLED.
    """
    return HttpResponse(f"EXM-02 & EXM-04: Phiếu khám #{pk}")


def add_examination_service(request, pk):
    """
    EXM-03 (Ghi nhận dịch vụ điều trị):
    - Chọn dịch vụ từ danh mục clinic.Service (của N5) và nhập số lượng, vị trí răng.
    - Tự động chụp đơn giá hiện hành (service.price) lưu vào ExaminationService.unit_price
      để N4 (billing) xuất hóa đơn chính xác.
    """
    return HttpResponse(f"EXM-03: Thêm dịch vụ cho phiếu khám #{pk}")


def remove_examination_service(request, pk, item_id):
    """
    EXM-03 (Xóa dịch vụ nhập nhầm khi phiếu khám chưa hoàn tất).
    """
    return HttpResponse(f"EXM-03: Xóa dịch vụ #{item_id} khỏi phiếu khám #{pk}")


def complete_examination(request, pk):
    """
    EXM-06 (Hoàn tất lượt khám):
    - Kiểm tra điều kiện: đã có chẩn đoán (diagnosis) và ít nhất 1 dịch vụ (hoặc xác nhận khám không phát sinh phí).
    - Cập nhật status=COMPLETED, completed_at=now.
    - Đồng bộ trạng thái Appointment sang COMPLETED và mở quyền lập hóa đơn cho N4.
    """
    return HttpResponse(f"EXM-06: Hoàn tất lượt khám #{pk}")