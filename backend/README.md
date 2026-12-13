# KAS Attendance Backend

Django 5.2 + Django REST Framework backend for KAS employee attendance, client site
visits, and administrator Excel reporting.

The backend is the source of truth for attendance calculations. Reports are generated
server-side and are never exposed through a public API.

## Stack

- Django 5.2, Django REST Framework, SimpleJWT
- Django Jazzmin admin theme
- SQLite for local development; PostgreSQL through `DATABASE_URL`
- `openpyxl` for Excel report generation
- WhiteNoise static handling
- Cloudinary optional for media storage
- Timezone: `Asia/Kolkata` by default (`DJANGO_TIME_ZONE`)

## Setup

```powershell
cd C:\Users\darsh\OneDrive\Desktop\KAS
venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
# Edit backend/.env before starting the server.
cd backend
..\venv\Scripts\python.exe manage.py migrate
..\venv\Scripts\python.exe manage.py createsuperuser
..\venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
```

Admin portal: <http://127.0.0.1:8000/admin/>

Attendance reports: <http://127.0.0.1:8000/admin/attendance-report/>

## Environment variables

Copy `backend/.env.example` to `backend/.env`. Never commit `.env`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | none | **Required when `DJANGO_DEBUG=False`.** Use a long random value. |
| `DJANGO_DEBUG` | `False` | Use `True` for local development only. |
| `DJANGO_ALLOWED_HOSTS` | localhost set | Comma-separated hostnames/IPs allowed to serve the app. |
| `DJANGO_TIME_ZONE` | `Asia/Kolkata` | Timezone used for day boundaries, reports, and display. |
| `DATABASE_URL` | none | PostgreSQL URL. When set, SQLite is not used. |
| `SQLITE_DB_PATH` | `backend/db.sqlite3` | Optional custom SQLite file path. |
| `CORS_ALLOWED_ORIGINS` | localhost set | Comma-separated browser origins allowed to call the API. |
| `CSRF_TRUSTED_ORIGINS` | empty | Comma-separated HTTPS origins for admin POSTs behind a proxy. |
| `OFFICE_ALLOWED_IPS` | built-in default IP | Comma-separated public IPs allowed for office punch-in/out. Leave the variable present but empty to disable IP pinning. |
| `TRUST_X_FORWARDED_FOR` | `True` | Read `X-Forwarded-For` for the client IP. Only enable behind a trusted proxy. |
| `AUTO_PUNCH_OUT_SECRET` | empty | Shared secret for the scheduled auto punch-out endpoint. Endpoint returns `503` when empty. |
| `DJANGO_SECURE_SSL_REDIRECT` | `False` | Redirect HTTP to HTTPS. Enable in production. |
| `DJANGO_SESSION_COOKIE_SECURE` | `not DEBUG` | Mark the session cookie Secure. |
| `DJANGO_CSRF_COOKIE_SECURE` | `not DEBUG` | Mark the CSRF cookie Secure. |
| `DJANGO_SECURE_HSTS_SECONDS` | `0` | HSTS max-age in seconds. Enable after HTTPS is verified. |
| `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | `False` | Include subdomains in HSTS. |
| `DJANGO_SECURE_HSTS_PRELOAD` | `False` | Enable HSTS preload. |
| `CLOUDINARY_URL` | empty | Enables Cloudinary media storage when set. |
| `CLOUDINARY_CLOUD_NAME` | empty | Alternative Cloudinary switch. |

If neither Cloudinary variable is configured, uploaded media is stored under
`backend/media/`.

## Attendance rules

### Sessions

- A punch-in creates an `Attendance` row with `status=present`.
- A punch-out sets `punch_out`, `status=completed`, and
  `punch_out_source=employee`.
- Only one open session is allowed per employee. A partial unique constraint enforces
  this at the database level.
- Each employee's history is returned newest first.
- Working duration is `punch_out - punch_in`; it is `None` for open or invalid records.

### Anomaly handling

| Case | How it is recorded | Counted in totals? |
| --- | --- | --- |
| Open session | `punch_out` is null, `is_incomplete=True` | No |
| Invalid timestamps | `punch_out <= punch_in` | No |
| Automatic midnight close | `punch_out_source=auto`, `is_auto_closed=True` | Yes, flagged |
| Employee punch-out | `punch_out_source=employee` | Yes |

### Midnight-crossing sessions

Day attribution uses the local date of the **punch-in**. A session from 22:00 to 06:00
is attributed in full to the punch-in date. The report explicitly notes that the session
crossed midnight.

### Automatic safety sweep

`auto_close_stale_attendance()`:

1. Finds open sessions whose punch-in local date is **before today**.
2. Sets the punch-out to the last instant of that local day.
3. Sets `status=completed` and `punch_out_source=auto`.
4. Closes any linked in-progress `SiteVisit` records with an audit note.
5. Never closes a session that started today.

This is a data-hygiene safety net. It is **not** proof that the employee physically
punched out. Reports label these records separately.

## API reference

Base URL: `/api/`

All attendance endpoints require:

```http
Authorization: Bearer <access_token>
Content-Type: application/json
```

### Authentication

| Method | Endpoint | Auth | Purpose |
| --- | --- | --- | --- |
| POST | `/api/auth/login/` | Public | Login with `email` and `password`. Returns `access`, `refresh`, and `employee`. |
| POST | `/api/auth/refresh/` | Public | Exchange a refresh token for a new access token. |
| GET | `/api/auth/me/` | Bearer | Return the authenticated employee profile. |

Login request:

```json
{
  "email": "employee@example.com",
  "password": "your-password"
}
```

Refresh request:

```json
{
  "refresh": "<refresh_token>"
}
```

The Flutter client performs refresh automatically once after a `401`.

### Attendance

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/attendance/punch-in/` | Start an office or site session. |
| POST | `/api/attendance/punch-out/` | Close the active session. |
| GET | `/api/attendance/history/` | List the authenticated employee's records. |

