from django.contrib import admin
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from .models import Attendance, SiteVisit


def _duration_label(obj):
    if obj.punch_out is None:
        return "INCOMPLETE"
    duration = obj.duration
    if duration is None:
        return "INVALID"
    total_minutes = int(duration.total_seconds() // 60)
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours:02d}:{minutes:02d}"


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = (
        "employee_name",
        "employee_email",
        "punch_in",
        "punch_out",
        "attendance_type",
        "status",
        "working_duration",
        "punch_out_source",
    )
    list_display_links = ("employee_name", "punch_in")
    list_filter = (
        ("employee", admin.RelatedOnlyFieldListFilter),
        ("punch_in", admin.DateFieldListFilter),
        "attendance_type",
        "status",
        "punch_out_source",
    )
    search_fields = (
        "employee__name",
        "employee__email",
        "employee__phone",
    )
    date_hierarchy = "punch_in"
    list_select_related = ("employee",)
    autocomplete_fields = ("employee",)
    list_per_page = 50
    ordering = ("-punch_in",)

    fieldsets = (
        (
            "Employee",
            {"fields": ("employee",)},
        ),
        (
            "Attendance",
            {"fields": ("attendance_type", "status", "punch_in", "punch_out")},
        ),
        (
            "Punch-out source",
            {
                "fields": ("punch_out_source",),
                "description": (
                    "Automatic midnight sweeps are flagged separately and are not "
                    "treated as verified employee punch-outs."
                ),
            },
        ),
        (
            "Location and media",
            {"fields": ("latitude", "longitude", "selfie")},
        ),
        (
            "Calculated",
            {"fields": ("working_duration_detail",)},
        ),
        (
            "Audit",
            {"fields": ("created_at", "updated_at")},
        ),
    )

    @admin.display(description="Employee name", ordering="employee__name")
    def employee_name(self, obj):
        return obj.employee.name

    @admin.display(description="Employee email", ordering="employee__email")
    def employee_email(self, obj):
        return obj.employee.email

    @admin.display(description="Working duration")
    def working_duration(self, obj):
        label = _duration_label(obj)
        if label == "INCOMPLETE":
            return format_html('<strong style="color:#b54708;">{}</strong>', label)
        if label == "INVALID":
            return format_html('<strong style="color:#b42318;">{}</strong>', label)
        return label

    @admin.display(description="Calculated working duration")
    def working_duration_detail(self, obj):
        return _duration_label(obj)

    def get_readonly_fields(self, request, obj=None):
        readonly = [
            "created_at",
            "updated_at",
            "working_duration_detail",
        ]
        # Only superusers may correct source attendance timestamps/status.
        if not request.user.is_superuser:
            readonly.extend(["punch_in", "punch_out", "status", "punch_out_source"])
        return readonly

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("employee")


@admin.register(SiteVisit)
class SiteVisitAdmin(admin.ModelAdmin):
    list_display = (
        "client_name",
        "employee",
        "arrived_at",
        "departed_at",
        "status",
        "meeting_duration",
    )
    list_filter = (
        "status",
        ("arrived_at", admin.DateFieldListFilter),
        ("employee", admin.RelatedOnlyFieldListFilter),
    )
    search_fields = ("client_name", "employee__name", "employee__email")
    date_hierarchy = "arrived_at"
    list_select_related = ("employee", "attendance")
    autocomplete_fields = ("employee", "attendance")
    readonly_fields = (
        "arrived_at",
        "check_in_latitude",
        "check_in_longitude",
        "map_view",
        "meeting_duration",
    )

    fieldsets = (
        (
            "Visit details",
            {
                "fields": (
                    "employee",
                    "client_name",
                    "attendance",
                    "status",
                    "arrived_at",
                    "departed_at",
                    "meeting_notes",
                )
            },
        ),
        (
            "Location map",
            {"fields": ("check_in_latitude", "check_in_longitude", "map_view")},
        ),
        (
            "Calculated",
            {"fields": ("meeting_duration",)},
        ),
    )

    @admin.display(description="Meeting duration")
    def meeting_duration(self, obj):
        return obj.meeting_duration

    def map_view(self, obj):
        if obj.check_in_latitude and obj.check_in_longitude:
            try:
                # Safely convert to float to prevent TypeErrors during math
                lat = float(obj.check_in_latitude)
                lon = float(obj.check_in_longitude)

                # Create a small bounding box to zoom the map in perfectly
                bbox_lon_min = lon - 0.005
                bbox_lat_min = lat - 0.005
                bbox_lon_max = lon + 0.005
                bbox_lat_max = lat + 0.005

                # Render an interactive OpenStreetMap iframe
                return mark_safe(
                    f"""
                    <div style="width: 100%; max-width: 600px; margin-top: 10px;">
                        <iframe width="100%" height="400" frameborder="0" scrolling="no"
                        marginheight="0" marginwidth="0"
                        src="https://www.openstreetmap.org/export/embed.html?bbox={bbox_lon_min}%2C{bbox_lat_min}%2C{bbox_lon_max}%2C{bbox_lat_max}&amp;layer=mapnik&amp;marker={lat}%2C{lon}"
                        style="border: 2px solid #ccc; border-radius: 8px;"></iframe>
                    </div>
                """
                )
            except Exception as exc:  # pragma: no cover - defensive display only
                return f"Map failed to load. Error: {exc}"

        return "Waiting for location data..."

    map_view.short_description = "Live Map"
