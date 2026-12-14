import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
    ]

    operations = [
        migrations.CreateModel(
            name='Employee',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                ('code', models.CharField(max_length=30, unique=True, verbose_name='Mã nhân viên')),
                ('full_name', models.CharField(max_length=255, verbose_name='Họ và tên')),
                ('dob', models.DateField(verbose_name='Ngày sinh')),
                ('gender', models.CharField(choices=[('male', 'Nam'), ('female', 'Nữ'), ('other', 'Khác')], max_length=10, verbose_name='Giới tính')),
                ('phone', models.CharField(max_length=20, verbose_name='Số điện thoại')),
                ('email', models.EmailField(max_length=254, verbose_name='Email')),
                ('address', models.TextField(verbose_name='Địa chỉ')),
                ('hire_date', models.DateField(verbose_name='Ngày vào làm')),
                ('job_title', models.CharField(choices=[('doctor', 'Bác sĩ'), ('receptionist', 'Lễ tân'), ('cashier', 'Thu ngân'), ('manager', 'Quản lý'), ('admin', 'Quản trị hệ thống'), ('assistant_nurse', 'Phụ tá / Y tá')], max_length=30, verbose_name='Chức danh')),
                ('specialty', models.CharField(blank=True, max_length=150, verbose_name='Chuyên môn')),
                ('license_no', models.CharField(blank=True, max_length=100, verbose_name='Số giấy phép hành nghề')),
                ('status', models.CharField(choices=[('working', 'Đang làm việc'), ('temporary_leave', 'Tạm nghỉ'), ('terminated', 'Đã nghỉ việc')], default='working', max_length=20, verbose_name='Trạng thái làm việc')),
                ('photo', models.ImageField(blank=True, null=True, upload_to='employees/', verbose_name='Ảnh nhân viên')),
            ],
            options={
                'verbose_name': 'Nhân viên',
                'verbose_name_plural': 'Danh sách nhân viên',
                'db_table': 'employees',
                'ordering': ['code'],
            },
        ),
        migrations.CreateModel(
            name='Service',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('code', models.CharField(max_length=20, unique=True, verbose_name='Mã dịch vụ')),
                ('name', models.CharField(max_length=255, verbose_name='Tên dịch vụ')),
                ('description', models.TextField(blank=True, null=True, verbose_name='Mô tả')),
                ('duration_minutes', models.PositiveIntegerField(default=30, verbose_name='Thời lượng dự kiến')),
                ('price', models.DecimalField(decimal_places=0, max_digits=12, verbose_name='Đơn giá')),
                ('status', models.CharField(choices=[('ACTIVE', 'Đang sử dụng'), ('INACTIVE', 'Ngừng sử dụng')], default='ACTIVE', max_length=20, verbose_name='Trạng thái')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Thời điểm tạo')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='Thời điểm cập nhật')),
            ],
            options={
                'verbose_name': 'Dịch vụ',
                'verbose_name_plural': 'Danh mục dịch vụ',
                'db_table': 'services',
                'ordering': ['code'],
                'constraints': [models.CheckConstraint(condition=models.Q(('price__gte', 0)), name='service_price_gte_0'), models.CheckConstraint(condition=models.Q(('duration_minutes__gt', 0)), name='service_duration_minutes_gt_0')],
            },
        ),
        migrations.CreateModel(
            name='WorkSchedule',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('work_date', models.DateField(verbose_name='Ngày làm')),
                ('shift', models.CharField(max_length=50, verbose_name='Ca làm')),
                ('start_time', models.TimeField(verbose_name='Giờ bắt đầu')),
                ('end_time', models.TimeField(verbose_name='Giờ kết thúc')),
                ('status', models.CharField(choices=[('SCHEDULED', 'Đã xếp lịch'), ('CANCELLED', 'Đã hủy'), ('COMPLETED', 'Hoàn thành')], default='SCHEDULED', max_length=20, verbose_name='Trạng thái lịch làm việc')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Thời điểm tạo')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='Thời điểm cập nhật')),
                ('employee', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='work_schedules', to='clinic.employee', verbose_name='Nhân viên')),
            ],
            options={
                'verbose_name': 'Lịch làm việc',
                'verbose_name_plural': 'Lịch làm việc',
                'db_table': 'work_schedules',
                'ordering': ['-work_date', 'start_time', 'employee'],
                'indexes': [models.Index(fields=['employee', 'work_date', 'status'], name='work_schedu_employe_72e050_idx')],
                'constraints': [models.CheckConstraint(condition=models.Q(('end_time__gt', models.F('start_time'))), name='work_schedule_end_time_gt_start_time')],
            },
        ),
    ]
