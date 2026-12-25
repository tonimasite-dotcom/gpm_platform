import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/worker/worker_home_screen.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';

import 'support/load_test_fonts.dart';

class _DashboardApi extends GpmApiService {
  @override
  bool get isApiMode => true;

  @override
  Future<List<Map<String, dynamic>>> getOrdersForWorker(String workerId) async =>
      [];

  @override
  Future<Map<String, dynamic>> getMyProfile() async => {};

  @override
  Future<Map<String, dynamic>> getMyDashboard() async => {
    'profile': {'rating': 4},
    'summary': {'active_orders': 1},
  };
}

void main() {
  setUpAll(loadMobileTestFonts);

  testWidgets('guide follows orders and profile at 320px and 120%', (
    tester,
  ) async {
    dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
    app.gpmApi = _DashboardApi();
    tester.view.physicalSize = const Size(320, 640);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(
        theme: buildGpmTheme(),
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(
            textScaler: TextScaler.linear(1.2),
          ),
          child: child!,
        ),
        home: const WorkerHomeScreen(),
      ),
    );
    await tester.pumpAndSettle();
    final header = find.text('Как начать работу');
    expect(header.hitTestable(), findsOneWidget);
    final refresh = tester.widget<RefreshIndicator>(find.byType(RefreshIndicator).first);
    await refresh.onRefresh();
    await tester.pumpAndSettle();
    expect(header.hitTestable(), findsOneWidget);
    expect(
      tester.getTopLeft(header).dy,
      lessThan(tester.getTopLeft(find.text('Сегодня')).dy),
    );
    expect(find.text('Проверить документы'), findsNothing);
    await tester.tap(header);
    await tester.pumpAndSettle();
    for (final title in [
      'Заполнить профиль',
      'Проверить документы',
      'Найти заявку',
      'Отметить смену',
    ]) {
      expect(find.text(title), findsOneWidget);
    }
    await tester.ensureVisible(find.text('Проверить документы'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Проверить документы'));
    await tester.pumpAndSettle();
    expect(find.textContaining('основного разворота паспорта'), findsOneWidget);
    await tester.ensureVisible(find.text('Понятно'));
    await tester.tap(find.text('Понятно'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Закрыть'));
    await tester.pumpAndSettle();
    expect(find.text('Отметить смену'), findsNothing);
    expect(find.text('Сегодня').hitTestable(), findsOneWidget);
    await tester.tap(find.text('Главная'));
    await tester.pumpAndSettle();
    expect(header, findsNothing);
    expect(find.text('Кабинет исполнителя'), findsNothing);
    final dashboard = tester.widget<RefreshIndicator>(
      find.byType(RefreshIndicator),
    );
    await dashboard.onRefresh();
    await tester.pumpAndSettle();
    expect(header, findsNothing);
    await tester.ensureVisible(find.text('Найти смену'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Найти смену'));
    await tester.pumpAndSettle();
    expect(header.hitTestable(), findsOneWidget);
    await tester.tap(find.text('Профиль'));
    await tester.pumpAndSettle();
    expect(header, findsOneWidget);
    expect(find.text('Заполнить профиль'), findsOneWidget);
    expect(find.text('Отметить смену'), findsNothing);
    expect(find.text('Далее'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
    expect(tester.takeException(), isNull);
  });
}