Punch-in request:

```json
{
  "attendance_type": "office"
}
```

Site punch-in request:

```json
{
  "attendance_type": "site",
  "latitude": 28.6139,
  "longitude": 77.2090
}
```

`latitude` and `longitude` are required for site punch-in. Office punch-in may be
rejected with `403` when `OFFICE_ALLOWED_IPS` is configured and the caller IP is not
allowed. Punch-out applies the same office IP check for office sessions.

Punch-out request:

```json
{}
```

Attendance record fields include:

```json
{
  "id": 1,
  "employee": 1,
  "employee_name": "Demo Employee",
  "employee_email": "employee@example.com",
  "punch_in": "2026-12-02T09:15:00+05:30",
  "punch_out": "2026-12-02T17:45:00+05:30",
  "latitude": "28.613900000000000",
  "longitude": "77.209000000000000",
  "selfie": null,
  "selfie_url": null,
  "attendance_type": "office",
  "status": "completed",
  "punch_out_source": "employee",
  "working_hours": 8.5,
  "is_incomplete": false,
  "is_auto_closed": false,
  "created_at": "2026-12-02T09:15:00+05:30"
}
```

### Client site visits

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/attendance/site-checkin/` | Start a client meeting. Punches in automatically when there is no active session. |
| POST | `/api/attendance/site-checkout/` | Complete the active meeting with notes. |

Check-in request:

```json
{
  "client_name": "Acme Corp",
  "check_in_latitude": 28.6139,
  "check_in_longitude": 77.2090
}
```

Check-out request:

```json
{
  "meeting_notes": "Discussed renewal and next steps."
}
```

A second in-progress meeting returns `400`. A meeting remains `in_progress` until
check-out, an administrator completes it, or the midnight sweep closes it.

### Scheduled auto punch-out

| Method | Endpoint | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/api/attendance/auto-punch-out/` | Shared secret | Close stale sessions from previous local days. |

