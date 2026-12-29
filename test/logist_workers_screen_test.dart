import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/help/help_topics.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/logist/logist_home_screen.dart';
import 'package:gpm_platform/screens/logist/logist_orders_screen.dart';
import 'package:gpm_platform/screens/logist/logist_profile_screen.dart';
import 'package:gpm_platform/screens/logist/logist_workers_screen.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/widgets/context_help.dart';

Map<String, dynamic> _worker(String id, String name) => {
  'id': id,
  'display_name': name,
  'phone_number': '+7 900 123-45-67',
  'nationality': true,
  'employment_type': 'contract',
  'is_active': true,
  'rating': -3,
  'success_requests': 2,
  'fail_requests': 4,
};

Map<String, dynamic> _page(
  List<Map<String, dynamic>> workers, {
  bool hasMore = false,
  int offset = 0,
}) => {
  'workers': workers,
  'has_more': hasMore,
  'next_offset': offset + workers.length,
};

class _DirectoryApi extends GpmApiService {
  final profile = _worker('without-orders', 'Рабочий без заказов');
  final requests = <int>[];
  String? editedWorker;
  bool failNext = false;

  @override
  Future<List<Map<String, dynamic>>> getOrders() async => [];

  @override
  Future<Map<String, dynamic>> getWorkerDirectory({
    String query = '',
    int offset = 0,
    int limit = 20,
  }) async {
    requests.add(offset);
    if (failNext) {
      failNext = false;
      throw StateError('synthetic outage');
    }
    return offset == 0
        ? _page([Map.of(profile)], hasMore: true)
        : _page([_worker('second-worker', 'Другой рабочий')], offset: offset);
  }

  @override
  Future<Map<String, dynamic>?> getWorkerProfile(String workerId) async =>
      Map.of(profile);

  @override
  Future<Map<String, dynamic>> updateWorkerStaffProfile(
    String workerId,
    Map<String, dynamic> patch,
  ) async {
    editedWorker = workerId;
    profile.addAll(patch);
    return Map.of(profile);
  }
}

class _CompanyAccessApi extends _DirectoryApi {
  _CompanyAccessApi(this.companyLogist);

  final bool companyLogist;

  @override
  bool get isApiMode => true;

  @override
  Future<Map<String, dynamic>> getMyProfile() async => {
    'is_gpm_company_logist': companyLogist,
    if (companyLogist) 'crm_logist_id': 1,
  };

  @override
  Future<List<Map<String, dynamic>>> getWorkerVerificationQueue() async => [
    {
      'submission_id': 'synthetic-request',
      'verification_type': 'identity',
      'worker_name': 'Тестовый исполнитель',
    },
  ];
}

class _SearchApi extends GpmApiService {
  final responses = <String, Completer<Map<String, dynamic>>>{};

  @override
  Future<Map<String, dynamic>> getWorkerDirectory({
    String query = '',
    int offset = 0,
    int limit = 20,
  }) {
    if (query.isEmpty) return Future.value(_page([]));
    return (responses[query] = Completer<Map<String, dynamic>>()).future;
  }
}

