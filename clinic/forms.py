from django import forms
from .models import Employee, Service, WorkSchedule

class ServiceForm(forms.ModelForm):
    """Form thêm và chỉnh sửa dịch vụ nha khoa."""

    class Meta:
        model = Service
        fields = [
            "code",
            "name",
            "description",
            "duration_minutes",
            "price",
            "status",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
        }

class EmployeeForm(forms.ModelForm):
    """Form thêm, chỉnh sửa hồ sơ, chức vụ và trạng thái làm việc của nhân viên."""

    class Meta:
        model = Employee
        fields = [
            "code",
            "full_name",
            "dob",
            "gender",
            "phone",
            "email",
            "address",
            "hire_date",
            "job_title",
            "specialty",
            "license_no",
            "status",
            "photo",
        ]
        widgets = {
            "dob": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "hire_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "address": forms.Textarea(attrs={"rows": 2}),
        }

class WorkScheduleForm(forms.ModelForm):
    """Form lập và chỉnh sửa lịch làm việc của nhân viên."""

    class Meta:
        model = WorkSchedule
        fields = [
            "employee",
            "work_date",
            "shift",
            "start_time",
            "end_time",
            "status",
        ]
        widgets = {
            "work_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "start_time": forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
            "end_time": forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
        }