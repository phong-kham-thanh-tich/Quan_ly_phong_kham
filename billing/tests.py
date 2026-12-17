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
        self.admin_emp = Employee.objects.create(
            code="AD01", full_name="Quan Tri", dob=datetime.date(1987, 1, 1),
            gender="male", phone="0905555555", email="ad@test.vn", address="DN",
            hire_date=datetime.date(2021, 1, 1), job_title="admin",
        )

        self.cashier = User.objects.create_user(login_id="cashier1", password="123", role="cashier", employee=self.cashier_emp)
        self.receptionist = User.objects.create_user(login_id="recep1", password="123", role="receptionist", employee=self.recep_emp)
        self.manager = User.objects.create_user(login_id="manager1", password="123", role="manager", employee=self.mgr_emp)
        self.admin = User.objects.create_user(login_id="admin1", password="123", role="admin", employee=self.admin_emp)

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

    def create_unpaid_invoice(self):
        self.exam.status = Examination.Status.COMPLETED
        self.exam.save(update_fields=["status"])
        return create_invoice(self.exam, self.cashier)

    def test_17_billing_dashboard_and_list_render_staff_shell_for_allowed_roles(self):
        staff = (
            (self.receptionist, self.recep_emp),
            (self.cashier, self.cashier_emp),
            (self.manager, self.mgr_emp),
            (self.admin, self.admin_emp),
        )
        for user, employee in staff:
            with self.subTest(role=user.role):
                self.client.force_login(user)
                for url_name in ("billing:dashboard", "billing:invoice_list"):
                    response = self.client.get(reverse(url_name))
                    self.assertEqual(response.status_code, 200)
                    self.assertContains(response, employee.full_name)
                    self.assertContains(response, employee.get_job_title_display())
                    self.assertContains(
                        response,
                        f'class="receptionist-dashboard__brand" href="{reverse("billing:dashboard")}"',
                    )
                    if url_name == "billing:dashboard":
                        self.assertContains(
                            response,
                            f'href="{reverse("billing:invoice_list")}"',
                        )
                    else:
                        self.assertContains(
                            response,
                            f'action="{reverse("billing:invoice_list")}"',
                        )
                    if user == self.cashier:
                        self.assertContains(response, "Thu ngân")
                        self.assertContains(response, "Báo cáo")
                    elif user == self.receptionist:
                        self.assertContains(response, "Quản lý lịch hẹn")
                    elif user == self.manager:
                        self.assertContains(response, "Tổng quan")

    def test_18_invoice_create_detail_and_print_pages_render(self):
        self.exam.status = Examination.Status.COMPLETED
        self.exam.save(update_fields=["status"])
        self.client.force_login(self.cashier)
        create_response = self.client.get(
            reverse("billing:invoice_create", args=[self.exam.pk]),
        )
        self.assertEqual(create_response.status_code, 200)
        self.assertContains(create_response, self.patient.full_name)
        self.assertContains(create_response, "100000 VNĐ")
        self.assertContains(create_response, "Xác nhận tạo hóa đơn")
        self.assertContains(
            create_response,
            f'class="receptionist-dashboard__brand" href="{reverse("billing:dashboard")}"',
        )

        dashboard_response = self.client.get(reverse("billing:dashboard"))
        self.assertContains(dashboard_response, "Phiếu khám chờ lập hóa đơn")
        self.assertContains(dashboard_response, self.patient.full_name)
        self.assertContains(
            dashboard_response,
            reverse("billing:invoice_create", args=[self.exam.pk]),
        )

        invoice = create_invoice(self.exam, self.cashier)
        filtered_list_response = self.client.get(
            reverse("billing:invoice_list"),
            {"status": Invoice.Status.UNPAID, "q": invoice.code},
        )
        self.assertEqual(filtered_list_response.status_code, 200)
        self.assertContains(filtered_list_response, invoice.code)
        detail_response = self.client.get(
            reverse("billing:invoice_detail", args=[invoice.pk]),
        )
        self.assertEqual(detail_response.status_code, 200)
        self.assertContains(detail_response, invoice.code)
        self.assertContains(detail_response, "Thanh toán và hoàn tiền")
        self.assertContains(detail_response, 'name="action" value="pay"')

        print_response = self.client.get(
            reverse("billing:invoice_print", args=[invoice.pk]),
        )
        self.assertEqual(print_response.status_code, 200)
        self.assertTemplateUsed(print_response, "billing/invoice_print.html")
        self.assertContains(print_response, invoice.patient.full_name)
        self.assertContains(print_response, "billing-print__actions")
        self.assertNotContains(print_response, "receptionist-dashboard__nav")

    def test_19_billing_forms_are_rendered_only_for_roles_with_permission(self):
        invoice = self.create_unpaid_invoice()

        role_expectations = (
            (self.cashier, True, False, True),
            (self.receptionist, False, False, True),
            (self.manager, False, True, True),
            (self.admin, False, False, False),
        )
        for user, can_pay, can_manage, can_add_item in role_expectations:
            with self.subTest(role=user.role):
                self.client.force_login(user)
                response = self.client.get(
                    reverse("billing:invoice_detail", args=[invoice.pk]),
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    "name=\"action\" value=\"pay\"" in response.content.decode(),
                    can_pay,
                )
                self.assertEqual(
                    "name=\"action\" value=\"discount\"" in response.content.decode(),
                    can_manage,
                )
                self.assertEqual(
                    "name=\"action\" value=\"cancel_refund\"" in response.content.decode(),
                    can_manage,
                )
                self.assertEqual(
                    "name=\"action\" value=\"add_item\"" in response.content.decode(),
                    can_add_item,
                )

    def test_20_cashier_payment_post_keeps_single_full_payment_flow(self):
        invoice = self.create_unpaid_invoice()
        self.client.force_login(self.cashier)

        response = self.client.post(
            reverse("billing:invoice_detail", args=[invoice.pk]),
            {
                "action": "pay",
                "method": Payment.Method.TRANSFER,
                "reference_no": "BANK-REF-01",
                "note": "Đã nhận đủ",
            },
        )

        self.assertRedirects(
            response,
            reverse("billing:invoice_detail", args=[invoice.pk]),
            fetch_redirect_response=False,
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PAID)
        payment = invoice.payments.get(type=Payment.Type.PAYMENT)
        self.assertEqual(payment.amount, invoice.total)
        self.assertEqual(payment.method, Payment.Method.TRANSFER)

    def test_21_cashier_cannot_post_manager_discount_or_cancel_actions(self):
        invoice = self.create_unpaid_invoice()
        self.client.force_login(self.cashier)
        detail_url = reverse("billing:invoice_detail", args=[invoice.pk])

        discount_response = self.client.post(
            detail_url,
            {
                "action": "discount",
                "discount_amount": "1000",
                "discount_reason": "Không được phép",
            },
        )
        self.assertEqual(discount_response.status_code, 200)
        invoice.refresh_from_db()
        self.assertEqual(invoice.discount_amount, Decimal("0"))

        cancel_response = self.client.post(
            detail_url,
            {"action": "cancel_refund", "reason": "Không được phép"},
        )
        self.assertEqual(cancel_response.status_code, 200)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.UNPAID)
        self.assertEqual(invoice.payments.count(), 0)

    def test_22_admin_cannot_open_invoice_creation_route(self):
        self.exam.status = Examination.Status.COMPLETED
        self.exam.save(update_fields=["status"])
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("billing:invoice_create", args=[self.exam.pk]),
        )

        self.assertEqual(response.status_code, 403)