void main() {
  setUp(() => dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n'));

  testWidgets('logist guide matches how the company publishes orders', (
    tester,
  ) async {
    for (final companyLogist in [true, false]) {
      app.gpmApi = _CompanyAccessApi(companyLogist);
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: LogistProfileScreen(key: ValueKey(companyLogist)),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Проверка документов'), findsNothing);
      await tester.tap(find.text('Как начать работу'));
      await tester.pumpAndSettle();

      final first = companyLogist ? 'Заявка из TS' : 'Опубликовать заказ';
      expect(find.text(first), findsOneWidget);
      expect(
        find.textContaining('ID для CRM из профиля'),
        companyLogist ? findsOneWidget : findsNothing,
      );
      expect(
        find.textContaining('Заполните черновик'),
        companyLogist ? findsNothing : findsOneWidget,
      );
      for (final title in [
        'Собрать команду',
        'Проверить табель',
        if (companyLogist) 'Проверить документы',
        'Принять работу',
      ]) {
        final next = find.text('Далее');
        await tester.ensureVisible(next);
        await tester.tap(next);
        await tester.pumpAndSettle();
        expect(find.text(title), findsOneWidget);
        expect(tester.takeException(), isNull);
      }
      expect(find.textContaining('оценку каждому'), findsOneWidget);
      expect(find.text('Готово').hitTestable(), findsOneWidget);
      await tester.tap(find.text('Готово'));
      await tester.pumpAndSettle();
      expect(find.text('Принять работу'), findsNothing);
    }
  });

  testWidgets('only outside logists see creation and publication help', (tester) async {
    for (final companyLogist in [true, false]) {
      app.gpmApi = _CompanyAccessApi(companyLogist);
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: LogistOrdersScreen(key: ValueKey(companyLogist)),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.widgetWithText(FilledButton, 'Создать'),
        companyLogist ? findsNothing : findsOneWidget,
      );
      final help = find.byType(ContextHelpButton);
      expect(help, companyLogist ? findsNothing : findsOneWidget);
      if (!companyLogist) {
        await tester.tap(help);
        await tester.pumpAndSettle();
        expect(find.text(HelpTopics.appOrders.title), findsOneWidget);
        await tester.tap(find.text('Понятно'));
        await tester.pumpAndSettle();
      }
    }
  });

  testWidgets('outside logists cannot open the directory or the document queue', (tester) async {
    final api = _CompanyAccessApi(false);
    app.gpmApi = api;
    await tester.pumpWidget(const MaterialApp(home: LogistHomeScreen()));
    await tester.pumpAndSettle();
    expect(find.text('Исполнители'), findsNothing);
    expect(api.requests, isEmpty);

    await tester.tap(find.text('Профиль'));
    await tester.pumpAndSettle();
    expect(find.text('Проверка документов'), findsNothing);
    expect(api.requests, isEmpty);
  });

  testWidgets('workers directory opens the document review queue', (tester) async {
    app.gpmApi = _CompanyAccessApi(true);
    await tester.pumpWidget(
      const MaterialApp(home: Scaffold(body: LogistWorkersScreen())),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Проверка документов'));
    await tester.pumpAndSettle();
    expect(find.text('Тестовый исполнитель'), findsOneWidget);
    expect(find.text('Паспортные данные'), findsOneWidget);
  });

  testWidgets('logist edits a worker from the directory without an order', (
    tester,
  ) async {
    // Five navigation items must also fit on a small phone.
    tester.view.physicalSize = const Size(320, 640);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final api = _CompanyAccessApi(true);
    app.gpmApi = api;
    await tester.pumpWidget(const MaterialApp(home: LogistHomeScreen()));
    await tester.pumpAndSettle();
    expect(find.text('Заказов пока нет'), findsOneWidget);
    await tester.tap(find.text('Исполнители'));
    await tester.pumpAndSettle();
    expect(
      find.bySemanticsLabel(RegExp('Рейтинг: -3 · Успешно: 2 · Не справился: 4')),
      findsOneWidget,
    );
    await tester.tap(find.text('Рабочий без заказов'));
    await tester.pumpAndSettle();
    expect(
      find.text('Рейтинг: -3 · Успешно: 2 · Не справился: 4'),
      findsOneWidget,
    );
    await tester.tap(find.byType(DropdownButtonFormField<bool>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Не РФ').last);
    await tester.pumpAndSettle();
    expect(
      find.text(
        'После изменения гражданства потребуется повторное подтверждение паспорта.',
      ),
      findsOneWidget,
    );
    await tester.tap(find.byType(DropdownButtonFormField<String>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Штатный').last);
    await tester.pumpAndSettle();
    if (find.text('Сохранить').evaluate().isEmpty) {
      await tester.scrollUntilVisible(
        find.text('Сохранить'),
        160,
        scrollable: find.byType(Scrollable).first,
      );
    }
    await tester.ensureVisible(find.text('Сохранить'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Сохранить'));
    await tester.pumpAndSettle();
    expect(api.editedWorker, 'without-orders');
    expect(api.profile['nationality'], false);
    expect(api.profile['employment_type'], 'state');
    expect(find.text('Профиль исполнителя'), findsNothing);
    expect(find.textContaining('Не РФ · Штатный'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'pagination retries a failed page without losing earlier workers',
    (tester) async {
      final api = _DirectoryApi();
      app.gpmApi = api;
      await tester.pumpWidget(
        const MaterialApp(home: Scaffold(body: LogistWorkersScreen())),
      );
      await tester.pumpAndSettle();
      api.failNext = true;
      await tester.tap(find.text('Показать еще'));
      await tester.pumpAndSettle();
      expect(find.text('Рабочий без заказов'), findsOneWidget);
      expect(find.text('Не удалось загрузить исполнителей'), findsOneWidget);
      await tester.tap(find.text('Показать еще'));
      await tester.pumpAndSettle();
      expect(api.requests, [0, 1, 1]);
      expect(find.text('Рабочий без заказов'), findsOneWidget);
      expect(find.text('Другой рабочий'), findsOneWidget);
      expect(find.text('Показать еще'), findsNothing);
      expect(find.text('Не удалось загрузить исполнителей'), findsNothing);
    },
  );

  testWidgets('older search responses cannot replace newer results', (
    tester,
  ) async {
    final api = _SearchApi();
    app.gpmApi = api;
    await tester.pumpWidget(
      const MaterialApp(home: Scaffold(body: LogistWorkersScreen())),
    );
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'старый');
    await tester.pump(const Duration(milliseconds: 300));
    await tester.enterText(find.byType(TextField), 'новый');
    await tester.pump(const Duration(milliseconds: 300));
    api.responses['новый']!.complete(
      _page([_worker('new', 'Новый результат')]),
    );
    await tester.pumpAndSettle();
    api.responses['старый']!.complete(
      _page([_worker('old', 'Старый результат')]),
    );
    await tester.pumpAndSettle();
    expect(find.text('Новый результат'), findsOneWidget);
    expect(find.text('Старый результат'), findsNothing);
  });
}
