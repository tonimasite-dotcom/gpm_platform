import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/logist/logist_profile_screen.dart';
import 'package:gpm_platform/screens/logist/logist_admin_screen.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';

class AdminTestApi extends GpmApiService {
  AdminTestApi({required this.admin, this.company = true, this.id = 2});

  final bool company;
  final int? id;

  final bool admin;
  int? updatedCrmId;
  Map<String, dynamic>? updatedPolicy;
  Map<String, dynamic>? ownPatch;

  @override
  bool get isApiMode => true;

  @override
  Future<Map<String, dynamic>> getMyProfile() async => {
    'display_name': 'Тестовый логист',
    'is_gpm_company_logist': company,
    'crm_logist_id': id,
    'is_gpm_admin': admin,
    'access_level': 'admin',
    'max_orders': 25,
  };

  @override
  Future<Map<String, dynamic>> updateMyProfile(
    Map<String, dynamic> patch,
  ) async {
    ownPatch = patch;
    return getMyProfile();
  }

  @override
  Future<List<Map<String, dynamic>>> getAdminLogists() async {
    if (!admin) throw StateError('forbidden');
    return [
      {
        'crm_logist_id': 2,
        'display_name': 'Тестовый администратор',
        'is_gpm_admin': true,
      },
      {
        'crm_logist_id': 3,
        'display_name': 'Тестовый сотрудник',
        'is_gpm_admin': false,
        'max_orders': null,
        'can_publish_orders': true,
        'can_approve_workers': true,
        'notify_new_orders': true,
        ...?updatedPolicy,
      },
    ];
  }

  @override
  Future<void> updateAdminLogistPolicy(
    int crmId,
    Map<String, dynamic> policy,
  ) async {
    updatedCrmId = crmId;
    updatedPolicy = policy;
  }
}

void main() {
  setUp(() => dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n'));

  testWidgets('ordinary logist has no administrative controls or self-save fields', (tester) async {
    final api = AdminTestApi(admin: false);
    app.gpmApi = api;
    await tester.pumpWidget(
      MaterialApp(theme: buildGpmTheme(), home: const Scaffold(body: LogistProfileScreen())),
    );
    await tester.pumpAndSettle();
    for (final label in [
      'Управление логистами', 'Уровень доступа', 'Лимит активных заявок',
      'Может публиковать заявки', 'Может согласовывать исполнителей',
      'Уведомлять о новых заявках',
    ]) {
      expect(find.text(label), findsNothing);
    }
    await tester.ensureVisible(find.text('Сохранить профиль'));
    await tester.tap(find.text('Сохранить профиль'));
    await tester.pumpAndSettle();
    expect(api.ownPatch, isNotNull);
    expect(api.ownPatch!.containsKey('max_orders'), isFalse);
    expect(api.ownPatch!.containsKey('notify_new_orders'), isFalse);
  });

  testWidgets('incomplete or external profiles cannot expose admin controls', (tester) async {
    for (final api in [
      AdminTestApi(admin: true, company: false),
      AdminTestApi(admin: true, id: null),
      AdminTestApi(admin: true, id: 0),
    ]) {
      app.gpmApi = api;
      await tester.pumpWidget(MaterialApp(
        key: ObjectKey(api),
        theme: buildGpmTheme(),
        home: const Scaffold(body: LogistProfileScreen()),
      ));
      await tester.pumpAndSettle();
      expect(find.text('Масштаб'), findsOneWidget);
      expect(find.text('Управление логистами'), findsNothing);
    }
  });

  testWidgets('admin manages another logist with unlimited default and reset', (tester) async {
    final api = AdminTestApi(admin: true);
    app.gpmApi = api;
    tester.view.physicalSize = const Size(900, 1100);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(theme: buildGpmTheme(), home: const Scaffold(body: LogistProfileScreen())),
    );
    await tester.pumpAndSettle();
    final manage = find.text('Управление логистами');
    await tester.ensureVisible(manage);
    await tester.tap(manage);
    await tester.pumpAndSettle();
    expect(find.byType(LogistAdminScreen), findsOneWidget);
    expect(find.text('Администратор'), findsOneWidget);
    expect(find.text('Лимит активных заявок: Без ограничений'), findsOneWidget);
    expect(find.text('Настроить'), findsOneWidget);
    await tester.tap(find.text('Настроить'));
    await tester.pumpAndSettle();
    final field = find.widgetWithText(TextFormField, 'Лимит активных заявок');
    expect(tester.widget<TextFormField>(field).controller!.text, isEmpty);
    await tester.enterText(field, '7');
    await tester.tap(find.text('Может согласовывать исполнителей'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Сохранить'));
    await tester.pumpAndSettle();
    expect(api.updatedCrmId, 3);
    expect(api.updatedPolicy!['max_orders'], 7);
    expect(api.updatedPolicy!['can_approve_workers'], false);
    await tester.tap(find.text('Настроить'));
    await tester.pumpAndSettle();
    await tester.enterText(field, '');
    await tester.tap(find.text('Сохранить'));
    await tester.pumpAndSettle();
    expect(api.updatedPolicy!['max_orders'], isNull);
  });
}
