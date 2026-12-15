# Hướng dẫn tích hợp N2 – Tài khoản và hồ sơ bệnh nhân

> **Dự án:** Quản lý phòng khám nha khoa Thành Tích  
> **Nhánh tham chiếu:** `feature/n2-auth-patients`  
> **Commit tham chiếu:** `2178333` – `feat(n2): complete patient accounts and portal UI`  
> **Mục đích:** Giúp N1, N3, N4 và N5 sử dụng thống nhất dữ liệu tài khoản, hồ sơ bệnh nhân và nhân viên khi tích hợp các module.

---

## 1. Nguyên tắc tích hợp

1. Chỉ có **một model tài khoản dùng chung** là `accounts.User`.
2. Chỉ có **một model hồ sơ bệnh nhân** là `patients.Patient`. Không tạo Patient riêng trong `appointments`, `examinations` hoặc `billing`.
3. Tài khoản bệnh nhân liên kết với hồ sơ bệnh nhân thông qua `patients.PatientAccountLink`; không liên kết trực tiếp bằng cách thêm FK vào `Patient`.
4. Tài khoản nhân viên liên kết với hồ sơ nhân viên qua `User.employee`. Model `Employee` hiện không có trường `user`.
5. Không tự động ghép tài khoản với hồ sơ chỉ vì trùng số điện thoại. Phải có bản ghi liên kết `PatientAccountLink` hợp lệ.
6. Không xóa hồ sơ bệnh nhân, hồ sơ nhân viên, lịch hẹn, lần khám hoặc hóa đơn đã phát sinh để thay thế cho việc đổi trạng thái. Giữ lịch sử theo quy tắc nghiệp vụ của từng module.
7. Không tự ý đổi tên trường, role, trạng thái hoặc ràng buộc trong model N2/N5. Nếu cần thay đổi, trao đổi với người phụ trách module trước và cập nhật migration đồng bộ.

## 2. Model `accounts.User`

Model: `accounts.models.User`  
Bảng dữ liệu: `users`  
Cấu hình dự án: `AUTH_USER_MODEL = "accounts.User"`.

### 2.1. Các vai trò hiện có

| Giá trị lưu trong DB | Ý nghĩa |
|---|---|
| `patient` | Bệnh nhân |
| `receptionist` | Lễ tân |
| `cashier` | Thu ngân |
| `doctor` | Bác sĩ |
| `manager` | Quản lý |
| `admin` | Quản trị hệ thống |

**Lưu ý về phụ tá/y tá:** `clinic.Employee.JobTitle` có `assistant_nurse`, nhưng `accounts.User.Role` hiện chưa có role tương ứng. Không tự gán phụ tá/y tá thành role lễ tân hoặc role khác. Cần thống nhất với N2/N5 trước khi tạo tài khoản cho chức danh này.

### 2.2. Trường cần biết

| Trường | Ý nghĩa / quy tắc |
|---|---|
| `login_id` | Định danh đăng nhập. Bệnh nhân dùng số điện thoại 10 chữ số bắt đầu bằng `0`; nhân viên dùng username chữ thường theo mẫu `[a-z0-9._-]+`. |
| `role` | Một trong sáu vai trò ở bảng trên. |
| `status` | `active` hoặc `locked`. |
| `is_active` | Cờ Django dùng để xác thực; `User.save()` đồng bộ theo `status`. |
| `employee` | FK tới `clinic.Employee`; bắt buộc với role nhân viên, để trống với role `patient`. |
| `must_change_password` | Cờ nghiệp vụ cho biết có yêu cầu đổi mật khẩu hay không. |
| `failed_attempts`, `locked_until` | Các trường theo dõi lần đăng nhập sai và thời điểm khóa tạm thời; không tự xây thêm cơ chế khác nếu chưa thống nhất. |

### 2.3. Quy tắc tài khoản nhân viên

- Mỗi tài khoản nhân viên phải liên kết một `Employee`.
- Một `Employee` tối đa có một tài khoản `User` do ràng buộc unique có điều kiện trên `User.employee`.
- Truy cập tài khoản từ nhân viên bằng `employee.user_accounts` hoặc `employee.user_accounts.first()`; không dùng `employee.user` vì trường đó không tồn tại.
- Giá trị role hiện tương ứng với chức danh chính: `doctor`, `receptionist`, `cashier`, `manager`, `admin`.
- Khi nhân viên chấm dứt làm việc, N5 cập nhật `Employee.status`; N2 phối hợp khóa `User.status`. Model hiện **không tự động** đồng bộ `Employee.status` sang `User.status`.
- Khi khóa tài khoản, cập nhật instance rồi gọi `save()` để `is_active` được đồng bộ:

