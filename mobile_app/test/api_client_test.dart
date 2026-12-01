import 'dart:convert';

import 'package:employee_attendance_app/services/api_client.dart';
import 'package:employee_attendance_app/utils/api_exception.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response jsonResponse(Object body, int statusCode) {
  return http.Response(
    jsonEncode(body),
    statusCode,
    headers: {'content-type': 'application/json'},
  );
}

void main() {
  group('ApiClient token refresh', () {
    test('retries the request after a successful silent refresh', () async {
      var token = 'old-token';
      var refreshCalls = 0;
      var requestCalls = 0;

      final client = MockClient((request) async {
        requestCalls++;
        if (request.headers['Authorization'] == 'Bearer new-token') {
          return jsonResponse({'ok': true}, 200);
        }
        return jsonResponse({'detail': 'Token is invalid'}, 401);
      });

      final apiClient = ApiClient(
        baseUrl: 'https://example.test/api',
        httpClient: client,
      )..tokenProvider = () => token;
      apiClient.tokenRefresher = () async {
        refreshCalls++;
        token = 'new-token';
        return true;
      };

      final result = await apiClient.getJson('/attendance/history/');

      expect(result['ok'], isTrue);
      expect(refreshCalls, 1);
      expect(requestCalls, 2);
    });

    test('shows a friendly session message when refresh fails', () async {
      final client = MockClient(
        (_) async => jsonResponse({'detail': 'Token is invalid'}, 401),
      );

      final apiClient = ApiClient(
        baseUrl: 'https://example.test/api',
        httpClient: client,
      )..tokenProvider = () => 'expired-token';
      apiClient.tokenRefresher = () async => false;

      await expectLater(
        apiClient.getJson('/attendance/history/'),
        throwsA(
          isA<ApiException>()
              .having((error) => error.statusCode, 'statusCode', 401)
              .having(
                (error) => error.message,
                'message',
                contains('session has expired'),
              ),
        ),
      );
    });

    test('surfaces network errors raised during refresh', () async {
      final client = MockClient(
        (_) async => jsonResponse({'detail': 'Token is invalid'}, 401),
      );
      final apiClient = ApiClient(
        baseUrl: 'https://example.test/api',
        httpClient: client,
      )..tokenProvider = () => 'expired-token';
      apiClient.tokenRefresher = () async {
        throw const ApiException(
          message: 'Cannot connect to the server. Check your internet connection.',
        );
      };

      await expectLater(
        apiClient.getJson('/attendance/history/'),
        throwsA(
          isA<ApiException>().having(
            (error) => error.message,
            'message',
            contains('Cannot connect'),
          ),
        ),
      );
    });

    test('does not refresh unauthenticated requests', () async {
      var refreshCalls = 0;
      final client = MockClient(
        (_) async => jsonResponse({'detail': 'Invalid credentials'}, 401),
      );

      final apiClient = ApiClient(
        baseUrl: 'https://example.test/api',
        httpClient: client,
      )..tokenProvider = () => 'ignored';
      apiClient.tokenRefresher = () async {
        refreshCalls++;
        return true;
      };

      await expectLater(
        apiClient.postJson(
          '/auth/login/',
          {'email': 'user@example.com', 'password': 'wrong'},
          authenticated: false,
        ),
        throwsA(isA<ApiException>()),
      );
      expect(refreshCalls, 0);
    });
  });

  group('ApiClient decoding', () {
    test('decodes UTF-8 JSON even without a charset header', () async {
      final client = MockClient(
        (_) async => http.Response.bytes(
          utf8.encode(jsonEncode({'employee_name': 'श्वेता'})),
          200,
          headers: {'content-type': 'application/json'},
        ),
      );
      final apiClient = ApiClient(
        baseUrl: 'https://example.test/api',
        httpClient: client,
      );

      final result = await apiClient.getJson('/auth/me/');

      expect(result['employee_name'], 'श्वेता');
    });
  });

  group('ApiClient network errors', () {
    test('maps client exceptions to a friendly message', () async {
      final client = MockClient(
        (_) async => throw http.ClientException('connection reset'),
      );
      final apiClient = ApiClient(
        baseUrl: 'https://example.test/api',
        httpClient: client,
      );

      await expectLater(
        apiClient.getJson('/attendance/history/'),
        throwsA(
          isA<ApiException>().having(
            (error) => error.message,
            'message',
            contains('Network error'),
          ),
        ),
      );
    });
  });
}
