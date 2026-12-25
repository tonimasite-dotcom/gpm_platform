import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/help/display_preferences.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/client/client_home_screen.dart';
import 'package:gpm_platform/screens/logist/logist_analytics_screen.dart';
import 'package:gpm_platform/screens/logist/logist_home_screen.dart';
import 'package:gpm_platform/screens/worker/worker_home_screen.dart';
import 'package:gpm_platform/screens/worker/worker_order_push_button.dart';
import 'package:gpm_platform/services/chat_service.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';
import 'package:gpm_platform/widgets/gpm_logo.dart';

const _longName = 'Александров-Воскресенский Константин Александрович';

class _ProfileApi extends GpmApiService {
  _ProfileApi(this.role);
  bool admin = false;
  bool external = false;
  final app.DevRole role;

  @override
  bool get isApiMode => true;

  @override
  String get currentRole => role.name;

  @override
  Future<Map<String, dynamic>> getMyProfile() async => {
    'display_name': switch (role) {
      app.DevRole.worker => 'Иванов Максим Игоревич',
      app.DevRole.logist => admin
          ? 'Демо Администратор'
          : external ? 'Орлов Антон Игоревич' : 'Петрова Анна Сергеевна',
      app.DevRole.client => 'Соколов Павел Андреевич',
    },
    'phone': '+70000000001',
    'email': 'demo@example.com',
    'address': 'Москва, Тестовая улица, 12',
    'contact': 'Павел',
    'company': 'ООО «Демо»',
    'date_birth': '21.03.1998',
    'address_city': 'Москва',
    'address_street': 'Тестовая улица',
    'address_house': '12',
    'address_apartment': '32',
    'cities': ['Москва', 'Химки'],
    'payout_method': 'card',
    if (role == app.DevRole.logist && !external) ...{
      'is_gpm_company_logist': true,
      'crm_logist_id': admin ? 1 : 42,
      'is_gpm_admin': admin,
    },
  };

  // Keep the worker's single offer independent of the staffing examples.
  static const _crews = [
    ('PROCESSED', 4, 3, 2), ('PROCESSED', 2, 2, 0), ('PROCESSED', 3, 2, 1),
    ('NEW', 2, 0, 0), ('PROCESSED', 2, 2, 0), ('IN_PROCESS', 3, 3, 0),
    ('IN_PROCESS', 2, 2, 0), ('DONE_PENDING', 2, 2, 0), ('IN_PROCESS', 3, 3, 0),
    ('PROCESSED', 2, 1, 0),
  ];

  final _today = DateTime.now();

  @override
  Future<List<Map<String, dynamic>>> getOrders() async => [
    if (role == app.DevRole.logist)
      for (final (i, crew) in _crews.indexed)
        {
          'id': 'demo-$i',
          'external_order_id': '10$i/26',
          'title': 'Заявка № 10$i/26',
          'source': 'external',
          'status': crew.$1,
          'city': 'Москва',
          'address': 'Тестовая улица, ${12 + i}',
          'workers_count': crew.$2,
          'assigned_worker_ids': [for (var j = 0; j < crew.$3; j++) 'demo-$j'],
          'work_mode': i == 2 || i == 7 ? 'shift' : 'rate',
          'price_per_hour': i == 2 || i == 7 ? 3400 : 650,
          'hours': 4,
          'created_at': _today.subtract(Duration(hours: i)).toIso8601String(),
          'scheduled_at': DateTime(
            _today.year, _today.month, _today.day + (i < 5 ? 1 + i ~/ 2 : i == 9 ? 4 : -1),
            9 + 3 * (i % 2),
          ).toIso8601String(),
        },
    if (role == app.DevRole.worker)
      {
        'id': 'demo-filter',
        'title': 'Разгрузка на складе',
        'status': 'PROCESSED',
        'city': 'Москва',
        'address': 'Тестовая улица, 12',
        'workers_count': 2,
        'price_per_hour': 650,
        'hours': 4,
        'created_at': DateTime.now().toIso8601String(),
        'scheduled_at': DateTime.now().toIso8601String(),
      },
  ];

