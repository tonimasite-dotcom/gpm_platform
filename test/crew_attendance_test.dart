import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/help/help_topics.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/screens/attendance/crew_attendance.dart';
import 'package:gpm_platform/screens/attendance/order_attendance.dart';
import 'package:gpm_platform/screens/worker/worker_orders_screen.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';
import 'package:gpm_platform/widgets/context_help.dart';
import 'support/load_test_fonts.dart';

class CrewFakeApi extends GpmApiService {
  Map<String, dynamic> state;
  final calls = <Map<String, dynamic>>[];
  CrewFakeApi(this.state);
  @override
  Future<Map<String, dynamic>> getOrderAttendance(String orderId) async => {
    'attendance': [
      {'status': state['legacy_status'] ?? 'not_started'},
    ],
  };

  @override
  Future<Map<String, dynamic>> getCrewAttendance(String orderId) async =>
      Map<String, dynamic>.from(jsonDecode(jsonEncode(state)) as Map);
  @override
  Future<Map<String, dynamic>> crewAttendanceRequest(
    String path, {
    String method = 'POST',
    Map<String, dynamic>? body,
  }) async {
    calls.add({'path': path, 'method': method, 'body': body});
    if (path.endsWith('/presence')) {
      return {
        'kind': 'presence',
        'evidence_id': 'synthetic-proof',
        'verifier_mode': 'crew_scan',
        'confirmation_url': 'gpm-crew-presence:synthetic-token',
        'expires_at': DateTime.now()
            .add(const Duration(seconds: 60))
            .toIso8601String(),
      };
    }
    if (path.contains('/crew-reviews/')) {
      state['proofs'] = [];
      return {'success': true};
    }
    return {'success': true, 'status': 'awaiting_confirmation'};
  }
}

Map<String, dynamic> fixture({
  bool logist = false,
  bool leader = true,
  bool pending = false,
}) => {
  'enabled': true,
  'paused': false,
  'role': logist ? 'logist' : 'worker',
  'is_leader': !logist && leader,
  'mode': 'crew',
  'leader_account_id': 'leader',
  'roster': [
    {
      'worker_account_id': 'leader',
      'worker_name': 'Тестовый старший',
      'is_leader': true,
      'check_in_at': null,
      'check_out_at': null,
    },
    {
      'worker_account_id': 'worker',
      'worker_name': 'Тестовый исполнитель',
      'is_leader': false,
      'check_in_at': null,
      'check_out_at': null,
    },
  ],
  'proofs': pending
      ? [
          {
            'evidence_id': 'synthetic-proof',
            'worker_account_id': 'worker',
            'worker_name': 'Тестовый исполнитель',
            'action': 'check_in',
            'status': 'pending_review',
            'geo_status': 'review',
            'collected_at': '2026-11-23T08:00:00Z',
            'worker_evidence': {'reason': 'Геолокация недоступна'},
            'scanner_evidence': {'distance_m': 20, 'accuracy': 8, 'reason': ''},
          },
        ]
      : [],
  'session': !logist && leader
      ? {
          'session_id': 'synthetic-session',
          'action': 'check_in',
          'status': 'collecting',
          'members': [
            {
              'worker_name': 'Тестовый старший',
              'geo_status': 'valid',
              'collected_at': '2026-11-23T08:00:00Z',
            },
            {
              'worker_name': 'Тестовый исполнитель',
              'geo_status': 'review',
              'collected_at': '2026-11-23T08:03:00Z',
            },
          ],
        }
      : null,
};

Widget host(Widget child) => MaterialApp(
  debugShowCheckedModeBanner: false,
  theme: buildGpmTheme(),
  home: Scaffold(
    appBar: AppBar(title: const Text('Табель')),
    body: SingleChildScrollView(
      padding: const EdgeInsets.all(14),
      child: child,
    ),
  ),
);

Future<void> capture(WidgetTester tester, GlobalKey key, String name) async {
  await tester.runAsync(() async {
    final boundary =
        key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
    final image = await boundary.toImage(pixelRatio: 1);
    final data = await image.toByteData(format: ui.ImageByteFormat.png);
    final file = File('build/crew-attendance-shots/$name.png');
    await file.parent.create(recursive: true);
    await file.writeAsBytes(data!.buffer.asUint8List());
    image.dispose();
  });
}

