enum AttendanceType {
  office('office', 'Office'),
  site('site', 'Site');

  const AttendanceType(this.value, this.label);

  final String value;
  final String label;

  static AttendanceType fromValue(String value) {
    return AttendanceType.values.firstWhere(
      (type) => type.value == value,
      orElse: () => AttendanceType.office,
    );
  }
}

enum AttendanceStatus {
  present('present', 'Present'),
  completed('completed', 'Completed'),
  pending('pending', 'Pending');

  const AttendanceStatus(this.value, this.label);

  final String value;
  final String label;

  static AttendanceStatus fromValue(String value) {
    return AttendanceStatus.values.firstWhere(
      (status) => status.value == value,
      orElse: () => AttendanceStatus.pending,
    );
  }
}

class AttendanceRecord {
  const AttendanceRecord({
    required this.id,
    required this.employeeId,
    required this.employeeName,
    required this.employeeEmail,
    required this.punchIn,
    required this.punchOut,
    required this.latitude,
    required this.longitude,
    required this.selfie,
    required this.selfieUrl,
    required this.attendanceType,
    required this.status,
    required this.punchOutSource,
    required this.workingHours,
    required this.isIncomplete,
    required this.isAutoClosed,
    required this.createdAt,
  });

  final int id;
  final int employeeId;
  final String employeeName;
  final String employeeEmail;
  final DateTime? punchIn;
  final DateTime? punchOut;
  final double? latitude;
  final double? longitude;
  final String selfie;
  final String selfieUrl;
  final AttendanceType attendanceType;
  final AttendanceStatus status;
  final String punchOutSource;
  final double? workingHours;
  final bool isIncomplete;
  final bool isAutoClosed;
  final DateTime? createdAt;

  bool get isOpen => punchOut == null && status == AttendanceStatus.present;

  bool get hasLocation => latitude != null && longitude != null;

  bool get hasInvalidTimestamps =>
      punchIn != null && punchOut != null && !punchOut!.isAfter(punchIn!);

  bool get hasCompletedDuration =>
      workingHours != null && workingHours! > 0 && !hasInvalidTimestamps;

  String get displayStatus {
    if (isOpen) return 'Active';
    if (isAutoClosed) return 'Auto-closed';
    if (isIncomplete) return 'Incomplete';
    if (hasInvalidTimestamps) return 'Invalid';
    return status.label;
  }

  factory AttendanceRecord.fromJson(Map<String, dynamic> json) {
    final punchIn = DateTime.tryParse(json['punch_in'] as String? ?? '');
    final punchOut = DateTime.tryParse(json['punch_out'] as String? ?? '');
    final punchOutSource = json['punch_out_source'] as String? ?? 'employee';

    return AttendanceRecord(
      id: json['id'] as int,
      employeeId: json['employee'] as int,
      employeeName: json['employee_name'] as String? ?? '',
      employeeEmail: json['employee_email'] as String? ?? '',
      punchIn: punchIn,
      punchOut: punchOut,
      latitude: _toDouble(json['latitude']),
      longitude: _toDouble(json['longitude']),
      selfie: json['selfie'] as String? ?? '',
      selfieUrl: json['selfie_url'] as String? ?? '',
      attendanceType: AttendanceType.fromValue(
        json['attendance_type'] as String? ?? 'office',
      ),
      status: AttendanceStatus.fromValue(json['status'] as String? ?? 'pending'),
      punchOutSource: punchOutSource,
      workingHours: _toDouble(json['working_hours']),
      isIncomplete: json['is_incomplete'] as bool? ?? punchOut == null,
      isAutoClosed:
          json['is_auto_closed'] as bool? ?? punchOutSource == 'auto',
      createdAt: DateTime.tryParse(json['created_at'] as String? ?? ''),
    );
  }

  static double? _toDouble(Object? value) {
    if (value is num) return value.toDouble();
    if (value is String) return double.tryParse(value);
    return null;
  }
}