```python
from accounts.models import User

account = employee.user_accounts.first()
if account:
    account.status = User.Status.LOCKED
    account.save(update_fields=["status"])
```

Không dùng `User.objects.filter(...).update(status="locked")` cho thao tác này: `QuerySet.update()` bỏ qua `User.save()`, do đó không chạy logic đồng bộ `is_active`.

### 2.4. Lấy tài khoản hiện tại

Trong view đã đăng nhập, dùng `request.user`; không truy vấn lại tài khoản bằng số điện thoại hoặc tự suy đoán người dùng từ dữ liệu form.

```python
user = request.user
if user.role == User.Role.PATIENT:
    # Luồng bệnh nhân
    ...
```

## 3. Model `patients.Patient`

Model: `patients.models.Patient`  
Bảng dữ liệu: `patients`.

### 3.1. Các trường nghiệp vụ chính

| Trường | Ý nghĩa |
|---|---|
| `code` | Mã bệnh nhân tự sinh dạng `BN-000001` theo ID. |
| `full_name` | Họ tên bệnh nhân. |
| `dob` | Ngày sinh; phải nhỏ hơn ngày hiện tại. |
| `gender` | Chuỗi tối đa 20 ký tự; hiện chưa khai báo `choices`. Không tự giả định enum cố định. |
| `phone` | Số điện thoại 10 chữ số bắt đầu bằng `0`; không phải trường unique. |
| `email`, `address` | Thông tin liên hệ. |
| `guardian_name`, `guardian_relation`, `guardian_phone` | Thông tin người giám hộ; bắt buộc khi bệnh nhân dưới 18 tuổi theo validation của model/form. |
| `emergency_contact`, `referral_source` | Liên hệ khẩn cấp và nguồn giới thiệu. |
| `medical_alerts` | Lưu ý y tế/dị ứng do bệnh nhân khai báo hoặc được cập nhật. |
| `medical_alerts_status` | `patient_reported` hoặc `doctor_confirmed`. |
| `medical_alerts_confirmed_by` | FK tới User bác sĩ đã xác nhận. |
| `medical_alerts_confirmed_at` | Thời điểm bác sĩ xác nhận. |
| `record_status` | `following` hoặc `not_following`; độc lập với trạng thái tài khoản đăng nhập. |
| `created_by`, `updated_by` | User tạo/cập nhật hồ sơ. |

### 3.2. Mã bệnh nhân và số điện thoại

- Mã bệnh nhân được sinh tự động theo dạng `BN-{id:06d}`.
- `Patient.phone` **không unique**. Có thể có nhiều hồ sơ bệnh nhân cùng số điện thoại, ví dụ thành viên trong gia đình.
- Không dùng `Patient.phone` để tự động gắn hồ sơ vào một tài khoản.
- Tài khoản bệnh nhân đăng ký bằng `login_id` (số điện thoại) là một bản ghi `User`; đó không có nghĩa đã có hồ sơ Patient được liên kết.

### 3.3. Lưu ý y tế

- `medical_alerts_status` có hai giá trị: `patient_reported`, `doctor_confirmed`.
- Khi đã `doctor_confirmed`, dữ liệu cần có `medical_alerts_confirmed_by` và `medical_alerts_confirmed_at`; người xác nhận phải có `User.role == doctor`.
- Khi nội dung lưu ý y tế thay đổi qua view cập nhật hồ sơ hiện tại, trạng thái được đưa về `patient_reported` và xóa thông tin xác nhận cũ để bác sĩ xác nhận lại.
- N3 phụ trách luồng bác sĩ kiểm tra/xác nhận. Lễ tân không được tự xác nhận thay bác sĩ.

**Lưu ý kỹ thuật:** `Patient.save()` hiện không tự gọi `full_clean()`. Khi ghi Patient bằng code nghiệp vụ trực tiếp (không qua `ModelForm`), cần gọi `full_clean()` trước khi `save()` để chạy validation của model.

## 4. Model trung gian `patients.PatientAccountLink`

Model: `patients.models.PatientAccountLink`  
Bảng dữ liệu: `user_patient_profiles`.

Model này là quan hệ giữa tài khoản bệnh nhân và hồ sơ bệnh nhân.

### 4.1. Trường và lựa chọn

