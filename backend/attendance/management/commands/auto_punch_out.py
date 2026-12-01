from django.core.management.base import BaseCommand

from attendance.services import auto_close_stale_attendance


class Command(BaseCommand):
    help = (
        "Close stale open attendance sessions from previous local days. "
        "Intended for a scheduled production job."
    )

    def handle(self, *args, **options):
        closed = auto_close_stale_attendance()
        self.stdout.write(
            self.style.SUCCESS(
                f"Auto punch-out sweep complete: closed {len(closed)} session(s)."
            )
        )
        for record in closed:
            self.stdout.write(
                f"  attendance id={record.id} employee={record.employee_id} "
                f"punch_out={record.punch_out.isoformat()}"
            )
