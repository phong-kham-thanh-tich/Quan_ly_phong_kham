from datetime import datetime, timedelta

from django.conf import settings
from django.core.validators import MinValueValidator
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import models
from django.utils import timezone


def _local_datetime(value):
	"""Normalize a datetime to an aware value in the current time zone."""
	current_tz = timezone.get_current_timezone()
	if timezone.is_aware(value):
		return timezone.localtime(value)
	return timezone.make_aware(value, current_tz)


class Appointment(models.Model):
	class AppointmentType(models.TextChoices):
		NEW = "new", "Lịch hẹn mới"
		FOLLOW_UP = "follow_up", "Tái khám"

	class Source(models.TextChoices):
		ONLINE = "online", "Trực tuyến"
		PHONE = "phone", "Điện thoại"
		COUNTER = "counter", "Tại quầy"

	class Status(models.TextChoices):
		PENDING = "PENDING", "Chờ xác nhận"
		CONFIRMED = "CONFIRMED", "Đã xác nhận"
		CHECKED_IN = "CHECKED_IN", "Đã check-in"
		IN_PROGRESS = "IN_PROGRESS", "Đang khám"
		COMPLETED = "COMPLETED", "Hoàn thành"
		CANCELLED = "CANCELLED", "Đã hủy"
		NO_SHOW = "NO_SHOW", "Không đến"

	code = models.CharField(max_length=30, unique=True)
	patient = models.ForeignKey(
		"patients.Patient",
		on_delete=models.PROTECT,
	)
	doctor = models.ForeignKey(
		"clinic.Employee",
		on_delete=models.PROTECT,
	)
	service = models.ForeignKey(
		"clinic.Service",
		on_delete=models.PROTECT,
	)
	work_schedule = models.ForeignKey(
		"clinic.WorkSchedule",
		on_delete=models.PROTECT,
	)
	appointment_type = models.CharField(
		max_length=20,
		choices=AppointmentType.choices,
	)
	source = models.CharField(
		max_length=20,
		choices=Source.choices,
	)
	parent_appointment = models.ForeignKey(
		"self",
		null=True,
		blank=True,
		on_delete=models.PROTECT,
	)
	start_at = models.DateTimeField()
	duration_minutes = models.PositiveIntegerField(validators=[MinValueValidator(1)])
	slot_count = models.PositiveIntegerField(validators=[MinValueValidator(1)])
	status = models.CharField(
		max_length=20,
		choices=Status.choices,
		default=Status.PENDING,
	)
	booking_note = models.TextField(blank=True)
	cancel_reason = models.TextField(blank=True)
	confirmed_by = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		null=True,
		blank=True,
		on_delete=models.SET_NULL,
		related_name="confirmed_appointments",
	)
	confirmed_at = models.DateTimeField(null=True, blank=True)
	cancelled_by = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		null=True,
		blank=True,
		on_delete=models.SET_NULL,
		related_name="cancelled_appointments",
	)
	cancelled_at = models.DateTimeField(null=True, blank=True)
	no_show_by = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		null=True,
		blank=True,
		on_delete=models.SET_NULL,
		related_name="no_show_appointments",
	)
	no_show_at = models.DateTimeField(null=True, blank=True)
	reschedule_count = models.PositiveIntegerField(default=0)
	created_by = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.PROTECT,
		related_name="created_appointments",
	)
	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	def clean(self):
		super().clean()
		errors = {}

		def add_error(field, message):
			errors.setdefault(field, []).append(message)

		doctor = None
		if self.doctor_id is not None:
			try:
				doctor = self.doctor
			except ObjectDoesNotExist:
				pass

		work_schedule = None
		if self.work_schedule_id is not None:
			try:
				work_schedule = self.work_schedule
			except ObjectDoesNotExist:
				pass

		if doctor is not None:
			if doctor.job_title != "doctor":
				add_error("doctor", "Nhân viên được chọn phải có chức danh bác sĩ.")
			if doctor.status != "working":
				add_error("doctor", "Bác sĩ được chọn phải đang làm việc.")

		if work_schedule is not None:
			if work_schedule.status != "SCHEDULED":
				add_error("work_schedule", "Lịch làm việc phải ở trạng thái SCHEDULED.")
			if (
				doctor is not None
				and work_schedule.employee_id != doctor.pk
			):
				add_error("doctor", "Bác sĩ phải trùng với nhân viên trong lịch làm việc.")
			if work_schedule.end_time <= work_schedule.start_time:
				add_error("work_schedule", "Không hỗ trợ lịch làm việc qua đêm.")

		if (
			isinstance(self.duration_minutes, int)
			and isinstance(self.slot_count, int)
		):
			expected_slot_count = (self.duration_minutes + 29) // 30
			if self.slot_count != expected_slot_count:
				add_error(
					"slot_count",
					"Số slot phải bằng số khoảng 30 phút cần cho thời lượng dịch vụ.",
				)

		if self.status == self.Status.CANCELLED and not (self.cancel_reason or "").strip():
			add_error("cancel_reason", "Vui lòng nhập lý do hủy lịch.")

		if self.start_at is not None and work_schedule is not None:
			start_at = _local_datetime(self.start_at)
			work_start = datetime.combine(
				work_schedule.work_date,
				work_schedule.start_time,
			)
			work_end = datetime.combine(
				work_schedule.work_date,
				work_schedule.end_time,
			)
			if timezone.is_aware(start_at):
				current_tz = timezone.get_current_timezone()
				work_start = timezone.make_aware(work_start, current_tz)
				work_end = timezone.make_aware(work_end, current_tz)

			if start_at.date() != work_schedule.work_date:
				add_error("start_at", "Ngày đặt lịch phải trùng ngày làm việc.")

			elapsed = start_at - work_start
			if elapsed < timedelta(0) or elapsed % timedelta(minutes=30):
				add_error(
					"start_at",
					"Thời gian bắt đầu phải nằm trên mốc 30 phút tính từ đầu lịch làm việc.",
				)

			if (
				isinstance(self.slot_count, int)
				and self.slot_count > 0
				and start_at + timedelta(minutes=self.slot_count * 30) > work_end
			):
				add_error(
					"start_at",
					"Toàn bộ thời gian giữ chỗ phải nằm trong lịch làm việc.",
				)

		parent_appointment = self._state.fields_cache.get("parent_appointment")
		parent_appointment_id = self.parent_appointment_id
		has_parent_appointment = (
			parent_appointment_id is not None or parent_appointment is not None
		)

		if self.appointment_type == self.AppointmentType.FOLLOW_UP:
			if not has_parent_appointment:
				add_error("parent_appointment", "Lịch tái khám phải có lịch hẹn gốc.")
		elif (
			self.appointment_type == self.AppointmentType.NEW
			and has_parent_appointment
		):
			add_error("parent_appointment", "Lịch hẹn mới không được có lịch hẹn gốc.")

		if parent_appointment is self or (
			self.pk is not None
			and parent_appointment_id == self.pk
		):
			add_error("parent_appointment", "Lịch hẹn không được tự tham chiếu chính nó.")
		elif parent_appointment_id is not None and parent_appointment is None:
			try:
				parent_appointment = self.parent_appointment
			except ObjectDoesNotExist:
				parent_appointment = None

		if parent_appointment is not None and parent_appointment is not self:
			if (
				self.pk is not None
				and parent_appointment.pk == self.pk
			):
				add_error("parent_appointment", "Lịch hẹn không được tự tham chiếu chính nó.")
			else:
				if (
					self.patient_id is not None
					and parent_appointment.patient_id != self.patient_id
				):
					add_error("parent_appointment", "Lịch hẹn gốc phải thuộc cùng bệnh nhân.")
				if parent_appointment.status != self.Status.COMPLETED:
					add_error("parent_appointment", "Lịch hẹn gốc phải có trạng thái COMPLETED.")

		if errors:
			raise ValidationError(errors)


