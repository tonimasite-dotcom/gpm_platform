// Standalone entrypoint for the design review on GitHub Pages only.
import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';

import 'main.dart' as app;
import 'services/chat_service.dart';
import 'services/gpm_api_service.dart';
import 'services/supabase_compat.dart';

class _ReviewApi extends GpmApiService {
  @override
  String get currentRole => 'worker';
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
  final api = _ReviewApi();
  if (api.hasAppBackend || api.isApiMode) {
    throw StateError('Для просмотра дизайна нужен режим демо');
  }
  app.gpmApi = api;
  app.bitrix24 = api;
  app.supabase = SupabaseCompatibilityLayer(api);
  app.chatService = ChatService(api: api);

  final now = DateTime.now();
  for (final tomorrow in [true, false]) {
    final date = DateTime(
      now.year,
      now.month,
      now.day + (tomorrow ? 1 : 0),
      tomorrow ? 10 : 18,
      tomorrow ? 0 : 30,
    );
    final order = await api.createOrder(
      title: tomorrow ? 'Помочь с переездом офиса' : 'Разгрузить коробки на складе',
      city: 'Москва',
      address: tomorrow ? 'Офисный проезд, 2' : 'Складская ул., 8',
      workersCount: tomorrow ? 3 : 2,
      hours: tomorrow ? 5 : 4,
      description: tomorrow
          ? 'Упаковать технику и перенести мебель в машину.'
          : 'Перенести коробки из машины на склад. Тележки на месте.',
      clientEmail: '',
      clientPhone: '',
      pricePerHour: tomorrow ? 700 : 650,
      scheduledAt: date.toIso8601String(),
    );
    if (order['success'] != true ||
        !await api.updateOrderStatus(order['orderId'].toString(), 'PROCESSED')) {
      throw StateError('Не удалось подготовить пример заявки');
    }
  }
  runApp(const app.GpmApp());
}
