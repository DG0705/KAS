class AppConfig {
  /// Production API by default. Override for local development with:
  /// `flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000/api`
  static const String apiBaseUrl = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'https://kas-j2r9.onrender.com/api',
  );
}