| Trường | Giá trị / ý nghĩa |
|---|---|
| `user` | FK tới `accounts.User`; chỉ tài khoản role `patient` được liên kết. |
| `patient` | FK tới `patients.Patient`. |
| `relationship` | `self`, `spouse`, `parent`, `child`, `guardian`, `other`. |
| `status` | `active` hoặc `revoked`. |
| `linked_by` | User thực hiện liên kết; có thể null. |
| `linked_at` | Thời điểm liên kết. |
| `revoked_at` | Thời điểm thu hồi liên kết; được đặt khi chuyển sang `revoked`. |

### 4.2. Ràng buộc liên kết

- Một tài khoản bệnh nhân có thể liên kết với nhiều hồ sơ Patient (ví dụ quản lý hồ sơ của người thân).
- Một hồ sơ Patient chỉ có tối đa **một liên kết đang active** tại một thời điểm.
- Không được tạo trùng cặp `user` + `patient` đang active.
- Liên kết đã thu hồi được giữ lại với `status="revoked"` và `revoked_at`; không xóa lịch sử.
- Không tạo liên kết cho tài khoản có role khác `patient`.
- Không tự ghép liên kết chỉ dựa vào việc số điện thoại tài khoản trùng `Patient.phone`.

**Lưu ý kỹ thuật:** `PatientAccountLink.save()` hiện cập nhật `revoked_at` nhưng không tự gọi `full_clean()`. Hãy dùng form/model validation hoặc chủ động gọi `full_clean()` trong luồng ghi trực tiếp. Các unique constraints ở DB vẫn bảo vệ các trường hợp liên kết active bị trùng.

## 5. Cách lấy hồ sơ bệnh nhân theo tài khoản

Đối với bệnh nhân đã đăng nhập, chỉ lấy các Patient có liên kết active với `request.user`:

```python
from patients.models import Patient, PatientAccountLink

my_patients = Patient.objects.filter(
    account_links__user=request.user,
    account_links__status=PatientAccountLink.Status.ACTIVE,
).distinct()
```

Lấy một hồ sơ bệnh nhân cụ thể theo phạm vi tài khoản hiện tại:

```python
from django.shortcuts import get_object_or_404
from patients.models import Patient, PatientAccountLink

patient = get_object_or_404(
    Patient.objects.filter(
        account_links__user=request.user,
        account_links__status=PatientAccountLink.Status.ACTIVE,
    ),
    pk=patient_id,
)
```

Không viết `Patient.objects.get(phone=request.user.login_id)` để tìm hồ sơ của bệnh nhân. Cách đó không an toàn và không xử lý được trường hợp một số điện thoại có nhiều hồ sơ.

## 6. Quyền truy cập module hồ sơ hiện tại

Theo `patients/views.py` trên nhánh N2:

| Role | Quyền trong module `patients` hiện tại |
|---|---|
| `patient` | Chỉ xem các hồ sơ có `PatientAccountLink` active với chính tài khoản đó; có thể tạo hồ sơ mới và liên kết qua luồng tạo hồ sơ. |
| `receptionist` | Có thể truy cập và quản lý danh sách hồ sơ bệnh nhân. |
| `manager` | Có thể truy cập và quản lý danh sách hồ sơ bệnh nhân. |
| `admin` | Có thể truy cập và quản lý danh sách hồ sơ bệnh nhân. |
| `doctor` | Hiện bị từ chối truy cập trực tiếp module `patients`. N3 cần cung cấp quyền xem thông tin bệnh nhân trong phạm vi lịch hẹn/lần khám được phân công. |
| `cashier` | Hiện bị từ chối truy cập trực tiếp module `patients`. N4 lấy thông tin bệnh nhân qua luồng hóa đơn/lần khám được phân quyền, không mở toàn bộ module hồ sơ. |

Không chỉ ẩn nút trên giao diện. Các view/API phải kiểm tra role và phạm vi dữ liệu ở phía server.

Các helper `can_access_patient_module()`, `can_manage_patient_records()` và `get_accessible_patients()` hiện nằm trong `patients.views` và được dùng bởi các view của module này. Không import view/helper từ `patients.views` vào module nghiệp vụ khác như một lớp service dùng chung; nếu cần dùng chung, trao đổi N2 để tách service/permission helper đúng vị trí.

## 7. Luồng đăng ký và đăng nhập hiện có

