from datetime import date, time, timedelta
from decimal import Decimal
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from clinic.models import Employee, Service, WorkSchedule


def _pick_choice(model_cls, field_name, preferred=(), fallback=None):
    field = model_cls._meta.get_field(field_name)
    choices = [c[0] for c in (field.choices or [])]
    if not choices:
        return fallback
    for pref in preferred:
        if pref in choices:
            return pref
    return choices[0]


class Command(BaseCommand):
    help = (
        "Seed dữ liệu mẫu cơ bản cho phòng khám (chỉ chạy khi DEBUG=True; "
        "phạm vi N5: Employee, Service, WorkSchedule) - idempotent & kiểm tra tính hợp lệ bản ghi hiện có."
    )

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "seed_demo_clinic chỉ được phép chạy khi settings.DEBUG=True (môi trường local/demo)."
            )

        active_emp_status = _pick_choice(
            Employee, "status", preferred=("working", "WORKING", "ACTIVE", "active"), fallback="working"
        )
        gender_val = _pick_choice(
            Employee, "gender", preferred=("male", "M", "MALE", "Nam", "other"), fallback="male"
        )
        doc_role = _pick_choice(
            Employee, "job_title", preferred=("doctor", "DOCTOR", "Bác sĩ"), fallback="doctor"
        )
        rec_role = _pick_choice(
            Employee, "job_title", preferred=("receptionist", "RECEPTIONIST", "Lễ tân"), fallback="receptionist"
        )

        # 1. Bác sĩ demo NV-DEMO-BS01: kiểm tra job_title, status, specialty, license_no
        doctor_code = "NV-DEMO-BS01"
        doctor = Employee.objects.filter(code=doctor_code).first()
        if doctor is None:
            doctor = Employee.objects.create(
                code=doctor_code,
                full_name="BS. Nguyễn Minh Khoa",
                dob=date(1992, 5, 15),
                gender=gender_val,
                phone="0905111222",
                email="bs.khoa.demo@thanhtich.local",
                address="Đà Nẵng",
                hire_date=date(2025, 1, 10),
                job_title=doc_role,
                specialty="Nha khoa tổng quát",
                license_no="001234/QNG-CCHN",
                status=active_emp_status,
            )
            self.stdout.write(self.style.SUCCESS(f"Employee bác sĩ {doctor_code}: CREATED"))
        else:
            errors = []
            if str(doctor.job_title).lower() != str(doc_role).lower():
                errors.append(f"job_title='{doctor.job_title}' (yêu cầu '{doc_role}')")
            if str(doctor.status).lower() != "working":
                errors.append(f"status='{doctor.status}' (yêu cầu 'working')")
            if not (doctor.specialty and doctor.specialty.strip()):
                errors.append("thiếu specialty")
            if not (doctor.license_no and doctor.license_no.strip()):
                errors.append("thiếu license_no")
            if errors:
                raise CommandError(
                    f"Bản ghi {doctor_code} đã tồn tại nhưng không khớp yêu cầu: {', '.join(errors)}. "
                    f"Dữ liệu hiện tại được giữ nguyên."
                )
            self.stdout.write(self.style.SUCCESS(f"Employee bác sĩ {doctor_code}: EXISTS & VALID (giữ nguyên)"))

        # 2. Lễ tân demo NV-DEMO-LT01: kiểm tra job_title và status
        rec_code = "NV-DEMO-LT01"
        receptionist = Employee.objects.filter(code=rec_code).first()
        if receptionist is None:
            receptionist = Employee.objects.create(
                code=rec_code,
                full_name="Trần Thu Hà",
                dob=date(1996, 8, 20),
                gender=gender_val,
                phone="0905333444",
                email="lt.ha.demo@thanhtich.local",
                address="Đà Nẵng",
                hire_date=date(2025, 2, 1),
                job_title=rec_role,
                specialty="",
                license_no="",
                status=active_emp_status,
            )
            self.stdout.write(self.style.SUCCESS(f"Employee lễ tân {rec_code}: CREATED"))
        else:
            rec_errors = []
            if str(receptionist.job_title).lower() != str(rec_role).lower():
                rec_errors.append(f"job_title='{receptionist.job_title}' (yêu cầu '{rec_role}')")
            if str(receptionist.status).lower() != "working":
                rec_errors.append(f"status='{receptionist.status}' (yêu cầu 'working')")
            if rec_errors:
                raise CommandError(
                    f"Bản ghi {rec_code} đã tồn tại nhưng không khớp yêu cầu: {', '.join(rec_errors)}. "
                    f"Dữ liệu hiện tại được giữ nguyên."
                )
            self.stdout.write(self.style.SUCCESS(f"Employee lễ tân {rec_code}: EXISTS & VALID (giữ nguyên)"))

        # 3. Dịch vụ DV01: phải ACTIVE, 30 phút, 100.000 VNĐ
        srv_status = _pick_choice(Service, "status", preferred=("ACTIVE", "active"), fallback="ACTIVE")
        service = Service.objects.filter(code="DV01").first()
        if service is None:
            service = Service.objects.create(
                code="DV01",
                name="Khám tổng quát",
                description="Dịch vụ khám răng miệng tổng quát định kỳ (30 phút).",
                duration_minutes=30,
                price=Decimal("100000"),
                status=srv_status,
            )
            self.stdout.write(self.style.SUCCESS("Service DV01 (Khám tổng quát, 30 phút, 100000): CREATED"))
        else:
            srv_errors = []
            if str(service.status).upper() != "ACTIVE":
                srv_errors.append(f"status='{service.status}' (yêu cầu 'ACTIVE')")
            if service.price != Decimal("100000"):
                srv_errors.append(f"price={service.price} (yêu cầu 100000)")
            if service.duration_minutes != 30:
                srv_errors.append(f"duration_minutes={service.duration_minutes} (yêu cầu 30)")
            if srv_errors:
                raise CommandError(
                    f"Service DV01 đã tồn tại nhưng không khớp yêu cầu: {', '.join(srv_errors)}. "
                    f"Dữ liệu hiện tại được giữ nguyên."
                )
            self.stdout.write(self.style.SUCCESS("Service DV01: EXISTS & VALID (giữ nguyên)"))

        # 4. WorkSchedule SCHEDULED cho bác sĩ: yêu cầu khớp chính xác 08:00-08:30
        sched_status = _pick_choice(WorkSchedule, "status", preferred=("SCHEDULED", "scheduled"), fallback="SCHEDULED")
        shift_val = _pick_choice(
            WorkSchedule,
            "shift",
            preferred=("Sáng", "Sang", "MORNING", "morning"),
            fallback="Sáng",
        )
        target_date = timezone.localdate() + timedelta(days=1)
        start_t = time(8, 0)
        end_t = time(8, 30)

        overlapping_qs = WorkSchedule.objects.filter(
            employee=doctor,
            work_date=target_date,
            start_time__lt=end_t,
            end_time__gt=start_t,
        ).exclude(status__in=("CANCELLED", "cancelled"))

        if overlapping_qs.exists():
            exact_matches = [
                s for s in overlapping_qs
                if str(s.status).upper() == "SCHEDULED" and s.start_time == start_t and s.end_time == end_t
            ]
            invalid_sched = [
                f"id={s.id} (status='{s.status}', {s.start_time}-{s.end_time})"
                for s in overlapping_qs
                if not (str(s.status).upper() == "SCHEDULED" and s.start_time == start_t and s.end_time == end_t)
            ]
            if invalid_sched or len(exact_matches) != 1:
                raise CommandError(
                    f"WorkSchedule giao khung giờ {target_date} {start_t}-{end_t} của {doctor_code} chưa khớp chính xác "
                    f"(yêu cầu SCHEDULED đúng 08:00:00-08:30:00): {', '.join(invalid_sched) or f'số bản ghi={len(exact_matches)}'}. "
                    f"Dữ liệu hiện tại được giữ nguyên."
                )
            self.stdout.write(
                self.style.SUCCESS(
                    f"WorkSchedule ({doctor_code}, {target_date} {start_t}-{end_t}): EXISTS & EXACT MATCH (giữ nguyên)."
                )
            )
        else:
            WorkSchedule.objects.create(
                employee=doctor,
                work_date=target_date,
                shift=shift_val,
                start_time=start_t,
                end_time=end_t,
                status=sched_status,
            )
            self.stdout.write(
                self.style.SUCCESS(
                    f"WorkSchedule ({doctor_code}, {target_date} {start_t}-{end_t}): CREATED ({sched_status})"
                )
            )
