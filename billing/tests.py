import datetime
from decimal import Decimal
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import resolve, reverse
from django.utils import timezone

from accounts.models import User
from appointments.models import Appointment
from clinic.models import Employee, Service, WorkSchedule
from examinations.models import Examination, ExaminationService
from patients.models import Patient
from reports.services import get_financial_report
from .models import Invoice, Payment
from .services import add_item, apply_discount, cancel_or_refund, create_invoice, pay


class BillingAndReportsTestCase(TestCase):
    def setUp(self):
        self.doc_emp = Employee.objects.create(
            code="BS01", full_name="BS An", dob=datetime.date(1985, 1, 1),
            gender="male", phone="0901111111", email="bs@test.vn", address="DN",
            hire_date=datetime.date(2020, 1, 1), job_title="doctor",
            specialty="Nha khoa", license_no="CCHN01",
        )
        self.cashier_emp = Employee.objects.create(
            code="TN01", full_name="Thu Ngan", dob=datetime.date(1995, 1, 1),
            gender="female", phone="0902222222", email="tn@test.vn", address="DN",
            hire_date=datetime.date(2022, 1, 1), job_title="cashier",
        )
        self.recep_emp = Employee.objects.create(
            code="LT01", full_name="Le Tan", dob=datetime.date(1996, 1, 1),
            gender="female", phone="0903333333", email="lt@test.vn", address="DN",
            hire_date=datetime.date(2022, 1, 1), job_title="receptionist",
        )
        self.mgr_emp = Employee.objects.create(
            code="QL01", full_name="Quan Ly", dob=datetime.date(1988, 1, 1),
            gender="male", phone="0904444444", email="ql@test.vn", address="DN",
            hire_date=datetime.date(2021, 1, 1), job_title="manager",
        )

        self.cashier = User.objects.create_user(login_id="cashier1", password="123", role="cashier", employee=self.cashier_emp)
        self.receptionist = User.objects.create_user(login_id="recep1", password="123", role="receptionist", employee=self.recep_emp)
        self.manager = User.objects.create_user(login_id="manager1", password="123", role="manager", employee=self.mgr_emp)

        self.patient = Patient.objects.create(
            full_name="Nguyen Van B", dob=datetime.date(1992, 5, 10),
            gender="Nam", phone="0912345678",
        )
        self.service1 = Service.objects.create(code="DV01", name="Khám tổng quát", duration_minutes=30, price=Decimal("100000"))
        self.service2 = Service.objects.create(code="DV02", name="Trám răng", duration_minutes=30, price=Decimal("300000"))

        work_date = timezone.localdate()
        self.schedule = WorkSchedule.objects.create(
            employee=self.doc_emp, work_date=work_date, shift="Sáng",
            start_time=datetime.time(8, 0), end_time=datetime.time(12, 0),
        )
        self.appointment = Appointment.objects.create(
            code="LH-001", patient=self.patient, doctor=self.doc_emp,
            service=self.service1, work_schedule=self.schedule,
            appointment_type="new", source="counter",
            start_at=timezone.now().replace(hour=8, minute=0, second=0, microsecond=0),
            duration_minutes=30, slot_count=1, created_by=self.receptionist,
        )
        self.exam = Examination.objects.create(
            appointment=self.appointment, queue_date=work_date, queue_number=1, status="IN_PROGRESS",
        )
        ExaminationService.objects.create(
            examination=self.exam, service=self.service1, quantity=1, unit_price=Decimal("100000"),
        )

    def test_1_cannot_create_invoice_when_exam_not_completed(self):
        with self.assertRaises(ValidationError):
            create_invoice(self.exam, self.cashier)

    def test_2_cannot_create_duplicate_active_invoice(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        create_invoice(self.exam, self.cashier)
        with self.assertRaises(ValidationError):
            create_invoice(self.exam, self.cashier)

    def test_3_invoice_total_calculation(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        inv = create_invoice(self.exam, self.cashier)
        add_item(inv, self.service2, 2, self.cashier)
        apply_discount(inv, Decimal("50000"), "Ưu đãi khai trương", self.manager)
        inv.refresh_from_db()
        self.assertEqual(inv.subtotal, Decimal("700000"))
        self.assertEqual(inv.total, Decimal("650000"))

    def test_4_payment_permissions_and_status_update(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        inv = create_invoice(self.exam, self.receptionist)

        with self.assertRaises(PermissionDenied):
            pay(inv, Payment.Method.CASH, self.receptionist)

        pay(inv, Payment.Method.TRANSFER, self.cashier, reference_no="VCB123")
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.PAID)
        self.assertEqual(inv.payments.count(), 1)

    def test_5_cancel_and_refund_preserves_history_and_reissue(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        inv1 = create_invoice(self.exam, self.cashier)
        pay(inv1, Payment.Method.CASH, self.cashier)

        inv2 = cancel_or_refund(inv1, "Sai dịch vụ", self.manager, reissue=True)
        inv1.refresh_from_db()
        self.assertEqual(inv1.status, Invoice.Status.REFUNDED)
        self.assertEqual(inv1.payments.filter(type="refund").count(), 1)
        self.assertEqual(inv2.reissue_of, inv1)
        self.assertEqual(inv2.status, Invoice.Status.UNPAID)

    def test_6_reports_from_real_data(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        inv = create_invoice(self.exam, self.cashier)
        pay(inv, Payment.Method.POS, self.cashier)

        report = get_financial_report()
        self.assertEqual(report["total_invoices"], 1)
        self.assertEqual(report["net_revenue"], Decimal("100000"))
        self.assertEqual(len(report["service_summary"]), 1)

    def test_7_locked_cashier_cannot_create_or_pay_invoice(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        inv = create_invoice(self.exam, self.cashier)
        self.cashier.status = User.Status.LOCKED
        self.cashier.save()
        with self.assertRaises(PermissionDenied):
            pay(inv, Payment.Method.CASH, self.cashier)
        with self.assertRaises(PermissionDenied):
            create_invoice(self.exam, self.cashier)

    def test_8_cannot_pay_invoice_twice(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        inv = create_invoice(self.exam, self.cashier)
        pay(inv, Payment.Method.CASH, self.cashier)
        with self.assertRaises(ValidationError):
            pay(inv, Payment.Method.CASH, self.cashier)
        self.assertEqual(inv.payments.filter(type=Payment.Type.PAYMENT).count(), 1)

    def test_9_invalid_discount_is_rejected(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        inv = create_invoice(self.exam, self.cashier)
        with self.assertRaises(ValidationError):
            apply_discount(inv, Decimal("10000"), "", self.manager)
        with self.assertRaises(ValidationError):
            apply_discount(inv, Decimal("200000"), "Giảm quá tổng", self.manager)

    def test_10_non_cashier_cannot_record_payment(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        inv = create_invoice(self.exam, self.cashier)
        with self.assertRaises(PermissionDenied):
            pay(inv, Payment.Method.CASH, self.manager)

    def test_11_invalid_payment_method_is_rejected(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        inv = create_invoice(self.exam, self.cashier)
        with self.assertRaises(ValidationError):
            pay(inv, "bitcoin", self.cashier)
        self.assertEqual(inv.payments.count(), 0)

    def test_12_add_item_rejects_inactive_service(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        inv = create_invoice(self.exam, self.cashier)
        inactive_service = Service.objects.create(
            code="DV99", name="Dịch vụ ngừng", duration_minutes=30, price=Decimal("150000"), status="INACTIVE"
        )
        with self.assertRaises(ValidationError):
            add_item(inv, inactive_service, 1, self.cashier)
        self.assertEqual(inv.items.count(), 1)

    def test_13_refund_rejected_when_paid_invoice_has_no_original_payment(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        inv = create_invoice(self.exam, self.cashier)
        inv.status = Invoice.Status.PAID
        inv.save(update_fields=["status"])

        with self.assertRaises(ValidationError):
            cancel_or_refund(inv, "Hoàn tiền thiếu giao dịch gốc", self.manager)

        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.PAID)
        self.assertEqual(inv.payments.count(), 0)

    def test_14_invoice_item_preserves_examination_service_snapshot_price(self):
        exam_service = self.exam.services.first()
        exam_service.unit_price = Decimal("120000")
        exam_service.save()

        self.service1.price = Decimal("250000")
        self.service1.save()

        self.exam.status = "COMPLETED"
        self.exam.save()
        inv = create_invoice(self.exam, self.cashier)
        item = inv.items.first()
        self.assertEqual(item.unit_price, Decimal("120000"))
        self.assertEqual(item.amount, Decimal("120000"))

    def test_15_invoice_create_view_uses_examination_service_line_total(self):
        self.exam.status = "COMPLETED"
        self.exam.save()
        self.client.force_login(self.cashier)
        response = self.client.get(reverse("billing:invoice_create", args=[self.exam.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "100000 VNĐ")
        self.assertEqual(response.context["estimated_total"], Decimal("100000"))

    def test_16_index_url_aliases_resolve_to_dashboard(self):
        self.assertEqual(
            resolve(reverse("billing:index")).func,
            resolve(reverse("billing:dashboard")).func,
        )
        self.assertEqual(
            resolve(reverse("reports:index")).func,
            resolve(reverse("reports:dashboard")).func,
        )