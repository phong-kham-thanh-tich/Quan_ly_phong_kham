from datetime import date

from django.test import TestCase

from patients.models import Patient


class PatientCodeGenerationTests(TestCase):

    def create_patient(self):
        return Patient.objects.create(
            full_name="Nguyen Van A",
            dob=date(1995, 6, 15),
            gender="Nam",
            phone="0912345678",
        )

    def test_new_patient_gets_generated_code(self):
        """Hồ sơ mới phải được cấp mã BN theo ID."""
        patient = self.create_patient()

        expected_code = f"BN-{patient.pk:06d}"

        self.assertEqual(patient.code, expected_code)

    def test_existing_patient_keeps_original_code(self):
        """Cập nhật hồ sơ không được làm thay đổi mã đã cấp."""
        patient = self.create_patient()
        original_code = patient.code

        patient.full_name = "Nguyen Van B"
        patient.save()

        patient.refresh_from_db()

        self.assertEqual(patient.code, original_code)

    def test_existing_patient_without_code_gets_new_code(self):
        """Hồ sơ cũ chưa có mã phải được cấp mã khi cập nhật."""
        patient = self.create_patient()

        # Giả lập hồ sơ cũ chưa có mã.
        Patient.objects.filter(pk=patient.pk).update(code="")
        patient.refresh_from_db()

        patient.full_name = "Nguyen Van C"
        patient.save(update_fields=["full_name"])

        patient.refresh_from_db()

        expected_code = f"BN-{patient.pk:06d}"

        self.assertEqual(patient.code, expected_code)