class AppointmentSlot(models.Model):
	appointment = models.ForeignKey(
		Appointment,
		on_delete=models.CASCADE,
		related_name="slots",
	)
	doctor = models.ForeignKey(
		"clinic.Employee",
		on_delete=models.PROTECT,
		related_name="appointment_slots",
	)
	slot_start = models.DateTimeField()

	class Meta:
		constraints = [
			models.UniqueConstraint(
				fields=["doctor", "slot_start"],
				name="uniq_doc_slot_start",
			),
			models.UniqueConstraint(
				fields=["appointment", "slot_start"],
				name="uniq_appt_slot_start",
			),
		]

	def clean(self):
		super().clean()
		errors = {}

		appointment = None
		if self.appointment_id is not None:
			try:
				appointment = self.appointment
			except ObjectDoesNotExist:
				pass

		if appointment is not None:
			if self.doctor_id != appointment.doctor_id:
				errors["doctor"] = "Bác sĩ của slot phải trùng với bác sĩ của lịch hẹn."

			if self.slot_start is not None:
				slot_start = _local_datetime(self.slot_start)
				appointment_start = _local_datetime(appointment.start_at)
				work_schedule = None
				try:
					work_schedule = appointment.work_schedule
				except ObjectDoesNotExist:
					pass

				if work_schedule is not None:
					work_start = _local_datetime(
						datetime.combine(
							work_schedule.work_date,
							work_schedule.start_time,
						)
					)
					elapsed_from_work_start = slot_start - work_start
					slot_end = slot_start + timedelta(minutes=30)
					held_until = appointment_start + timedelta(
						minutes=appointment.slot_count * 30
					)

					if (
						elapsed_from_work_start < timedelta(0)
						or elapsed_from_work_start % timedelta(minutes=30)
						or slot_start.date() != work_schedule.work_date
						or slot_start < appointment_start
						or slot_end > held_until
					):
						errors["slot_start"] = (
							"Slot phải nằm trên lưới 30 phút từ đầu lịch làm việc "
							"và trọn trong khoảng thời gian được giữ của lịch hẹn."
						)

		if errors:
			raise ValidationError(errors)
