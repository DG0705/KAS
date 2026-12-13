"""Employee-wise attendance Excel reporting.

The report engine is intentionally server-side and authoritative. It reads the
stored ``Attendance`` records, groups them by the employee's local calendar date
(``settings.TIME_ZONE``) and builds a formatted ``.xlsx`` workbook.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from django.conf import settings
from django.utils import timezone

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .models import Attendance
from .services import PAID_WEEKLY_OFF_STATUS, is_paid_weekly_off, local_day_bounds

# ---------------------------------------------------------------------------
# Presentation constants
# ---------------------------------------------------------------------------

BRAND_COLOUR = "1F6F5B"
BRAND_DARK = "154C3F"
HEADER_FILL = PatternFill("solid", fgColor=BRAND_COLOUR)
HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
TITLE_FONT = Font(color="FFFFFF", bold=True, size=16)
SUBTITLE_FONT = Font(color="FFFFFF", bold=True, size=11)
LABEL_FONT = Font(bold=True, color="1F2933")
SECTION_FONT = Font(bold=True, color="FFFFFF", size=11)
SECTION_FILL = PatternFill("solid", fgColor=BRAND_DARK)
ALT_FILL = PatternFill("solid", fgColor="F2F7F5")
INCOMPLETE_FILL = PatternFill("solid", fgColor="FFF1CC")
INVALID_FILL = PatternFill("solid", fgColor="FADBD8")
AUTO_FILL = PatternFill("solid", fgColor="DDEBF7")
ABSENT_FILL = PatternFill("solid", fgColor="FBE3E3")
PRESENT_FILL = PatternFill("solid", fgColor="E4F2E8")
SUNDAY_FILL = PatternFill("solid", fgColor="EDEDED")
FUTURE_FILL = PatternFill("solid", fgColor="FFFFFF")
THIN_BORDER = Border(
    left=Side(style="thin", color="D0D7DE"),
    right=Side(style="thin", color="D0D7DE"),
    top=Side(style="thin", color="D0D7DE"),
    bottom=Side(style="thin", color="D0D7DE"),
)
WRAP_ALIGNMENT = Alignment(vertical="top", wrap_text=True)
CENTER_ALIGNMENT = Alignment(horizontal="center", vertical="center", wrap_text=True)

DATE_FORMAT = "DD-MM-YYYY"
TIME_FORMAT = "HH:MM AM/PM"
DATETIME_FORMAT = "DD-MM-YYYY HH:MM AM/PM"
DATETIME_DISPLAY_FORMAT = "%d-%m-%Y %I:%M %p"
HOURS_FORMAT = "0.00"
DURATION_FORMAT = "[h]:mm"
MINUTES_FORMAT = "0"

DAILY_HEADERS = [
    "Sr. No.",
    "Date",
    "Day",
    "Employee Name",
    "Punch In",
    "Punch Out",
    "Working Hours",
    "Attendance Status",
]

SESSION_HEADERS = [
    "Sr. No.",
    "Date",
    "Day",
    "Session",
    "Employee Name",
    "Employee ID",
    "Punch In",
    "Punch Out",
    "Attendance Type",
    "Session Status",
    "Total Working Hours",
    "Total Working Time",
    "Punch Out Source",
    "Remarks",
]

DAILY_WIDTHS = [8, 13, 12, 28, 14, 14, 16, 22]
SESSION_WIDTHS = [8, 13, 12, 9, 24, 12, 22, 22, 16, 24, 18, 18, 24, 52]


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class SessionDetail:
    record: Attendance
    local_date: date
    status: str
    duration_seconds: int
    remark: str
    crosses_midnight: bool = False
    is_incomplete: bool = False
    is_invalid: bool = False
    is_auto_closed: bool = False
    is_paid_weekly_off: bool = False


@dataclass
class DailyAttendance:
    day: date
    sessions: list[SessionDetail] = field(default_factory=list)
    first_punch_in: datetime | None = None
    last_punch_out: datetime | None = None
    total_seconds: int = 0
    status: str = "Absent"
    remarks: list[str] = field(default_factory=list)
    is_paid_weekly_off: bool = False

    @property
    def attendance_types(self) -> list[str]:
        known = {session.record.attendance_type for session in self.sessions}
        labels = []
        if Attendance.AttendanceType.OFFICE in known:
            labels.append("Office")
        if Attendance.AttendanceType.SITE in known:
            labels.append("Site")
        return labels

    @property
    def attendance_type_label(self) -> str:
        labels = self.attendance_types
        if not labels:
            return "-"
        return " / ".join(labels)

    @property
    def has_office(self) -> bool:
        return Attendance.AttendanceType.OFFICE in {
            session.record.attendance_type for session in self.sessions
        }

    @property
    def has_site(self) -> bool:
        return Attendance.AttendanceType.SITE in {
            session.record.attendance_type for session in self.sessions
        }


@dataclass
class ReportSummary:
    total_days: int
    working_days: int
    paid_weekly_off_days: int
    attended_days: int
    absent_days: int
    sessions_on_paid_weekly_off: int
    completed_sessions: int
    incomplete_sessions: int
    invalid_sessions: int
    auto_closed_sessions: int
    anomaly_sessions: int
    total_seconds: int
    total_minutes: int
    total_hours: float
    average_hours_per_attended_day: float
    office_days: int
    site_days: int


@dataclass
class ReportBundle:
    employee: object
    start_date: date
    end_date: date
    report_type: str
    report_label: str
    daily_rows: list[DailyAttendance]
    sessions: list[SessionDetail]
    summary: ReportSummary
    generated_at: datetime

    @property
    def filename(self) -> str:
        return build_report_filename(
            self.employee.name, self.start_date, self.end_date, self.report_type
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _to_local_naive(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return timezone.localtime(value, timezone.get_current_timezone()).replace(
        tzinfo=None
    )


def _format_local_time(value: datetime | None) -> str:
    local = _to_local_naive(value)
    return local.strftime("%I:%M %p").lstrip("0") if local else "-"


def _safe_filename(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", ascii_value).strip("_")
    return (cleaned or "Employee")[:80]


def build_report_filename(
    employee_name: str,
    start_date: date,
    end_date: date,
    report_type: str,
) -> str:
    employee_part = _safe_filename(employee_name)
    if (
        report_type == "monthly"
        and start_date.year == end_date.year
        and start_date.month == end_date.month
    ):
        period = f"{start_date.year:04d}-{start_date.month:02d}"
    else:
        period = f"{start_date.isoformat()}_to_{end_date.isoformat()}"
    return f"KAS_Attendance_{employee_part}_{period}.xlsx"


def _seconds_to_duration_fraction(seconds: int) -> float:
    return seconds / 86400


def _decimal_hours(seconds: int) -> float:
    return round(seconds / 3600, 2)


def _format_hours_minutes(seconds: int) -> str:
    """Return a fixed ``HH:MM`` working-hours label (for example ``08:30``)."""
    total_minutes = int(round(seconds / 60))
    return f"{total_minutes // 60:02d}:{total_minutes % 60:02d}"


def _session_status_and_remark(record: Attendance) -> tuple[str, str, bool, bool, bool, bool, int]:
    """Return status, remark, incomplete, invalid, auto, cross-midnight, seconds."""
    local_in = timezone.localtime(record.punch_in, timezone.get_current_timezone())
    local_out = (
        timezone.localtime(record.punch_out, timezone.get_current_timezone())
        if record.punch_out
        else None
    )
    crosses_midnight = bool(local_out and local_out.date() > local_in.date())

    if record.punch_out is None:
        return (
            "Incomplete",
            f"Open session punched in at {_format_local_time(record.punch_in)}; "
            "not counted as a completed session.",
            True,
            False,
            False,
            crosses_midnight,
            0,
        )

    if record.punch_out <= record.punch_in:
        return (
            "Invalid",
            "Invalid timestamps: punch-out is not after punch-in; session excluded.",
            False,
            True,
            False,
            crosses_midnight,
            0,
        )

    seconds = int((record.punch_out - record.punch_in).total_seconds())
    is_auto = record.punch_out_source == Attendance.PunchOutSource.AUTO
    remarks = []
    if is_auto:
        remarks.append(
            "Auto-closed by scheduled job; physical punch-out not verified."
        )
    if crosses_midnight:
        remarks.append(
            "Session crosses midnight; full elapsed hours are attributed to the "
            "punch-in date."
        )
    status = "Completed (auto-closed)" if is_auto else "Completed"
    return status, " ".join(remarks), False, False, is_auto, crosses_midnight, seconds


def collect_report_data(
    employee,
    start_date: date,
    end_date: date,
    report_type: str = "custom",
    report_label: str | None = None,
) -> ReportBundle:
    if end_date < start_date:
        raise ValueError("End date cannot be earlier than start date.")

    tz = timezone.get_current_timezone()
    start_dt, _ = local_day_bounds(start_date)
    _, end_dt = local_day_bounds(end_date)

    records = list(
        Attendance.objects.filter(
            employee=employee,
            punch_in__gte=start_dt,
            punch_in__lt=end_dt,
        )
        .select_related("employee")
        .order_by("punch_in", "id")
    )

    sessions: list[SessionDetail] = []
    by_date: dict[date, list[SessionDetail]] = {}

    for record in records:
        local_date = timezone.localtime(record.punch_in, tz).date()
        status, remark, incomplete, invalid, auto, crosses, seconds = (
            _session_status_and_remark(record)
        )
        session = SessionDetail(
            record=record,
            local_date=local_date,
            status=status,
            duration_seconds=seconds,
            remark=remark,
            crosses_midnight=crosses,
            is_incomplete=incomplete,
            is_invalid=invalid,
            is_auto_closed=auto,
            is_paid_weekly_off=is_paid_weekly_off(local_date),
        )
        sessions.append(session)
        by_date.setdefault(local_date, []).append(session)

    today = timezone.localdate()
    daily_rows: list[DailyAttendance] = []
    current = start_date
    while current <= end_date:
        paid_off = is_paid_weekly_off(current)
        row = DailyAttendance(
            day=current,
            sessions=by_date.get(current, []),
            is_paid_weekly_off=paid_off,
        )
        if row.sessions:
            completed = [s for s in row.sessions if not s.is_incomplete and not s.is_invalid]
            row.first_punch_in = min(s.record.punch_in for s in row.sessions)
            completed_outs = [
                s.record.punch_out for s in completed if s.record.punch_out is not None
            ]
            row.last_punch_out = max(completed_outs) if completed_outs else None
            row.total_seconds = (
                0 if paid_off else sum(s.duration_seconds for s in completed)
            )

            if len(row.sessions) > 1:
                row.remarks.append(f"{len(row.sessions)} attendance sessions.")
            if any(s.is_incomplete for s in row.sessions):
                row.remarks.append("Includes an open session that is not counted.")
            if any(s.is_auto_closed for s in row.sessions):
                row.remarks.append("Includes a record auto-closed by the scheduled job.")
            if any(s.is_invalid for s in row.sessions):
                row.remarks.append("Includes invalid timestamp data; excluded from totals.")
            if any(s.crosses_midnight for s in row.sessions):
                row.remarks.append("Includes a midnight-crossing session.")

            if paid_off:
                row.status = PAID_WEEKLY_OFF_STATUS
                row.remarks.append(
                    "Every Sunday is a paid weekly off; recorded attendance is "
                    "retained for audit but excluded from working-day and "
                    "working-hour totals."
                )
            elif any(s.is_incomplete for s in row.sessions):
                row.status = "Incomplete"
            elif completed:
                row.status = "Present"
            else:
                row.status = "Invalid"
        else:
            if paid_off:
                row.status = PAID_WEEKLY_OFF_STATUS
                row.remarks.append("Every Sunday is a paid weekly off.")
            elif current > today:
                row.status = "Future"
                row.remarks.append("Future date.")
            elif current == today:
                row.status = "No Record Yet"
                row.remarks.append("No attendance recorded yet for today.")
            else:
                row.status = "Absent"
                row.remarks.append("No attendance recorded.")

        daily_rows.append(row)
        current += timedelta(days=1)

    paid_off_sessions = [s for s in sessions if s.is_paid_weekly_off]
    counted_sessions = [s for s in sessions if not s.is_paid_weekly_off]
    completed_sessions = [
        s for s in counted_sessions if not s.is_incomplete and not s.is_invalid
    ]
    incomplete_sessions = [s for s in counted_sessions if s.is_incomplete]
    invalid_sessions = [s for s in counted_sessions if s.is_invalid]
    auto_closed_sessions = [s for s in completed_sessions if s.is_auto_closed]
    anomaly_sessions = incomplete_sessions + invalid_sessions + auto_closed_sessions

    total_seconds = sum(s.duration_seconds for s in completed_sessions)
    attended_days = sum(
        1 for row in daily_rows if row.sessions and not row.is_paid_weekly_off
    )
    paid_weekly_off_days = sum(1 for row in daily_rows if row.is_paid_weekly_off)
    summary = ReportSummary(
        total_days=len(daily_rows),
        working_days=len(daily_rows) - paid_weekly_off_days,
        paid_weekly_off_days=paid_weekly_off_days,
        attended_days=attended_days,
        absent_days=sum(1 for row in daily_rows if row.status == "Absent"),
        sessions_on_paid_weekly_off=len(paid_off_sessions),
        completed_sessions=len(completed_sessions),
        incomplete_sessions=len(incomplete_sessions),
        invalid_sessions=len(invalid_sessions),
        auto_closed_sessions=len(auto_closed_sessions),
        anomaly_sessions=len(anomaly_sessions),
        total_seconds=total_seconds,
        total_minutes=int(round(total_seconds / 60)),
        total_hours=_decimal_hours(total_seconds),
        average_hours_per_attended_day=(
            round(_decimal_hours(total_seconds) / attended_days, 2)
            if attended_days
            else 0.0
        ),
        office_days=sum(
            1 for row in daily_rows if row.has_office and not row.is_paid_weekly_off
        ),
        site_days=sum(
            1 for row in daily_rows if row.has_site and not row.is_paid_weekly_off
        ),
    )

    if report_label is None:
        report_label = (
            f"{start_date.strftime('%d-%m-%Y')} to {end_date.strftime('%d-%m-%Y')}"
        )

    return ReportBundle(
        employee=employee,
        start_date=start_date,
        end_date=end_date,
        report_type=report_type,
        report_label=report_label,
        daily_rows=daily_rows,
        sessions=sessions,
        summary=summary,
        generated_at=timezone.now(),
    )


# ---------------------------------------------------------------------------
# Workbook construction
# ---------------------------------------------------------------------------


def _merge_title(ws: Worksheet, row: int, text: str, last_column: int) -> None:
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_column)
    cell = ws.cell(row=row, column=1, value=text)
    cell.font = TITLE_FONT
    cell.fill = HEADER_FILL
    cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[row].height = 30


def _write_meta_line(
    ws: Worksheet,
    row: int,
    pairs: list[tuple[str, object]],
    last_column: int,
) -> None:
    column = 1
    for label, value in pairs:
        if column > last_column:
            break
        label_cell = ws.cell(row=row, column=column, value=label)
        label_cell.font = SUBTITLE_FONT
        label_cell.fill = HEADER_FILL
        label_cell.alignment = Alignment(horizontal="right", vertical="center")
        column += 1
        if column > last_column:
            break
        value_cell = ws.cell(row=row, column=column, value=value)
        value_cell.font = Font(bold=True, color="1F2933")
        value_cell.fill = HEADER_FILL
        value_cell.alignment = Alignment(horizontal="left", vertical="center")
        column += 1
    for col in range(1, last_column + 1):
        ws.cell(row=row, column=col).fill = PatternFill("solid", fgColor="E8F1EE")


def _write_header(ws: Worksheet, row: int, headers: list[str]) -> None:
    for index, header in enumerate(headers, start=1):
        cell = ws.cell(row=row, column=index, value=header)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER_ALIGNMENT
        cell.border = THIN_BORDER
    ws.row_dimensions[row].height = 32


def _set_widths(ws: Worksheet, widths: list[int]) -> None:
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(index)].width = width


def _apply_data_border(ws: Worksheet, row: int, column_count: int) -> None:
    for column in range(1, column_count + 1):
        ws.cell(row=row, column=column).border = THIN_BORDER


def _build_daily_sheet(wb: Workbook, bundle: ReportBundle) -> None:
    ws = wb.create_sheet("Daily Attendance")
    last_column = len(DAILY_HEADERS)
    _set_widths(ws, DAILY_WIDTHS)
    ws.sheet_view.showGridLines = False

    _merge_title(ws, 1, "KAS Employee Attendance Report", last_column)
    _write_meta_line(
        ws,
        2,
        [
            ("Employee:", bundle.employee.name),
            ("Reporting period:", bundle.report_label),
        ],
        last_column,
    )
    _write_meta_line(
        ws,
        3,
        [
            ("Report type:", bundle.report_type.title()),
            (
                "Generated:",
                _to_local_naive(bundle.generated_at).strftime(DATETIME_DISPLAY_FORMAT),
            ),
        ],
        last_column,
    )
    ws.merge_cells(
        start_row=4, start_column=1, end_row=4, end_column=last_column
    )
    rule_cell = ws.cell(
        row=4,
        column=1,
        value=(
            "Weekly off rule: every Sunday is a Paid Weekly Off. Sundays are not "
            "counted as working days or absences and do not reduce leave balances."
        ),
    )
    rule_cell.font = Font(italic=True, color="52606D")
    rule_cell.fill = PatternFill("solid", fgColor="F2F7F5")
    rule_cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[4].height = 22

    header_row = 6
    _write_header(ws, header_row, DAILY_HEADERS)
    ws.freeze_panes = "A7"

    status_styles = {
        "Present": (PRESENT_FILL, "1E6B3A"),
        PAID_WEEKLY_OFF_STATUS: (SUNDAY_FILL, "4D4D4D"),
        "Incomplete": (INCOMPLETE_FILL, "8A5A00"),
        "Invalid": (INVALID_FILL, "9C1C1C"),
        "Absent": (ABSENT_FILL, "9C1C1C"),
        "Future": (FUTURE_FILL, "7B8794"),
        "No Record Yet": (AUTO_FILL, "1F4E79"),
    }

    row_number = header_row + 1
    for index, row in enumerate(bundle.daily_rows, start=1):
        sr_cell = ws.cell(row=row_number, column=1, value=index)
        date_cell = ws.cell(row=row_number, column=2, value=row.day)
        date_cell.number_format = DATE_FORMAT
        day_cell = ws.cell(row=row_number, column=3, value=row.day.strftime("%A"))
        ws.cell(row=row_number, column=4, value=bundle.employee.name)

        if row.first_punch_in:
            first_cell = ws.cell(
                row=row_number, column=5, value=_to_local_naive(row.first_punch_in)
            )
            first_cell.number_format = TIME_FORMAT
        else:
            ws.cell(row=row_number, column=5, value=None)

        if row.last_punch_out:
            last_cell = ws.cell(
                row=row_number, column=6, value=_to_local_naive(row.last_punch_out)
            )
            last_cell.number_format = TIME_FORMAT
        else:
            ws.cell(row=row_number, column=6, value=None)

        hours_cell = ws.cell(
            row=row_number,
            column=7,
            value=_format_hours_minutes(row.total_seconds),
        )
        hours_cell.alignment = CENTER_ALIGNMENT

        status_cell = ws.cell(row=row_number, column=8, value=row.status)
        status_cell.alignment = CENTER_ALIGNMENT
        status_fill, status_colour = status_styles.get(
            row.status, (None, "1F2933")
        )
        status_cell.font = Font(bold=True, color=status_colour)

        if row.is_paid_weekly_off:
            fill = SUNDAY_FILL
        elif status_fill is not None:
            fill = status_fill
        elif any(session.is_auto_closed for session in row.sessions):
            fill = AUTO_FILL
        elif index % 2 == 0:
            fill = ALT_FILL
        else:
            fill = None
        if fill is not None:
            for column in range(1, last_column + 1):
                ws.cell(row=row_number, column=column).fill = fill

        for column in (1, 2, 3, 5, 6, 8):
            ws.cell(row=row_number, column=column).alignment = CENTER_ALIGNMENT
        ws.cell(row=row_number, column=4).alignment = Alignment(
            vertical="center", wrap_text=False
        )
        ws.row_dimensions[row_number].height = 20
        sr_cell.alignment = CENTER_ALIGNMENT
        day_cell.alignment = CENTER_ALIGNMENT
        _apply_data_border(ws, row_number, last_column)
        row_number += 1

    if row_number > header_row + 1:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(last_column)}{row_number - 1}"
    else:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(last_column)}{header_row}"

    footer_row = row_number + 1
    notes = [
        "Working hours sum only completed punch-in/punch-out sessions. Breaks between sessions are not counted; open sessions are Incomplete and excluded.",
        "Sessions are attributed to the local calendar date of their punch-in. A session crossing midnight is counted in full on its punch-in date.",
        "Every Sunday is a Paid Weekly Off: it is never Absent, does not count as a working day, and is excluded from working-hour totals. Any Sunday punch records are shown for reference only.",
        "Dates without a record are Absent only when they are not Sundays. Future dates are marked Future; today without a record is No Record Yet.",
    ]
    for note in notes:
        ws.merge_cells(
            start_row=footer_row,
            start_column=1,
            end_row=footer_row,
            end_column=last_column,
        )
        cell = ws.cell(row=footer_row, column=1, value=note)
        cell.font = Font(italic=True, size=9, color="52606D")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        footer_row += 1

    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{header_row}:{header_row}"


def _build_session_sheet(wb: Workbook, bundle: ReportBundle) -> None:
    ws = wb.create_sheet("Session Details")
    last_column = len(SESSION_HEADERS)
    _set_widths(ws, SESSION_WIDTHS)
    ws.sheet_view.showGridLines = False

    _merge_title(ws, 1, "KAS Attendance - Session Details", last_column)
    _write_meta_line(
        ws,
        2,
        [
            ("Employee:", bundle.employee.name),
            ("Employee ID:", bundle.employee.id),
            ("Email:", bundle.employee.email),
        ],
        last_column,
    )
    _write_meta_line(
        ws,
        3,
        [
            ("Reporting period:", bundle.report_label),
            ("Timezone:", settings.TIME_ZONE),
        ],
        last_column,
    )

    header_row = 5
    _write_header(ws, header_row, SESSION_HEADERS)
    ws.freeze_panes = "A6"

    row_number = header_row + 1
    serial = 0
    session_numbers: dict[date, int] = {}
    for session in bundle.sessions:
        serial += 1
        session_numbers[session.local_date] = session_numbers.get(session.local_date, 0) + 1
        record = session.record

        ws.cell(row=row_number, column=1, value=serial)
        date_cell = ws.cell(row=row_number, column=2, value=session.local_date)
        date_cell.number_format = DATE_FORMAT
        ws.cell(row=row_number, column=3, value=session.local_date.strftime("%A"))
        ws.cell(row=row_number, column=4, value=session_numbers[session.local_date])
        ws.cell(row=row_number, column=5, value=bundle.employee.name)
        ws.cell(row=row_number, column=6, value=bundle.employee.id)

        in_cell = ws.cell(row=row_number, column=7, value=_to_local_naive(record.punch_in))
        in_cell.number_format = DATETIME_FORMAT
        if record.punch_out:
            out_cell = ws.cell(
                row=row_number, column=8, value=_to_local_naive(record.punch_out)
            )
            out_cell.number_format = DATETIME_FORMAT
        else:
            ws.cell(row=row_number, column=8, value="-")

        ws.cell(
            row=row_number,
            column=9,
            value=record.get_attendance_type_display(),
        )
        status_cell = ws.cell(row=row_number, column=10, value=session.status)
        status_cell.alignment = CENTER_ALIGNMENT
        status_cell.font = Font(bold=True)

        hours_cell = ws.cell(
            row=row_number, column=11, value=_decimal_hours(session.duration_seconds)
        )
        hours_cell.number_format = HOURS_FORMAT
        duration_cell = ws.cell(
            row=row_number,
            column=12,
            value=_seconds_to_duration_fraction(session.duration_seconds),
        )
        duration_cell.number_format = DURATION_FORMAT

        if record.punch_out:
            ws.cell(
                row=row_number,
                column=13,
                value=record.get_punch_out_source_display(),
            )
        else:
            ws.cell(row=row_number, column=13, value="-")
        remark = session.remark
        if session.is_paid_weekly_off:
            weekly_off_note = (
                "Sunday paid weekly off; session retained for audit only and "
                "excluded from working-day and working-hour totals."
            )
            remark = f"{weekly_off_note} {remark}".strip()
        ws.cell(row=row_number, column=14, value=remark)

        fill = None
        if session.is_incomplete:
            fill = INCOMPLETE_FILL
        elif session.is_invalid:
            fill = INVALID_FILL
        elif session.is_auto_closed:
            fill = AUTO_FILL
        elif serial % 2 == 0:
            fill = ALT_FILL
        if fill is not None:
            for column in range(1, last_column + 1):
                ws.cell(row=row_number, column=column).fill = fill

        for column in (7, 8, 11, 12):
            ws.cell(row=row_number, column=column).alignment = CENTER_ALIGNMENT
        _apply_data_border(ws, row_number, last_column)
        row_number += 1

    if row_number > header_row + 1:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(last_column)}{row_number - 1}"
    else:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(last_column)}{header_row}"


def _build_summary_sheet(wb: Workbook, bundle: ReportBundle) -> None:
    ws = wb.create_sheet("Summary", 1)
    ws.sheet_view.showGridLines = False
    for column, width in enumerate([38, 28, 18, 80], start=1):
        ws.column_dimensions[get_column_letter(column)].width = width

    ws.merge_cells("A1:D1")
    title = ws["A1"]
    title.value = "KAS Employee Attendance - Summary"
    title.font = TITLE_FONT
    title.fill = HEADER_FILL
    title.alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 30

    summary = bundle.summary
    current_row = 3

    def section(title_text: str) -> None:
        nonlocal current_row
        ws.merge_cells(
            start_row=current_row, start_column=1, end_row=current_row, end_column=4
        )
        cell = ws.cell(row=current_row, column=1, value=title_text)
        cell.font = SECTION_FONT
        cell.fill = SECTION_FILL
        cell.alignment = Alignment(vertical="center")
        current_row += 1

    def item(label: str, value: object, number_format: str | None = None) -> None:
        nonlocal current_row
        label_cell = ws.cell(row=current_row, column=1, value=label)
        label_cell.font = LABEL_FONT
        label_cell.alignment = Alignment(vertical="center")
        label_cell.border = THIN_BORDER
        ws.merge_cells(
            start_row=current_row, start_column=2, end_row=current_row, end_column=4
        )
        value_cell = ws.cell(row=current_row, column=2, value=value)
        value_cell.border = THIN_BORDER
        value_cell.alignment = Alignment(horizontal="left", vertical="center")
        if number_format:
            value_cell.number_format = number_format
        current_row += 1

    section("Employee Details")
    item("Employee Name", bundle.employee.name)
    item("Employee ID", bundle.employee.id)
    item("Email", bundle.employee.email)
    item("Role", bundle.employee.get_role_display())
    item("Reporting Period", bundle.report_label)
    item("Report Type", bundle.report_type.title())
    item(
        "Generated At",
        _to_local_naive(bundle.generated_at).strftime(DATETIME_DISPLAY_FORMAT),
    )
    item("Timezone", settings.TIME_ZONE)

    current_row += 1
    section("Attendance Summary")
    item("Total calendar days in reporting period", summary.total_days, MINUTES_FORMAT)
    item(
        "Working days (excludes paid weekly offs)",
        summary.working_days,
        MINUTES_FORMAT,
    )
    item(
        "Paid weekly off days (Sundays)",
        summary.paid_weekly_off_days,
        MINUTES_FORMAT,
    )
    item("Days with recorded attendance", summary.attended_days, MINUTES_FORMAT)
    item("Absent days (no record)", summary.absent_days, MINUTES_FORMAT)
    item(
        "Sessions on paid weekly off days (not counted)",
        summary.sessions_on_paid_weekly_off,
        MINUTES_FORMAT,
    )
    item("Completed sessions", summary.completed_sessions, MINUTES_FORMAT)
    item("Incomplete sessions", summary.incomplete_sessions, MINUTES_FORMAT)
    item("Invalid sessions", summary.invalid_sessions, MINUTES_FORMAT)
    item(
        "Auto-closed sessions (not verified punch-outs)",
        summary.auto_closed_sessions,
        MINUTES_FORMAT,
    )
    item("Attendance records with anomalies", summary.anomaly_sessions, MINUTES_FORMAT)

    current_row += 1
    section("Working Hours")
    item("Total working hours", summary.total_hours, HOURS_FORMAT)
    item("Total working minutes", summary.total_minutes, MINUTES_FORMAT)
    duration_value = ws.cell(row=current_row, column=2)
    duration_value.value = _seconds_to_duration_fraction(summary.total_seconds)
    duration_value.number_format = DURATION_FORMAT
    duration_value.border = THIN_BORDER
    ws.cell(row=current_row, column=1, value="Total working time").font = LABEL_FONT
    ws.cell(row=current_row, column=1).border = THIN_BORDER
    ws.merge_cells(
        start_row=current_row, start_column=2, end_row=current_row, end_column=4
    )
    current_row += 1
    item(
        "Average working hours per attended day",
        summary.average_hours_per_attended_day,
        HOURS_FORMAT,
    )

    current_row += 1
    section("Attendance Types")
    item("Office attendance days", summary.office_days, MINUTES_FORMAT)
    item("Site attendance days", summary.site_days, MINUTES_FORMAT)

    current_row += 1
    section("Calculation Rules And Notes")
    notes = [
        "Every Sunday is a Paid Weekly Off. Sundays are never counted as Absent, are excluded from working days, working hours, session totals, and office/site day counts, and do not reduce any leave balance.",
        "Working hours are calculated only from completed sessions: punch_out - punch_in. Open punch-ins are incomplete and are never counted.",
        "A day is attributed to the employee's local calendar date (Asia/Kolkata by default) of the punch-in timestamp. Sessions that cross midnight are counted in full on the punch-in date.",
        "Multiple sessions on the same date are summed. Breaks between sessions are not counted as working time.",
        "Auto-closed records are included in totals but are flagged; they are not proof that the employee physically punched out at midnight.",
        "Invalid timestamp sequences (punch-out not after punch-in) are excluded from totals and flagged.",
        "Sunday punch records are kept in Session Details for audit only. The report does not create, modify, or delete attendance or leave records.",
        "Calendar dates without any attendance record are reported as Absent only when they are not Sundays. Dates after the report generation date are Future; today with no record is No Record Yet.",
    ]
    for note in notes:
        ws.merge_cells(
            start_row=current_row, start_column=1, end_row=current_row, end_column=4
        )
        cell = ws.cell(row=current_row, column=1, value=note)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        cell.font = Font(size=9, color="52606D")
        ws.row_dimensions[current_row].height = 28
        current_row += 1

    ws.freeze_panes = "A3"


def build_attendance_workbook(bundle: ReportBundle) -> Workbook:
    wb = Workbook()
    # Remove the default sheet before adding our explicit sheets so Daily
    # Attendance is the first, primary sheet managers see when the workbook opens.
    default_sheet = wb.active
    wb.remove(default_sheet)
    _build_daily_sheet(wb, bundle)
    _build_session_sheet(wb, bundle)
    _build_summary_sheet(wb, bundle)
    wb.active = 0
    wb.properties.title = "KAS Employee Attendance Report"
    wb.properties.subject = f"{bundle.employee.name} - {bundle.report_label}"
    wb.properties.creator = "KAS Attendance"
    return wb


def build_attendance_report(
    employee,
    start_date: date,
    end_date: date,
    report_type: str = "custom",
    report_label: str | None = None,
) -> tuple[Workbook, ReportBundle]:
    bundle = collect_report_data(
        employee,
        start_date,
        end_date,
        report_type=report_type,
        report_label=report_label,
    )
    return build_attendance_workbook(bundle), bundle
