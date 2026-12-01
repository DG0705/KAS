import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../models/auth_response.dart';
import '../models/employee.dart';
import '../utils/api_exception.dart';
import 'api_client.dart';

class AuthService {
  AuthService({
    required ApiClient apiClient,
    FlutterSecureStorage? storage,
  })  : _apiClient = apiClient,
        _storage = storage ?? const FlutterSecureStorage() {
    _apiClient.tokenRefresher = refreshSession;
  }

  static const _accessTokenKey = 'access_token';
  static const _refreshTokenKey = 'refresh_token';
  static const _employeeKey = 'employee_profile';

  final ApiClient _apiClient;
  final FlutterSecureStorage _storage;

  String? _accessToken;
  String? _refreshToken;
  Employee? _currentEmployee;

  String? get accessToken => _accessToken;
  Employee? get currentEmployee => _currentEmployee;
  bool get isAuthenticated => _accessToken != null && _currentEmployee != null;

  Future<bool> restoreSession() async {
    _accessToken = await _storage.read(key: _accessTokenKey);
    _refreshToken = await _storage.read(key: _refreshTokenKey);

    if (_accessToken == null || _accessToken!.isEmpty) return false;

    final storedProfile = await _storage.read(key: _employeeKey);
    if (storedProfile != null) {
      try {
        _currentEmployee = Employee.fromJson(
          jsonDecode(storedProfile) as Map<String, dynamic>,
        );
      } catch (_) {
        _currentEmployee = null;
      }
    }

    try {
      final profile = await _apiClient.getJson('/auth/me/');
      _currentEmployee = Employee.fromJson(profile);
      await _persistEmployee();
      return true;
    } on ApiException catch (error) {
      if (error.statusCode == 401) {
        await logout();
        return false;
      }
      // Keep a cached session usable while the network is unavailable.
      return _currentEmployee != null;
    } catch (_) {
      return _currentEmployee != null;
    }
  }

  Future<Employee> login({
    required String email,
    required String password,
  }) async {
    final json = await _apiClient.postJson(
      '/auth/login/',
      {'email': email.trim(), 'password': password},
      authenticated: false,
    );
    final authResponse = AuthResponse.fromJson(json);

    _accessToken = authResponse.accessToken;
    _refreshToken = authResponse.refreshToken;
    _currentEmployee = authResponse.employee;

    await _storage.write(key: _accessTokenKey, value: _accessToken);
    await _storage.write(key: _refreshTokenKey, value: _refreshToken);
    await _persistEmployee();

    return authResponse.employee;
  }

  /// Refreshes the access token. Returns false when the refresh token is
  /// missing, rejected, or the server cannot be reached.
  Future<bool> refreshSession() async {
    final refreshToken =
        _refreshToken ?? await _storage.read(key: _refreshTokenKey);

    if (refreshToken == null || refreshToken.isEmpty) {
      await logout();
      return false;
    }

    try {
      final json = await _apiClient.postJson(
        '/auth/refresh/',
        {'refresh': refreshToken},
        authenticated: false,
      );

      final accessToken = json['access'] as String?;
      if (accessToken == null || accessToken.isEmpty) {
        await logout();
        return false;
      }

      _accessToken = accessToken;
      _refreshToken = (json['refresh'] as String?) ?? refreshToken;

      await _storage.write(key: _accessTokenKey, value: _accessToken);
      await _storage.write(key: _refreshTokenKey, value: _refreshToken);
      return true;
    } on ApiException catch (error) {
      if (error.statusCode == 401 || error.statusCode == 403) {
        await logout();
        return false;
      }
      // Network/server failures should surface as connectivity errors rather
      // than incorrectly telling the user that their session expired.
      rethrow;
    } catch (_) {
      return false;
    }
  }

  Future<void> logout() async {
    _accessToken = null;
    _refreshToken = null;
    _currentEmployee = null;
    await _storage.delete(key: _accessTokenKey);
    await _storage.delete(key: _refreshTokenKey);
    await _storage.delete(key: _employeeKey);
  }

  Future<void> _persistEmployee() async {
    final employee = _currentEmployee;
    if (employee == null) return;
    await _storage.write(
      key: _employeeKey,
      value: jsonEncode(employee.toJson()),
    );
  }
}
