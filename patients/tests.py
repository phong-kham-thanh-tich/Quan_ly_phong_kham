from datetime import date
from unittest.mock import patch

from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from clinic.models import Employee
from patients.models import Patient, PatientAccountLink


class PatientCodeGenerationTests(TestCase):

    def create_patient(self):
        return Patient.objects.create(
            full_name="Nguyen Van A",
            dob=date(1995, 6, 15),
            gender="Nam",
            phone="0912345678",
        )

    def test_new_patient_gets_generated_code(self):
        patient = self.create_patient()

        expected_code = f"BN-{patient.pk:06d}"

        self.assertEqual(patient.code, expected_code)

    def test_existing_patient_keeps_original_code(self):
        patient = self.create_patient()
        original_code = patient.code

        patient.full_name = "Nguyen Van B"
        patient.save()
        patient.refresh_from_db()

        self.assertEqual(patient.code, original_code)

    def test_existing_patient_without_code_gets_new_code(self):
        patient = self.create_patient()

        Patient.objects.filter(pk=patient.pk).update(code="")
        patient.refresh_from_db()

        patient.full_name = "Nguyen Van C"
        patient.save(update_fields=["full_name"])
        patient.refresh_from_db()

        expected_code = f"BN-{patient.pk:06d}"

        self.assertEqual(patient.code, expected_code)


