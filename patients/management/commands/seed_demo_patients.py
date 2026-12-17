
from datetime import date

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User
from patients.models import Patient, PatientAccountLink


DEMO_LOGIN_ID = "0900000001"
DEMO_PASSWORD = "DemoPatient@2026"
DEMO_PATIENT_CODE = "BN-DEMO-001"


class Command(BaseCommand):
    help = "Tạo tài khoản và hồ sơ bệnh nhân demo trên môi trường local."

    @transaction.atomic
    def handle(self, *args, **options):
        # Chỉ cho phép chạy ở môi trường DEBUG.
        if not settings.DEBUG:
            raise CommandError(
                "Command demo chỉ được chạy khi DEBUG=True. "
                "Không sử dụng trên production."
            )

        user, user_created = self.get_or_create_demo_user()
        patient, patient_created = self.get_or_create_demo_patient()

        link = PatientAccountLink.objects.filter(
            patient=patient,
            status=PatientAccountLink.Status.ACTIVE,
        ).first()

        if link and link.user_id != user.pk:
            raise CommandError(
                "Hồ sơ demo đang được liên kết với tài khoản khác. "
                "Không tự ý thay đổi liên kết hiện có."
            )

        link_created = False

        if link is None:
            PatientAccountLink.objects.create(
                user=user,
                patient=patient,
                relationship=PatientAccountLink.Relationship.SELF,
                status=PatientAccountLink.Status.ACTIVE,
            )
            link_created = True

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(
            "Hoàn tất chuẩn bị dữ liệu bệnh nhân demo!"
        ))

        self.stdout.write(
            f"User: {'Tạo mới' if user_created else 'Giữ nguyên'} "
            f"- {user.login_id}"
        )
        self.stdout.write(
            f"Patient: {'Tạo mới' if patient_created else 'Giữ nguyên'} "
            f"- {patient.code}"
        )
        self.stdout.write(
            f"PatientAccountLink: "
            f"{'Tạo mới' if link_created else 'Đã tồn tại'}"
        )

        self.stdout.write("")
        self.stdout.write(
            self.style.WARNING(
                "Tài khoản demo chỉ dùng trên local. "
                "Không sử dụng mật khẩu này trên production."
            )
        )
        if user_created:
            self.stdout.write(f"Login ID: {DEMO_LOGIN_ID}")
            self.stdout.write(f"Password khởi tạo: {DEMO_PASSWORD}")
        else:
            self.stdout.write(
                "Tài khoản đã tồn tại. Mật khẩu hiện tại được giữ nguyên."
            )

    def get_or_create_demo_user(self):
        user = User.objects.filter(
            login_id=DEMO_LOGIN_ID
        ).first()

        if user:
            if (
                user.role != User.Role.PATIENT
                or user.employee_id is not None
            ):
                raise CommandError(
                    "Login ID demo đã được sử dụng cho tài khoản "
                    "không phải bệnh nhân. Không ghi đè."
                )

            if (
                user.status != User.Status.ACTIVE
                or not user.is_active
            ):
                raise CommandError(
                    "Tài khoản demo đã tồn tại nhưng đang bị khóa. "
                    "Command không tự mở khóa tài khoản."
                )

            return user, False

        user = User.objects.create_user(
            login_id=DEMO_LOGIN_ID,
            password=DEMO_PASSWORD,
            role=User.Role.PATIENT,
            first_name="Minh",
            last_name="Anh",
            email="patient.demo@example.com",
        )

        return user, True

    def get_or_create_demo_patient(self):
        patient = Patient.objects.filter(
            code=DEMO_PATIENT_CODE
        ).first()

        if patient:
            if patient.phone != DEMO_LOGIN_ID:
                raise CommandError(
                    "Mã bệnh nhân demo đã thuộc hồ sơ khác. "
                    "Không ghi đè dữ liệu."
                )

            return patient, False

        patient = Patient.objects.create(
            code=DEMO_PATIENT_CODE,
            full_name="Nguyễn Minh Anh",
            dob=date(1995, 5, 20),
            gender="female",
            phone=DEMO_LOGIN_ID,
            email="patient.demo@example.com",
            address="Đà Nẵng",
        )

        return patient, True