void main() {
  setUpAll(loadMobileTestFonts);
  setUp(() => dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n'));
  testWidgets('future assignment cannot request QR even with an older API', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 640);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final api = CrewFakeApi({...fixture(), 'mode': 'solo', 'session': null});
    app.gpmApi = api;
    await tester.pumpWidget(
      MaterialApp(
        theme: buildGpmTheme(),
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(
            textScaler: TextScaler.linear(1.2),
          ),
          child: child!,
        ),
        home: WorkerOrderDetailsScreen(order: {
          'id': 'FUTURE',
          'title': 'Завтрашняя смена',
          'status': 'PROCESSED',
          'is_assigned_to_worker': true,
          'scheduled_at': DateTime.now().toUtc().add(
            const Duration(days: 1),
          ).toIso8601String(),
        }),
      ),
    );
    await tester.pumpAndSettle();
    final qr = find.byKey(const Key('crew_presence'));
    expect(tester.widget<FilledButton>(qr).onPressed, isNull);
    expect(find.textContaining('Приход можно отметить с'), findsOneWidget);
    expect(api.calls, isEmpty);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  for (final mode in ['solo', 'leader', 'member', 'legacy']) {
    testWidgets('server unlocks check-in on the open screen ($mode)', (
      tester,
    ) async {
      final api = CrewFakeApi({
        ...fixture(leader: mode != 'member'),
        'enabled': mode != 'legacy',
        'mode': mode == 'solo' ? 'solo' : 'crew',
        'session': null,
        'check_in_allowed': false,
        // The device clock is already past this time. The server still wins.
        'check_in_opens_at': '2020-01-02T08:45:00Z',
      });
      app.gpmApi = api;
      await tester.pumpWidget(
        host(const WorkerAttendancePanel(orderId: 'test')),
      );
      await tester.pumpAndSettle();
      final button = switch (mode) {
        'legacy' => find.widgetWithText(FilledButton, 'Отметить приход'),
        'leader' => find.widgetWithText(FilledButton, 'Собрать приход'),
        _ => find.byKey(const Key('crew_presence')),
      };
      expect(tester.widget<FilledButton>(button).onPressed, isNull);
      expect(find.textContaining('Приход можно отметить с'), findsOneWidget);
      api.state['check_in_allowed'] = true;
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
      expect(find.textContaining('Приход можно отметить с'), findsNothing);
      expect(api.calls, isEmpty);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('check-out stays enabled when arrivals are blocked', (tester) async {
    for (final legacy in [true, false]) {
      app.gpmApi = CrewFakeApi({
        ...fixture(),
        'enabled': !legacy,
        'mode': 'solo',
        'session': null,
        'roster': [
          {'worker_account_id': 'leader', 'check_in_at': '2026-01-01T10:00:00Z'},
        ],
        'legacy_status': 'checked_in',
        'check_in_allowed': false,
      });
      await tester.pumpWidget(host(const WorkerAttendancePanel(orderId: 'test')));
      await tester.pumpAndSettle();
      final button = legacy
          ? find.widgetWithText(FilledButton, 'Отметить уход')
          : find.byKey(const Key('crew_presence'));
      expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
      expect(find.textContaining('Уточните время'), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    }
  });

  testWidgets('attendance help follows the role and QR mode', (tester) async {
    final cases = [
      (fixture(logist: true), HelpTopics.logistAttendance),
      (fixture(), HelpTopics.crewLeader),
      (fixture(leader: false), HelpTopics.crewMember),
      ({...fixture(), 'mode': 'solo'}, HelpTopics.soloAttendance),
    ];
    for (final (data, topic) in cases) {
      app.gpmApi = CrewFakeApi(data);
      await tester.pumpWidget(
        host(const CrewAttendanceGate(orderId: 'test', child: Text('legacy'))),
      );
      await tester.pumpAndSettle();
      expect(
        tester.widget<ContextHelpButton>(find.byType(ContextHelpButton)).topic,
        topic,
      );
      await tester.pumpWidget(const SizedBox.shrink());
    }
  });

  testWidgets('disabled feature preserves the existing attendance interface', (
    tester,
  ) async {
    app.gpmApi = CrewFakeApi({'enabled': false});
    await tester.pumpWidget(
      host(
        const CrewAttendanceGate(
          orderId: 'test',
          child: Text('Прежний табель'),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Прежний табель'), findsOneWidget);
  });
  testWidgets(
    'worker submits denied geolocation for review, not a fabricated point',
    (tester) async {
      final api = CrewFakeApi(fixture(leader: false));
      app.gpmApi = api;
      await tester.pumpWidget(
        host(
          CrewAttendanceGate(
            orderId: 'test',
            locationProvider: () async => {'error': 'denied'},
            child: const Text('legacy'),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.byKey(const Key('crew_presence')));
      await tester.tap(find.byKey(const Key('crew_presence')));
      await tester.pumpAndSettle();
      expect(find.text('QR для старшего'), findsOneWidget);
      expect(api.calls.single['body'], {
        'location': null,
      });
      expect(
        api.calls.any((c) => c['path'].toString().contains('confirm')),
        isFalse,
      );
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
  testWidgets('one review line per visible reading and proof', (tester) async {
    final state = fixture(logist: true, pending: true);
    final proof = (state['proofs'] as List).single as Map;
    const reason = 'Координаты за пределами зоны объекта';
    final evidence = {
      'reason': reason,
      'accuracy': 11.095014,
      'distance_m': 321,
    };
    proof['worker_evidence'] = evidence;
    proof['scanner_evidence'] = {...evidence, 'received_at': 'different'};
    state['mode'] = 'solo';
    state['roster'] = [(state['roster'] as List).first];
    app.gpmApi = CrewFakeApi(state);
    await tester.pumpWidget(
      host(const CrewAttendanceGate(orderId: 'test', child: Text('legacy'))),
    );
    await tester.pumpAndSettle();
    expect(find.textContaining(reason), findsOneWidget);
    expect(find.textContaining('321 м от объекта'), findsOneWidget);
    expect(find.textContaining('11.095014'), findsNothing);
    expect(find.text('Подтвердить'), findsOneWidget);
    expect(find.text('Отклонить'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('different worker and leader readings remain distinguishable', (
    tester,
  ) async {
    final state = fixture(logist: true, pending: true);
    app.gpmApi = CrewFakeApi(state);
    await tester.pumpWidget(
      host(const CrewAttendanceGate(orderId: 'test', child: Text('legacy'))),
    );
    await tester.pumpAndSettle();
    expect(find.text('Исполнитель · Геолокация недоступна'), findsOneWidget);
    expect(find.text('Старший · 20 м от объекта · точность 8 м'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('a failed refresh still requests one QR for manual review', (
    tester,
  ) async {
    final api = CrewFakeApi({...fixture(), 'mode': 'solo', 'session': null});
    app.gpmApi = api;
    await tester.pumpWidget(
      host(
        CrewAttendanceGate(
          orderId: 'test',
          locationProvider: () async => {'error': 'stale'},
          child: const Text('legacy'),
        ),
      ),
    );
    await tester.pumpAndSettle();
    final button = find.byKey(const Key('crew_presence'));
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(api.calls.single['body'], {
      'location': null,
    });
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
    'manual approval requires an explicit reason and carries no editable time',
    (tester) async {
      final api = CrewFakeApi(fixture(logist: true, pending: true));
      app.gpmApi = api;
      await tester.pumpWidget(
        host(const CrewAttendanceGate(orderId: 'test', child: Text('legacy'))),
      );
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Подтвердить'));
      await tester.tap(find.text('Подтвердить'));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.byKey(const Key('crew_review_reason')),
        'Присутствие проверено',
      );
      await tester.tap(find.text('Сохранить решение'));
      await tester.pumpAndSettle();
      expect(api.calls.single['body'], {
        'decision': 'approve',
        'reason': 'Присутствие проверено',
      });
      expect(api.state['proofs'], isEmpty);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
  for (final manualEnableAllowed in [false, true]) {
    testWidgets('manual QR enable follows server permission $manualEnableAllowed', (
      tester,
    ) async {
      final state = fixture(logist: true)
        ..['setup_required'] = true
        ..['manual_enable_allowed'] = manualEnableAllowed;
      app.gpmApi = CrewFakeApi(state);
      await tester.pumpWidget(
        host(const CrewAttendanceGate(orderId: 'test', child: Text('legacy'))),
      );
      await tester.pumpAndSettle();
      expect(
        find.text('Включить QR-табель'),
        manualEnableAllowed ? findsOneWidget : findsNothing,
      );
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('TS brigadier setup needs no manual enable button', (tester) async {
    final state = fixture(logist: true);
    state['leader_in_crm'] = true;
    state['manual_enable_allowed'] = true;
    state['leader_sync_managed'] = false;
    state['setup_required'] = true;
    state['setup_message'] = 'Назначьте бригадира этой заявки в TS';
    state['paused'] = true;
    app.gpmApi = CrewFakeApi(state);
    await tester.pumpWidget(
      host(const CrewAttendanceGate(orderId: 'test', child: Text('legacy'))),
    );
    await tester.pumpAndSettle();
    expect(find.text('Включить QR-табель'), findsNothing);
    expect(find.text('Назначьте бригадира этой заявки в TS'), findsNothing);
    expect(find.byKey(const Key('crew_leader_selector')), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
  });
  for (final width in [390.0, 1280.0, 320.0]) {
    for (final logist in [false, true]) {
      testWidgets('crew attendance fits $width logist=$logist', (tester) async {
        tester.view.physicalSize = Size(width, 900);
        tester.view.devicePixelRatio = 1;
        tester.platformDispatcher.textScaleFactorTestValue = width == 320
            ? 2
            : 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        app.gpmApi = CrewFakeApi(fixture(logist: logist, pending: logist));
        final key = GlobalKey();
        await tester.pumpWidget(
          RepaintBoundary(
            key: key,
            child: host(
              const CrewAttendanceGate(orderId: 'test', child: Text('legacy')),
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.byType(Checkbox), findsNothing);
        await capture(tester, key, 'crew_${width.toInt()}_$logist');
        await tester.pumpWidget(const SizedBox.shrink());
      });
    }
  }
}