class PatientWorkflowTests(TestCase):

    def setUp(self):
        self.patient_user = User.objects.create_user(
            login_id="0900000001",
            password="Test@12345",
            role=User.Role.PATIENT,
        )

        self.receptionist_user = self.create_staff_user(
            job_title=Employee.JobTitle.RECEPTIONIST,
            role=User.Role.RECEPTIONIST,
            login_id="le_tan1",
        )

        self.cashier_user = self.create_staff_user(
            job_title=Employee.JobTitle.CASHIER,
            role=User.Role.CASHIER,
            login_id="thu_ngan1",
        )

        self.doctor_user = self.create_staff_user(
            job_title=Employee.JobTitle.DOCTOR,
            role=User.Role.DOCTOR,
            login_id="bac_si1",
        )

    def create_staff_user(self, job_title, role, login_id):
        code = f"EMP-{job_title.upper()}"

        employee = Employee.objects.create(
            code=code,
            full_name=f"Nhan vien {job_title}",
            dob=date(1985, 1, 1),
            gender=Employee.Gender.MALE,
            phone="0901111111",
            email=f"{login_id}@test.local",
            address="Da Nang",
            hire_date=date(2020, 1, 1),
            job_title=job_title,
            specialty="Nha khoa tong quat" if job_title == Employee.JobTitle.DOCTOR else "",
            license_no="CCHN-TEST" if job_title == Employee.JobTitle.DOCTOR else "",
        )

        return User.objects.create_user(
            login_id=login_id,
            password="Test@12345",
            role=role,
            employee=employee,
        )

    def create_patient_profile(self, phone="0987654321"):
        return Patient.objects.create(
            full_name="Nguyen Van A",
            dob=date(1995, 6, 15),
            gender="Nam",
            phone=phone,
            medical_alerts="",
        )

    def link_patient(self, user, patient):
        return PatientAccountLink.objects.create(
            user=user,
            patient=patient,
            relationship=PatientAccountLink.Relationship.SELF,
            linked_by=user,
        )

    def test_patient_only_sees_own_linked_profiles(self):
        own_patient = self.create_patient_profile("0987654321")
        other_patient = self.create_patient_profile("0987654322")

        other_user = User.objects.create_user(
            login_id="0900000002",
            password="Test@12345",
            role=User.Role.PATIENT,
        )

        self.link_patient(self.patient_user, own_patient)
        self.link_patient(other_user, other_patient)

        self.client.force_login(self.patient_user)

        captured = {}

        def fake_render(request, template_name, context=None, **kwargs):
            captured.update(context or {})
            return HttpResponse("OK")

        with patch("patients.views.render", side_effect=fake_render):
            response = self.client.get(reverse("patients:index"))

        self.assertEqual(response.status_code, 200)

        visible_ids = set(
            captured["patients"].values_list("pk", flat=True)
        )

        self.assertEqual(visible_ids, {own_patient.pk})

    def test_patient_cannot_view_other_patient_profile(self):
        other_patient = self.create_patient_profile()

        self.client.force_login(self.patient_user)

        response = self.client.get(
            reverse(
                "patients:detail",
                kwargs={"patient_id": other_patient.pk},
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_cashier_cannot_access_patient_module(self):
        self.client.force_login(self.cashier_user)

        response = self.client.get(reverse("patients:index"))

        self.assertEqual(response.status_code, 403)

    def test_doctor_cannot_access_patient_module_directly(self):
        self.client.force_login(self.doctor_user)

        response = self.client.get(reverse("patients:index"))

        self.assertEqual(response.status_code, 403)

    def test_receptionist_can_view_all_patient_profiles(self):
        patient1 = self.create_patient_profile("0987654321")
        patient2 = self.create_patient_profile("0987654322")

        self.client.force_login(self.receptionist_user)

        captured = {}

        def fake_render(request, template_name, context=None, **kwargs):
            captured.update(context or {})
            return HttpResponse("OK")

        with patch("patients.views.render", side_effect=fake_render):
            response = self.client.get(reverse("patients:index"))

        self.assertEqual(response.status_code, 200)

        visible_ids = set(
            captured["patients"].values_list("pk", flat=True)
        )

        self.assertEqual(visible_ids, {patient1.pk, patient2.pk})

    def test_patient_creating_profile_gets_automatic_link(self):
        self.client.force_login(self.patient_user)

        response = self.client.post(
            reverse("patients:create"),
            {
                "full_name": "Tran Thi B",
                "dob": "1995-06-15",
                "gender": "Nu",
                "phone": "0981234567",
                "medical_alerts": "",
                "relationship": PatientAccountLink.Relationship.SELF,
            },
        )

        self.assertEqual(response.status_code, 302)

        patient = Patient.objects.get(phone="0981234567")

        self.assertTrue(
            PatientAccountLink.objects.filter(
                user=self.patient_user,
                patient=patient,
                status=PatientAccountLink.Status.ACTIVE,
            ).exists()
        )

    def test_updating_medical_alerts_resets_doctor_confirmation(self):
        patient = self.create_patient_profile()

        patient.medical_alerts = "Dị ứng thuốc A"
        patient.medical_alerts_status = (
            Patient.MedicalAlertsStatus.DOCTOR_CONFIRMED
        )
        patient.medical_alerts_confirmed_by = self.doctor_user
        patient.medical_alerts_confirmed_at = timezone.now()
        patient.save()

        self.link_patient(self.patient_user, patient)
        self.client.force_login(self.patient_user)

        response = self.client.post(
            reverse(
                "patients:update",
                kwargs={"patient_id": patient.pk},
            ),
            {
                "full_name": patient.full_name,
                "dob": "1995-06-15",
                "gender": "Nam",
                "phone": patient.phone,
                "medical_alerts": "Dị ứng thuốc B",
            },
        )

        self.assertEqual(response.status_code, 302)

        patient.refresh_from_db()

        self.assertEqual(
            patient.medical_alerts_status,
            Patient.MedicalAlertsStatus.PATIENT_REPORTED,
        )
        self.assertIsNone(patient.medical_alerts_confirmed_by)
        self.assertIsNone(patient.medical_alerts_confirmed_at)

    def test_receptionist_can_link_existing_patient_profile(self):
        patient = self.create_patient_profile()

        self.client.force_login(self.receptionist_user)

        response = self.client.post(
            reverse(
                "patients:link_account",
                kwargs={"patient_id": patient.pk},
            ),
            {
                "user": self.patient_user.pk,
                "relationship": PatientAccountLink.Relationship.SELF,
            },
        )

        self.assertEqual(response.status_code, 302)

        link = PatientAccountLink.objects.get(patient=patient)

        self.assertEqual(link.user, self.patient_user)
        self.assertEqual(link.linked_by, self.receptionist_user)

    def test_patient_cannot_link_existing_profile(self):
        patient = self.create_patient_profile()

        self.client.force_login(self.patient_user)

        response = self.client.post(
            reverse(
                "patients:link_account",
                kwargs={"patient_id": patient.pk},
            ),
            {
                "user": self.patient_user.pk,
                "relationship": PatientAccountLink.Relationship.SELF,
            },
        )

        self.assertEqual(response.status_code, 403)