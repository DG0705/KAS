import calendar
from datetime import date

from django import forms
from django.contrib import admin
from django.contrib.admin.widgets import AutocompleteSelect
from django.utils import timezone

from accounts.models import Employee

from .models import Attendance

MAX_REPORT_DAYS = 366


class AttendanceReportForm(forms.Form):
    REPORT_MONTHLY = "monthly"
    REPORT_CUSTOM = "custom"
    REPORT_TYPE_CHOICES = (
        (REPORT_MONTHLY, "Monthly report"),
        (REPORT_CUSTOM, "Custom date range"),
    )

    employee = forms.ModelChoiceField(
        queryset=Employee.objects.none(),
        required=True,
        label="Employee",
        help_text="Search by employee name or email.",
        widget=AutocompleteSelect(
            Attendance._meta.get_field("employee"),
            admin.site,
            attrs={"data-placeholder": "Search employee by name or email..."},
        ),
    )
    report_type = forms.ChoiceField(
        choices=REPORT_TYPE_CHOICES,
        initial=REPORT_MONTHLY,
        label="Report generation method",
    )
    month = forms.ChoiceField(
        choices=[(str(month), calendar.month_name[month]) for month in range(1, 13)],
        required=False,
        label="Month",
    )
    year = forms.IntegerField(
        required=False,
        min_value=2000,
        max_value=2100,
        label="Year",
    )
    start_date = forms.DateField(
        required=False,
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    end_date = forms.DateField(
        required=False,
        label="End date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["employee"].queryset = Employee.objects.all().order_by("name")
        today = timezone.localdate()
        self.fields["month"].initial = str(today.month)
        self.fields["year"].initial = today.year
        self.report_start_date: date | None = None
        self.report_end_date: date | None = None
        self.report_label = ""

    def clean(self):
        cleaned_data = super().clean()
        report_type = cleaned_data.get("report_type")
        start = None
        end = None
        label = ""

        if report_type == self.REPORT_MONTHLY:
            month_raw = cleaned_data.get("month")
            year = cleaned_data.get("year")
            if not month_raw:
                self.add_error("month", "Select a month for a monthly report.")
            if not year:
                self.add_error("year", "Select a year for a monthly report.")
            if month_raw and year:
                try:
                    month = int(month_raw)
                    start = date(year, month, 1)
                    end = date(year, month, calendar.monthrange(year, month)[1])
                    label = (
                        f"{calendar.month_name[month]} {year} "
                        f"({start.strftime('%d-%m-%Y')} to {end.strftime('%d-%m-%Y')})"
                    )
                except (TypeError, ValueError):
                    self.add_error("month", "Enter a valid month and year.")
        elif report_type == self.REPORT_CUSTOM:
            start = cleaned_data.get("start_date")
            end = cleaned_data.get("end_date")
            if not start:
                self.add_error("start_date", "Start date is required for a custom report.")
            if not end:
                self.add_error("end_date", "End date is required for a custom report.")
            if start and end:
                if end < start:
                    self.add_error(
                        "end_date", "End date cannot be earlier than start date."
                    )
                else:
                    label = (
                        f"{start.strftime('%d-%m-%Y')} to {end.strftime('%d-%m-%Y')}"
                    )
        else:
            self.add_error("report_type", "Select a valid report generation method.")

        if start and end and end >= start:
            span = (end - start).days + 1
            if span > MAX_REPORT_DAYS:
                self.add_error(
                    "end_date",
                    f"Reporting period cannot exceed {MAX_REPORT_DAYS} days.",
                )
                start = end = None

        self.report_start_date = start
        self.report_end_date = end
        self.report_label = label
        return cleaned_data
