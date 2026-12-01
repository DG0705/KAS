from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import Employee

from .models import Attendance, SiteVisit
from .services import auto_close_stale_attendance, punch_out_employee


@override_settings(OFFICE_ALLOWED_IPS=[], AUTO_PUNCH_OUT_SECRET="test-secret")
class AttendanceApiTests(APITestCase):
    def setUp(self):
        self.employee = Employee.objects.create_user(
            email="employee@example.com",
            password="StrongPass123!",
            name="Demo Employee",
            phone="9876543210",
        )
        self.other_employee = Employee.objects.create_user(
            email="other@example.com",
            password="StrongPass123!",
            name="Other Employee",
        )

    def authenticate(self, email="employee@example.com"):
        login_response = self.client.post(
            reverse("accounts:login"),
            {"email": email, "password": "StrongPass123!"},
            format="json",
        )
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {login_response.data['access']}"
        )

    def punch_in(
        self,
        attendance_type=Attendance.AttendanceType.SITE,
        latitude="28.613900",
        longitude="77.209000",
        remote_addr=None,
    ):
        payload = {"attendance_type": attendance_type}
        if latitude is not None:
            payload["latitude"] = latitude
        if longitude is not None:
            payload["longitude"] = longitude
        extra = {"REMOTE_ADDR": remote_addr} if remote_addr else {}
        return self.client.post(
            reverse("attendance:punch-in"),
            payload,
            format="json",
            **extra,
        )

    def test_attendance_flow_punch_in_history_and_punch_out(self):
        self.authenticate()

        punch_in_response = self.punch_in()

        self.assertEqual(punch_in_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(punch_in_response.data["message"], "Punch in successful.")
        self.assertEqual(
            punch_in_response.data["attendance"]["attendance_type"],
            Attendance.AttendanceType.SITE,
        )
        self.assertEqual(
            punch_in_response.data["attendance"]["status"],
            Attendance.Status.PRESENT,
        )
        attendance = Attendance.objects.get(
            id=punch_in_response.data["attendance"]["id"]
        )
        self.assertEqual(attendance.employee, self.employee)
        self.assertIsNone(attendance.punch_out)
        self.assertTrue(punch_in_response.data["attendance"]["is_incomplete"])

        history_response = self.client.get(reverse("attendance:history"))

        self.assertEqual(history_response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(history_response.data), 1)
        self.assertEqual(history_response.data[0]["id"], attendance.id)
        self.assertTrue(history_response.data[0]["is_incomplete"])
        self.assertIsNone(history_response.data[0]["working_hours"])

        punch_out_response = self.client.post(reverse("attendance:punch-out"))

        self.assertEqual(punch_out_response.status_code, status.HTTP_200_OK)
        self.assertEqual(punch_out_response.data["message"], "Punch out successful.")
        self.assertIsNotNone(punch_out_response.data["punch_out"])

        attendance.refresh_from_db()
        self.assertEqual(attendance.status, Attendance.Status.COMPLETED)
        self.assertEqual(
            attendance.punch_out_source, Attendance.PunchOutSource.EMPLOYEE
        )
        self.assertIsNotNone(attendance.punch_out)
        self.assertFalse(punch_out_response.data["attendance"]["is_incomplete"])

    def test_punch_in_requires_authentication(self):
        response = self.punch_in()

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_duplicate_punch_in_is_rejected(self):
        self.authenticate()
        first_response = self.punch_in()
        second_response = self.punch_in()

        self.assertEqual(first_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already punched in", str(second_response.data).lower())
        self.assertEqual(Attendance.objects.count(), 1)

    def test_punch_out_without_open_attendance_is_rejected(self):
        self.authenticate()

        response = self.client.post(reverse("attendance:punch-out"))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("no active punch-in", str(response.data).lower())

    def test_double_punch_out_is_rejected(self):
        self.authenticate()
        self.punch_in()
        first = self.client.post(reverse("attendance:punch-out"))
        second = self.client.post(reverse("attendance:punch-out"))

        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("no active punch-in", str(second.data).lower())

    def test_punch_out_cannot_use_another_employees_session(self):
        self.authenticate()
        self.punch_in()

        self.authenticate(email="other@example.com")
        response = self.client.post(reverse("attendance:punch-out"))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        attendance = Attendance.objects.get(employee=self.employee)
        self.assertIsNone(attendance.punch_out)

    def test_invalid_attendance_type_and_missing_site_gps_are_rejected(self):
        self.authenticate()

        invalid_type_response = self.client.post(
            reverse("attendance:punch-in"),
            {
                "latitude": "28.613900",
                "longitude": "77.209000",
                "attendance_type": "remote",
            },
            format="json",
        )
        missing_gps_response = self.client.post(
            reverse("attendance:punch-in"),
            {"attendance_type": Attendance.AttendanceType.SITE},
            format="json",
        )
        invalid_gps_response = self.client.post(
            reverse("attendance:punch-in"),
            {
                "latitude": "91.000000",
                "longitude": "77.209000",
                "attendance_type": Attendance.AttendanceType.SITE,
            },
            format="json",
        )

        self.assertEqual(
            invalid_type_response.status_code, status.HTTP_400_BAD_REQUEST
        )
        self.assertEqual(missing_gps_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(invalid_gps_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Attendance.objects.count(), 0)

    @override_settings(OFFICE_ALLOWED_IPS=["203.0.113.10"])
    def test_office_punch_in_requires_an_allowed_ip(self):
        self.authenticate()

        denied = self.punch_in(
            attendance_type=Attendance.AttendanceType.OFFICE,
            latitude=None,
            longitude=None,
            remote_addr="198.51.100.7",
        )
        allowed = self.punch_in(
            attendance_type=Attendance.AttendanceType.OFFICE,
            latitude=None,
            longitude=None,
            remote_addr="203.0.113.10",
        )

        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(allowed.status_code, status.HTTP_201_CREATED)

    def test_history_returns_only_authenticated_employee_records_latest_first(self):
        self.authenticate()
        older_record = Attendance.objects.create(
            employee=self.employee,
            punch_in=timezone.now() - timedelta(days=1),
            punch_out=timezone.now() - timedelta(days=1) + timedelta(hours=2),
            latitude="28.613900",
            longitude="77.209000",
            attendance_type=Attendance.AttendanceType.OFFICE,
            status=Attendance.Status.COMPLETED,
        )
        newer_record = Attendance.objects.create(
            employee=self.employee,
            punch_in=timezone.now(),
            punch_out=timezone.now() + timedelta(hours=1),
            latitude="28.704100",
            longitude="77.102500",
            attendance_type=Attendance.AttendanceType.SITE,
            status=Attendance.Status.COMPLETED,
        )
        Attendance.objects.create(
            employee=self.other_employee,
            punch_in=timezone.now(),
            latitude="19.076000",
            longitude="72.877700",
            attendance_type=Attendance.AttendanceType.SITE,
            status=Attendance.Status.PRESENT,
        )

        response = self.client.get(reverse("attendance:history"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [record["id"] for record in response.data],
            [newer_record.id, older_record.id],
        )

    def test_model_rejects_punch_out_before_punch_in(self):
        now = timezone.now()
        attendance = Attendance(
            employee=self.employee,
            punch_in=now,
            punch_out=now - timedelta(minutes=5),
            latitude="28.613900",
            longitude="77.209000",
            attendance_type=Attendance.AttendanceType.SITE,
            status=Attendance.Status.COMPLETED,
        )

        with self.assertRaises(ValidationError):
            attendance.full_clean()

    def test_punch_out_service_rejects_invalid_future_punch_in(self):
        record = Attendance.objects.create(
            employee=self.employee,
            punch_in=timezone.now() + timedelta(hours=1),
            latitude="28.613900",
            longitude="77.209000",
            attendance_type=Attendance.AttendanceType.SITE,
            status=Attendance.Status.PRESENT,
        )

        with self.assertRaises(ValidationError):
            punch_out_employee(self.employee)

        record.refresh_from_db()
        self.assertIsNone(record.punch_out)

    def test_site_visit_starts_session_and_checkout_completes_it(self):
        self.authenticate()

        check_in = self.client.post(
            reverse("attendance:site-checkin"),
            {
                "client_name": "Acme Corp",
                "check_in_latitude": "28.613900",
                "check_in_longitude": "77.209000",
            },
            format="json",
        )

        self.assertEqual(check_in.status_code, status.HTTP_201_CREATED)
        self.assertTrue(check_in.data["punched_in"])
        visit = SiteVisit.objects.get(id=check_in.data["visit"]["id"])
        self.assertEqual(visit.status, SiteVisit.VisitStatus.IN_PROGRESS)
        self.assertIsNone(visit.departed_at)
        self.assertEqual(Attendance.objects.filter(employee=self.employee).count(), 1)

        duplicate = self.client.post(
            reverse("attendance:site-checkin"),
            {
                "client_name": "Another Client",
                "check_in_latitude": "28.613900",
                "check_in_longitude": "77.209000",
            },
            format="json",
        )
        self.assertEqual(duplicate.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Attendance.objects.filter(employee=self.employee).count(), 1)
        self.assertEqual(SiteVisit.objects.filter(employee=self.employee).count(), 1)

        check_out = self.client.post(
            reverse("attendance:site-checkout"),
            {"meeting_notes": "Discussed renewal."},
            format="json",
        )
        self.assertEqual(check_out.status_code, status.HTTP_200_OK)
        visit.refresh_from_db()
        self.assertEqual(visit.status, SiteVisit.VisitStatus.COMPLETED)
        self.assertIsNotNone(visit.departed_at)
        self.assertEqual(visit.meeting_notes, "Discussed renewal.")

    def test_site_visit_with_existing_open_attendance_does_not_duplicate(self):
        self.authenticate()
        self.punch_in(attendance_type=Attendance.AttendanceType.SITE)

        response = self.client.post(
            reverse("attendance:site-checkin"),
            {
                "client_name": "Acme Corp",
                "check_in_latitude": "28.613900",
                "check_in_longitude": "77.209000",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertFalse(response.data["punched_in"])
        self.assertEqual(Attendance.objects.filter(employee=self.employee).count(), 1)

    def test_site_visit_requires_client_name_and_does_not_create_attendance(self):
        self.authenticate()

        response = self.client.post(
            reverse("attendance:site-checkin"),
            {
                "check_in_latitude": "28.613900",
                "check_in_longitude": "77.209000",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Attendance.objects.count(), 0)
        self.assertEqual(SiteVisit.objects.count(), 0)

    def test_auto_punch_out_closes_only_previous_day_sessions(self):
        previous_day = timezone.now() - timedelta(days=2)
        stale_record = Attendance.objects.create(
            employee=self.employee,
            punch_in=previous_day,
            latitude="28.613900",
            longitude="77.209000",
            attendance_type=Attendance.AttendanceType.SITE,
            status=Attendance.Status.PRESENT,
        )
        active_record = Attendance.objects.create(
            employee=self.other_employee,
            punch_in=timezone.now(),
            latitude="28.613900",
            longitude="77.209000",
            attendance_type=Attendance.AttendanceType.SITE,
            status=Attendance.Status.PRESENT,
        )

        response = self.client.get(
            reverse("attendance:auto-punch-out"),
            HTTP_X_AUTO_PUNCH_OUT_SECRET="test-secret",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["closed_count"], 1)
        stale_record.refresh_from_db()
        active_record.refresh_from_db()
        self.assertEqual(stale_record.status, Attendance.Status.COMPLETED)
        self.assertEqual(
            stale_record.punch_out_source, Attendance.PunchOutSource.AUTO
        )
        self.assertIsNotNone(stale_record.punch_out)
        self.assertGreater(stale_record.punch_out, stale_record.punch_in)
        self.assertIsNone(active_record.punch_out)

    @override_settings(AUTO_PUNCH_OUT_SECRET="")
    def test_auto_punch_out_returns_503_when_not_configured(self):
        response = self.client.get(reverse("attendance:auto-punch-out"))

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

    def test_auto_punch_out_rejects_wrong_or_missing_secret(self):
        missing = self.client.get(reverse("attendance:auto-punch-out"))
        wrong = self.client.get(
            reverse("attendance:auto-punch-out"),
            HTTP_X_AUTO_PUNCH_OUT_SECRET="wrong",
        )

        self.assertEqual(missing.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(wrong.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_auto_close_service_updates_site_visits(self):
        previous_day = timezone.now() - timedelta(days=2)
        record = Attendance.objects.create(
            employee=self.employee,
            punch_in=previous_day,
            latitude="28.613900",
            longitude="77.209000",
            attendance_type=Attendance.AttendanceType.SITE,
            status=Attendance.Status.PRESENT,
        )
        visit = SiteVisit.objects.create(
            employee=self.employee,
            attendance=record,
            client_name="Acme Corp",
            arrived_at=previous_day,
            status=SiteVisit.VisitStatus.IN_PROGRESS,
        )

        closed = auto_close_stale_attendance()

        self.assertEqual(len(closed), 1)
        visit.refresh_from_db()
        self.assertEqual(visit.status, SiteVisit.VisitStatus.COMPLETED)
        self.assertIsNotNone(visit.departed_at)
        self.assertIn("Auto-closed", visit.meeting_notes)
