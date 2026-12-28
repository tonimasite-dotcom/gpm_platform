import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/worker/worker_orders_screen.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';
import 'support/load_test_fonts.dart';

class _CitizenshipApi extends GpmApiService {
  final bool isRussian;
  _CitizenshipApi(this.isRussian);

  @override
  Map<String, dynamic>? getWorkerProfileSync(String workerId) => {
    'nationality': isRussian,
  };

  @override
  Future<List<Map<String, dynamic>>> getOrdersForWorker(
    String workerId,
  ) async => [
    for (final requirement in ['yes', 'every', 'no'])
      {
        'id': 'citizenship-$requirement',
        'title': 'Заявка $requirement',
        'status': 'PROCESSED',
        'national': requirement,
      },
  ];
}

class _OrderPushApi extends GpmApiService {
  @override
  Future<List<Map<String, dynamic>>> getOrdersForWorker(String workerId) async => [
    for (final id in ['OTHER/108', 'PUSH/108'])
      {
        'id': id,
        'title': 'Заявка $id',
        'status': 'IN_PROCESS',
        'is_assigned_to_worker': true,
        'scheduled_at': '2050-12-01T10:00:00+03:00',
        'worker_order_change': {
          'revision': 'current',
          'changes': [
            {'field': 'description', 'before': 'Разгрузка', 'after': 'Подъем коробок'},
          ],
        },
      },
  ];
}

