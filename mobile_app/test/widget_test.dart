import 'package:employee_attendance_app/models/attendance_record.dart';
import 'package:employee_attendance_app/widgets/attendance_record_card.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

Map<String, dynamic> attendanceJson({
  String? punchOut = '2026-05-28T17:45:00+05:30',
  String punchOutSource = 'employee',
  double? workingHours = 8.5,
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
    'is_incomplete': punchOut == null,
    'is_auto_closed': punchOutSource == 'auto',
    'created_at': '2026-05-28T09:15:00+05:30',
  };
}

Future<void> pumpCard(WidgetTester tester, AttendanceRecord record) async {
  await tester.pumpWidget(
    MaterialApp(
      home: Scaffold(body: AttendanceRecordCard(record: record)),
    ),
  );
}

void main() {
  testWidgets('completed record card shows duration and location', (tester) async {
    await pumpCard(tester, AttendanceRecord.fromJson(attendanceJson()));

    expect(find.text('Completed'), findsOneWidget);
    expect(find.text('Worked 8.50 hours'), findsOneWidget);
    expect(find.text('Office'), findsOneWidget);
    expect(find.textContaining('12.9716'), findsOneWidget);
  });

  testWidgets('active record card asks the employee to punch out', (tester) async {
    await pumpCard(
      tester,
      AttendanceRecord.fromJson(
        attendanceJson(punchOut: null, workingHours: null, status: 'present'),
      ),
    );

    expect(find.text('Active'), findsOneWidget);
    expect(find.textContaining('No punch-out recorded yet'), findsOneWidget);
  });

  testWidgets('auto-closed record card warns about midnight closure', (tester) async {
    await pumpCard(
      tester,
      AttendanceRecord.fromJson(
        attendanceJson(punchOutSource: 'auto', workingHours: 9),
      ),
    );

    expect(find.text('Auto-closed'), findsOneWidget);
    expect(find.textContaining('Closed automatically at midnight'), findsOneWidget);
  });
}