Preferred request:

```http
GET /api/attendance/auto-punch-out/
X-Auto-Punch-Out-Secret: <AUTO_PUNCH_OUT_SECRET>
```

The legacy `?secret=` query parameter is still accepted but should not be used because
URLs are commonly logged.

Responses:

- `200` - sweep complete; includes `closed_count` and `closed_attendance_ids`.
- `401` - wrong or missing secret.
- `503` - `AUTO_PUNCH_OUT_SECRET` is not configured.

### Common errors

```json
{
  "detail": "You are already punched in. Please punch out first."
}
```

```json
{
  "detail": "No active punch-in found. Please punch in first."
}
```

Validation errors return `400` with field-level messages or a `detail` key.

## Admin guide

### Employees

1. Open **Accounts -> Employees**.
2. Create the employee with name, email, phone, and role.
3. Set **Is active** so the employee can log in.
4. Set **Is staff** only for users who need admin portal access.
5. For report access, a staff user must also have role **Admin**. Superusers always
   have report access.

### Attendance records

Open **Attendance -> Attendance** to search by employee name, email, or phone and filter
by date, type, status, or punch-out source.

- Working duration is shown as `HH:MM`; open sessions show `INCOMPLETE` and invalid
  timestamp pairs show `INVALID`.
- Only superusers can edit punch timestamps, status, and punch-out source.
- Non-superuser staff see those fields read-only.
- Automatic midnight closures are visually distinct and described in the field help.

### Site visits

Open **Attendance -> Site visits** to review client meetings. The admin shows the
employee, client, arrival/departure, status, notes, and an OpenStreetMap preview when
coordinates exist.

### Excel reports

Open **Attendance Reports** in the sidebar, or go directly to
`/admin/attendance-report/`.

1. Search and select an employee by name or email.
2. Choose **Monthly report** and select a month/year, or choose **Custom date range**
   and enter start/end dates.
3. Submit the form to download the workbook.

Validation rules:

- An employee is required.
- Monthly reports require a month and year between 2000 and 2100.
- Custom reports require both dates, and the end date cannot be earlier than the start.
- A reporting period cannot exceed 366 days.
- The report has no public URL and requires administrator access.

The workbook contains three sheets, with **Daily Attendance** first and primary:

1. **Daily Attendance** - every calendar date with exactly eight columns:
   `Sr. No.`, `Date`, `Day`, `Employee Name`, `Punch In`, `Punch Out`,
   `Working Hours`, and `Attendance Status`. Dates use `DD-MM-YYYY`, working hours use
   `HH:MM`, the header is frozen and filtered, and Sundays are highlighted light grey.
2. **Summary** - employee details, period, generation time, calendar/working/paid-weekly-off
   day counts, session counts, anomalies, total hours, average hours per attended day,
   and office/site day counts.
3. **Session Details** - every session with punch-in/out, type, status, duration,
   punch-out source, and remarks. Sunday sessions are retained here for audit only.

Report day statuses:

| Status | Meaning |
| --- | --- |
| `Present` | At least one completed session exists on a non-Sunday. |
| `Paid Weekly Off` | Every Sunday, regardless of whether a punch record exists. Never absent; zero working hours; excluded from working-day and working-hour totals. |
| `Incomplete` | At least one open session exists. Totals include only completed sessions. |
| `Invalid` | No completed session and only invalid timestamp data. |
| `Absent` | A past non-Sunday date with no attendance record. |
| `Future` | A date after the report generation date. |
| `No Record Yet` | Today with no attendance record. |

Sunday rules:

- Every Sunday is a paid weekly off and is never counted as an absence.
- Sundays do not count as working days and contribute `00:00` working hours.
- Sunday punch records are shown in Daily Attendance when they exist and in Session
  Details for audit, but they are excluded from working-hour, session, office/site,
  and average totals.
- The report does not create leave or attendance records and does not reduce any leave
  balance. Existing attendance history is left untouched.

