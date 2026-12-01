from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from attendance.admin_views import attendance_report_view

urlpatterns = [
    # Custom admin report page must be declared before the admin.site catch-all.
    path(
        "admin/attendance-report/",
        attendance_report_view,
        name="attendance-report",
    ),
    path("admin/", admin.site.urls),
    path("api/attendance/", include("attendance.urls")),
    path("api/auth/", include("accounts.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
