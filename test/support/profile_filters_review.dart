import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/client/client_home_screen.dart';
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
  final app.DevRole role;

  @override
  bool get isApiMode => true;

  @override
  String get currentRole => role.name;

  @override
  Future<Map<String, dynamic>> getMyProfile() async => {
    'display_name': switch (role) {
      app.DevRole.worker => 'Иванов Максим Игоревич',
      app.DevRole.logist => 'Петрова Анна Сергеевна',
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
    if (role == app.DevRole.logist) ...{
      'is_gpm_company_logist': true,
      'crm_logist_id': 42,
      'is_gpm_admin': true,
    },
  };

  @override
  Future<List<Map<String, dynamic>>> getOrders() async => [
    if (role != app.DevRole.client)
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
  Future<List<Map<String, dynamic>>> getApplicationsForOrder(String orderId) async => [];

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
  for (final (width, height, size) in [
    (360.0, 800.0, 'mobile'),
    (1280.0, 860.0, 'desktop'),
  ]) {
    for (final role in app.DevRole.values) {
      testWidgets('profiles and filters ${role.name} $size', (tester) async {
        tester.view.physicalSize = Size(width, height);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
        app.gpmApi = _ProfileApi(role);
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
                      menu: role == app.DevRole.logist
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

        if (role == app.DevRole.worker) {
          expect(tester.getSize(find.byType(TabBar)).height, inInclusiveRange(40, 46));
          await shot('orders');
          await tap(find.text('Мои'));
          await tap(find.text('История'));
          expect(find.textContaining('На выбранную дату'), findsOneWidget);
        }
        if (role == app.DevRole.logist) {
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
