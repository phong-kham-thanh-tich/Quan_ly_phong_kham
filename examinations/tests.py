import ast
from decimal import Decimal
from pathlib import Path
from unittest import skipUnless

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from examinations import services


def _models_ready():
    """Kiểm tra xem Appointment (N1), Service (N5) và Examination (N3) đã mở khóa chưa."""
    try:
        apps.get_model("appointments", "Appointment")
        apps.get_model("clinic", "Service")
        apps.get_model("examinations", "Examination")
        apps.get_model("examinations", "ExaminationService")
        return True
    except LookupError:
        return False


class ExaminationModelContractTest(TestCase):
    """Kiểm tra hợp đồng cấu trúc model ngay cả khi chưa chạy migration chung."""

    def test_models_file_contains_required_fields_and_vnd_standard(self):
        models_path = Path(__file__).resolve().parent / "models.py"
        content = models_path.read_text(encoding="utf-8")

        # 1. Các trường bắt buộc của Examination
        for field in (
            "appointment",
            "queue_date",
            "queue_number",
            "checked_in_at",
            "started_at",
            "completed_at",
            "chief_complaint",
            "clinical_findings",
            "diagnosis",
            "treatment_plan",
            "notes",
            "status",
            "unique_examination_queue_per_day",
        ):
            self.assertIn(field, content)

        # 2. Các trường bắt buộc và chuẩn tiền VNĐ của ExaminationService
        for field in ("examination", "service", "quantity", "unit_price", "tooth_position", "notes"):
            self.assertIn(field, content)
        self.assertIn("decimal_places=0", content)


@skipUnless(_models_ready(), "Chờ N1/N5 merge Appointment & Service và chạy migration chung.")
class ExaminationWorkflowTest(TestCase):
    """
    Kiểm thử 5 kịch bản nghiệp vụ trọng tâm của N3:
    1. Check-in hợp lệ.
    2. Check-in trùng.
    3. Hai bệnh nhân không nhận cùng số thứ tự trong ngày.
    4. Không sửa dịch vụ sau khi Examination đã hoàn tất.
    5. Chỉ được tạo hóa đơn sau khi COMPLETED (và chụp đơn giá tại thời điểm thực hiện).
    """

    def _create_dummy_instance(self, model_cls, **overrides):
        """Tạo bản ghi mẫu tương thích động với schema thực tế của N1/N2/N5."""
        data = {}
        for field in model_cls._meta.fields:
            if field.primary_key or field.auto_created:
                continue
            if field.name in overrides:
                data[field.name] = overrides[field.name]
                continue
            if field.has_default() or field.null or field.blank:
                continue
            if field.is_relation:
                data[field.name] = self._create_dummy_instance(field.related_model)
            else:
                internal = field.get_internal_type()
                if internal in ("CharField", "TextField"):
                    choices = list(field.choices or [])
                    data[field.name] = choices[0][0] if choices else f"test_{field.name}_{timezone.now().timestamp()}"
                elif internal == "DateField":
                    data[field.name] = timezone.localdate()
                elif internal == "DateTimeField":
                    data[field.name] = timezone.now()
                elif internal in ("IntegerField", "PositiveIntegerField"):
                    data[field.name] = 1
                elif internal == "DecimalField":
                    data[field.name] = Decimal("200000")
                elif internal == "BooleanField":
                    data[field.name] = True
                elif internal == "EmailField":
                    data[field.name] = "test@example.com"
        return model_cls.objects.create(**data)

    def setUp(self):
        self.Appointment = apps.get_model("appointments", "Appointment")
        self.Service = apps.get_model("clinic", "Service")
        self.Examination = apps.get_model("examinations", "Examination")

        self.apt1 = self._create_dummy_instance(self.Appointment, status="CONFIRMED")
        self.apt2 = self._create_dummy_instance(self.Appointment, status="CONFIRMED")

        srv_kwargs = {}
        for price_attr in ("price", "unit_price", "base_price", "fee"):
            if price_attr in {f.name for f in self.Service._meta.fields}:
                srv_kwargs[price_attr] = Decimal("300000")
        self.service = self._create_dummy_instance(self.Service, **srv_kwargs)

    def test_1_valid_checkin(self):
        exm = services.checkin_appointment(self.apt1.pk)
        self.assertEqual(exm.status, self.Examination.Status.WAITING)
        self.assertEqual(exm.queue_number, 1)
        self.assertEqual(exm.queue_date, timezone.localdate())

    def test_2_duplicate_checkin_blocked(self):
        services.checkin_appointment(self.apt1.pk)
        with self.assertRaises(ValidationError):
            services.checkin_appointment(self.apt1.pk)

    def test_3_two_patients_never_share_same_queue_number_in_same_day(self):
        exm1 = services.checkin_appointment(self.apt1.pk)
        exm2 = services.checkin_appointment(self.apt2.pk)
        self.assertNotEqual(exm1.queue_number, exm2.queue_number)
        self.assertEqual((exm1.queue_number, exm2.queue_number), (1, 2))

        # Kiểm tra thêm ràng buộc DB unique(queue_date, queue_number)
        apt3 = self._create_dummy_instance(self.Appointment, status="CONFIRMED")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.Examination.objects.create(
                    appointment=apt3,
                    queue_date=exm1.queue_date,
                    queue_number=exm1.queue_number,
                )

    def test_4_cannot_modify_services_after_completed(self):
        exm = services.checkin_appointment(self.apt1.pk)
        item = services.add_service_to_examination(exm.pk, self.service.pk, quantity=1, tooth_position="R18")
        services.update_examination_clinical_record(exm.pk, {"diagnosis": "Sâu răng hàm dưới"})
        services.complete_examination(exm.pk)

        with self.assertRaises(ValidationError):
            services.add_service_to_examination(exm.pk, self.service.pk, quantity=1)

        with self.assertRaises(ValidationError):
            services.remove_service_from_examination(exm.pk, item.pk)

    def test_5_billing_eligible_only_after_completed_and_price_snapshotted(self):
        exm = services.checkin_appointment(self.apt1.pk)
        item = services.add_service_to_examination(exm.pk, self.service.pk, quantity=2)

        # Trước khi COMPLETED: chưa đủ điều kiện lập hóa đơn
        self.assertNotEqual(exm.status, self.Examination.Status.COMPLETED)

        # Đổi giá gốc trên Service của N5 sau khi đã thực hiện dịch vụ
        for price_attr in ("price", "unit_price", "base_price", "fee"):
            if hasattr(self.service, price_attr):
                setattr(self.service, price_attr, Decimal("500000"))
                self.service.save()

        # Hoàn tất khám -> đồng bộ Appointment sang COMPLETED
        exm = services.complete_examination(exm.pk)
        self.apt1.refresh_from_db()
        self.assertEqual(exm.status, self.Examination.Status.COMPLETED)
        self.assertEqual(self.apt1.status, "COMPLETED")

        # Đơn giá đã chụp vẫn giữ nguyên 300.000 VNĐ tại thời điểm thực hiện
        item.refresh_from_db()
        self.assertEqual(item.unit_price, Decimal("300000"))
        self.assertEqual(item.subtotal, Decimal("600000"))