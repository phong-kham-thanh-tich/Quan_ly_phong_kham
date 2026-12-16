"""Forms for booking appointments (N1)."""

from datetime import date, datetime, timedelta

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from accounts.models import User
from clinic.models import Employee, Service, WorkSchedule
from patients.models import Patient, PatientAccountLink

from .models import Appointment


STAFF_BOOKING_ROLES = {
	User.Role.RECEPTIONIST,
	User.Role.MANAGER,
	User.Role.ADMIN,
}
BOOKING_ROLES = STAFF_BOOKING_ROLES | {User.Role.PATIENT}
PATIENT_SEARCH_MIN_LENGTH = 2


class AppointmentBookingForm(forms.Form):
	"""Collect booking input with role-scoped and dependent model choices.

	Pass either ``request`` or ``user`` when constructing the form. Patient
	choices are limited to active account links; staff choices are populated
	only after a patient search term is supplied. Schedule choices depend on
	the selected doctor and date, allowing a view to stage these fields in a
	wizard rather than presenting every schedule at once.

	This form prepares and validates user input only. The booking service
	remains responsible for authorization, availability, slot integrity, and
	atomic creation of Appointment and AppointmentSlot records.
	"""

	patient_search = forms.CharField(
		label="Tìm bệnh nhân",
		required=False,
		min_length=PATIENT_SEARCH_MIN_LENGTH,
		help_text="Tìm theo mã, họ tên hoặc số điện thoại (tối thiểu 2 ký tự).",
		widget=forms.SearchInput(
			attrs={"placeholder": "Mã, họ tên hoặc số điện thoại"}
		),
	)
	patient = forms.ModelChoiceField(
		label="Hồ sơ bệnh nhân",
		queryset=Patient.objects.none(),
		empty_label="Chọn hồ sơ bệnh nhân",
	)
	service = forms.ModelChoiceField(
		label="Dịch vụ",
		queryset=Service.objects.filter(
			status=Service.Status.ACTIVE
		).order_by("name", "pk"),
		empty_label="Chọn dịch vụ",
	)
	doctor = forms.ModelChoiceField(
		label="Bác sĩ",
		queryset=Employee.objects.filter(
			job_title=Employee.JobTitle.DOCTOR,
			status=Employee.Status.WORKING,
		).order_by("full_name", "pk"),
		empty_label="Chọn bác sĩ",
	)
	work_date = forms.DateField(
		label="Ngày khám",
		widget=forms.DateInput(attrs={"type": "date"}),
	)
	work_schedule = forms.ModelChoiceField(
		label="Ca làm việc",
		queryset=WorkSchedule.objects.none(),
		empty_label="Chọn khung làm việc",
	)
	start_at = forms.TimeField(
		label="Giờ bắt đầu",
		input_formats=["%H:%M"],
		widget=forms.TimeInput(
			format="%H:%M",
			attrs={"type": "time"},
		),
	)
	appointment_type = forms.ChoiceField(
		label="Loại lịch hẹn",
		choices=Appointment.AppointmentType.choices,
	)
	source = forms.ChoiceField(
		label="Nguồn đặt lịch",
		choices=Appointment.Source.choices,
	)
	parent_appointment = forms.ModelChoiceField(
		label="Lịch hẹn gốc",
		queryset=Appointment.objects.none(),
		required=False,
		empty_label="Không có",
	)
	booking_note = forms.CharField(
		label="Ghi chú",
		required=False,
		widget=forms.Textarea(attrs={"rows": 3}),
	)

	def __init__(self, *args, request=None, user=None, **kwargs):
		super().__init__(*args, **kwargs)

		self.request = request
		self.user = user if user is not None else getattr(request, "user", None)
		role = getattr(self.user, "role", None)
		self.booking_role = role
		self.user_is_authorized = (
			getattr(self.user, "is_authenticated", False)
			and getattr(self.user, "pk", None) is not None
			and role in BOOKING_ROLES
			and getattr(self.user, "status", None) == User.Status.ACTIVE
			and getattr(self.user, "is_active", False)
		)

		search_term = self._submitted_value("patient_search")
		if not search_term and request is not None:
			search_term = request.GET.get("patient_search", "")
		search_term = str(search_term or "").strip()
		self.initial.setdefault("patient_search", search_term)

		patient_queryset = Patient.objects.none()
		if self.user_is_authorized and role == User.Role.PATIENT:
			self.fields.pop("source")
			patient_queryset = Patient.objects.filter(
				account_links__user=self.user,
				account_links__status=PatientAccountLink.Status.ACTIVE,
			).distinct().order_by("full_name", "dob", "pk")
			self.fields.pop("patient_search")
		elif self.user_is_authorized and role in STAFF_BOOKING_ROLES:
			staff_sources = {
				Appointment.Source.PHONE,
				Appointment.Source.COUNTER,
			}
			self.fields["source"].choices = [
				choice
				for choice in Appointment.Source.choices
				if choice[0] in staff_sources
			]
			if len(search_term) >= PATIENT_SEARCH_MIN_LENGTH:
				patient_queryset = (
					Patient.objects.filter(
						Q(code__icontains=search_term)
						| Q(full_name__icontains=search_term)
						| Q(phone__icontains=search_term)
					)
					.order_by("full_name", "dob", "pk")
				)
		else:
			self.fields.pop("patient_search")
			self.fields["service"].queryset = Service.objects.none()
			self.fields["doctor"].queryset = Employee.objects.none()

		self.fields["patient"].queryset = patient_queryset

		doctor_value = self._submitted_value("doctor")
		doctor_id = getattr(doctor_value, "pk", doctor_value)
		doctor_id = self._allowed_pk(self.fields["doctor"].queryset, doctor_id)
		work_date = self._parse_work_date(self._submitted_value("work_date"))
		schedule_queryset = WorkSchedule.objects.none()
		if (
			self.user_is_authorized
			and doctor_id
			and work_date
		):
			schedule_queryset = WorkSchedule.objects.filter(
				employee_id=doctor_id,
				work_date=work_date,
				status=WorkSchedule.Status.SCHEDULED,
			).order_by("start_time", "pk")
		self.fields["work_schedule"].queryset = schedule_queryset

		patient_value = self._submitted_value("patient")
		patient_id = getattr(patient_value, "pk", patient_value)
		patient_id = self._allowed_pk(patient_queryset, patient_id)
		if patient_id:
			self.fields["parent_appointment"].queryset = Appointment.objects.filter(
				patient_id=patient_id,
				status=Appointment.Status.COMPLETED,
			).order_by("-start_at", "-pk")

	def _submitted_value(self, field_name):
		"""Read a bound value, falling back to the form's initial data."""
		if self.is_bound:
			value = self.data.get(self.add_prefix(field_name))
			if value not in (None, ""):
				return value
		return self.initial.get(field_name)

	@staticmethod
	def _allowed_pk(queryset, value):
		"""Return a submitted primary key only when it belongs to its queryset."""
		if not value:
			return None
		try:
			return queryset.filter(pk=value).values_list("pk", flat=True).first()
		except (TypeError, ValueError, ValidationError):
			return None

	@staticmethod
	def _parse_work_date(value):
		if isinstance(value, datetime):
			return value.date()
		if isinstance(value, date):
			return value
		if not value:
			return None
		try:
			return forms.DateField().to_python(value)
		except ValidationError:
			return None

	def clean(self):
		cleaned_data = super().clean()
		if not self.user_is_authorized:
			raise ValidationError(
				"Tài khoản không có quyền sử dụng biểu mẫu đặt lịch."
			)
		if self.booking_role == User.Role.PATIENT:
			cleaned_data["source"] = Appointment.Source.ONLINE

		patient = cleaned_data.get("patient")
		doctor = cleaned_data.get("doctor")
		work_schedule = cleaned_data.get("work_schedule")
		work_date = cleaned_data.get("work_date")
		start_time = cleaned_data.get("start_at")
		start_at = None
		if work_date is not None and start_time is not None:
			start_at = timezone.make_aware(
				datetime.combine(work_date, start_time),
				timezone.get_current_timezone(),
			)
			cleaned_data["start_at"] = start_at
		appointment_type = cleaned_data.get("appointment_type")
		parent_appointment = cleaned_data.get("parent_appointment")

		if work_schedule is not None and doctor is not None:
			if work_schedule.employee_id != doctor.pk:
				self.add_error(
					"work_schedule",
					"Lịch làm việc phải thuộc bác sĩ đã chọn.",
				)
			if work_schedule.status != WorkSchedule.Status.SCHEDULED:
				self.add_error(
					"work_schedule",
					"Lịch làm việc phải ở trạng thái SCHEDULED.",
				)
			if work_schedule.work_date != work_date:
				self.add_error(
					"work_schedule",
					"Ngày lịch làm việc phải trùng ngày đã chọn.",
				)

		if work_schedule is not None and start_at is not None:
			if work_schedule.end_time <= work_schedule.start_time:
				self.add_error(
					"work_schedule",
					"Không hỗ trợ lịch làm việc qua đêm.",
				)
			else:
				current_tz = timezone.get_current_timezone()
				schedule_start = datetime.combine(
					work_schedule.work_date,
					work_schedule.start_time,
				)
				schedule_end = datetime.combine(
					work_schedule.work_date,
					work_schedule.end_time,
				)
				local_start_at = timezone.localtime(start_at)
				schedule_start = timezone.make_aware(schedule_start, current_tz)
				schedule_end = timezone.make_aware(schedule_end, current_tz)

				if not schedule_start <= local_start_at < schedule_end:
					self.add_error(
						"start_at",
						"Giờ bắt đầu phải nằm trong khung giờ làm việc.",
					)
				else:
					elapsed = local_start_at - schedule_start
					if elapsed % timedelta(minutes=30):
						self.add_error(
							"start_at",
							(
								"Giờ bắt đầu phải theo mốc 30 phút tính từ "
								"giờ bắt đầu lịch làm việc."
							),
						)

		if appointment_type == Appointment.AppointmentType.NEW:
			if parent_appointment is not None:
				self.add_error(
					"parent_appointment",
					"Lịch hẹn mới không được có lịch hẹn gốc.",
				)
		elif appointment_type == Appointment.AppointmentType.FOLLOW_UP:
			if parent_appointment is None:
				self.add_error(
					"parent_appointment",
					"Lịch tái khám phải có lịch hẹn gốc.",
				)
			else:
				if patient is not None and parent_appointment.patient_id != patient.pk:
					self.add_error(
						"parent_appointment",
						"Lịch hẹn gốc phải thuộc cùng bệnh nhân.",
					)
				if parent_appointment.status != Appointment.Status.COMPLETED:
					self.add_error(
						"parent_appointment",
						"Lịch hẹn gốc phải có trạng thái COMPLETED.",
					)

		return cleaned_data
