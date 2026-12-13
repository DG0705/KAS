from datetime import datetime, time, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Attendance, SiteVisit

PAID_WEEKLY_OFF_STATUS = "Paid Weekly Off"


def is_paid_weekly_off(day) -> bool:
    """Return ``True`` when ``day`` is the KAS paid weekly off (Sunday).

    KAS treats every Sunday as a paid weekly off. This is report/business logic
    only: it never creates leave records, attendance records, or database
    changes. The rule is shared so the Excel export and any future attendance
    calculation use the same definition.
    """
    return day.weekday() == 6


def get_open_attendance(employee):
    return (
        Attendance.objects.filter(employee=employee, punch_out__isnull=True)
        .order_by("-punch_in")
        .first()
    )


def local_day_bounds(day):
    """Return the [start, end) aware datetimes for a local calendar day."""
    current_tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(day, time.min), current_tz)
    end = start + timedelta(days=1)
    return start, end


def local_end_of_day(day):
    """Return the last representable instant of a local calendar day."""
    _, next_day_start = local_day_bounds(day)
    return next_day_start - timedelta(microseconds=1)


@transaction.atomic
def punch_in_employee(employee, **attendance_data):
    # Serialize punch-in attempts for the same employee where the database
    # supports row locks. The partial unique constraint remains the final guard.
    try:
        return Attendance.objects.create(
            employee=employee,
            punch_in=timezone.now(),
            status=Attendance.Status.PRESENT,
            punch_out_source=Attendance.PunchOutSource.EMPLOYEE,
            **attendance_data,
        )
    except IntegrityError as exc:
        raise ValueError("You are already punched in. Please punch out first.") from exc


@transaction.atomic
def punch_out_employee(employee):
    attendance = (
        Attendance.objects.select_for_update()
        .filter(employee=employee, punch_out__isnull=True)
        .order_by("-punch_in")
        .first()
    )

    if attendance is None:
        return None

    attendance.punch_out = timezone.now()
    attendance.status = Attendance.Status.COMPLETED
    attendance.punch_out_source = Attendance.PunchOutSource.EMPLOYEE
    attendance.full_clean()
    attendance.save(
        update_fields=["punch_out", "status", "punch_out_source", "updated_at"]
    )
    return attendance


@transaction.atomic
def auto_close_stale_attendance(now=None):
    """Close open sessions that started before the current local day.

    The scheduled sweep is a data-hygiene safety net, not a verified physical
    checkout. The punch-out is recorded at the end of the session's local day
    and ``punch_out_source`` is set to ``auto`` so reports can flag it.
    """
    now = now or timezone.now()
    current_tz = timezone.get_current_timezone()
    today = timezone.localtime(now, current_tz).date()

    open_records = list(
        Attendance.objects.select_for_update().filter(punch_out__isnull=True)
    )

    closed = []
    for record in open_records:
        punch_in_local = timezone.localtime(record.punch_in, current_tz)
        if punch_in_local.date() >= today:
            # Never close a shift that started today; it may still be active.
            continue

        auto_punch_out = local_end_of_day(punch_in_local.date())
        if auto_punch_out <= record.punch_in:
            # Defensive fallback for corrupted data: retain a positive duration.
            auto_punch_out = record.punch_in + timedelta(seconds=1)

        record.punch_out = auto_punch_out
        record.status = Attendance.Status.COMPLETED
        record.punch_out_source = Attendance.PunchOutSource.AUTO
        record.full_clean()
        record.save(
            update_fields=["punch_out", "status", "punch_out_source", "updated_at"]
        )
        closed.append(record)

        SiteVisit.objects.filter(
            attendance=record,
            status=SiteVisit.VisitStatus.IN_PROGRESS,
        ).update(
            departed_at=auto_punch_out,
            status=SiteVisit.VisitStatus.COMPLETED,
            meeting_notes="Auto-closed by scheduled punch-out sweep.",
        )

    return closed
