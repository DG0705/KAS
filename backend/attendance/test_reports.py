from datetime import date, datetime, timedelta
from io import BytesIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from accounts.models import Employee

from .models import Attendance
from .reporting import build_report_filename

# ---------------------------------------------------------------------------
# Fixed reference date
# ---------------------------------------------------------------------------
# Report statuses such as Absent / Future / No Record Yet depend on "today".
# Pinning the report reference date keeps the suite stable over time.
REPORT_TODAY = date(2027, 1, 1)


def local_dt(year, month, day, hour=0, minute=0):
    return timezone.make_aware(
        datetime(year, month, day, hour, minute), ZoneInfo(settings.TIME_ZONE)
    )


def workbook_from_response(response):
    return load_workbook(BytesIO(response.content), data_only=False)


def sheet(workbook, name):
    return workbook[name]


def daily_row(ws, day):
    for row in ws.iter_rows(min_row=7, values_only=False):
        value = row[1].value
        if isinstance(value, datetime):
            value = value.date()
        if value == day:
            return row
    raise AssertionError(f"Daily row not found for {day}")


def summary_value(ws, label):
    for row in ws.iter_rows(min_col=1, max_col=2, values_only=False):
        if row[0].value == label:
            return row[1].value
    raise AssertionError(f"Summary label not found: {label}")


def hours_to_minutes(value):
    hours, minutes = str(value).split(":")
    return int(hours) * 60 + int(minutes)


