import 'dart:ui' show PointerDeviceKind;

import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/help/help_topics.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';
import 'package:gpm_platform/widgets/context_help.dart';

class _HelpScreenshotApi extends GpmApiService {
  _HelpScreenshotApi(this.role);

  final String role;

  @override
  String get currentRole => role;

  @override
  bool get isApiMode => true;

  @override
  bool get requiresAuth => true;

  @override
  Future<Map<String, dynamic>> getMyProfile() async => {
    'display_name': role == 'worker' ? 'Тестовый исполнитель' : 'Тестовый логист',
    'cities': ['Санкт-Петербург'],
    'identity_status': 'unverified',
    'npd_status': 'unverified',
    'is_gpm_company_logist': role == 'logist',
    if (role == 'logist') 'crm_logist_id': 42,
  };

  @override
  Future<List<Map<String, dynamic>>> getOrdersForWorker(String workerId) async => [];

  @override
  Future<List<Map<String, dynamic>>> getApplicationsForOrder(String orderId) async => [];

  @override
  Future<List<Map<String, dynamic>>> getOrders() async => [
    {
      'id': 'demo-101',
      'external_order_id': '101/26',
      'source': 'crm',
      'title': 'Учебная заявка · разгрузка коробок',
      'city': 'Санкт-Петербург',
      'address': 'Тестовая улица, 1',
      'description': 'Разгрузить коробки на складе.',
      'status': 'NEW',
      'created_at': '2026-12-16T10:00:00',
      'scheduled_at': '2026-12-17T09:00:00',
      'workers_count': 2,
      'hours': 4,
      'assigned_worker_ids': <String>[],
    },
    {
      'id': 'demo-100',
      'external_order_id': '100/26',
      'source': 'crm',
      'title': 'Учебная заявка · помощь на складе',
      'city': 'Санкт-Петербург',
      'address': 'Тестовая улица, 2',
      'description': 'Помочь расставить товар.',
      'status': 'PROCESSED',
      'created_at': '2026-12-15T10:00:00',
      'scheduled_at': '2026-12-18T10:00:00',
      'workers_count': 3,
      'hours': 6,
      'assigned_worker_ids': <String>[],
    },
  ];
}

void registerContextHelpScreenshots(
  Future<void> Function(WidgetTester, GlobalKey, String) capture,
) {
  for (final (role, roleFile, topic) in [
    ('worker', 'ispolnitel', HelpTopics.passport),
    ('logist', 'logist', HelpTopics.companyOrders),
  ]) {
    for (final (device, size) in [
      ('kompyuter', const Size(1280, 800)),
      ('telefon', const Size(390, 844)),
    ]) {
      testWidgets('capture help for $role on $device', (tester) async {
        tester.view.devicePixelRatio = 1;
        tester.view.physicalSize = size;
        addTearDown(tester.view.resetDevicePixelRatio);
        addTearDown(tester.view.resetPhysicalSize);

        dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
        app.gpmApi = _HelpScreenshotApi(role);
        final screenshot = GlobalKey();
        await tester.pumpWidget(
          RepaintBoundary(
            key: screenshot,
            child: MaterialApp(
              debugShowCheckedModeBanner: false,
              theme: buildGpmTheme(),
              locale: const Locale('ru', 'RU'),
              supportedLocales: const [Locale('ru', 'RU')],
              localizationsDelegates: GlobalMaterialLocalizations.delegates,
              home: app.DevRoleSwitcher(onSignedOut: () {}),
            ),
          ),
        );
        await tester.pumpAndSettle();
        if (role == 'worker') {
          await tester.tap(find.text('Профиль'));
          await tester.pumpAndSettle();
          await Scrollable.ensureVisible(
            tester.element(find.text('Проверки')),
            alignment: 0.12,
          );
          await tester.pumpAndSettle();
        }

        final button = find.byWidgetPredicate(
          (widget) => widget is ContextHelpButton && widget.topic == topic,
        );
        expect(button, findsOneWidget);
        expect(button.hitTestable(), findsOneWidget);
        expect(tester.takeException(), isNull);
        final name = 'context-help-$roleFile-$device';

        if (device == 'kompyuter') {
          final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
          await mouse.addPointer(location: Offset.zero);
          await mouse.moveTo(tester.getCenter(button));
          await tester.pump(const Duration(milliseconds: 400));
          await tester.pumpAndSettle();
          expect(find.text(topic.preview, findRichText: true), findsOneWidget);
          await capture(tester, screenshot, '$name-navedenie');
          await mouse.removePointer();
          await tester.pumpAndSettle();
        } else {
          await capture(tester, screenshot, '$name-znachok');
        }

        await tester.tap(button);
        await tester.pumpAndSettle();
        expect(find.text(topic.title), findsOneWidget);
        expect(find.text('Понятно'), findsOneWidget);
        expect(tester.takeException(), isNull);
        await capture(tester, screenshot, '$name-nazhatie');
      });
    }
  }
}
