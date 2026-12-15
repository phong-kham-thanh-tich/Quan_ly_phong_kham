from django import forms

from accounts.models import User
from .models import Patient, PatientAccountLink


class PatientForm(forms.ModelForm):
    """Form tạo và cập nhật hồ sơ bệnh nhân."""

    relationship = forms.ChoiceField(
        label="Quan hệ với tài khoản",
        choices=PatientAccountLink.Relationship.choices,
        required=False,
    )

    class Meta:
        model = Patient
        fields = [
            "full_name",
            "dob",
            "gender",
            "phone",
            "email",
            "address",
            "guardian_name",
            "guardian_relation",
            "guardian_phone",
            "emergency_contact",
            "referral_source",
            "medical_alerts",
        ]

        labels = {
            "full_name": "Họ và tên",
            "dob": "Ngày sinh",
            "gender": "Giới tính",
            "phone": "Số điện thoại",
            "email": "Email",
            "address": "Địa chỉ",
            "guardian_name": "Họ tên người giám hộ",
            "guardian_relation": "Quan hệ với người giám hộ",
            "guardian_phone": "Số điện thoại người giám hộ",
            "emergency_contact": "Thông tin liên hệ khẩn cấp",
            "referral_source": "Nguồn giới thiệu",
            "medical_alerts": "Lưu ý y tế / Dị ứng",
        }

        widgets = {
           "dob": forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date"},),
            "medical_alerts": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, for_patient_account=False, **kwargs):
        super().__init__(*args, **kwargs)

        if for_patient_account:
            self.fields["relationship"].required = True
        else:
            self.fields.pop("relationship", None)


class PatientAccountLinkForm(forms.ModelForm):
    """Form để nhân viên liên kết tài khoản với hồ sơ bệnh nhân."""

    class Meta:
        model = PatientAccountLink
        fields = ["user", "relationship"]

        labels = {
            "user": "Tài khoản bệnh nhân",
            "relationship": "Quan hệ với bệnh nhân",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["user"].queryset = User.objects.filter(
            role=User.Role.PATIENT,
            status=User.Status.ACTIVE,
        ).order_by("login_id")