from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from appointments.models import Appointment, AppointmentSlot
from clinic.models import Employee, Service, WorkSchedule
from patients.models import Patient
from .models import Examination
from .services import (
    add_service_to_examination,
    checkin_appointment,
    complete_examination,
    get_daily_queue,
    start_examination,
    update_examination_notes,
)

User = get_user_model()


class ExaminationWorkflowTests(TestCase):
    def setUp(self):
        self.receptionist_emp = Employee.objects.create(
            code="NV_LT01",
            full_name="Nguyễn Thị Lễ Tân",
            dob=date(1995, 5, 10),
            gender=Employee.Gender.FEMALE,
            phone="0901111111",
            email="letan@thanhtich.vn",
            address="Đà Nẵng",
            hire_date=date(2024, 1, 1),
            job_title=Employee.JobTitle.RECEPTIONIST,
        )
        self.doctor_emp = Employee.objects.create(
            code="NV_BS01",
            full_name="Bác sĩ Trần Văn A",
            dob=date(1988, 3, 15),
            gender=Employee.Gender.MALE,
            phone="0902222222",
            email="bsa@thanhtich.vn",
            address="Đà Nẵng",
            hire_date=date(2023, 6, 1),
            job_title=Employee.JobTitle.DOCTOR,
            specialty="Răng Hàm Mặt",
            license_no="CCHN-001",
        )
        self.other_doctor_emp = Employee.objects.create(
            code="NV_BS02",
            full_name="Bác sĩ Lê Thị B",
            dob=date(1990, 8, 20),
            gender=Employee.Gender.FEMALE,
            phone="0903333333",
            email="bsb@thanhtich.vn",
            address="Đà Nẵng",
            hire_date=date(2024, 2, 1),
            job_title=Employee.JobTitle.DOCTOR,
            specialty="Chỉnh nha",
            license_no="CCHN-002",
        )

        self.receptionist_user = User.objects.create_user(
            login_id="0901111111",
            password="Password123!",
            role=User.Role.RECEPTIONIST,
            employee=self.receptionist_emp,
        )
        self.doctor_user = User.objects.create_user(
            login_id="0902222222",
            password="Password123!",
            role=User.Role.DOCTOR,
            employee=self.doctor_emp,
        )
        self.other_doctor_user = User.objects.create_user(
            login_id="0903333333",
            password="Password123!",
            role=User.Role.DOCTOR,
            employee=self.other_doctor_emp,
        )

        self.active_service = Service.objects.create(
            code="DV_CAO_VOI",
            name="Cạo vôi răng siêu âm",
            duration_minutes=60,
            price=Decimal("200000"),
            status=Service.Status.ACTIVE,
        )
        self.inactive_service = Service.objects.create(
            code="DV_NGUNG",
            name="Dịch vụ cũ ngừng áp dụng",
            duration_minutes=30,
            price=Decimal("500000"),
            status=Service.Status.INACTIVE,
        )

        self.today = timezone.localdate()
        self.tomorrow = self.today + timedelta(days=1)

        self.schedule_today = WorkSchedule.objects.create(
            employee=self.doctor_emp,
            work_date=self.today,
            shift="Sáng",
            start_time=time(8, 0),
            end_time=time(12, 0),
        )
        self.schedule_tomorrow = WorkSchedule.objects.create(
            employee=self.doctor_emp,
            work_date=self.tomorrow,
            shift="Sáng",
            start_time=time(8, 0),
            end_time=time(12, 0),
        )

        self.patient_1 = Patient.objects.create(
            code="BN001",
            full_name="Phạm Minh Tuấn",
            dob=date(1998, 4, 12),
            gender="male",
            phone="0911111111",
        )
        self.patient_2 = Patient.objects.create(
            code="BN002",
            full_name="Hoàng Thu Hà",
            dob=date(2000, 9, 25),
            gender="female",
            phone="0922222222",
        )

    def _create_appointment_with_slots(
        self,
        code,
        patient,
        target_date,
        hour=8,
        slot_count=2,
        status=Appointment.Status.CONFIRMED,
        schedule=None,
    ):
        tz = timezone.get_current_timezone()
        start_dt = timezone.make_aware(datetime.combine(target_date, time(hour, 0)), tz)
        appt = Appointment.objects.create(
            code=code,
            patient=patient,
            doctor=self.doctor_emp,
            service=self.active_service,
            work_schedule=schedule or self.schedule_today,
            appointment_type=Appointment.AppointmentType.NEW,
            source=Appointment.Source.COUNTER,
            start_at=start_dt,
            duration_minutes=30 * slot_count,
            slot_count=slot_count,
            status=status,
            created_by=self.receptionist_user,
        )
        for idx in range(slot_count):
            AppointmentSlot.objects.create(
                appointment=appt,
                doctor=self.doctor_emp,
                slot_start=start_dt + timedelta(minutes=30 * idx),
            )
        return appt

    def test_checkin_creates_examination_and_transitions_appointment(self):
        appt_confirmed = self._create_appointment_with_slots(
            "LH_OK", self.patient_1, self.today, status=Appointment.Status.CONFIRMED
        )
        appt_pending = self._create_appointment_with_slots(
            "LH_PENDING", self.patient_2, self.today, hour=9, status=Appointment.Status.PENDING
        )

        with self.assertRaises(PermissionDenied):
            checkin_appointment(appt_confirmed.id, user=self.doctor_user)

        with self.assertRaises(ValidationError):
            checkin_appointment(appt_pending.id, user=self.receptionist_user)

        exam = checkin_appointment(appt_confirmed.id, user=self.receptionist_user)
        appt_confirmed.refresh_from_db()

        self.assertEqual(exam.queue_number, 1)
        self.assertEqual(exam.status, Examination.Status.WAITING)
        self.assertEqual(appt_confirmed.status, Appointment.Status.CHECKED_IN)
        self.assertEqual(AppointmentSlot.objects.filter(appointment=appt_confirmed).count(), 2)

    def test_queue_numbering_and_daily_filter_by_start_at_date(self):
        appt1 = self._create_appointment_with_slots("LH_01", self.patient_1, self.today, hour=8)
        appt2 = self._create_appointment_with_slots("LH_02", self.patient_2, self.today, hour=9)
        appt_next_day = self._create_appointment_with_slots(
            "LH_03", self.patient_1, self.tomorrow, hour=8, schedule=self.schedule_tomorrow
        )

        exam1 = checkin_appointment(appt1.id, user=self.receptionist_user)
        exam2 = checkin_appointment(appt2.id, user=self.receptionist_user)
        exam_tomorrow = checkin_appointment(appt_next_day.id, user=self.receptionist_user)

        self.assertEqual(exam1.queue_number, 1)
        self.assertEqual(exam2.queue_number, 2)
        self.assertEqual(exam_tomorrow.queue_number, 1)

        today_queue = list(get_daily_queue(self.today))
        self.assertEqual(today_queue, [exam1, exam2])

    def test_full_workflow_syncs_states_and_releases_appointment_slots(self):
        appt = self._create_appointment_with_slots(
            "LH_FULL", self.patient_1, self.today, hour=10, slot_count=2
        )
        self.assertEqual(AppointmentSlot.objects.filter(appointment=appt).count(), 2)

        exam = checkin_appointment(appt.id, user=self.receptionist_user)

        with self.assertRaises(PermissionDenied):
            start_examination(exam.id, user=self.other_doctor_user)

        # Bắt đầu khám đồng bộ cả hai trạng thái sang IN_PROGRESS
        exam = start_examination(exam.id, user=self.doctor_user)
        appt.refresh_from_db()
        self.assertEqual(exam.status, Examination.Status.IN_PROGRESS)
        self.assertEqual(appt.status, Appointment.Status.IN_PROGRESS)
        self.assertEqual(AppointmentSlot.objects.filter(appointment=appt).count(), 2)

        # Chỉ nhận dịch vụ ACTIVE và lưu snapshot đơn giá
        with self.assertRaises(ValidationError):
            add_service_to_examination(
                exam.id, self.inactive_service.id, quantity=1, user=self.doctor_user
            )

        item = add_service_to_examination(
            exam.id,
            self.active_service.id,
            quantity=2,
            tooth_position="Hàm trên + dưới",
            user=self.doctor_user,
        )
        self.assertEqual(item.unit_price, Decimal("200000"))

        self.active_service.price = Decimal("350000")
        self.active_service.save()
        item.refresh_from_db()
        self.assertEqual(item.unit_price, Decimal("200000"))
        self.assertEqual(exam.total_service_amount, Decimal("400000"))

        # Hoàn thành khám đồng bộ COMPLETED và giải phóng toàn bộ AppointmentSlot
        update_examination_notes(
            exam.id,
            symptoms="Ê buốt răng, cao răng nhiều",
            diagnosis="Viêm nướu do cao răng",
            clinical_notes="Đã cạo vôi đánh bóng, hẹn tái khám sau 6 tháng",
            user=self.doctor_user,
        )
        exam = complete_examination(exam.id, user=self.doctor_user)
        appt.refresh_from_db()

        self.assertEqual(exam.status, Examination.Status.COMPLETED)
        self.assertIsNotNone(exam.completed_at)
        self.assertEqual(appt.status, Appointment.Status.COMPLETED)
        self.assertEqual(AppointmentSlot.objects.filter(appointment=appt).count(), 0)

    def test_atomic_rollback_when_transition_fails(self):
        appt = self._create_appointment_with_slots(
            "LH_ROLLBACK", self.patient_1, self.today, hour=11, slot_count=2
        )

        # 1. Lỗi khi tạo Examination trong check-in -> Appointment vẫn giữ nguyên CONFIRMED
        with patch(
            "examinations.services.Examination.objects.create",
            side_effect=RuntimeError("DB error during check-in"),
        ):
            with self.assertRaises(RuntimeError):
                checkin_appointment(appt.id, user=self.receptionist_user)

        appt.refresh_from_db()
        self.assertEqual(appt.status, Appointment.Status.CONFIRMED)
        self.assertFalse(Examination.objects.filter(appointment=appt).exists())

        # Check-in hợp lệ để test rollback cho start_examination và complete_examination
        exam = checkin_appointment(appt.id, user=self.receptionist_user)

        # 2. Lỗi ở start_appointment() của N1 -> Examination không bị chuyển sang IN_PROGRESS
        with patch(
            "examinations.services.n1_start_appointment",
            side_effect=ValidationError("Transition error in N1 start_appointment"),
        ):
            with self.assertRaises(ValidationError):
                start_examination(exam.id, user=self.doctor_user)

        exam.refresh_from_db()
        appt.refresh_from_db()
        self.assertEqual(exam.status, Examination.Status.WAITING)
        self.assertIsNone(exam.started_at)
        self.assertEqual(appt.status, Appointment.Status.CHECKED_IN)

        # Bắt đầu khám hợp lệ và nhập chẩn đoán
        start_examination(exam.id, user=self.doctor_user)
        update_examination_notes(
            exam.id,
            symptoms="Đau răng hàm dưới",
            diagnosis="Sâu răng độ 2",
            user=self.doctor_user,
        )

        # 3. Lỗi ở complete_appointment() của N1 -> cả Examination, Appointment và Slot đều rollback
        with patch(
            "examinations.services.n1_complete_appointment",
            side_effect=ValidationError("Transition error in N1 complete_appointment"),
        ):
            with self.assertRaises(ValidationError):
                complete_examination(exam.id, user=self.doctor_user)

        exam.refresh_from_db()
        appt.refresh_from_db()
        self.assertEqual(exam.status, Examination.Status.IN_PROGRESS)
        self.assertIsNone(exam.completed_at)
        self.assertEqual(appt.status, Appointment.Status.IN_PROGRESS)
        self.assertEqual(AppointmentSlot.objects.filter(appointment=appt).count(), 2)

