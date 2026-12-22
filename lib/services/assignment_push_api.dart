import 'dart:convert';

import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:http/http.dart' as http;

import 'demo_storage.dart';
import 'gpm_api_service.dart';

// These requests use the same configured API and authenticated browser session
// as GpmApiService. No subscription or credential is logged or sent elsewhere.
Future<Map<String, dynamic>> _request(
  GpmApiService api, String path, {Map<String, dynamic>? payload, bool post = false}
) async {
  if (!api.requiresAuth || !api.hasAuthSession) {
    throw StateError('Требуется вход');
  }
  final session = api.sessionRevision;
  final token = readDemoValue('gpm_app_access_token_v1')?.trim() ?? '';
  final base = dotenv.env['GPM_APP_API_URL']?.trim() ?? '';
  if (token.isEmpty || base.isEmpty) throw StateError('Требуется вход');
  final uri = Uri.parse(base).resolve(path);
  final headers = {
    'Accept': 'application/json',
    'Authorization': 'Bearer $token',
    'Content-Type': 'application/json',
  };
  final response = await (post
      ? http.post(uri, headers: headers, body: jsonEncode(payload ?? const <String, dynamic>{}))
      : http.get(uri, headers: headers))
      .timeout(const Duration(seconds: 15));
  if (session != api.sessionRevision) throw StateError('Сессия изменилась');
  if (response.statusCode == 401) {
    // Let the existing authenticated service clear its session in the usual way.
    try {
      await api.getMyProfile();
    } catch (_) {
      // The session-expired handler belongs to GpmApiService.
    }
    throw StateError('Сессия истекла. Войдите снова');
  }
  if (response.statusCode < 200 || response.statusCode >= 300) {
    throw StateError('Не удалось изменить настройку уведомлений');
  }
  final result = jsonDecode(response.body);
  if (result is! Map<String, dynamic>) {
    throw StateError('Сервер вернул некорректный ответ');
  }
  return result;
}

Future<Map<String, dynamic>> getAssignmentPushSettings(GpmApiService api) =>
    _request(api, '/app-api/me/assignment-push');

Future<void> subscribeToAssignmentPush(
  GpmApiService api, Map<String, dynamic> subscription,
) async {
  await _request(api, '/app-api/me/assignment-push', payload: subscription, post: true);
}

Future<bool> unsubscribeFromAssignmentPush(GpmApiService api) async {
  final result = await _request(api, '/app-api/me/assignment-push/disable', post: true);
  return result['keep_device'] == true;
}

Future<bool> unsubscribeFromVerificationPushKeepingDevice(GpmApiService api) async {
  final result = await _request(api, '/app-api/me/verification-push/disable', post: true);
  return result['keep_device'] == true;
}