| URL | Chức năng |
|---|---|
| `/accounts/register/` | Đăng ký tài khoản bệnh nhân. |
| `/accounts/login/` | Cổng đăng nhập bệnh nhân; chỉ chấp nhận role `patient`. |
| `/accounts/staff-login/` | Cổng đăng nhập nhân viên; từ chối role `patient`. |
| `/accounts/password-change/` | Đổi mật khẩu cho người dùng đã đăng nhập. |
| `/accounts/password-change/done/` | Trang thông báo đổi mật khẩu thành công. |
| `/accounts/logout/` | Đăng xuất bằng POST. |

Khi đăng ký:

1. Tạo `User` với `role=patient` và `login_id` là số điện thoại.
2. Tự đăng nhập tài khoản vừa tạo.
3. Chuyển đến trang tạo hồ sơ `patients:create`.
4. Khi bệnh nhân gửi form tạo Patient, hệ thống tạo `PatientAccountLink` với quan hệ người dùng đã chọn.

Đăng ký tài khoản và tạo hồ sơ Patient là hai bước riêng. Không xem tài khoản mới đăng ký là đã có Patient nếu chưa tạo liên kết.

## 8. Quy tắc phối hợp Employee – User với N5

Quan hệ hiện tại nằm ở phía `User`:

```python
# User có FK employee -> clinic.Employee
employee = user.employee

# Từ Employee lấy các tài khoản liên kết
accounts = employee.user_accounts.all()
```

Không dùng:

```python
employee.user  # Không có trường này trong model Employee hiện tại.
```

`Employee.status` và `User.status` là hai trạng thái riêng:

- `Employee.status`: `working`, `temporary_leave`, `terminated`.
- `User.status`: `active`, `locked`.

Việc đổi trạng thái Employee không tự động đổi trạng thái User. Khi chấm dứt làm việc, N5 cập nhật Employee và phối hợp N2 khóa tài khoản tương ứng. Chính sách đối với `temporary_leave` cần nhóm thống nhất; không tự suy diễn rằng mọi trường hợp tạm nghỉ đều phải khóa tài khoản.

## 9. Điểm tích hợp N1, N3, N4 cần thống nhất trước khi code

Tại commit tham chiếu `2178333`, hai file:

- `appointments/models.py`
- `examinations/models.py`

vẫn là khung placeholder, chưa có model nghiệp vụ chính thức. Vì vậy, các thuộc tính như `Appointment.patient`, `Examination.appointment` **chưa phải trường đã được xác nhận trong code của commit này**.

Hướng tích hợp đã thống nhất ở mức nghiệp vụ:

1. **N1:** lịch hẹn cần tham chiếu đến hồ sơ `Patient` của N2; không tạo bảng bệnh nhân thứ hai.
2. **N3:** phiếu khám cần liên kết với lịch hẹn tương ứng và lấy bệnh nhân từ quan hệ đó sau khi hai nhóm thống nhất tên trường/model.
3. **N4:** luồng hóa đơn chỉ dùng dữ liệu lần khám đã hoàn thành; quan hệ bệnh nhân dự kiến đi theo chuỗi lần khám → lịch hẹn → Patient theo quyết định nghiệp vụ nhóm đã thống nhất.
4. **N5:** khi quản lý Employee/Service/WorkSchedule, sử dụng các model `clinic` hiện có; không tạo bản sao model trong module khác.

Trước khi N1/N3 thêm migration, cần thống nhất bằng trao đổi PR:

- Tên model và tên FK chính xác.
- Trạng thái lịch hẹn, trạng thái check-in, trạng thái Examination.
- Quy tắc hủy lịch và lịch sử.
- Cách chọn bác sĩ/dịch vụ/khung giờ từ Employee, Service, WorkSchedule.
- Quyền truy cập dữ liệu bệnh nhân của bác sĩ và thu ngân trong đúng phạm vi nghiệp vụ.

Không copy code ví dụ sử dụng `appointment.patient` hoặc `examination.appointment.patient` cho đến khi trường tương ứng được tạo và merge.

## 10. Tham chiếu Service, Employee và WorkSchedule của N5

Các model đã có trong `clinic.models`:

- `Employee`: `code`, `full_name`, `dob`, `gender`, `phone`, `email`, `address`, `hire_date`, `job_title`, `specialty`, `license_no`, `status`, `photo`.
- `Service`: `code`, `name`, `description`, `duration_minutes`, `price`, `status`.
- `WorkSchedule`: `employee`, `work_date`, `shift`, `start_time`, `end_time`, `status`.

Ví dụ lấy dịch vụ đang hoạt động:

```python
from clinic.models import Service

active_services = Service.objects.filter(
    status=Service.Status.ACTIVE
)
```

Ví dụ lấy bác sĩ đang làm việc:

