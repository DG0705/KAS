import 'package:employee_attendance_app/models/attendance_record.dart';
import 'package:flutter_test/flutter_test.dart';

Map<String, dynamic> attendanceJson({
  String? punchOut = '2026-05-28T17:45:00+05:30',
  String punchOutSource = 'employee',
  double? workingHours = 8.5,
  bool? isIncomplete,
  bool? isAutoClosed,
  String status = 'completed',
}) {
  return {
    'id': 7,
    'employee': 1,
    'employee_name': 'Darshan',
    'employee_email': 'darshan@example.com',
    'punch_in': '2026-05-28T09:15:00+05:30',
    'punch_out': punchOut,
    'latitude': '12.9715987',
    'longitude': '77.5945627',
    'selfie': null,
    'selfie_url': null,
    'attendance_type': 'office',
    'status': status,
    'punch_out_source': punchOutSource,
    'working_hours': workingHours,
    'is_incomplete': isIncomplete ?? punchOut == null,
    'is_auto_closed': isAutoClosed ?? punchOutSource == 'auto',
    'created_at': '2026-05-28T09:15:00+05:30',
  };
}

void main() {
  group('AttendanceRecord', () {
    test('parses a completed session with working hours and location', () {
      final record = AttendanceRecord.fromJson(attendanceJson());

      expect(record.displayStatus, 'Completed');
      expect(record.isOpen, isFalse);
      expect(record.isIncomplete, isFalse);
      expect(record.isAutoClosed, isFalse);
      expect(record.hasCompletedDuration, isTrue);
      expect(record.workingHours, 8.5);
      expect(record.hasLocation, isTrue);
      expect(record.latitude, closeTo(12.9715987, 0.0000001));
      expect(record.longitude, closeTo(77.5945627, 0.0000001));
    });

    test('treats a session without punch-out as active and incomplete', () {
      final record = AttendanceRecord.fromJson(
        attendanceJson(punchOut: null, workingHours: null, status: 'present'),
      );

      expect(record.isOpen, isTrue);
      expect(record.isIncomplete, isTrue);
      expect(record.displayStatus, 'Active');
      expect(record.hasCompletedDuration, isFalse);
    });

    test('flags automatic midnight closure', () {
      final record = AttendanceRecord.fromJson(
        attendanceJson(punchOutSource: 'auto', isAutoClosed: true),
      );

      expect(record.isAutoClosed, isTrue);
      expect(record.displayStatus, 'Auto-closed');
    });

    test('flags invalid punch-out timestamps', () {
      final record = AttendanceRecord.fromJson(
        attendanceJson(
          punchOut: '2026-05-28T08:00:00+05:30',
          workingHours: 8.5,
        ),
      );

      expect(record.hasInvalidTimestamps, isTrue);
      expect(record.hasCompletedDuration, isFalse);
      expect(record.displayStatus, 'Invalid');
    });

    test('handles missing location values', () {
      final json = attendanceJson();
      json['latitude'] = null;
      json['longitude'] = null;

      final record = AttendanceRecord.fromJson(json);

      expect(record.latitude, isNull);
      expect(record.longitude, isNull);
      expect(record.hasLocation, isFalse);
    });
  });
}
