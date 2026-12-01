# Employee Attendance Flutter App

Flutter app for KAS employees: login, office/site punch-in, punch-out, client site
visits, and attendance history with working-hour details.

## Structure

- `lib/models/`: Employee, auth response, and attendance record models.
- `lib/services/`: API client, auth/session handling, attendance calls, and GPS.
- `lib/screens/`: Splash, login, dashboard, punch-in, site visit, and history screens.
- `lib/widgets/`: Reusable buttons, cards, status display, and error UI.
- `lib/utils/`: API base URL, API exception, and date formatting helpers.

## Run

Start the backend first:

```powershell
cd C:\Users\darsh\OneDrive\Desktop\KAS\backend
..\venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
```

Run the app:

```powershell
cd C:\Users\darsh\OneDrive\Desktop\KAS\mobile_app
flutter pub get
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000/api
```

For a physical device, replace `10.0.2.2` with the computer's LAN IP. Without
`--dart-define`, the app uses the production API configured in `lib/utils/app_config.dart`.

## Session and network handling

- Access and refresh tokens are stored with `flutter_secure_storage`.
- The employee profile is cached so a network outage does not immediately sign the user out.
- The API client retries an authenticated request once after a `401` by calling
  `/api/auth/refresh/`.
- If the refresh token is rejected, the local session is cleared and the login screen is shown.
- Timeouts, offline devices, and malformed server responses produce friendly messages.

## Attendance display

The history card shows:

- Active, Completed, Incomplete, Invalid, or Auto-closed status.
- Punch-in and punch-out times.
- Working hours for completed sessions.
- Office/site type and GPS coordinates when available.
- A warning when a session was auto-closed at midnight or needs correction.

## Required permissions

Android `android/app/src/main/AndroidManifest.xml`:

```xml
<uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />
<uses-permission android:name="android.permission.ACCESS_COARSE_LOCATION" />
```

iOS `ios/Runner/Info.plist`:

```xml
<key>NSLocationWhenInUseUsageDescription</key>
<string>Location access is required to capture attendance GPS coordinates.</string>
```

Camera permission is no longer required because attendance does not use selfies.

## Backend endpoints used

- `POST /api/auth/login/`
- `POST /api/auth/refresh/`
- `GET /api/auth/me/`
- `POST /api/attendance/punch-in/`
- `POST /api/attendance/punch-out/`
- `GET /api/attendance/history/`
- `POST /api/attendance/site-checkin/`
- `POST /api/attendance/site-checkout/`

## Tests

```powershell
flutter pub get
flutter analyze
flutter test
```