```python
from clinic.models import Employee

doctors = Employee.objects.filter(
    job_title=Employee.JobTitle.DOCTOR,
    status=Employee.Status.WORKING,
)
```

Ví dụ lấy lịch làm việc đã xếp của một nhân viên trong ngày:

```python
from clinic.models import WorkSchedule

schedules = WorkSchedule.objects.filter(
    employee=employee,
    work_date=work_date,
    status=WorkSchedule.Status.SCHEDULED,
)
```

`WorkSchedule.save()` gọi `full_clean()`, trong đó kiểm tra giờ kết thúc lớn hơn giờ bắt đầu và phát hiện lịch chồng lấn cùng nhân viên/ngày (bỏ qua lịch đã hủy). Không bỏ qua validation này khi tạo/cập nhật lịch.

## 11. Quy trình Git và kiểm thử khi tích hợp

- Mỗi thành viên tiếp tục làm trên branch feature riêng; không code trực tiếp lên `main`.
- Sau khi PR N2 được review và merge, mỗi thành viên fetch `origin/main`, rồi merge `origin/main` vào branch feature của mình.
- Không force push, không xóa/revert code người khác khi chưa trao đổi.
- Nếu cần thay đổi model N2/N5, tạo PR và thông báo các module phụ thuộc trước khi merge.

Trước khi tạo PR, chạy:

```powershell
python manage.py check
python manage.py test
python manage.py makemigrations --check --dry-run
git diff --check
```

Nếu có thay đổi model:

```powershell
python manage.py makemigrations
python manage.py migrate
python manage.py makemigrations --check --dry-run
```

Trong PR, ghi rõ model/field thay đổi, migration phụ thuộc, module bị ảnh hưởng và kết quả kiểm thử.

## 12. Checklist cho từng thành viên

### N1 – Appointments

- [ ] Dùng `patients.Patient` làm hồ sơ bệnh nhân tham chiếu.
- [ ] Không tạo model Patient mới.
- [ ] Thống nhất FK và tên trường với N2/N3 trước migration.
- [ ] Kiểm tra bệnh nhân chỉ xem lịch hẹn thuộc các Patient được liên kết.
- [ ] Dùng `Service` và `WorkSchedule` của N5 theo trạng thái hợp lệ.

### N3 – Reception / Examinations

- [ ] Lấy thông tin Patient từ lịch hẹn, không sao chép hồ sơ bệnh nhân.
- [ ] Kiểm tra quyền bác sĩ theo lịch/phiếu khám được phân công.
- [ ] Chỉ bác sĩ được xác nhận lưu ý y tế.
- [ ] Khi lưu ý y tế thay đổi, yêu cầu xác nhận lại.
- [ ] Thống nhất trạng thái Examination với N4 trước khi hoàn thiện luồng hóa đơn.

### N4 – Billing / Reports

- [ ] Lấy Patient theo quan hệ lần khám/lịch hẹn đã thống nhất.
- [ ] Không tạo Patient hoặc Employee trùng.
- [ ] Thu ngân chỉ xem dữ liệu trong phạm vi hóa đơn được phân quyền.
- [ ] Chỉ lập hóa đơn khi Examination hoàn thành theo quy tắc nhóm.
- [ ] Giữ lịch sử hóa đơn/thanh toán, không xóa dữ liệu đã phát sinh.

### N5 – Clinic / Deployment

- [ ] Dùng Employee, Service, WorkSchedule hiện có.
- [ ] Không dùng `employee.user`; truy cập qua `employee.user_accounts`.
- [ ] Khi nhân viên chấm dứt làm việc, phối hợp N2 khóa User liên kết.
- [ ] Kiểm tra biến môi trường, database, migrations, static files và bảo mật trước deploy.

---

## 13. Nguồn code đối chiếu

Tài liệu được đối chiếu theo các file trên nhánh `feature/n2-auth-patients` tại commit tham chiếu `2178333`:

- `accounts/models.py`
- `accounts/managers.py`
- `accounts/forms.py`
- `accounts/urls.py`
- `patients/models.py`
- `patients/forms.py`
- `patients/urls.py`
- `patients/views.py`
- `clinic/models.py`
- `appointments/models.py`
- `examinations/models.py`
- `config/settings.py`

Khi PR thay đổi model/permissions hoặc sau khi N1/N3 merge model nghiệp vụ, cần cập nhật tài liệu này theo code mới nhất. Tài liệu này mô tả trạng thái code tham chiếu và các hợp đồng phối hợp; không thay thế quyết định nghiệp vụ hoặc review PR của nhóm.
