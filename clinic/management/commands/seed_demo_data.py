from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from appointments.models import Appointment, AppointmentSlot
from appointments.services import (
    cancel_appointment,
    confirm_appointment,
    mark_appointment_no_show,
)
from billing.models import Invoice, Payment
from billing.services import create_invoice, pay
from clinic.models import Employee, Service, WorkSchedule
from examinations.models import Examination
from examinations.services import (
    add_service_to_examination,
    checkin_appointment,
    complete_examination,
    start_examination,
    update_examination_notes,
)
from patients.models import Patient


DEMO_APPOINTMENT_PREFIX = "DEMO-APT-"
DEMO_INVOICE_NOTE = "DEMO: seed_demo_data"
DEMO_SCHEDULE_SHIFT = "DEMO seed_demo_data"
APPOINTMENT_COUNT = 40
EXAMINATION_COUNT = 20
INVOICE_COUNT = 12

SERVICE_DATA = (
    ("Khám tổng quát", 30, "150000"),
    ("Cạo vôi răng", 30, "250000"),
    ("Trám răng thẩm mỹ", 60, "450000"),
    ("Nhổ răng thường", 30, "350000"),
    ("Điều trị viêm nướu", 60, "600000"),
    ("Tẩy trắng răng", 60, "1800000"),
    ("Chụp phim nha khoa", 30, "300000"),
    ("Điều trị tủy", 60, "1200000"),
    ("Máng chống nghiến", 60, "950000"),
    ("Tư vấn chỉnh nha", 30, "200000"),
)

PATIENT_NAMES = (
    "Nguyễn An", "Trần Bình", "Lê Chi", "Phạm Dũng", "Hoàng Hà",
    "Võ Hạnh", "Đặng Khoa", "Bùi Lan", "Đỗ Minh", "Ngô Ngọc",
    "Dương Phúc", "Phan Quỳnh", "Mai Sơn", "Vũ Thảo", "Đinh Uyên",
    "Cao Vân", "Hồ Xuân", "Lý Yến", "Tạ Bảo", "Châu Diễm",
    "La Gia", "Tôn Hiếu", "Kiều Khánh", "Quách Linh", "Ninh Nam",
)