Report filenames:

- Monthly: `KAS_Attendance_{Employee}_{YYYY-MM}.xlsx`
- Custom: `KAS_Attendance_{Employee}_{YYYY-MM-DD}_to_{YYYY-MM-DD}.xlsx`

Employee names are sanitised to safe ASCII characters.

## Scheduled jobs

Run the auto punch-out sweep once per day shortly after local midnight, for example at
00:15 Asia/Kolkata.

Management command:

```powershell
cd backend
..\venv\Scripts\python.exe manage.py auto_punch_out
```

HTTP endpoint (for a platform scheduler):

```powershell
curl.exe -H "X-Auto-Punch-Out-Secret: %AUTO_PUNCH_OUT_SECRET%" `
  "https://your-domain.example/api/attendance/auto-punch-out/"
```

A common Linux cron entry:

```cron
15 0 * * * cd /app/backend && /app/venv/bin/python manage.py auto_punch_out >> /var/log/kas-auto-punch-out.log 2>&1
```

## Migrations

```powershell
cd backend
..\venv\Scripts\python.exe manage.py makemigrations
..\venv\Scripts\python.exe manage.py migrate
```

Migration `attendance/migrations/0008_attendance_punch_out_source_and_more.py` adds the
`punch_out_source` field with a safe default and supporting indexes. It is
non-destructive and does not remove or rewrite existing employees or attendance.

Never delete or recreate the production database to apply upgrades. Back up the
database first, then run `migrate`.

## Tests

Backend tests cover punch-in/out, duplicate prevention, office IP checks, site visits,
auto punch-out, permission gates, report calculations, midnight-crossing sessions,
incomplete/invalid handling, and Excel output.

```powershell
cd backend
..\venv\Scripts\python.exe manage.py test
```

Useful targeted runs:

```powershell
..\venv\Scripts\python.exe manage.py test attendance.tests
..\venv\Scripts\python.exe manage.py test attendance.test_reports
```

The Flutter app has its own tests:

```powershell
cd ..\mobile_app
flutter pub get
flutter analyze
flutter test
```

## Deployment checklist

1. Set `DJANGO_SECRET_KEY` to a long random value and `DJANGO_DEBUG=False`.
2. Set `DJANGO_ALLOWED_HOSTS` to the real hostnames.
3. Set `DATABASE_URL` for PostgreSQL, or configure a persistent SQLite path.
4. Set `CSRF_TRUSTED_ORIGINS` and `CORS_ALLOWED_ORIGINS` for the deployed frontend/admin.
5. Run `python manage.py migrate`.
6. Run `python manage.py collectstatic --noinput`.
7. Start Gunicorn, for example:
   `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT`
8. Serve behind HTTPS and enable secure cookies/HSTS.
9. Set `OFFICE_ALLOWED_IPS` if office Wi-Fi enforcement is required.
10. Set `AUTO_PUNCH_OUT_SECRET` and schedule the daily sweep.
11. Configure Cloudinary if the host has ephemeral disk storage.
12. Back up the database and media regularly.
13. Log in as an administrator and generate a test report before go-live.

## Troubleshooting

**`ImproperlyConfigured: DJANGO_SECRET_KEY must be set`**

Set `DJANGO_SECRET_KEY` in `backend/.env` (or the hosting environment). This is
intentional production protection.

**Office punch-in returns `403`**

The caller's public IP is not in `OFFICE_ALLOWED_IPS`. Add the office IP, configure
`TRUST_X_FORWARDED_FOR` correctly behind a proxy, or leave `OFFICE_ALLOWED_IPS` empty to
disable IP pinning.

**Report page returns `403`**

The signed-in user must be a superuser, or staff with role `admin`.

**Auto punch-out returns `503`**

`AUTO_PUNCH_OUT_SECRET` is not configured.

**Reports fail with an `openpyxl` import error**

Install requirements again:

```powershell
..\venv\Scripts\python.exe -m pip install -r requirements.txt
```