from django.urls import reverse


class ExaminationViewAndRoutingTests(TestCase):
    def setUp(self):
        self.receptionist_emp = Employee.objects.create(
            code="NV_VIEW_LT",
            full_name="Lễ tân Test View",
            dob=date(1996, 2, 14),
            gender=Employee.Gender.FEMALE,
            phone="0981111111",
            email="view_lt@thanhtich.vn",
            address="Đà Nẵng",
            hire_date=date(2024, 1, 1),
            job_title=Employee.JobTitle.RECEPTIONIST,
        )
        self.doctor_emp = Employee.objects.create(
            code="NV_VIEW_BS",
            full_name="Bác sĩ Test View",
            dob=date(1989, 7, 10),
            gender=Employee.Gender.MALE,
            phone="0982222222",
            email="view_bs@thanhtich.vn",
            address="Đà Nẵng",
            hire_date=date(2023, 5, 1),
            job_title=Employee.JobTitle.DOCTOR,
            specialty="Nha khoa tổng quát",
            license_no="CCHN-VIEW-01",
        )
        self.receptionist_user = User.objects.create_user(
            login_id="0981111111",
            password="Password123!",
            role=User.Role.RECEPTIONIST,
            employee=self.receptionist_emp,
        )
        self.doctor_user = User.objects.create_user(
            login_id="0982222222",
            password="Password123!",
            role=User.Role.DOCTOR,
            employee=self.doctor_emp,
        )
        self.patient_user = User.objects.create_user(
            login_id="0983333333",
            password="Password123!",
            role=User.Role.PATIENT,
        )

        self.service = Service.objects.create(
            code="DV_VIEW_01",
            name="Khám tổng quát",
            duration_minutes=30,
            price=Decimal("100000"),
            status=Service.Status.ACTIVE,
        )
        self.today = timezone.localdate()
        self.schedule = WorkSchedule.objects.create(
            employee=self.doctor_emp,
            work_date=self.today,
            shift="Sáng",
            start_time=time(8, 0),
            end_time=time(12, 0),
        )
        self.patient = Patient.objects.create(
            code="BN_VIEW_01",
            full_name="Nguyễn Văn Bệnh Nhân",
            dob=date(1992, 11, 20),
            gender="male",
            phone="0983333333",
        )
        tz = timezone.get_current_timezone()
        start_dt = timezone.make_aware(datetime.combine(self.today, time(9, 0)), tz)
        self.appointment = Appointment.objects.create(
            code="LH_VIEW_01",
            patient=self.patient,
            doctor=self.doctor_emp,
            service=self.service,
            work_schedule=self.schedule,
            appointment_type=Appointment.AppointmentType.NEW,
            source=Appointment.Source.COUNTER,
            start_at=start_dt,
            duration_minutes=30,
            slot_count=1,
            status=Appointment.Status.CONFIRMED,
            created_by=self.receptionist_user,
        )
        AppointmentSlot.objects.create(
            appointment=self.appointment,
            doctor=self.doctor_emp,
            slot_start=start_dt,
        )

    def test_patient_user_cannot_access_queue_or_detail_views(self):
        exam = checkin_appointment(self.appointment.id, user=self.receptionist_user)
        self.client.force_login(self.patient_user)

        res_queue = self.client.get(reverse("examinations:queue"))
        self.assertEqual(res_queue.status_code, 403)

        res_detail = self.client.get(reverse("examinations:detail", args=[exam.pk]))
        self.assertEqual(res_detail.status_code, 403)

    def test_urls_and_ui_workflow_end_to_end(self):
        # 1. Lễ tân truy cập queue và check-in qua URL
        self.client.force_login(self.receptionist_user)
        res_queue = self.client.get(reverse("examinations:queue"))
        self.assertEqual(res_queue.status_code, 200)
        self.assertIn("confirmed_appointments", res_queue.context)
        self.assertIn("examinations", res_queue.context)
        self.assertIn("selected_date", res_queue.context)

        res_checkin = self.client.post(
            reverse("examinations:checkin", args=[self.appointment.id])
        )
        self.assertEqual(res_checkin.status_code, 302)
        exam = Examination.objects.get(appointment=self.appointment)

        # 2. Bác sĩ mở phiếu khám, bắt đầu khám, lưu ghi chú, thêm/xóa dịch vụ và hoàn tất
        self.client.force_login(self.doctor_user)
        detail_url = reverse("examinations:detail", args=[exam.pk])

        res_detail = self.client.get(detail_url)
        self.assertEqual(res_detail.status_code, 200)

        self.client.post(detail_url, {"action": "start"})
        exam.refresh_from_db()
        self.assertEqual(exam.status, Examination.Status.IN_PROGRESS)

        self.client.post(
            detail_url,
            {
                "action": "save_notes",
                "symptoms": "Đau răng số 6",
                "diagnosis": "Viêm tủy răng",
                "clinical_notes": "Điều trị tủy buổi 1",
            },
        )
        exam.refresh_from_db()
        self.assertEqual(exam.symptoms, "Đau răng số 6")
        self.assertEqual(exam.diagnosis, "Viêm tủy răng")
        self.assertEqual(exam.clinical_notes, "Điều trị tủy buổi 1")

        self.client.post(
            reverse("examinations:add_service", args=[exam.pk]),
            {"service_id": self.service.id, "quantity": 1, "tooth_position": "R36"},
        )
        self.assertEqual(exam.services.count(), 1)
        item = exam.services.first()

        self.client.post(
            reverse("examinations:remove_service", args=[exam.pk, item.id])
        )
        self.assertEqual(exam.services.count(), 0)

        self.client.post(reverse("examinations:complete", args=[exam.pk]))
        exam.refresh_from_db()
        self.appointment.refresh_from_db()
        self.assertEqual(exam.status, Examination.Status.COMPLETED)
        self.assertEqual(self.appointment.status, Appointment.Status.COMPLETED)

    def test_admin_with_temporary_leave_employee_is_blocked_403(self):
        admin_emp = Employee.objects.create(
            code="NV_VIEW_ADMIN_LEAVE",
            full_name="Admin Nghỉ Tạm Thời",
            dob=date(1988, 3, 15),
            gender=Employee.Gender.MALE,
            phone="0984444444",
            email="admin_leave@thanhtich.vn",
            address="Đà Nẵng",
            hire_date=date(2022, 1, 1),
            job_title=Employee.JobTitle.ADMIN,
            status=Employee.Status.TEMPORARY_LEAVE,
        )
        admin_user = User.objects.create_user(
            login_id="0984444444",
            password="Password123!",
            role=User.Role.ADMIN,
            employee=admin_emp,
            is_staff=True,
            is_superuser=True,
        )
        exam = checkin_appointment(self.appointment.id, user=self.receptionist_user)
        self.client.force_login(admin_user)

        res_queue = self.client.get(reverse("examinations:queue"))
        self.assertEqual(res_queue.status_code, 403)

        res_detail = self.client.get(reverse("examinations:detail", args=[exam.pk]))
        self.assertEqual(res_detail.status_code, 403)

    def test_doctor_cannot_view_other_doctor_queue_or_detail(self):
        # Tạo bác sĩ B (đang làm việc)
        doctor_b_emp = Employee.objects.create(
            code="BS_OTHER_01",
            full_name="Bác sĩ B",
            dob=date(1990, 5, 10),
            gender=Employee.Gender.FEMALE,
            phone="0909888777",
            email="bs_b@example.com",
            address="Đà Nẵng",
            hire_date=date(2024, 1, 1),
            specialty="Nha khoa tổng quát",
            license_no="GPHN-BS-OTHER-01",
            job_title=Employee.JobTitle.DOCTOR,
            status=Employee.Status.WORKING,
        )
        doctor_b_user = User.objects.create_user(
            login_id="doctor_b_view_test",
            password="Password123!",
            role=User.Role.DOCTOR,
            status=User.Status.ACTIVE,
            employee=doctor_b_emp,
        )

        # Kiểm tra khi lịch hẹn còn ở danh sách chờ check-in (confirmed_appointments)
        self.client.force_login(doctor_b_user)
        res_queue_b = self.client.get(reverse("examinations:queue"))
        self.assertEqual(res_queue_b.status_code, 200)
        self.assertNotIn(
            self.appointment,
            res_queue_b.context["confirmed_appointments"],
        )

        # Check-in để tạo Examination thuộc bác sĩ A
        exam = checkin_appointment(self.appointment.pk, self.receptionist_user)

        # 1. Bác sĩ B không thấy phiếu khám của bác sĩ A trong hàng đợi
        res_queue_b = self.client.get(reverse("examinations:queue"))
        self.assertEqual(res_queue_b.status_code, 200)
        self.assertNotIn(exam, res_queue_b.context["examinations"])

        # 2. Bác sĩ B mở trực tiếp detail phiếu khám của bác sĩ A -> 403
        detail_url = reverse("examinations:detail", args=[exam.pk])
        res_detail_b = self.client.get(detail_url)
        self.assertEqual(res_detail_b.status_code, 403)

        # 3. Bác sĩ A (được phân công) vẫn xem được queue và detail -> 200
        self.client.force_login(self.doctor_user)
        res_queue_a = self.client.get(reverse("examinations:queue"))
        self.assertEqual(res_queue_a.status_code, 200)
        self.assertIn(exam, res_queue_a.context["examinations"])
        self.assertEqual(self.client.get(detail_url).status_code, 200)

        # 4. Lễ tân vẫn xem được queue và detail -> 200
        self.client.force_login(self.receptionist_user)
        res_queue_rec = self.client.get(reverse("examinations:queue"))
        self.assertEqual(res_queue_rec.status_code, 200)
        self.assertIn(exam, res_queue_rec.context["examinations"])
        self.assertEqual(self.client.get(detail_url).status_code, 200)

    def test_index_and_queue_url_aliases_work(self):
        self.client.force_login(self.receptionist_user)

        queue_url = reverse("examinations:queue")
        index_url = reverse("examinations:index")

        res_queue = self.client.get(queue_url)
        res_index = self.client.get(index_url)

        self.assertEqual(res_queue.status_code, 200)
        self.assertEqual(res_index.status_code, 200)
        self.assertEqual(res_queue.resolver_match.func, res_index.resolver_match.func)