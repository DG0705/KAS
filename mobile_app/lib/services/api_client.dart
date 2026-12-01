import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import '../utils/api_exception.dart';

typedef TokenProvider = String? Function();
typedef TokenRefresher = Future<bool> Function();

class ApiClient {
  ApiClient({
    required String baseUrl,
    http.Client? httpClient,
    this.requestTimeout = const Duration(seconds: 30),
  })  : baseUrl = baseUrl.endsWith('/')
            ? baseUrl.substring(0, baseUrl.length - 1)
            : baseUrl,
        _httpClient = httpClient ?? http.Client();

  final String baseUrl;
  final Duration requestTimeout;
  final http.Client _httpClient;

  /// Supplies the current access token for authenticated requests.
  TokenProvider? tokenProvider;

  /// Attempts one silent refresh when an authenticated request returns 401.
  TokenRefresher? tokenRefresher;

  Future<bool>? _refreshInFlight;

  Future<Map<String, dynamic>> getJson(
    String path, {
    bool authenticated = true,
  }) async {
    final response = await _send(
      () => _httpClient.get(
        _uri(path),
        headers: _headers(authenticated: authenticated),
      ),
      authenticated: authenticated,
    );
    return _decodeMap(response);
  }

  Future<List<dynamic>> getList(
    String path, {
    bool authenticated = true,
  }) async {
    final response = await _send(
      () => _httpClient.get(
        _uri(path),
        headers: _headers(authenticated: authenticated),
      ),
      authenticated: authenticated,
    );
    final decoded = _decode(response);
    if (decoded is List) return decoded;
    throw const ApiException(message: 'Unexpected list response from server.');
  }

  Future<Map<String, dynamic>> postJson(
    String path,
    Map<String, dynamic> body, {
    bool authenticated = true,
  }) async {
    final response = await _send(
      () => _httpClient.post(
        _uri(path),
        headers: _headers(authenticated: authenticated),
        body: jsonEncode(body),
      ),
      authenticated: authenticated,
    );
    return _decodeMap(response);
  }

  Uri _uri(String path) {
    final normalizedPath = path.startsWith('/') ? path : '/$path';
    return Uri.parse('$baseUrl$normalizedPath');
  }

  Map<String, String> _headers({required bool authenticated}) {
    final headers = <String, String>{
      'Accept': 'application/json',
      'Content-Type': 'application/json',
    };
    final token = tokenProvider?.call();
    if (authenticated && token != null && token.isNotEmpty) {
      headers['Authorization'] = 'Bearer $token';
    }
    return headers;
  }

  /// Sends a request, retrying once after a silent token refresh on HTTP 401.
  Future<http.Response> _send(
    Future<http.Response> Function() request, {
    required bool authenticated,
  }) async {
    var response = await _perform(request);

    if (authenticated && response.statusCode == 401) {
      final refreshed = await _refreshTokens();
      if (refreshed) {
        response = await _perform(request);
      }
      if (response.statusCode == 401) {
        throw const ApiException(
          statusCode: 401,
          message: 'Your session has expired. Please sign in again.',
        );
      }
    }

    return response;
  }

  Future<bool> _refreshTokens() {
    final refresher = tokenRefresher;
    if (refresher == null) return Future.value(false);

    final existing = _refreshInFlight;
    if (existing != null) return existing;

    final future = refresher().whenComplete(() => _refreshInFlight = null);
    _refreshInFlight = future;
    return future;
  }

  Future<http.Response> _perform(
    Future<http.Response> Function() request,
  ) async {
    try {
      return await request().timeout(requestTimeout);
    } on TimeoutException {
      throw const ApiException(
        message: 'The server took too long to respond. Please try again.',
      );
    } on SocketException {
      throw const ApiException(
        message: 'Cannot connect to the server. Check your internet connection.',
      );
    } on http.ClientException {
      throw const ApiException(
        message: 'Network error. Check your internet connection and try again.',
      );
    }
  }

  Map<String, dynamic> _decodeMap(http.Response response) {
    final decoded = _decode(response);
    if (decoded is Map<String, dynamic>) return decoded;
    throw const ApiException(message: 'Unexpected response from server.');
  }

  Object? _decode(http.Response response) {
    // JSON is UTF-8 by definition. Using response.body can fall back to latin-1
    // when the server omits a charset, which corrupts non-ASCII names.
    final body = utf8.decode(response.bodyBytes, allowMalformed: true).trim();
    Object? decoded;
    if (body.isNotEmpty) {
      try {
        decoded = jsonDecode(body);
      } on FormatException {
        decoded = body;
      }
    }

    if (response.statusCode >= 200 && response.statusCode < 300) {
      return decoded;
    }

    throw ApiException(
      statusCode: response.statusCode,
      message: _extractErrorMessage(decoded),
      errors: decoded,
    );
  }

  String _extractErrorMessage(Object? decoded) {
    if (decoded is String && decoded.isNotEmpty) {
      return decoded;
    }

    if (decoded is Map<String, dynamic>) {
      final detail = decoded['detail'];
      if (detail is String && detail.isNotEmpty) return detail;
      if (detail is List && detail.isNotEmpty) return detail.first.toString();

      for (final entry in decoded.entries) {
        final value = entry.value;
        if (value is List && value.isNotEmpty) {
          return '${entry.key}: ${value.first}';
        }
        if (value is String) return '${entry.key}: $value';
      }
    }
    return 'Request failed. Please try again.';
  }
}