void main() {
  setUpAll(loadMobileTestFonts);

  testWidgets('a push opens the matching current order regardless of date', (
    tester,
  ) async {
    dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
    app.gpmApi = _OrderPushApi();
    await tester.pumpWidget(
      MaterialApp(
        theme: buildGpmTheme(),
        home: const Scaffold(
          body: WorkerOrdersScreen(initialOrderChangeId: 'PUSH/108'),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Заявка № PUSH/108'), findsOneWidget);
    expect(find.text('Заявка № OTHER/108'), findsNothing);
    expect(find.text('Было: Разгрузка'), findsOneWidget);
    expect(find.text('Стало: Подъем коробок'), findsOneWidget);
    expect(find.text('Принять'), findsOneWidget);
    expect(find.text('Отклонить'), findsOneWidget);
  });
  for (final isRussian in [true, false]) {
    testWidgets('demo citizenship list matches server rules: RF=$isRussian', (
      tester,
    ) async {
      dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
      app.gpmApi = _CitizenshipApi(isRussian);
      await tester.pumpWidget(
        MaterialApp(theme: buildGpmTheme(), home: const Scaffold(body: WorkerOrdersScreen())),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Все'));
      await tester.pumpAndSettle();
      expect(
        find.text('Заявка yes'),
        isRussian ? findsOneWidget : findsNothing,
      );
      expect(find.text('Заявка every'), findsOneWidget);
      await tester.scrollUntilVisible(find.text('Заявка no'), 180, scrollable: find.descendant(of: find.byType(OrdersList).first, matching: find.byType(Scrollable)).first);
      await tester.pumpAndSettle();
      expect(find.text('Заявка no'), findsOneWidget);
    });
  }

  testWidgets('new assignment asks whether the worker will attend', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: buildGpmTheme(),
        home: const WorkerOrderDetailsScreen(
          order: {
            'id': 'new-assignment',
            'title': 'Заявка на смену',
            'status': 'IN_PROCESS',
            'worker_application_status': 'APPROVED',
            'is_assigned_to_worker': true,
            'worker_assignment_confirmation': {'revision': 'assignment-revision'},
          },
        ),
      ),
    );
    expect(find.text('Вы назначены на заявку. Подтвердите выход.'), findsOneWidget);
    expect(find.text('Буду'), findsOneWidget);
    await tester.tap(find.text('Не буду'));
    await tester.pumpAndSettle();
    expect(find.text('Назначение будет снято. Логист увидит ваш отказ.'), findsOneWidget);
  });

  testWidgets('changed conditions show both decisions and the description diff', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: buildGpmTheme(),
        home: const WorkerOrderDetailsScreen(
          order: {
            'id': 'changed-order',
            'title': 'Заявка на смену',
            'terms_changed_at': '2026-12-21T13:30:00',
            'status': 'IN_PROCESS',
            'worker_application_status': 'APPROVED',
            'is_assigned_to_worker': true,
            'worker_order_change': {
              'revision': 'new-revision',
              'changes': [
                {'field': 'description', 'before': 'Разгрузка', 'after': 'Перенос коробок'},
              ],
            },
          },
        ),
      ),
    );
    expect(find.text('Изменена 21.12.2026 13:30'), findsOneWidget);
    expect(find.text('Логист изменил заявку'), findsOneWidget);
    expect(find.text('Было: Разгрузка'), findsOneWidget);
    expect(find.text('Стало: Перенос коробок'), findsOneWidget);
    expect(find.text('Принять'), findsOneWidget);
    await tester.tap(find.text('Отклонить'));
    await tester.pumpAndSettle();
    expect(find.text('Вы откажетесь от заявки. Рейтинг сохранится.'), findsOneWidget);
  });

  testWidgets('worker order details hide the citizenship requirement', (
    tester,
  ) async {
    dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
    app.gpmApi = GpmApiService();
    for (final requirement in ['yes', 'every', 'no']) {
      await tester.pumpWidget(
        MaterialApp(theme: buildGpmTheme(), 
          home: WorkerOrderDetailsScreen(
            key: ValueKey(requirement),
            order: {
              'id': 'citizenship-$requirement',
              'title': 'Проверка карточки',
              'status': 'PROCESSED',
              'national': requirement,
            },
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Гражданство исполнителя'), findsNothing);
      expect(find.text('Только РФ'), findsNothing);
      expect(find.text('Только не РФ'), findsNothing);
      expect(find.text('Любое'), findsNothing);
      expect(find.text('Откликнуться на заказ'), findsOneWidget);
    }
  });

  testWidgets('completed shift shows the same accrual in history and details', (
    tester,
  ) async {
    dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
    app.gpmApi = GpmApiService();
    await tester.pumpWidget(
      MaterialApp(
        theme: buildGpmTheme(),
        home: Scaffold(
          body: OrdersList(
            orders: const [
              {
                'id': 'shift',
                'title': 'Завершенная заявка',
                'status': 'CONVERTED',
                'price_per_hour': 650,
                'min_time': 4,
                'hours': 4,
                'worker_accrual': 3250,
                'is_assigned_to_worker': true,
              },
            ],
            emptyText: '',
            onChanged: () {},
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Начислено: 3 250 ₽'), findsOneWidget);
    expect(find.textContaining('Предполагаемый заработок'), findsNothing);
    await tester.tap(find.text('Завершенная заявка'));
    await tester.pumpAndSettle();
    expect(find.text('Начислено: 3 250 ₽'), findsOneWidget);
    expect(find.textContaining('Предполагаемый заработок'), findsNothing);
  });

  testWidgets('all order statuses show rates before opening the order', (
    tester,
  ) async {
    for (final status in [
      'NEW',
      'PROCESSED',
      'IN_PROCESS',
      'DONE_PENDING',
      'CONVERTED',
      'JUNK',
    ]) {
      await tester.pumpWidget(
        MaterialApp(theme: buildGpmTheme(), 
          home: Scaffold(
            body: OrdersList(
              orders: [
                {
                  'id': 'hourly-$status',
                  'title': 'Почасовая заявка',
                  'status': status,
                  'price_per_hour': 700,
                  'hours': 4,
                },
                {
                  'id': 'shift-$status',
                  'title': 'Заявка на смену',
                  'status': status,
                  'work_mode': 'shift',
                  'price_per_hour': 5000,
                },
                {
                  'id': 'legacy-$status',
                  'title': 'Старая заявка',
                  'status': status,
                  'individual_price': 4400,
                  'workers_count': 2,
                  'hours': 4,
                },
              ],
              emptyText: '',
              onChanged: () {},
            ),
          ),
        ),
      );
      await tester.pump();
      expect(find.text('Ставка: 700 ₽/ч'), findsOneWidget);
      expect(find.text('Ставка: 5000 ₽/смена'), findsOneWidget);
      await tester.scrollUntilVisible(find.text('Ставка не указана'), 150);
      expect(find.text('Ставка не указана'), findsOneWidget);
    }
  });

  testWidgets('worker who responded sees recruitment as completed', (
    tester,
  ) async {
    dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
    final api = GpmApiService();
    app.gpmApi = api;
    await api.updateOrderStatus('1001', 'PROCESSED');
    await api.applyToOrder(
      orderId: '1001',
      workerId: GpmApiService.demoWorkerId,
      workerName: GpmApiService.demoWorkerName,
    );

    await tester.pumpWidget(
      MaterialApp(theme: buildGpmTheme(), home: const Scaffold(body: WorkerOrdersScreen())),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Все'));
    await tester.pumpAndSettle();

    await tester.tap(find.byType(Tab).at(1));
    await tester.pumpAndSettle();

    expect(find.text('👷 Набор исполнителей завершен'), findsNWidgets(2));
    expect(find.textContaining('/2 чел.'), findsNothing);
    expect(find.textContaining('/3 чел.'), findsNothing);
  });
}
