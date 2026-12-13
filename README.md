# KAS Employee Attendance

Production-ready attendance platform for KAS employees: a Django REST backend with a
Jazzmin admin portal and a Flutter mobile app for office attendance, site attendance,
and client meetings.

## Highlights

- JWT authentication with automatic silent token refresh in the mobile app.
- Office and site punch-in/punch-out with optional office Wi-Fi IP enforcement.
- Multiple attendance sessions per day, with correct working-hour totals.
- Client site-visit workflow (`in_progress` -> `completed`) with notes and map links.
- Admin-only, employee-wise Excel reports for a month or a custom date range.
- Professional `.xlsx` workbook with Daily Attendance, Summary, and Session Details.
- Automatic midnight safety sweep that flags auto-closed sessions instead of
  silently treating them as verified punch-outs.
- Django admin with searchable attendance, duration display, filters, and protected
  punch timestamps.
- SQLite for local use; PostgreSQL through `DATABASE_URL` in production.
- Local media storage by default; Cloudinary when credentials are configured.
- Timezone-aware calculations using `Asia/Kolkata` by default.

## Repository layout

```text
KAS/
├── backend/                  Django REST backend, admin, reports, tests
│   ├── accounts/             Custom Employee model and JWT auth API
│   ├── attendance/           Attendance, site visits, reporting, admin views
│   ├── config/               Settings, URLs, WSGI
│   └── README.md             Full backend, API, report, and deployment guide
├── mobile_app/               Flutter application and tests
├── venv/                     Local Python virtual environment
└── README.md
```

## Quick start

### 1. Backend

```powershell
cd C:\Users\darsh\OneDrive\Desktop\KAS
venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
# Edit backend/.env and set DJANGO_SECRET_KEY, database, and office settings.
cd backend
..\venv\Scripts\python.exe manage.py migrate
..\venv\Scripts\python.exe manage.py createsuperuser
..\venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
```

Open the admin portal at <http://127.0.0.1:8000/admin/>. The attendance report page is
at <http://127.0.0.1:8000/admin/attendance-report/> and is restricted to authorised
administrators.

### 2. Mobile app

```powershell
cd C:\Users\darsh\OneDrive\Desktop\KAS\mobile_app
flutter pub get
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000/api
```

Use `http://10.0.2.2:8000/api` for the Android emulator. For a physical phone use the
computer's LAN address, for example `http://192.168.1.25:8000/api`. Without a
`--dart-define`, the app targets the production API configured in
`lib/utils/app_config.dart`.

## Attendance rules

- Every punch-in starts a session. Punching out closes that session.
- Multiple sessions on the same local date are summed; breaks are not counted.
- A session is attributed to the local calendar date of its **punch-in**.
- A session that crosses midnight is counted in full on its punch-in date.
- Only completed sessions (`punch_out - punch_in`, positive duration) count toward
  working hours.
- Open sessions are **Incomplete** and excluded from totals.
- Sessions whose punch-out is not after their punch-in are **Invalid** and excluded.
- Sessions closed by the midnight safety sweep are **Auto-closed**, included in totals,
  and clearly flagged because a physical punch-out was not verified.
- Every Sunday is a **Paid Weekly Off**. Sundays are never marked Absent, do not count as
  working days or absence days, are excluded from working-hour totals, and do not reduce
  any leave balance. No leave or attendance records are created for Sundays.
- Calendar dates without a record are reported as **Absent** only when they are not
  Sundays.
- Future dates are marked **Future**; today without a record is **No Record Yet**.

## Excel reports

Administrators can generate an employee-wise `.xlsx` report from
`/admin/attendance-report/` for:

- a full month, or
- any custom date range up to 366 days.

The **Daily Attendance** sheet is the primary report and opens first. The workbook
contains:

1. **Daily Attendance** - one row per calendar date with exactly these columns:
   `Sr. No.`, `Date`, `Day`, `Employee Name`, `Punch In`, `Punch Out`,
   `Working Hours`, `Attendance Status`. Dates use `DD-MM-YYYY`, working hours use
   `HH:MM` (for example `08:30`), the header is frozen and filtered, and Sundays are
   highlighted light grey as `Paid Weekly Off`.
2. **Summary** - employee details, calendar/working/paid-weekly-off day counts,
   anomalies, total hours, averages, office/site day counts, and calculation notes.
3. **Session Details** - every session with punch-in/out, type, duration, punch-out
   source, and anomaly remarks. Sunday punch records are kept here for audit only and
   are excluded from totals.

Reports are generated on the server only. There is no public export endpoint. Only
superusers, or staff members whose role is `admin`, can download them.

Filenames:

- Monthly: `KAS_Attendance_{Employee}_{YYYY-MM}.xlsx`
- Custom: `KAS_Attendance_{Employee}_{YYYY-MM-DD}_to_{YYYY-MM-DD}.xlsx`

## Scheduled automatic punch-out

The safety sweep closes sessions whose punch-in was on a previous local day. It never
closes a session that started today. It sets the punch-out to the end of the session's
local day and marks `punch_out_source = auto`.

Run it daily after midnight, for example at 00:15 Asia/Kolkata, using either:

```powershell
..\venv\Scripts\python.exe manage.py auto_punch_out
```

or the authenticated HTTP endpoint:

```http
GET /api/attendance/auto-punch-out/
X-Auto-Punch-Out-Secret: <AUTO_PUNCH_OUT_SECRET>
```

If `AUTO_PUNCH_OUT_SECRET` is unset the endpoint returns `503`; a wrong secret returns
`401`.

## Testing

Backend:

```powershell
cd backend
..\venv\Scripts\python.exe manage.py test
```

Mobile:

```powershell
cd mobile_app
flutter pub get
flutter analyze
flutter test
```

## Deployment

1. Set production environment variables in `backend/.env` (see
   [backend/README.md](backend/README.md) for every variable).
2. Run `python manage.py migrate` and `python manage.py collectstatic --noinput`.
3. Serve Django with Gunicorn behind HTTPS.
4. Set `DJANGO_ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, and secure-cookie/HSTS settings.
5. Configure `OFFICE_ALLOWED_IPS` for office punch validation, or leave it empty to
   disable IP pinning.
6. Set `AUTO_PUNCH_OUT_SECRET` and schedule the daily sweep.
7. Optionally configure Cloudinary for media storage.
8. Back up the database and uploaded media regularly.

Do not reset or delete the database during upgrades. The reporting migration is
non-destructive and preserves existing employees and attendance records.

## Security notes

- `DJANGO_SECRET_KEY` is required in production; the app refuses to start without it.
- Never commit `backend/.env`.
- The automatic punch-out secret must be long and random.
- Only superusers can edit attendance timestamps in the admin; other staff see them
  read-only.
- Report access requires superuser status or staff + `role=admin`.
- JWT access tokens last 8 hours and refresh tokens last 7 days.
- The Flutter client refreshes tokens automatically once after a `401` and shows
  friendly network/session errors.

See [backend/README.md](backend/README.md) for the complete API reference, admin guide,
environment variable table, migrations, and deployment checklist.
