from io import BytesIO

from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from accounts.models import Employee

from .forms import AttendanceReportForm
from .reporting import build_attendance_report

XLSX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)


def is_report_administrator(user) -> bool:
    if not user.is_authenticated or not user.is_active:
        return False
    return bool(
        user.is_superuser
        or (
            user.is_staff
            and getattr(user, "role", None) == Employee.Role.ADMIN
        )
    )


@staff_member_required
@require_http_methods(["GET", "POST"])
def attendance_report_view(request):
    if not is_report_administrator(request.user):
        raise PermissionDenied(
            "Only authorised KAS administrators may generate attendance reports."
        )

    form = AttendanceReportForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        workbook, bundle = build_attendance_report(
            employee=form.cleaned_data["employee"],
            start_date=form.report_start_date,
            end_date=form.report_end_date,
            report_type=form.cleaned_data["report_type"],
            report_label=form.report_label,
        )
        output = BytesIO()
        workbook.save(output)
        response = HttpResponse(output.getvalue(), content_type=XLSX_CONTENT_TYPE)
        response["Content-Disposition"] = f'attachment; filename="{bundle.filename}"'
        response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response["Pragma"] = "no-cache"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    context = admin.site.each_context(request)
    context.update(
        {
            "title": "Attendance Reports",
            "subtitle": "Download an employee-wise Excel attendance report.",
            "form": form,
            "report_admin": True,
            "has_permission": True,
        }
    )
    return render(request, "admin/attendance_report.html", context)
