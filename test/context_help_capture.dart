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

import 'crew_attendance_test.dart' as crew_test show fixture;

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

enum _OrderHelpScene {
  recruitment(
    'otkliki',
    'PROCESSED',
    'Отклики исполнителей',
    HelpTopics.recruitment,
  ),
  attendance(
    'qr',
    'IN_PROCESS',
    'Учет рабочего времени',
    HelpTopics.logistAttendance,
  ),
  acceptance(
    'priemka',
    'DONE_PENDING',
    'Оценка исполнителей',
    HelpTopics.acceptance,
  );

  const _OrderHelpScene(this.fileName, this.status, this.heading, this.topic);

  final String fileName;
  final String status;
  final String heading;
  final HelpTopic topic;
}

class _OrderHelpScreenshotApi extends _HelpScreenshotApi {
  _OrderHelpScreenshotApi(this.scene) : super('logist');

  final _OrderHelpScene scene;

  Map<String, dynamic> get order => {
    'id': 'demo-detail-101',
    'external_order_id': '101/26',
    'source': 'crm',
    'title': 'Учебная заявка · разгрузка коробок',
    'city': 'Санкт-Петербург',
    'address': 'Тестовая улица, 1',
    'description': 'Разгрузить коробки на складе.',
    'status': scene.status,
    'created_at': '2026-12-16T07:00:00',
    'scheduled_at': '2026-12-16T09:00:00',
    'workers_count': 2,
    'hours': 4,
    'assigned_worker_ids': switch (scene) {
      _OrderHelpScene.recruitment => ['worker'],
      _OrderHelpScene.attendance => ['leader', 'worker'],
      _OrderHelpScene.acceptance => ['worker'],
    },
  };

  @override
  Future<List<Map<String, dynamic>>> getOrders() async => [order];

  Map<String, dynamic> _application(String id, String name, String status) => {
    'id': 'demo-application-$id',
    'worker_id': id,
    'status': status,
    'worker': {'display_name': name},
  };

  @override
  Future<List<Map<String, dynamic>>> getApplicationsForOrder(
    String orderId,
  ) async => [
    if (scene == _OrderHelpScene.recruitment)
      _application('applicant', 'Учебный отклик', 'PENDING'),
    if (scene == _OrderHelpScene.attendance)
      _application('leader', 'Учебный старший', 'APPROVED'),
    _application('worker', 'Учебный исполнитель', 'APPROVED'),
  ];

  @override
  Future<Map<String, dynamic>> getOrderAttendance(String orderId) async => {
    'attendance': [
      {
        'worker_id': 'worker',
        'worker_name': 'Учебный исполнитель',
        'status': scene == _OrderHelpScene.acceptance
            ? 'completed'
            : 'not_started',
        if (scene == _OrderHelpScene.acceptance) ...{
          'check_in_at': '2026-12-16T09:00:00',
          'check_out_at': '2026-12-16T13:00:00',
        },
      },
    ],
  };

  @override
  Future<Map<String, dynamic>> getCrewAttendance(String orderId) async {
    if (scene != _OrderHelpScene.attendance) return {'enabled': false};
    final crew = crew_test.fixture(logist: true, pending: true);
    final roster = (crew['roster'] as List).whereType<Map>();
    final proofs = (crew['proofs'] as List).whereType<Map>();
    return {
      ...crew,
      'leader_in_crm': true,
      'roster': [
        for (final person in roster)
          {
            ...person,
            'worker_name': person['is_leader'] == true
                ? 'Учебный старший'
                : 'Учебный исполнитель',
            if (person['is_leader'] == true)
              'check_in_at': '2026-12-16T06:00:00Z',
          },
      ],
      'proofs': [
        for (final proof in proofs)
          {
            ...proof,
            'worker_name': 'Учебный исполнитель',
            'collected_at': '2026-12-16T06:04:00Z',
          },
      ],
    };
  }
}

void registerOrderDetailHelpScreenshots(
  Future<void> Function(WidgetTester, GlobalKey, String) capture,
) {
  for (final scene in _OrderHelpScene.values) {
    for (final (device, size) in [
      ('kompyuter', const Size(1280, 800)),
      ('telefon', const Size(390, 844)),
    ]) {
      testWidgets('capture order help ${scene.name} on $device', (tester) async {
        tester.view.devicePixelRatio = 1;
        tester.view.physicalSize = size;
        addTearDown(tester.view.resetDevicePixelRatio);
        addTearDown(tester.view.resetPhysicalSize);

        dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
        final api = _OrderHelpScreenshotApi(scene);
        app.gpmApi = api;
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
        await tester.tap(find.text(api.order['title'] as String));
        await tester.pumpAndSettle();
        expect(find.text('Детали заказа'), findsOneWidget);
        expect(find.text(scene.heading), findsOneWidget);
        if (scene == _OrderHelpScene.acceptance) {
          expect(find.text('Принять выполненную работу'), findsOneWidget);
        }

        final button = find.byWidgetPredicate(
          (widget) => widget is ContextHelpButton && widget.topic == scene.topic,
        );
        expect(button, findsOneWidget);
        await Scrollable.ensureVisible(tester.element(button), alignment: 0.16);
        await tester.pumpAndSettle();
        expect(button.hitTestable(), findsOneWidget);
        expect(tester.takeException(), isNull);
        final name = 'order-help-${scene.fileName}-$device';

        if (device == 'kompyuter') {
          final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
          await mouse.addPointer(location: Offset.zero);
          await mouse.moveTo(tester.getCenter(button));
          await tester.pump(const Duration(milliseconds: 400));
          await tester.pumpAndSettle();
          expect(
            find.text(scene.topic.preview, findRichText: true),
            findsOneWidget,
          );
          await capture(tester, screenshot, '$name-navedenie');
          await mouse.removePointer();
          await tester.pumpAndSettle();
        } else {
          await capture(tester, screenshot, '$name-znachok');
        }

        await tester.tap(button);
        await tester.pumpAndSettle();
        expect(find.text(scene.topic.title), findsOneWidget);
        expect(find.text('Понятно'), findsOneWidget);
        expect(tester.takeException(), isNull);
        await capture(tester, screenshot, '$name-nazhatie');
      });
    }
  }
}