  @override
  Future<List<Map<String, dynamic>>> getOrdersForWorker(String workerId) => getOrders();

  @override
  Future<List<Map<String, dynamic>>> getApplicationsForOrder(String orderId) async {
    if (role != app.DevRole.logist) return [];
    final crew = _crews[int.parse(orderId.split('-').last)];
    return [
      for (var j = 0; j < crew.$3 + crew.$4; j++)
        {
          'id': '$orderId-$j',
          'worker_id': 'demo-$j',
          'worker_name': 'Исполнитель ${j + 1}',
          'status': j < crew.$3 ? 'APPROVED' : 'PENDING',
        },
    ];
  }

  @override
  Future<Map<String, dynamic>> getOrderAttendance(String orderId) async => {
    'order_id': orderId,
    'attendance': [
      if (role == app.DevRole.logist)
        for (var j = 0; j < _crews[int.parse(orderId.split('-').last)].$3; j++)
          {
            'worker_account_id': 'demo-$j',
            'worker_name': 'Исполнитель ${j + 1}',
            'status': 'not_started',
          },
    ],
  };

  @override
  Future<Map<String, dynamic>> getWorkerDirectory({
    String query = '',
    int offset = 0,
    int limit = 20,
  }) async {
    const names = [
      'Иванов Максим Игоревич',
      _longName,
      'Карпова Анна Олеговна',
      'Смирнов Артем Павлович',
      'Лебедев Денис Романович',
    ];
    return {
      'workers': [
        for (final (i, name) in names.indexed)
          if (name.contains(query))
            {
              'id': 'demo-$i',
              'display_name': name,
              'phone_number': '+7 (000) 000-00-0$i',
              'employment_type': i.isEven ? 'state' : 'contract',
              'nationality': true,
              'rating': 9 - i,
              'success_requests': 10 - i,
              'fail_requests': i.isEven ? 0 : 1,
              'is_active': i != 4,
            },
      ],
      'has_more': false,
    };
  }
}

typedef ProfileCapture = Future<void> Function(WidgetTester, GlobalKey, String);