@override_settings(AUTO_PUNCH_OUT_SECRET="test-secret")
class AttendanceReportTests(TestCase):
    def setUp(self):
        self.admin = Employee.objects.create_superuser(
            email="admin@example.com",
            password="StrongPass123!",
            name="Admin User",
        )
        self.employee = Employee.objects.create_user(
            email="demo.employee@example.com",
            password="StrongPass123!",
            name="Demo Employee",
            phone="9876543210",
        )
        self.other_employee = Employee.objects.create_user(
            email="other@example.com",
            password="StrongPass123!",
            name="Other Employee",
        )
        self.client.force_login(self.admin)

        today_patcher = patch(
            "attendance.reporting.timezone.localdate",
            return_value=REPORT_TODAY,
        )
        today_patcher.start()
        self.addCleanup(today_patcher.stop)

    def create_session(
        self,
        start,
        end=None,
        employee=None,
        attendance_type=Attendance.AttendanceType.OFFICE,
        source=Attendance.PunchOutSource.EMPLOYEE,
    ):
        return Attendance.objects.create(
            employee=employee or self.employee,
            punch_in=start,
            punch_out=end,
            latitude="28.613900",
            longitude="77.209000",
            attendance_type=attendance_type,
            status=(
                Attendance.Status.COMPLETED
                if end is not None
                else Attendance.Status.PRESENT
            ),
            punch_out_source=source,
        )

    def post_report(self, **overrides):
        payload = {
            "employee": self.employee.id,
            "report_type": "monthly",
            "month": "12",
            "year": "2026",
        }
        payload.update(overrides)
        return self.client.post(reverse("attendance-report"), payload)

    def test_admin_can_download_monthly_report(self):
        self.create_session(local_dt(2026, 12, 1, 9), local_dt(2026, 12, 1, 13))
        self.create_session(local_dt(2026, 12, 2, 10), local_dt(2026, 12, 2, 18))

        response = self.post_report()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertIn(
            'filename="KAS_Attendance_Demo_Employee_2026-12.xlsx"',
            response["Content-Disposition"],
        )

        wb = workbook_from_response(response)
        self.assertEqual(
            wb.sheetnames, ["Daily Attendance", "Summary", "Session Details"]
        )
        daily = sheet(wb, "Daily Attendance")
        row = daily_row(daily, date(2026, 12, 1))
        self.assertEqual(row[3].value, "Demo Employee")
        self.assertEqual(row[4].value, local_dt(2026, 12, 1, 9).replace(tzinfo=None))
        self.assertEqual(row[5].value, local_dt(2026, 12, 1, 13).replace(tzinfo=None))
        self.assertEqual(row[6].value, "04:00")
        self.assertEqual(row[7].value, "Present")
        self.assertEqual(row[1].number_format, "DD-MM-YYYY")

        summary = sheet(wb, "Summary")
        self.assertEqual(summary_value(summary, "Employee Name"), "Demo Employee")
        self.assertEqual(summary_value(summary, "Employee ID"), self.employee.id)
        self.assertEqual(
            summary_value(summary, "Email"), "demo.employee@example.com"
        )
        self.assertEqual(
            summary_value(summary, "Total calendar days in reporting period"), 31
        )

    def test_non_admin_staff_cannot_download(self):
        staff_employee = Employee.objects.create_user(
            email="staff@example.com",
            password="StrongPass123!",
            name="Staff Employee",
            is_staff=True,
            role=Employee.Role.EMPLOYEE,
        )
        self.client.force_login(staff_employee)

        response = self.post_report()

        self.assertEqual(response.status_code, 403)

    def test_regular_employee_cannot_download(self):
        self.client.force_login(self.employee)

        response = self.post_report()

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_unauthenticated_user_cannot_download(self):
        self.client.logout()

        response = self.post_report()

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_monthly_filtering_excludes_other_months(self):
        self.create_session(local_dt(2026, 11, 30, 9), local_dt(2026, 11, 30, 10))
        self.create_session(local_dt(2026, 12, 1, 9), local_dt(2026, 12, 1, 11))
        self.create_session(local_dt(2027, 1, 1, 9), local_dt(2027, 1, 1, 10))

        response = self.post_report()
        wb = workbook_from_response(response)
        sessions = sheet(wb, "Session Details")

        dates = []
        for row in sessions.iter_rows(min_row=6, values_only=True):
            value = row[1]
            if isinstance(value, datetime):
                dates.append(value.date())
        self.assertEqual(dates, [date(2026, 12, 1)])

    def test_custom_date_range_filters_and_filename(self):
        self.create_session(local_dt(2026, 12, 4, 9), local_dt(2026, 12, 4, 10))
        self.create_session(local_dt(2026, 12, 5, 9), local_dt(2026, 12, 5, 15))
        self.create_session(local_dt(2026, 12, 8, 9), local_dt(2026, 12, 8, 10))

        response = self.post_report(
            report_type="custom",
            start_date="2026-12-05",
            end_date="2026-12-06",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "KAS_Attendance_Demo_Employee_2026-12-05_to_2026-12-06.xlsx",
            response["Content-Disposition"],
        )
        wb = workbook_from_response(response)
        summary = sheet(wb, "Summary")
        self.assertEqual(
            summary_value(summary, "Total calendar days in reporting period"), 2
        )
        self.assertEqual(
            summary_value(summary, "Working days (excludes paid weekly offs)"), 1
        )
        self.assertEqual(
            summary_value(summary, "Paid weekly off days (Sundays)"), 1
        )
        self.assertEqual(summary_value(summary, "Total working hours"), 6.0)
        daily = sheet(wb, "Daily Attendance")
        self.assertEqual(daily_row(daily, date(2026, 12, 5))[6].value, "06:00")
        sunday = daily_row(daily, date(2026, 12, 6))
        self.assertEqual(sunday[2].value, "Sunday")
        self.assertEqual(sunday[6].value, "00:00")
        self.assertEqual(sunday[7].value, "Paid Weekly Off")
        self.assertIsNone(sunday[4].value)
        self.assertIsNone(sunday[5].value)

    def test_no_attendance_records_generates_a_valid_workbook(self):
        response = self.post_report(month="1", year="2020")

        self.assertEqual(response.status_code, 200)
        wb = workbook_from_response(response)
        summary = sheet(wb, "Summary")
        self.assertEqual(
            summary_value(summary, "Total calendar days in reporting period"), 31
        )
        self.assertEqual(
            summary_value(summary, "Working days (excludes paid weekly offs)"), 27
        )
        self.assertEqual(
            summary_value(summary, "Paid weekly off days (Sundays)"), 4
        )
        self.assertEqual(summary_value(summary, "Days with recorded attendance"), 0)
        self.assertEqual(summary_value(summary, "Absent days (no record)"), 27)
        self.assertEqual(summary_value(summary, "Total working hours"), 0)

        daily = sheet(wb, "Daily Attendance")
        self.assertEqual(daily_row(daily, date(2020, 1, 15))[7].value, "Absent")
        sunday = daily_row(daily, date(2020, 1, 5))
        self.assertEqual(sunday[2].value, "Sunday")
        self.assertEqual(sunday[6].value, "00:00")
        self.assertEqual(sunday[7].value, "Paid Weekly Off")

    def test_multiple_sessions_are_summed_without_counting_the_break(self):
        self.create_session(local_dt(2026, 12, 2, 9), local_dt(2026, 12, 2, 13))
        self.create_session(local_dt(2026, 12, 2, 14), local_dt(2026, 12, 2, 18, 30))

        response = self.post_report()
        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")
        row = daily_row(daily, date(2026, 12, 2))

        self.assertEqual(row[4].value, local_dt(2026, 12, 2, 9).replace(tzinfo=None))
        self.assertEqual(
            row[5].value, local_dt(2026, 12, 2, 18, 30).replace(tzinfo=None)
        )
        self.assertEqual(row[6].value, "08:30")
        self.assertEqual(row[7].value, "Present")

        summary = sheet(wb, "Summary")
        self.assertEqual(summary_value(summary, "Completed sessions"), 2)
        self.assertEqual(summary_value(summary, "Total working hours"), 8.5)
        self.assertEqual(summary_value(summary, "Total working minutes"), 510)
        self.assertEqual(
            summary_value(summary, "Average working hours per attended day"), 8.5
        )

    def test_single_session_displays_hh_mm(self):
        self.create_session(local_dt(2026, 12, 1, 9), local_dt(2026, 12, 1, 18))

        response = self.post_report()
        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")
        row = daily_row(daily, date(2026, 12, 1))

        self.assertEqual(row[6].value, "09:00")
        self.assertEqual(row[7].value, "Present")

    def test_incomplete_session_is_flagged_and_not_counted(self):
        self.create_session(local_dt(2026, 12, 3, 9), local_dt(2026, 12, 3, 11))
        self.create_session(local_dt(2026, 12, 3, 14))

        response = self.post_report()
        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")
        row = daily_row(daily, date(2026, 12, 3))

        self.assertEqual(row[4].value, local_dt(2026, 12, 3, 9).replace(tzinfo=None))
        self.assertEqual(row[5].value, local_dt(2026, 12, 3, 11).replace(tzinfo=None))
        self.assertEqual(row[6].value, "02:00")
        self.assertEqual(row[7].value, "Incomplete")

        summary = sheet(wb, "Summary")
        self.assertEqual(summary_value(summary, "Completed sessions"), 1)
        self.assertEqual(summary_value(summary, "Incomplete sessions"), 1)
        self.assertEqual(summary_value(summary, "Total working hours"), 2.0)

    def test_midnight_crossing_session_is_counted_on_punch_in_date(self):
        self.create_session(
            local_dt(2026, 12, 4, 23), local_dt(2026, 12, 5, 1)
        )

        response = self.post_report()
        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")
        row = daily_row(daily, date(2026, 12, 4))

        self.assertEqual(row[4].value, local_dt(2026, 12, 4, 23).replace(tzinfo=None))
        self.assertEqual(row[5].value, local_dt(2026, 12, 5, 1).replace(tzinfo=None))
        self.assertEqual(row[6].value, "02:00")
        self.assertEqual(row[7].value, "Present")
        self.assertEqual(daily_row(daily, date(2026, 12, 5))[7].value, "Absent")

        sessions = sheet(wb, "Session Details")
        session_date = sessions.cell(row=6, column=2).value
        if isinstance(session_date, datetime):
            session_date = session_date.date()
        self.assertEqual(session_date, date(2026, 12, 4))
        self.assertIn("midnight", sessions.cell(row=6, column=14).value.lower())

    def test_invalid_timestamp_sequence_is_flagged_and_excluded(self):
        self.create_session(
            local_dt(2026, 12, 7, 10), local_dt(2026, 12, 7, 9)
        )

        response = self.post_report()
        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")
        row = daily_row(daily, date(2026, 12, 7))

        self.assertEqual(row[6].value, "00:00")
        self.assertEqual(row[7].value, "Invalid")

        summary = sheet(wb, "Summary")
        self.assertEqual(summary_value(summary, "Invalid sessions"), 1)
        self.assertEqual(summary_value(summary, "Total working hours"), 0)

    def test_auto_closed_session_is_flagged(self):
        self.create_session(
            local_dt(2026, 12, 7, 9),
            local_dt(2026, 12, 7, 18),
            source=Attendance.PunchOutSource.AUTO,
        )

        response = self.post_report()
        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")
        row = daily_row(daily, date(2026, 12, 7))

        self.assertEqual(row[7].value, "Present")
        summary = sheet(wb, "Summary")
        self.assertEqual(
            summary_value(summary, "Auto-closed sessions (not verified punch-outs)"),
            1,
        )
        sessions = sheet(wb, "Session Details")
        self.assertIn("auto-closed", sessions.cell(row=6, column=14).value.lower())

    def test_summary_reconciles_with_daily_rows_and_employee_details(self):
        self.create_session(local_dt(2026, 12, 8, 9), local_dt(2026, 12, 8, 12))
        self.create_session(
            local_dt(2026, 12, 8, 13),
            local_dt(2026, 12, 8, 17, 15),
            attendance_type=Attendance.AttendanceType.SITE,
        )
        self.create_session(local_dt(2026, 12, 9, 10), local_dt(2026, 12, 9, 11, 30))

        response = self.post_report()
        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")
        daily_minutes = sum(
            hours_to_minutes(row[6])
            for row in daily.iter_rows(min_row=7, values_only=True)
            if isinstance(row[1], (date, datetime))
        )
        summary = sheet(wb, "Summary")

        self.assertAlmostEqual(
            daily_minutes / 60,
            summary_value(summary, "Total working hours"),
            places=2,
        )
        self.assertEqual(summary_value(summary, "Completed sessions"), 3)
        self.assertEqual(summary_value(summary, "Office attendance days"), 2)
        self.assertEqual(summary_value(summary, "Site attendance days"), 1)
        self.assertEqual(summary_value(summary, "Employee Name"), "Demo Employee")
        self.assertEqual(summary_value(summary, "Email"), self.employee.email)

    def test_excel_formatting_is_applied(self):
        self.create_session(local_dt(2026, 12, 10, 9), local_dt(2026, 12, 10, 18))

        response = self.post_report()
        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")

        self.assertEqual(daily.freeze_panes, "A7")
        self.assertTrue(daily.auto_filter.ref.startswith("A6:"))
        row = daily_row(daily, date(2026, 12, 10))
        self.assertEqual(daily.cell(row=6, column=1).font.bold, True)
        self.assertEqual(row[1].number_format, "DD-MM-YYYY")
        self.assertEqual(row[4].number_format, "HH:MM AM/PM")
        self.assertEqual(row[5].number_format, "HH:MM AM/PM")
        self.assertEqual(row[7].font.bold, True)
        self.assertEqual(daily.column_dimensions["A"].width, 8)
        self.assertEqual(daily.column_dimensions["D"].width, 28)

    def test_sunday_monthly_report_is_paid_weekly_off(self):
        response = self.post_report()

        self.assertEqual(response.status_code, 200)
        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")

        sundays = [date(2026, 12, 6), date(2026, 12, 13), date(2026, 12, 20), date(2026, 12, 27)]
        for sunday in sundays:
            row = daily_row(daily, sunday)
            self.assertEqual(row[2].value, "Sunday")
            self.assertEqual(row[6].value, "00:00")
            self.assertEqual(row[7].value, "Paid Weekly Off")
            self.assertIsNone(row[4].value)
            self.assertIsNone(row[5].value)
            self.assertTrue(str(row[0].fill.start_color.rgb).endswith("EDEDED"))

        monday = daily_row(daily, date(2026, 12, 7))
        self.assertEqual(monday[7].value, "Absent")
        self.assertEqual(monday[6].value, "00:00")

        summary = sheet(wb, "Summary")
        self.assertEqual(
            summary_value(summary, "Total calendar days in reporting period"), 31
        )
        self.assertEqual(
            summary_value(summary, "Working days (excludes paid weekly offs)"), 27
        )
        self.assertEqual(
            summary_value(summary, "Paid weekly off days (Sundays)"), 4
        )
        self.assertEqual(summary_value(summary, "Absent days (no record)"), 27)

    def test_custom_range_includes_sunday_without_counting_it_as_absence(self):
        response = self.post_report(
            report_type="custom",
            start_date="2026-12-12",
            end_date="2026-12-14",
        )

        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")
        sunday = daily_row(daily, date(2026, 12, 13))
        self.assertEqual(sunday[7].value, "Paid Weekly Off")
        self.assertEqual(sunday[6].value, "00:00")
        self.assertEqual(daily_row(daily, date(2026, 12, 12))[7].value, "Absent")
        self.assertEqual(daily_row(daily, date(2026, 12, 14))[7].value, "Absent")

        summary = sheet(wb, "Summary")
        self.assertEqual(
            summary_value(summary, "Total calendar days in reporting period"), 3
        )
        self.assertEqual(
            summary_value(summary, "Working days (excludes paid weekly offs)"), 2
        )
        self.assertEqual(
            summary_value(summary, "Paid weekly off days (Sundays)"), 1
        )
        self.assertEqual(summary_value(summary, "Absent days (no record)"), 2)

    def test_sunday_attendance_record_is_kept_but_not_counted(self):
        self.create_session(local_dt(2026, 12, 13, 9), local_dt(2026, 12, 13, 17))

        response = self.post_report(
            report_type="custom",
            start_date="2026-12-13",
            end_date="2026-12-13",
        )

        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")
        row = daily_row(daily, date(2026, 12, 13))

        self.assertEqual(row[2].value, "Sunday")
        self.assertEqual(row[4].value, local_dt(2026, 12, 13, 9).replace(tzinfo=None))
        self.assertEqual(row[5].value, local_dt(2026, 12, 13, 17).replace(tzinfo=None))
        self.assertEqual(row[6].value, "00:00")
        self.assertEqual(row[7].value, "Paid Weekly Off")

        summary = sheet(wb, "Summary")
        self.assertEqual(summary_value(summary, "Total working hours"), 0)
        self.assertEqual(summary_value(summary, "Completed sessions"), 0)
        self.assertEqual(
            summary_value(summary, "Sessions on paid weekly off days (not counted)"), 1
        )
        self.assertEqual(summary_value(summary, "Days with recorded attendance"), 0)
        self.assertEqual(
            summary_value(summary, "Paid weekly off days (Sundays)"), 1
        )
        self.assertEqual(summary_value(summary, "Absent days (no record)"), 0)

        sessions = sheet(wb, "Session Details")
        self.assertIn("paid weekly off", sessions.cell(row=6, column=14).value.lower())
        self.assertEqual(Attendance.objects.count(), 1)

    def test_sunday_open_session_is_still_paid_weekly_off(self):
        self.create_session(local_dt(2026, 12, 13, 9))

        response = self.post_report(
            report_type="custom",
            start_date="2026-12-13",
            end_date="2026-12-13",
        )

        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")
        row = daily_row(daily, date(2026, 12, 13))

        self.assertEqual(row[2].value, "Sunday")
        self.assertEqual(row[4].value, local_dt(2026, 12, 13, 9).replace(tzinfo=None))
        self.assertIsNone(row[5].value)
        self.assertEqual(row[6].value, "00:00")
        self.assertEqual(row[7].value, "Paid Weekly Off")

        summary = sheet(wb, "Summary")
        self.assertEqual(summary_value(summary, "Incomplete sessions"), 0)
        self.assertEqual(summary_value(summary, "Total working hours"), 0)
        self.assertEqual(
            summary_value(summary, "Sessions on paid weekly off days (not counted)"), 1
        )

    def test_report_generation_does_not_create_records(self):
        self.create_session(local_dt(2026, 12, 1, 9), local_dt(2026, 12, 1, 10))
        before = Attendance.objects.count()

        self.post_report()

        self.assertEqual(Attendance.objects.count(), before)

    def test_future_and_today_statuses_are_preserved(self):
        response = self.post_report(
            report_type="custom",
            start_date="2027-01-01",
            end_date="2027-01-02",
        )

        wb = workbook_from_response(response)
        daily = sheet(wb, "Daily Attendance")
        self.assertEqual(daily_row(daily, date(2027, 1, 1))[7].value, "No Record Yet")
        self.assertEqual(daily_row(daily, date(2027, 1, 2))[7].value, "Future")

    def test_end_date_before_start_date_is_rejected(self):
        response = self.post_report(
            report_type="custom",
            start_date="2026-12-10",
            end_date="2026-12-01",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "End date cannot be earlier than start date",
            response.content.decode(),
        )
        self.assertNotIn(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            response.get("Content-Type", ""),
        )

    def test_missing_employee_is_rejected(self):
        response = self.post_report(employee="")

        self.assertEqual(response.status_code, 200)
        self.assertIn("required", response.content.decode().lower())

    def test_invalid_month_is_rejected(self):
        response = self.post_report(month="13", year="2026")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Select a valid choice", response.content.decode())

    def test_report_page_is_available_to_admin(self):
        response = self.client.get(reverse("attendance-report"))

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("Attendance Reports", content)
        self.assertIn("Generate &amp; Download Excel", content)
        self.assertIn("id_employee", content)

    def test_filename_sanitization(self):
        filename = build_report_filename(
            "O'Brien / Test Employee",
            date(2026, 12, 1),
            date(2026, 12, 31),
            "custom",
        )
        self.assertEqual(
            filename,
            "KAS_Attendance_O_Brien_Test_Employee_2026-12-01_to_2026-12-31.xlsx",
        )

    def test_employee_report_contains_only_requested_employee(self):
        self.create_session(
            local_dt(2026, 12, 11, 9),
            local_dt(2026, 12, 11, 10),
            employee=self.other_employee,
        )
        self.create_session(local_dt(2026, 12, 12, 9), local_dt(2026, 12, 12, 10))

        response = self.post_report()
        wb = workbook_from_response(response)
        sessions = sheet(wb, "Session Details")
        names = {
            row[4]
            for row in sessions.iter_rows(min_row=6, values_only=True)
            if row[4]
        }
        self.assertEqual(names, {"Demo Employee"})
