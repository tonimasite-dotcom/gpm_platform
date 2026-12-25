import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/worker/worker_order_push_button.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';

import 'support/load_test_fonts.dart';

class _MenuApi extends GpmApiService {
  _MenuApi(this.currentRole);

  @override
  final String currentRole;

  @override
  bool get requiresAuth => true;

  @override
  Future<bool> isCompanyLogist() async => true;

  @override
  Future<List<Map<String, dynamic>>> getOrders() async => [];

  @override
  Future<List<Map<String, dynamic>>> getOrdersForWorker(String workerId) async =>
      [];
}

void main() {
  setUpAll(loadMobileTestFonts);
  setUp(() => dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n'));

  for (final role in app.DevRole.values) {
    testWidgets('one push control in the signed-in ${role.name} header', (
      tester,
    ) async {
      app.gpmApi = _MenuApi(role.name);
      await tester.pumpWidget(
        MaterialApp(
          theme: buildGpmTheme(),
          home: app.DevRoleSwitcher(onSignedOut: () {}),
        ),
      );
      await tester.pumpAndSettle();
      final header = find.byType(app.GpmHeader);
      expect(find.descendant(of: header, matching: find.text(role.label)), findsNothing);
      expect(find.byTooltip('Выйти'), findsOneWidget);
      final push = find.byType(WorkerOrderPushButton);
      expect(push, findsOneWidget);
      expect(find.descendant(of: header, matching: push), findsOneWidget);
      final button = tester.widget<WorkerOrderPushButton>(push);
      expect(button.assignmentOwner, role != app.DevRole.worker);
      if (role == app.DevRole.logist) {
        expect(await button.companyAccess, isTrue);
      } else {
        expect(button.companyAccess, isNull);
      }
      // The VM has no browser push service. It must not pretend to be off.
      expect(find.byType(OrderPushBell), findsNothing);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('demo keeps role navigation without a subscription', (tester) async {
    app.gpmApi = GpmApiService();
    await tester.pumpWidget(
      MaterialApp(home: app.DevRoleSwitcher(onSignedOut: () {})),
    );
    await tester.pumpAndSettle();
    expect(find.byType(SegmentedButton<app.DevRole>), findsOneWidget);
    expect(find.byType(WorkerOrderPushButton), findsNothing);
    expect(find.byTooltip('Выйти'), findsNothing);
    await tester.tap(find.text('Исполнитель'));
    await tester.pumpAndSettle();
    expect(find.text('Как начать работу'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  for (final width in [320.0, 360.0, 600.0, 1280.0]) {
    testWidgets('bell status and action at $width px', (tester) async {
      tester.view.physicalSize = Size(width, 800);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      for (final owner in [false, true]) {
        final topic = owner ? 'об отказах' : 'о заявках';
        var subscribed = false;
        var exits = 0;
        await tester.pumpWidget(
          MaterialApp(
            theme: buildGpmTheme(),
            home: Scaffold(
              body: Column(
                children: [
                  StatefulBuilder(
                    builder: (context, update) => app.GpmHeader(
                      menu: OrderPushBell(
                        subscribed: subscribed,
                        assignmentOwner: owner,
                        onPressed: () => update(() => subscribed = !subscribed),
                      ),
                      onSignOut: () => exits++,
                    ),
                  ),
                ],
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();
        final bell = find.byType(OrderPushBell);
        expect(tester.getSize(bell).height, greaterThanOrEqualTo(48));
        expect(tester.getSize(find.byType(app.GpmHeader)).height, lessThanOrEqualTo(64));
        for (final active in [false, true]) {
          final action = active
              ? 'Выключить уведомления $topic'
              : 'Включить уведомления $topic';
          expect(find.byTooltip(action), findsOneWidget);
          expect(find.text(width < 600 ? (active ? 'Вкл' : 'Выкл') : action), findsOneWidget);
          expect(
            find.byIcon(active
                ? Icons.notifications_active_outlined
                : Icons.notifications_off_outlined),
            findsOneWidget,
          );
          await tester.tap(bell);
          await tester.pumpAndSettle();
          expect(subscribed, !active);
          expect(exits, 0);
          expect(tester.takeException(), isNull);
        }
        await tester.tap(find.byTooltip('Выйти'));
        expect(exits, 1);
      }
    });
  }
}
