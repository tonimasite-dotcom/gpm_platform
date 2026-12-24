// Loopback-only test entry point, excluded from the application build.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/attendance/crew_attendance.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';
import 'package:http/http.dart' as http;
import 'package:web/web.dart' as web;

class LocalAttendance extends GpmApiService {
  LocalAttendance(this.role);
  final String role;

  Future<Map<String, dynamic>> call(String path, [Map? payload]) async {
    final url = Uri.base.resolve('/sim/$role/$path');
    final reply = payload == null
        ? await http.get(url)
        : await http.post(
            url,
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode(payload),
          );
    if (reply.statusCode != 200) throw StateError('Test HTTP ${reply.statusCode}');
    return jsonDecode(utf8.decode(reply.bodyBytes)) as Map<String, dynamic>;
  }

  @override
  Future<Map<String, dynamic>> getCrewAttendance(String orderId) =>
      call('state/$orderId');

  @override
  Future<Map<String, dynamic>> crewAttendanceRequest(
    String path, {
    String method = 'POST',
    Map<String, dynamic>? body,
  }) async {
    if (path.endsWith('/presence')) {
      return call('presence/${path.split('/').reversed.elementAt(1)}', body);
    }
    if (path.contains('/crew-sessions/') && method == 'GET') {
      return call('session/${path.split('/').last}');
    }
    throw StateError('Unexpected QR call');
  }

  @override
  Future<Map<String, dynamic>> completeGuestAttendance(String code) =>
      call('complete', {'code': code});
}

void main() {
  if (Uri.base.host != '127.0.0.1') throw StateError('Loopback test only');
  WidgetsFlutterBinding.ensureInitialized();
  dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
  final role = Uri.base.queryParameters['role'] == 'logist' ? 'logist' : 'worker';
  app.gpmApi = LocalAttendance(role);
  final order = ValueNotifier(Uri.base.queryParameters['order'] ?? 'near');
  runApp(
    MaterialApp(
      theme: buildGpmTheme(),
      home: Scaffold(
        body: SafeArea(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(14),
            child: ValueListenableBuilder<String>(
              valueListenable: order,
              builder: (_, id, child) => CrewAttendanceGate(
                key: ValueKey(id),
                orderId: id,
                child: const Text('Legacy'),
              ),
            ),
          ),
        ),
      ),
    ),
  );

  // Drive the real controls and report only counts, never GPS or QR data.
  final root = web.document.documentElement!;
  const outside = 'Координаты за пределами зоны объекта';
  Timer.periodic(const Duration(milliseconds: 100), (_) {
    final items = <Widget>[];
    void collect(Element element) {
      items.add(element.widget);
      element.visitChildElements(collect);
    }

    final tree = WidgetsBinding.instance.rootElement;
    if (tree == null) return;
    collect(tree);
    final text = items.whereType<Text>().map((t) => t.data ?? '').toList();
    final btn = items.whereType<FilledButton>().where(
      (b) => b.key == const Key('crew_presence'),
    ).firstOrNull;
    final code = items.whereType<TextField>().where(
      (f) => f.key == const Key('crew_guest_code'),
    ).firstOrNull;
    final send = items.whereType<FilledButton>().where(
      (b) => b.child is Text && (b.child as Text).data == 'Подтвердить код',
    ).firstOrNull;
    root.setAttribute('data-panel', jsonEncode({
      'order': order.value,
      'enabled': btn?.onPressed != null,
      'tooEarly': text.any((t) => t.contains('Приход можно отметить с')),
      'qr': code != null && send?.onPressed != null,
      'hint': text.any((t) => t.contains('Устаревший замер')),
      'waiting': text.any((t) => t.contains('На проверке у логиста')),
      'outside': text.where((t) => t.contains(outside)).length,
      'missingPoint': text.where((t) => t.contains('Не задана точная точка объекта')).length,
      'unavailable': text.where((t) => t.contains('Геолокация недоступна')).length,
      'checkedIn': text.any((t) => t.startsWith('Приход: ') && !t.startsWith('Приход: —')),
      'checkedOut': text.any((t) => t.contains(' · Уход: ') && !t.endsWith('Уход: —')),
      'error': text.any((t) => t.contains('Не удалось обновить')),
    }));
    final command = root.getAttribute('data-sim-command');
    if (command == null) return;
    root.removeAttribute('data-sim-command');
    if (command == 'far' || command == 'missing') {
      order.value = command;
    } else if (command == 'show') {
      btn?.onPressed?.call();
    } else if (RegExp(r'^\d{6}$').hasMatch(command) && code != null) {
      code.controller!.text = command;
      send?.onPressed?.call();
    }
  });
}
