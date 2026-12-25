import 'dart:convert';

import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:web/web.dart' as web;

String? readDemoValue(String key) {
  final kind = Uri.base.queryParameters['guide'];
  if (key == 'gpm.logist.profile.v1' &&
      (kind == 'company' || kind == 'external') &&
      dotenv.env['GPM_APP_MODE'] == 'demo') {
    return jsonEncode({
      'display_name': kind == 'company' ? 'Петрова Анна Сергеевна' : 'Орлов Антон Игоревич',
      'phone': '+70000000001',
      'email': 'demo@example.com',
      'cities': ['Москва', 'Химки'],
      if (kind == 'company') ...{
        'is_gpm_company_logist': true,
        'crm_logist_id': 42,
      },
    });
  }
  return web.window.localStorage.getItem(key);
}

void writeDemoValue(String key, String value) {
  web.window.localStorage.setItem(key, value);
}

void removeDemoValue(String key) {
  web.window.localStorage.removeItem(key);
}