void registerProfileReview(ProfileCapture capture) {
  _overviewCases();
  for (final (width, height, size) in [
    (320.0, 710.0, 'narrow'),
    (360.0, 800.0, 'mobile'),
    (1280.0, 860.0, 'desktop'),
  ]) {
    for (final (role, kind) in [
      (app.DevRole.worker, 'worker'),
      (app.DevRole.logist, 'company'),
      (app.DevRole.logist, 'external'),
      (app.DevRole.client, 'client'),
    ]) {
      if (size == 'narrow' && role == app.DevRole.client) continue;
      testWidgets('profiles and filters $kind $size', (tester) async {
        tester.view.physicalSize = Size(width, height);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
        final api = _ProfileApi(role)..external = kind == 'external';
        app.gpmApi = api;
        final scale = DisplayPreferences.instance;
        final saved = scale.scale;
        scale.setScale(100);
        addTearDown(() => scale.setScale(saved));
        app.chatService = ChatService(api: app.gpmApi);
        final key = GlobalKey();
        var documents = false;
        var assignments = true;
        await tester.pumpWidget(
          RepaintBoundary(
            key: key,
            child: MaterialApp(
              debugShowCheckedModeBanner: false,
              locale: const Locale('ru', 'RU'),
              supportedLocales: const [Locale('ru', 'RU')],
              localizationsDelegates: GlobalMaterialLocalizations.delegates,
              builder: (context, child) => DisplayTextScale(child: child!),
              theme: buildGpmTheme().copyWith(
                platform: size == 'desktop' ? TargetPlatform.windows : TargetPlatform.android,
                visualDensity: size == 'desktop'
                    ? VisualDensity.compact
                    : VisualDensity.standard,
              ),
              home: Scaffold(
                body: Column(
                  children: [
                    app.GpmHeader(
                      menu: kind == 'company'
                          ? StatefulBuilder(
                              builder: (context, update) => LogistPushMenu(
                                documents: documents,
                                assignments: assignments,
                                onDocuments: () => update(() => documents = !documents),
                                onAssignments: () => update(() => assignments = !assignments),
                              ),
                            )
                          : OrderPushBell(
                              subscribed: true,
                              assignmentOwner: role != app.DevRole.worker,
                              onPressed: () {},
                            ),
                      onSignOut: () {},
                    ),
                    Expanded(
                      child: Center(
                        child: ConstrainedBox(
                          constraints: const BoxConstraints(maxWidth: 1120),
                          child: switch (role) {
                            app.DevRole.worker => const WorkerHomeScreen(),
                            app.DevRole.logist => const LogistHomeScreen(),
                            app.DevRole.client => const ClientHomeScreen(),
                          },
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        );
        await tester.runAsync(() => precacheImage(
          const AssetImage('assets/images/gpm_logo.png'),
          tester.element(find.byType(GpmLogoImage)),
        ));
        await tester.pumpAndSettle();

        Future<void> tap(Finder target) async {
          await tester.tap(target);
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
        }

        Future<void> shot(String name) async {
          expect(tester.takeException(), isNull);
          await capture(tester, key, 'fields_${name}_$size');
        }

        if (kind == 'external' || size == 'narrow') {
          await tap(find.text('Профиль'));
          if (size == 'narrow') {
            scale.setScale(120);
            await tester.pumpAndSettle();
          }
          await _reviewGuide(tester, kind, shot);
          return;
        }
        if (role == app.DevRole.worker) {
          expect(tester.getSize(find.byType(TabBar)).height, inInclusiveRange(40, 46));
          await shot('orders');
          await tap(find.text('Мои'));
          await tap(find.text('История'));
          expect(find.textContaining('На выбранную дату'), findsOneWidget);
        }
        if (role == app.DevRole.logist) {
          expect(find.text('Внешняя'), findsNothing);
          await shot('logorders');
          await tap(find.text('Заявка № 100/26'));
          expect(find.text('Заявка № 100/26'), findsOneWidget);
          expect(find.textContaining('внешняя система'), findsNothing);
          await shot('details');
          await tap(find.byType(BackButton));
          await tap(find.byKey(const Key('logist_publication_dates')));
          await shot('dates');
          final start = find.widgetWithText(TextField, 'С даты');
          final end = find.widgetWithText(TextField, 'По дату');
          expect(tester.getSize(start).width, greaterThan(140));
          expect(tester.getSize(start).height, lessThanOrEqualTo(52));
          await tester.enterText(start, '01122026');
          await tester.enterText(end, '25122026');
          await tester.pumpAndSettle();
          expect(find.text('01.12.2026'), findsOneWidget);
          await shot('range');
          await tap(find.text('Применить'));
          expect(find.text('Сбросить даты'), findsOneWidget);
          await tap(find.text('Аналитика'));
          expect(find.text('Внешние'), findsNothing);
          expect(find.text('Идет набор · 3 заявки'), findsOneWidget);
          expect(find.text('6 из 9', findRichText: true), findsOneWidget);
          expect(find.text('67%'), findsOneWidget);
          expect(find.text('Не хватает 3'), findsOneWidget);
          expect(find.text('1200 ₽'), findsOneWidget);
          expect(find.text('23'), findsOneWidget);
          await shot('analytics');
          await tap(find.byTooltip('Обновить'));
          expect(find.text('67%'), findsOneWidget);
          if (size == 'desktop') {
            scale.setScale(120);
            await tester.pumpAndSettle();
          }
          final feed = find.byType(ListView);
          await tester.drag(feed, const Offset(0, -1200));
          await tester.pumpAndSettle();
          expect(find.textContaining('Внешняя'), findsNothing);
          expect(find.text('За смену'), findsOneWidget);
          await shot('modes');
          scale.setScale(100);
          await tester.pumpAndSettle();
          await tap(find.text('Исполнители'));
          expect(find.text('Проверка документов'), findsOneWidget);
          expect(find.textContaining('уведомления о паспортах'), findsNothing);
          expect(tester.getSize(find.byType(TextField)).height, lessThanOrEqualTo(50));
          final name = tester.widget<Text>(find.text(_longName));
          expect(name.maxLines, 2);
          expect(name.overflow, TextOverflow.ellipsis);
          await shot('directory');
          await tap(find.byTooltip('Настроить уведомления'));
          expect(find.text('О паспортах'), findsOneWidget);
          await shot('bell');
          await tap(find.text('О паспортах'));
          expect(documents && assignments, isTrue);
          await tap(find.text('Об отказах от заявок'));
          expect(documents && !assignments, isTrue);
          await tester.tapAt(const Offset(18, 30));
          await tester.pumpAndSettle();
          await tester.enterText(find.byType(TextField), 'Карпова');
          await tester.pump(const Duration(milliseconds: 320));
          await tester.pumpAndSettle();
          expect(find.text(_longName), findsNothing);
          expect(find.text('Карпова Анна Олеговна'), findsOneWidget);
          await tap(find.byTooltip('Очистить поиск'));
          expect(find.text(_longName), findsOneWidget);
        }
        await tap(find.text('Профиль'));
        expect(find.text('Проверка документов'), findsNothing);
        expect(find.text('Управление логистами'), findsNothing);
        expect(find.text('Кабинет логиста'), findsNothing);
        expect(find.text('Настройки отображения'), findsNothing);
        if (role != app.DevRole.client) {
          await _reviewGuide(tester, kind, shot);
        } else {
          expect(find.text('Как начать работу'), findsNothing);
        }
        expect(find.text('Масштаб'), findsOneWidget);
        final minus = find.byTooltip('Уменьшить текст');
        final plus = find.byTooltip('Увеличить текст');
        if (role == app.DevRole.worker) {
          await Scrollable.ensureVisible(tester.element(plus), alignment: 0.5);
        }
        await tester.pumpAndSettle();
        expect(tester.getCenter(minus).dy, closeTo(tester.getCenter(find.text('Масштаб')).dy, 1));
        await tap(plus);
        expect(find.text('110%'), findsOneWidget);
        await tap(plus);
        expect(find.text('120%'), findsOneWidget);
        await tap(minus);
        await tap(minus);
        expect(find.text('100%'), findsOneWidget);
        await tap(minus);
        expect(find.text('90%'), findsOneWidget);
        await tap(minus);
        expect(find.text('80%'), findsOneWidget);
        if (role == app.DevRole.worker) {
          await Scrollable.ensureVisible(tester.element(plus), alignment: 0.1);
          await tester.pumpAndSettle();
          await shot('scale');
        }
        await tap(plus);
        await tap(plus);
        expect(find.text('100%'), findsOneWidget);
        if (role == app.DevRole.worker) {
          await Scrollable.ensureVisible(
            tester.element(find.text('Основные данные')),
            alignment: 0.06,
          );
          await tester.pumpAndSettle();
        }
        final name = find.widgetWithText(TextField, 'ФИО').first;
        final phone = find.widgetWithText(TextField, 'Телефон').first;
        final rowHeight = tester.getSize(name).height;
        expect(rowHeight, inInclusiveRange(size == 'desktop' ? 40 : 48, 52));
        expect(tester.getSize(phone).height, closeTo(rowHeight, 1));
        if (role == app.DevRole.logist) {
          final department = find.byType(DropdownButtonFormField<String>);
          expect(tester.getSize(department).height, closeTo(rowHeight, 1));
          final boxes = find.descendant(
            of: find.byType(Form),
            matching: find.byType(InputDecorator),
          );
          // Compare the painted editors as well as their padded tap targets.
          final heights = boxes.evaluate().map((el) => el.size!.height);
          for (final height in heights) {
            expect(height, closeTo(heights.first, 2));
          }
        }
        await shot(role.name);
        if (role == app.DevRole.logist) {
          api.admin = true;
          await tap(find.text('Заказы'));
          await tap(find.text('Профиль'));
          expect(find.text('Управление логистами'), findsOneWidget);
          await shot('admin');
        }
        if (role == app.DevRole.client) {
          await tap(find.text('Юрлицо'));
          expect(find.text('Название компании'), findsOneWidget);
          await shot('company');
          await tester.ensureVisible(find.text('Реквизиты для счета'));
          await tester.ensureVisible(find.text('Email для документов'));
          await tester.pumpAndSettle();
          await shot('invoice');
        }
        expect(tester.takeException(), isNull);
      });
    }
  }
}

class _OverviewApi extends GpmApiService {
  bool offline = true;
  List<Map<String, dynamic>> rows = [];

  @override
  Future<List<Map<String, dynamic>>> getOrders() async {
    if (offline) throw StateError('offline');
    return rows;
  }

  @override
  Future<List<Map<String, dynamic>>> getApplicationsForOrder(String orderId) async => [];
}

void _overviewCases() {
  testWidgets('staffing follows open vacancies through closing and reopening', (tester) async {
    dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
    final now = DateTime.now();
    final open = <String, dynamic>{
      'status': 'PROCESSED',
      'scheduled_at': now.add(const Duration(days: 1)).toIso8601String(),
      'hours': 3,
      'workers_count': 4,
      'assigned_worker_ids': ['a', 'a', 'b', null, ''],
    };
    final closed = [
      for (final status in ['NEW', 'IN_PROCESS', 'DONE_PENDING', 'CONVERTED', 'JUNK'])
        {...open, 'status': status},
      {...open, 'moderation_parent_id': 'original'},
      {...open, 'recruitment_closed_at': now.toIso8601String()},
      {...open, 'workers_count': 0},
      {...open, 'workers_count': 1},
      {...open, 'workers_count': 2},
      {...open, 'scheduled_at': now.subtract(const Duration(days: 1)).toIso8601String()},
    ];
    final api = _OverviewApi()
      ..offline = false
      ..rows = [
        ...closed,
        open,
        {...open, 'workers_count': 3, 'assigned_worker_ids': ['a']},
      ];
    app.gpmApi = api;
    await tester.pumpWidget(MaterialApp(
      theme: buildGpmTheme(),
      home: const Scaffold(body: LogistAnalyticsScreen()),
    ));
    await tester.pumpAndSettle();
    expect(find.text('Идет набор · 2 заявки'), findsOneWidget);
    expect(find.text('3 из 7', findRichText: true), findsOneWidget);
    expect(find.text('Не хватает 4'), findsOneWidget);
    expect(find.text('43%'), findsOneWidget);

    Future<void> refresh(List<Map<String, dynamic>> rows) async {
      api.rows = rows;
      await tester.tap(find.byTooltip('Обновить'));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    }

    await refresh(closed);
    expect(find.text('Нет заявок на подбор'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsNothing);
    expect(find.textContaining('Не хватает'), findsNothing);
    await refresh([...closed, {...open, 'assigned_worker_ids': <String>[]}]);
    expect(find.text('Идет набор · 1 заявка'), findsOneWidget);
    expect(find.text('0 из 4', findRichText: true), findsOneWidget);
    expect(find.text('0%'), findsOneWidget);
    await refresh([{'status': 'PROCESSED', 'workers_count': 5, 'assigned_count': 3}]);
    expect(find.text('3 из 5', findRichText: true), findsOneWidget);
    expect(find.text('60%'), findsOneWidget);
  });

  testWidgets('analytics retries, handles zero demand and scales on narrow phones', (tester) async {
    tester.view.physicalSize = const Size(320, 700);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
    final api = _OverviewApi();
    app.gpmApi = api;
    await tester.pumpWidget(MaterialApp(
      theme: buildGpmTheme(),
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(1.5)),
        child: child!,
      ),
      home: const Scaffold(body: LogistAnalyticsScreen()),
    ));
    await tester.pumpAndSettle();
    expect(find.text('Не удалось загрузить аналитику'), findsOneWidget);
    api.offline = false;
    await tester.tap(find.text('Повторить'));
    await tester.pumpAndSettle();
    expect(find.text('Нет заявок на подбор'), findsOneWidget);
    expect(find.text('100%'), findsNothing);
    api.rows = [{
      'id': 'demo',
      'status': 'DONE_PENDING',
      'source': 'crm',
      'title': 'Длинное название заявки без указанного формата работ',
      'workers_count': 2,
      'assigned_worker_ids': ['a', 'b'],
      'scheduled_at': DateTime.now().add(const Duration(days: 1)).toIso8601String(),
    }];
    await tester.tap(find.byTooltip('Обновить'));
    await tester.pumpAndSettle();
    expect(find.text('Нет заявок на подбор'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsNothing);
    expect(find.textContaining('Не хватает'), findsNothing);
    await tester.drag(find.byType(ListView), const Offset(0, -1200));
    await tester.pumpAndSettle();
    expect(find.text('Не указан'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}

Future<void> _reviewGuide(
  WidgetTester tester,
  String kind,
  Future<void> Function(String) shot,
) async {
  final header = find.text('Как начать работу');
  final titles = [
    if (kind == 'worker') ...[
      'Заполнить профиль',
      'Проверить документы',
      'Найти заявку',
      'Отметить смену',
    ] else ...[
      if (kind == 'company') 'Заявка из TS' else 'Опубликовать заказ',
      'Собрать команду',
      'Проверить табель',
      if (kind == 'company') 'Проверить документы',
      'Принять работу',
    ],
  ];
  Future<void> tap(Finder control) async {
    if (control.hitTestable().evaluate().isEmpty) {
      await tester.ensureVisible(control);
      await tester.pumpAndSettle();
    }
    await tester.tap(control);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  }

  expect(header, findsOneWidget);
  if (kind != 'worker') {
    expect(find.text(titles.first), findsNothing);
    await tap(header);
  }
  for (final (index, title) in titles.indexed) {
    final last = index == titles.length - 1;
    final next = find.text(last ? 'Готово' : 'Далее');
    expect(find.text(title), findsOneWidget);
    expect(find.textContaining('${index + 1} из ${titles.length}'), findsOneWidget);
    expect(find.byType(AlertDialog), findsNothing);
    if (kind == 'external') {
      expect(find.textContaining('из TS'), findsNothing);
      expect(find.text('Проверить документы'), findsNothing);
      expect(find.text('Исполнители'), findsNothing);
    } else if (kind == 'company') {
      expect(find.text('Опубликовать заказ'), findsNothing);
    }
    await shot('steps_${kind}_${index + 1}');
    if (index == 1) {
      await tap(find.byTooltip('Предыдущий шаг'));
      expect(find.text(titles.first), findsOneWidget);
      await tap(find.text('Далее'));
      await tap(header);
      expect(find.text(title), findsNothing);
      await tap(header);
      expect(find.text(title), findsOneWidget);
    }
    await tap(next);
  }
  expect(find.text(titles.last), findsNothing);
  await shot('steps_${kind}_closed');
  await tap(header);
  expect(find.text(titles.first), findsOneWidget);
  if (kind != 'worker') await tap(header);
}
