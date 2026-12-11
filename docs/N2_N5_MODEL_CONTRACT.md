# Hợp đồng model N2–N5 (04/12/2026)

## Quyết định đã chốt

- Dùng một custom model `accounts.User` cho toàn bộ tài khoản.
- Sáu role: `patient`, `receptionist`, `cashier`, `doctor`, `manager`, `admin`.
- Tài khoản nhân viên bắt buộc liên kết một `clinic.Employee`; tài khoản bệnh nhân không liên kết Employee.
- Khóa ngoại Employee nằm ở phía User (`User.employee`, cột DB `employee_id`). Dùng `ForeignKey` cộng `UniqueConstraint`, không đặt `OneToOneField` ở Employee.
- Một User patient có thể liên kết nhiều Patient qua bảng `user_patient_profiles`.
- Trong P1, mỗi Patient chỉ có tối đa một liên kết đang hoạt động với một User.
- Không tự động liên kết hồ sơ chỉ vì trùng số điện thoại.
- Nhân viên nghỉ việc: N5 cập nhật Employee; logic tích hợp sẽ khóa User tương ứng.

## Hợp đồng N5 cần đáp ứng

Trong `clinic/models.py`, N5 cần định nghĩa model `Employee` trước khi chạy `makemigrations`, tối thiểu có các trường:

- `code` (unique),
- `full_name`,
- `dob`, `gender`, `phone`, `email`, `address`, `hire_date`,
- `job_title`, `specialty`, `license_no`, `status`, `photo`.

Danh mục chức danh phải phân biệt rõ các loại sau (N5 có thể dùng mã nội bộ khác nhưng phải có ánh xạ):

| Chức danh | Role đăng nhập |
|---|---|
| Bác sĩ | `doctor` |
| Lễ tân | `receptionist` |
| Thu ngân | `cashier` |
| Quản lý | `manager` |
| Quản trị hệ thống | `admin` |
| Phụ tá / Y tá | Không có tài khoản trong P1 |

Model Employee không thêm `user_id`; liên kết được đặt tại `User.employee`.

## Trước migration đầu tiên

1. Merge/checkout code có `clinic.Employee`.
2. Thêm `AUTH_USER_MODEL = "accounts.User"` trong `config/settings.py`.
3. Chạy `python manage.py check`.
4. Chạy `python manage.py makemigrations clinic accounts patients`.
5. Kiểm tra thứ tự phụ thuộc migration rồi mới `python manage.py migrate`.

Không tạo migration với User mặc định của Django trước khi cấu hình custom user.

## Ghi chú

`UserManager.create_superuser()` trong gói này yêu cầu truyền `employee` hoặc `employee_id`, đúng với quyết định Admin phải có Employee. Lệnh khởi tạo Admin đầu tiên cần được bổ sung sau khi model Employee của N5 hoàn tất; hiện không nên chạy `createsuperuser` theo cách mặc định.