class Command(BaseCommand):
    help = "Tạo dữ liệu demo liên kết cho bệnh nhân, lịch hẹn, phiếu khám và hóa đơn."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "seed_demo_data chỉ được chạy khi settings.DEBUG=True."
            )

        self.created = Counter()
        self.new_appointment_ids = []
        protected_before = self._protected_records()

        existing_demo_appointments = Appointment.objects.filter(
            code__startswith=DEMO_APPOINTMENT_PREFIX
        )
        if existing_demo_appointments.exists():
            self._validate_existing_seed(existing_demo_appointments)
            self._assert_protected_records(protected_before)
            self._write_report()
            self.stdout.write(self.style.SUCCESS("Bộ dữ liệu DEMO đã tồn tại; không tạo trùng."))
            return

        receptionist_employee = self._ensure_employee(
            code="NV-DEMO-LT01",
            name="DEMO - Trần Thu Hà",
            phone="0905333444",
            email="lt.ha.demo@thanhtich.local",
            title=Employee.JobTitle.RECEPTIONIST,
        )
        doctor_employee = self._ensure_employee(
            code="NV-DEMO-BS01",
            name="DEMO - Nguyễn Minh Khoa",
            phone="0905111222",
            email="bs.khoa.demo@thanhtich.local",
            title=Employee.JobTitle.DOCTOR,
        )
        cashier_employee = self._ensure_employee(
            code="NV-DEMO-TN01",
            name="DEMO - Lê Thu Ngân",
            phone="0905444555",
            email="tn.ngan.demo@thanhtich.local",
            title=Employee.JobTitle.CASHIER,
        )

        receptionist = self._ensure_staff_user(
            employee=receptionist_employee,
            login_id="demo.receptionist",
            role=User.Role.RECEPTIONIST,
            first_name="DEMO",
            last_name="Lễ tân",
        )
        doctor = self._ensure_staff_user(
            employee=doctor_employee,
            login_id="demo.doctor",
            role=User.Role.DOCTOR,
            first_name="DEMO",
            last_name="Bác sĩ",
        )
        cashier = self._ensure_staff_user(
            employee=cashier_employee,
            login_id="demo.cashier",
            role=User.Role.CASHIER,
            first_name="DEMO",
            last_name="Thu ngân",
        )

        services = [self._ensure_service(index, *row) for index, row in enumerate(SERVICE_DATA, 1)]
        patients = [self._ensure_patient(index, receptionist) for index in range(1, 26)]

        specs = self._appointment_specs()
        historical_specs = specs[:30]
        future_specs = specs[30:]
        historical_dates = self._dates_between(
            timezone.localdate() - timedelta(days=14),
            timezone.localdate() - timedelta(days=1),
        )
        future_dates = self._dates_between(
            timezone.localdate() + timedelta(days=1),
            timezone.localdate() + timedelta(days=13),
        )

        appointments = {}
        completed_by_patient = {}
        self._create_appointments_for_dates(
            historical_specs,
            historical_dates,
            services,
            patients,
            doctor_employee,
            receptionist,
            doctor,
            appointments,
            completed_by_patient,
        )
        self._create_appointments_for_dates(
            future_specs,
            future_dates,
            services,
            patients,
            doctor_employee,
            receptionist,
            doctor,
            appointments,
            completed_by_patient,
        )

        invoice_examinations = [
            appointments[number].examination
            for number in range(1, INVOICE_COUNT + 1)
        ]
        for index, examination in enumerate(invoice_examinations, 1):
            invoice = create_invoice(
                examination,
                cashier,
                note=DEMO_INVOICE_NOTE,
            )
            self.created["Hóa đơn"] += 1
            self.created["Chi tiết hóa đơn"] += invoice.items.count()
            if index <= 6:
                method = (
                    Payment.Method.CASH,
                    Payment.Method.TRANSFER,
                    Payment.Method.POS,
                )[(index - 1) % 3]
                pay(
                    invoice,
                    method,
                    cashier,
                    reference_no=f"DEMO-PAY-{index:04d}",
                    note="DEMO: giao dịch giả lập.",
                )
                self.created["Thanh toán"] += 1

        self._assert_protected_records(protected_before)
        self._write_report()
        self.stdout.write(self.style.SUCCESS("Đã tạo xong bộ dữ liệu DEMO."))

    def _ensure_employee(self, *, code, name, phone, email, title):
        employee = Employee.objects.filter(code=code).first()
        if employee is None:
            # Reuse a matching employee created by the existing clinic demo seeder.
            email_match = Employee.objects.filter(email=email).first()
            if email_match is not None:
                employee = email_match
            else:
                today = timezone.localdate()
                employee = Employee.objects.create(
                    code=code,
                    full_name=name,
                    dob=date(1990, 5, 15),
                    gender=Employee.Gender.OTHER,
                    phone=phone,
                    email=email,
                    address="DEMO - Địa chỉ giả lập",
                    hire_date=today - timedelta(days=365),
                    job_title=title,
                    specialty=("Nha khoa tổng quát - DEMO" if title == Employee.JobTitle.DOCTOR else ""),
                    license_no=("DEMO-CCHN-001" if title == Employee.JobTitle.DOCTOR else ""),
                    status=Employee.Status.WORKING,
                )
                self.created["Nhân viên"] += 1

        if employee.job_title != title or employee.status != Employee.Status.WORKING:
            raise CommandError(
                f"Nhân viên demo {employee.code} không khớp chức danh/trạng thái; dữ liệu được giữ nguyên."
            )
        if title == Employee.JobTitle.DOCTOR and not (employee.specialty and employee.license_no):
            raise CommandError(
                f"Bác sĩ demo {employee.code} thiếu chuyên môn hoặc giấy phép; dữ liệu được giữ nguyên."
            )
        return employee

    def _ensure_staff_user(self, *, employee, login_id, role, first_name, last_name):
        user = User.objects.filter(employee=employee).first()
        if user is not None:
            if (
                user.role != role
                or user.status != User.Status.ACTIVE
                or not user.is_active
            ):
                raise CommandError(
                    f"Tài khoản liên kết với {employee.code} không hoạt động hoặc sai vai trò; không ghi đè."
                )
            return user

        if User.objects.filter(login_id=login_id).exists():
            raise CommandError(
                f"Tên đăng nhập {login_id} đã thuộc tài khoản khác; không ghi đè."
            )

        user = User.objects.create_user(
            login_id=login_id,
            password=None,
            role=role,
            employee=employee,
            first_name=first_name,
            last_name=last_name,
            email=employee.email,
        )
        self.created["Tài khoản nhân viên"] += 1
        return user

    def _ensure_service(self, index, name, duration, price):
        code = f"DEMO-SVC-{index:03d}"
        defaults = {
            "name": f"DEMO - {name}",
            "description": "DEMO - Dịch vụ giả lập để trình diễn; không dùng làm bảng giá thực tế.",
            "duration_minutes": duration,
            "price": Decimal(price),
            "status": Service.Status.ACTIVE,
        }
        service = Service.objects.filter(code=code).first()
        if service is None:
            service = Service.objects.create(code=code, **defaults)
            self.created["Dịch vụ"] += 1
        elif (
            service.status != Service.Status.ACTIVE
            or service.duration_minutes != duration
            or service.price != Decimal(price)
        ):
            raise CommandError(f"Dịch vụ {code} đã tồn tại nhưng khác dữ liệu demo; không sửa dữ liệu.")
        return service

    def _ensure_patient(self, index, created_by):
        code = f"DEMO-BN-{index:03d}"
        phone = f"09990001{index:02d}"
        patient = Patient.objects.filter(code=code).first()
        if patient is not None:
            if patient.phone != phone or not patient.full_name.startswith("DEMO - "):
                raise CommandError(f"Mã bệnh nhân {code} đã thuộc dữ liệu khác; không ghi đè.")
            return patient

        if Patient.objects.filter(phone=phone).exists():
            raise CommandError(f"Số điện thoại demo {phone} đã được sử dụng; không tạo trùng.")

        patient = Patient(
            code=code,
            full_name=f"DEMO - {PATIENT_NAMES[index - 1]}",
            dob=date(1985 + (index % 20), 1 + (index % 12), 1 + (index % 26)),
            gender=("Nữ" if index % 2 else "Nam"),
            phone=phone,
            email=f"demo.patient.{index:03d}@thanhtich.local",
            address="DEMO - Địa chỉ giả lập, Đà Nẵng",
            emergency_contact="DEMO - Liên hệ giả lập",
            referral_source="DEMO - Nguồn giả lập",
            medical_alerts="DEMO - Dữ liệu y tế giả lập; không dùng cho chăm sóc thực tế.",
            medical_alerts_status=Patient.MedicalAlertsStatus.PATIENT_REPORTED,
            record_status=Patient.RecordStatus.FOLLOWING,
            created_by=created_by,
        )
        patient.full_clean()
        patient.save(force_insert=True)
        self.created["Bệnh nhân"] += 1
        return patient

    @staticmethod
    def _appointment_specs():
        specs = []
        categories = (
            [("completed", False)] * 12
            + [("in_progress", False)] * 4
            + [("waiting", False)] * 4
            + [("cancelled", False)] * 5
            + [("no_show", False)] * 5
            + [("pending", True)] * 5
            + [("confirmed", True)] * 5
        )
        for number, (category, is_future) in enumerate(categories, 1):
            specs.append({"number": number, "category": category, "is_future": is_future})
        return specs

    @staticmethod
    def _dates_between(first, last):
        dates = []
        current = first
        while current <= last:
            dates.append(current)
            current += timedelta(days=1)
        # Prefer ordinary clinic days, then use weekends only if more capacity is needed.
        return [day for day in dates if day.weekday() < 5] + [
            day for day in dates if day.weekday() >= 5
        ]

    def _schedule_for_date(self, doctor, work_date):
        existing = WorkSchedule.objects.filter(
            employee=doctor,
            work_date=work_date,
            status=WorkSchedule.Status.SCHEDULED,
        ).order_by("start_time")
        demo_schedule = existing.filter(shift=DEMO_SCHEDULE_SHIFT).first()
        if demo_schedule is not None:
            return demo_schedule

        usable = [
            schedule
            for schedule in existing
            if datetime.combine(work_date, schedule.end_time)
            - datetime.combine(work_date, schedule.start_time)
            >= timedelta(hours=4)
        ]
        if usable:
            return usable[0]

        occupied = list(
            WorkSchedule.objects.filter(employee=doctor, work_date=work_date)
            .exclude(status=WorkSchedule.Status.CANCELLED)
            .values_list("start_time", "end_time")
        )
        window_start = time(8, 0)
        for offset in range(0, 19):
            start = (datetime.combine(work_date, window_start) + timedelta(minutes=30 * offset)).time()
            end_dt = datetime.combine(work_date, start) + timedelta(hours=4)
            end = end_dt.time()
            if end > time(17, 0):
                break
            if any(start < other_end and end > other_start for other_start, other_end in occupied):
                continue
            schedule = WorkSchedule.objects.create(
                employee=doctor,
                work_date=work_date,
                shift=DEMO_SCHEDULE_SHIFT,
                start_time=start,
                end_time=end,
                status=WorkSchedule.Status.SCHEDULED,
            )
            self.created["Lịch làm việc"] += 1
            return schedule
        return None

    def _find_start_at(self, schedule, doctor, service):
        slot_count = (service.duration_minutes + 29) // 30
        duration = timedelta(minutes=slot_count * 30)
        day_start = timezone.make_aware(
            datetime.combine(schedule.work_date, time.min),
            timezone.get_current_timezone(),
        )
        day_end = day_start + timedelta(days=1)
        existing = Appointment.objects.filter(
            doctor=doctor,
            start_at__gte=day_start,
            start_at__lt=day_end,
        )
        occupied = []
        for appointment in existing:
            start = timezone.localtime(appointment.start_at)
            occupied.append((start, start + timedelta(minutes=appointment.slot_count * 30)))

        candidate = timezone.make_aware(
            datetime.combine(schedule.work_date, schedule.start_time),
            timezone.get_current_timezone(),
        )
        end_of_schedule = timezone.make_aware(
            datetime.combine(schedule.work_date, schedule.end_time),
            timezone.get_current_timezone(),
        )
        while candidate + duration <= end_of_schedule:
            candidate_end = candidate + duration
            if not any(candidate < other_end and candidate_end > other_start for other_start, other_end in occupied):
                return candidate
            candidate += timedelta(minutes=30)
        return None

    def _create_appointments_for_dates(
        self,
        specs,
        dates,
        services,
        patients,
        doctor_employee,
        receptionist,
        doctor,
        appointments,
        completed_by_patient,
    ):
        cursor = 0
        per_day = 3 if specs and not specs[0]["is_future"] else 2
        for work_date in dates:
            if cursor >= len(specs):
                break
            schedule = self._schedule_for_date(doctor_employee, work_date)
            if schedule is None:
                continue
            for _ in range(per_day):
                if cursor >= len(specs):
                    break
                spec = specs[cursor]
                number = spec["number"]
                service = services[(number - 1) % len(services)]
                start_at = self._find_start_at(schedule, doctor_employee, service)
                if start_at is None:
                    break

                if spec["is_future"]:
                    patient_index = number - 31
                else:
                    patient_index = (number - 1) % len(patients)
                patient = patients[patient_index]

                parent = None
                appointment_type = Appointment.AppointmentType.NEW
                if spec["is_future"]:
                    parent = completed_by_patient.get(patient.pk)
                    if parent is None:
                        raise CommandError("Thiếu lịch hẹn COMPLETED gốc cho lịch tái khám demo.")
                    appointment_type = Appointment.AppointmentType.FOLLOW_UP

                # These records are deliberately historical. The booking service correctly
                # rejects new past bookings, so seed them through model validation and valid
                # 30-minute slots; all appointment state transitions still use domain services.
                appointment = Appointment(
                    code=f"{DEMO_APPOINTMENT_PREFIX}{number:04d}",
                    patient=patient,
                    doctor=doctor_employee,
                    service=service,
                    work_schedule=schedule,
                    appointment_type=appointment_type,
                    source=Appointment.Source.COUNTER,
                    parent_appointment=parent,
                    start_at=start_at,
                    duration_minutes=service.duration_minutes,
                    slot_count=(service.duration_minutes + 29) // 30,
                    status=Appointment.Status.PENDING,
                    booking_note="DEMO - Lịch hẹn giả lập, không dùng điều phối thực tế.",
                    created_by=receptionist,
                )
                appointment.full_clean()
                appointment.save(force_insert=True)
                self.created["Lịch hẹn"] += 1
                for slot_index in range(appointment.slot_count):
                    slot = AppointmentSlot(
                        appointment=appointment,
                        doctor=doctor_employee,
                        slot_start=start_at + timedelta(minutes=30 * slot_index),
                    )
                    slot.full_clean()
                    slot.save(force_insert=True)
                    self.created["Slot lịch hẹn tạo"] += 1

                category = spec["category"]
                if category != "pending":
                    appointment = confirm_appointment(appointment, actor=receptionist)
                if category == "cancelled":
                    appointment = cancel_appointment(
                        appointment,
                        actor=receptionist,
                        cancel_reason="DEMO - Lịch hẹn giả lập đã hủy.",
                    )
                elif category == "no_show":
                    appointment = mark_appointment_no_show(appointment, actor=receptionist)
                elif category in {"completed", "in_progress", "waiting"}:
                    examination = checkin_appointment(appointment.pk, user=receptionist)
                    # Synthetic historical check-in is placed after the scheduled start.
                    examination.checked_in_at = start_at + timedelta(minutes=5)
                    examination.save(update_fields=["checked_in_at"])
                    self.created["Phiếu khám"] += 1

                    if category in {"completed", "in_progress"}:
                        start_examination(examination.pk, user=doctor)
                        update_examination_notes(
                            examination.pk,
                            symptoms="DEMO - Triệu chứng giả lập: ê buốt nhẹ khi dùng đồ lạnh.",
                            diagnosis="DEMO - Chẩn đoán giả lập: mảng bám và viêm nướu mức độ nhẹ.",
                            clinical_notes="DEMO - Ghi chú giả lập: hướng dẫn vệ sinh răng miệng định kỳ.",
                            user=doctor,
                        )
                        treatment = services[(number + 2) % len(services)]
                        add_service_to_examination(
                            examination.pk,
                            treatment.pk,
                            quantity=1,
                            tooth_position=f"DEMO-{10 + number % 20}",
                            notes="DEMO - Chỉ định giả lập.",
                            user=doctor,
                        )
                        self.created["Dịch vụ phiếu khám"] += 1
                        if category == "completed":
                            examination = complete_examination(examination.pk, user=doctor)
                            appointment.refresh_from_db()
                            completed_by_patient[patient.pk] = appointment
                    appointments[number] = appointment
                    appointments[number].examination = examination
                # Future PENDING appointments intentionally remain pending.
                appointment.refresh_from_db()
                appointments[number] = appointment
                self.new_appointment_ids.append(appointment.pk)
                cursor += 1

        if cursor != len(specs):
            kind = "lịch sử" if specs and not specs[0]["is_future"] else "tương lai"
            raise CommandError(
                f"Chỉ xếp được {cursor}/{len(specs)} lịch hẹn {kind} trong khung lịch hiện có. "
                "Không ghi đè lịch làm việc hoặc lịch hẹn khác."
            )

    def _protected_records(self):
        return {
            "examination_1": Examination.objects.filter(pk=1).values().first(),
            "invoice_HD-202612-0001": Invoice.objects.filter(
                code="HD-202612-0001"
            ).values().first(),
        }

    def _assert_protected_records(self, before):
        after = self._protected_records()
        for key, previous_record in before.items():
            if previous_record is not None and previous_record != after[key]:
                raise CommandError(
                    "Phát hiện thay đổi ngoài ý muốn ở phiếu khám #1 hoặc hóa đơn HD-202612-0001; "
                    "toàn bộ giao dịch seed đã được rollback."
                )

    def _validate_existing_seed(self, existing):
        expected_codes = {
            f"{DEMO_APPOINTMENT_PREFIX}{number:04d}"
            for number in range(1, APPOINTMENT_COUNT + 1)
        }
        actual_codes = set(existing.values_list("code", flat=True))
        if actual_codes != expected_codes:
            raise CommandError(
                "Đã có một phần lịch hẹn DEMO-APT; để nguyên dữ liệu hiện có và kiểm tra thủ công."
            )
        demo_exams = Examination.objects.filter(
            appointment__code__startswith=DEMO_APPOINTMENT_PREFIX
        )
        if demo_exams.count() != EXAMINATION_COUNT:
            raise CommandError("Bộ dữ liệu lịch hẹn DEMO hiện có không đầy đủ; không ghi đè.")
        demo_invoices = Invoice.objects.filter(
            examination__appointment__code__startswith=DEMO_APPOINTMENT_PREFIX
        )
        if demo_invoices.count() != INVOICE_COUNT:
            raise CommandError("Bộ dữ liệu hóa đơn DEMO hiện có không đầy đủ; không ghi đè.")
        for exam in demo_exams.select_related("appointment"):
            if timezone.localtime(exam.checked_in_at).date() < timezone.localtime(exam.appointment.start_at).date():
                raise CommandError("Dữ liệu DEMO có ngày check-in trước ngày hẹn; không sửa tự động.")

    def _write_report(self):
        demo_appointments = Appointment.objects.filter(code__startswith=DEMO_APPOINTMENT_PREFIX)
        self.created["Slot lịch hẹn còn giữ"] = AppointmentSlot.objects.filter(
            appointment_id__in=self.new_appointment_ids
        ).count()
        self.stdout.write("Số bản ghi tạo mới trong lần chạy này:")
        labels = (
            "Bệnh nhân", "Nhân viên", "Tài khoản nhân viên", "Dịch vụ",
            "Lịch làm việc", "Lịch hẹn", "Slot lịch hẹn tạo",
            "Slot lịch hẹn còn giữ", "Phiếu khám",
            "Dịch vụ phiếu khám", "Hóa đơn", "Chi tiết hóa đơn", "Thanh toán",
        )
        for label in labels:
            self.stdout.write(f"  {label}: {self.created[label]}")
