import hmac

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.generics import ListAPIView
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Attendance, SiteVisit
from .serializers import (
    AttendanceSerializer,
    PunchInSerializer,
    PunchOutSerializer,
    SiteVisitSerializer,
)
from .services import auto_close_stale_attendance, get_open_attendance


def get_client_ip(request):
    """Return the caller IP, trusting forwarded headers only when configured."""
    if getattr(settings, "TRUST_X_FORWARDED_FOR", True):
        x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
        if x_forwarded_for:
            return x_forwarded_for.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def office_ip_allowed(request) -> bool:
    allowed_ips = getattr(settings, "OFFICE_ALLOWED_IPS", [])
    if not allowed_ips:
        return True
    return get_client_ip(request) in allowed_ips


def office_ip_error(request):
    return Response(
        {
            "detail": (
                "You must be connected to the Office Wi-Fi to use office "
                f"attendance. (Detected IP: {get_client_ip(request)})"
            )
        },
        status=status.HTTP_403_FORBIDDEN,
    )


class PunchInView(APIView):
    permission_classes = (IsAuthenticated,)
    parser_classes = (JSONParser, MultiPartParser, FormParser)

    def post(self, request):
        attendance_type = request.data.get("attendance_type")

        if attendance_type == Attendance.AttendanceType.OFFICE and not office_ip_allowed(
            request
        ):
            return office_ip_error(request)

        serializer = PunchInSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        attendance = serializer.save()

        return Response(
            {
                "message": "Punch in successful.",
                "attendance": AttendanceSerializer(
                    attendance, context={"request": request}
                ).data,
            },
            status=status.HTTP_201_CREATED,
        )


class PunchOutView(APIView):
    permission_classes = (IsAuthenticated,)
    parser_classes = (JSONParser, MultiPartParser, FormParser)

    def post(self, request):
        employee = request.user
        open_attendance = get_open_attendance(employee)

        if not open_attendance:
            return Response(
                {"detail": "No active punch-in found."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if (
            open_attendance.attendance_type == Attendance.AttendanceType.OFFICE
            and not office_ip_allowed(request)
        ):
            return office_ip_error(request)

        serializer = PunchOutSerializer(data={}, context={"request": request})
        serializer.is_valid(raise_exception=True)
        attendance = serializer.save()

        return Response(
            {
                "message": "Punch out successful.",
                "punch_out": attendance.punch_out,
                "attendance": AttendanceSerializer(
                    attendance, context={"request": request}
                ).data,
            },
            status=status.HTTP_200_OK,
        )


class AttendanceHistoryView(ListAPIView):
    permission_classes = (IsAuthenticated,)
    serializer_class = AttendanceSerializer

    def get_queryset(self):
        return (
            Attendance.objects.filter(employee=self.request.user)
            .select_related("employee")
            .order_by("-punch_in")
        )


class SiteVisitCheckInView(APIView):
    permission_classes = (IsAuthenticated,)
    parser_classes = (JSONParser, MultiPartParser, FormParser)

    @transaction.atomic
    def post(self, request):
        employee = request.user
        client_name = (request.data.get("client_name") or "").strip()
        if not client_name:
            return Response(
                {"detail": "Client name is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if SiteVisit.objects.filter(
            employee=employee, status=SiteVisit.VisitStatus.IN_PROGRESS
        ).exists():
            return Response(
                {"detail": "You already have an active client meeting. Check out first."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        open_attendance = get_open_attendance(employee)
        punched_in_now = False

        if not open_attendance:
            data = request.data.copy() if hasattr(request.data, "copy") else dict(request.data)
            data["attendance_type"] = Attendance.AttendanceType.SITE

            if data.get("check_in_latitude") is not None:
                data["latitude"] = data.get("check_in_latitude")
            if data.get("check_in_longitude") is not None:
                data["longitude"] = data.get("check_in_longitude")

            punch_in_serializer = PunchInSerializer(
                data=data, context={"request": request}
            )
            punch_in_serializer.is_valid(raise_exception=True)
            open_attendance = punch_in_serializer.save()
            punched_in_now = True

        lat = request.data.get("check_in_latitude")
        lon = request.data.get("check_in_longitude")

        visit = SiteVisit.objects.create(
            employee=employee,
            attendance=open_attendance,
            client_name=client_name,
            arrived_at=timezone.now(),
            check_in_latitude=lat,
            check_in_longitude=lon,
            status=SiteVisit.VisitStatus.IN_PROGRESS,
        )

        return Response(
            {
                "message": (
                    "Site visit started."
                    if not punched_in_now
                    else "Site visit started and attendance punched in."
                ),
                "punched_in": punched_in_now,
                "visit": SiteVisitSerializer(visit).data,
            },
            status=status.HTTP_201_CREATED,
        )


class SiteVisitCheckOutView(APIView):
    permission_classes = (IsAuthenticated,)
    parser_classes = (JSONParser, MultiPartParser, FormParser)

    @transaction.atomic
    def post(self, request):
        employee = request.user
        active_meeting = (
            SiteVisit.objects.select_for_update()
            .filter(employee=employee, status=SiteVisit.VisitStatus.IN_PROGRESS)
            .order_by("-arrived_at")
            .first()
        )

        if not active_meeting:
            return Response(
                {"detail": "No active client meeting found to check out of."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        notes = request.data.get("meeting_notes", "")
        active_meeting.departed_at = timezone.now()
        active_meeting.status = SiteVisit.VisitStatus.COMPLETED
        active_meeting.meeting_notes = notes
        active_meeting.full_clean()
        active_meeting.save(
            update_fields=["departed_at", "status", "meeting_notes"]
        )

        return Response(
            {
                "message": "Checked out of client site successfully.",
                "visit": SiteVisitSerializer(active_meeting).data,
            },
            status=status.HTTP_200_OK,
        )


class AutoPunchOutView(APIView):
    """Scheduled safety sweep.

    Preferred production authentication is the ``X-Auto-Punch-Out-Secret``
    header. The legacy ``?secret=`` query parameter is accepted for backwards
    compatibility but is discouraged because URLs are commonly logged.
    """

    permission_classes = ()
    authentication_classes = ()
    http_method_names = ["get"]

    def get(self, request):
        configured_secret = getattr(settings, "AUTO_PUNCH_OUT_SECRET", "")
        if not configured_secret:
            return Response(
                {
                    "detail": (
                        "Automatic punch-out is not configured. Set "
                        "AUTO_PUNCH_OUT_SECRET in the environment."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        supplied_secret = (
            request.headers.get("X-Auto-Punch-Out-Secret")
            or request.query_params.get("secret")
            or ""
        )
        if not hmac.compare_digest(str(supplied_secret), str(configured_secret)):
            return Response(
                {"detail": "Unauthorized"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        closed_records = auto_close_stale_attendance()
        response = Response(
            {
                "message": (
                    "Scheduled punch-out sweep complete. "
                    f"Closed {len(closed_records)} stale open session(s)."
                ),
                "closed_count": len(closed_records),
                "closed_attendance_ids": [record.id for record in closed_records],
                "auto_closed": True,
            }
        )
        response["Cache-Control"] = "no-store"
        return response
