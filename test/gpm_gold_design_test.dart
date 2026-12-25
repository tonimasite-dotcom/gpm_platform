import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/models/chat_models.dart';
import 'package:gpm_platform/screens/logist/logist_home_screen.dart';
import 'package:gpm_platform/services/chat_service.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/screens/worker/worker_home_screen.dart';
import 'package:gpm_platform/screens/worker/worker_order_push_button.dart';
import 'package:gpm_platform/screens/worker/worker_referral_promo.dart';
import 'package:gpm_platform/screens/worker/worker_shortcut_art.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';
import 'package:gpm_platform/widgets/gpm_logo.dart';
import 'package:gpm_platform/widgets/context_help.dart';
import 'package:gpm_platform/widgets/adaptive_buttons.dart';
import 'support/load_test_fonts.dart';
import 'support/chat_review.dart';
import 'support/profile_filters_review.dart';
import 'package:gpm_platform/screens/client/client_home_screen.dart';
import 'package:gpm_platform/widgets/gpm_line_icon.dart';
import 'chat_threads_screen_test.dart' show ThreadsService;

double contrast(Color first, Color second) {
  final a = first.computeLuminance();
  final b = second.computeLuminance();
  return ((a > b ? a : b) + .05) / ((a > b ? b : a) + .05);
}

class _DesignOrdersApi extends GpmApiService {
  final bool empty;
  _DesignOrdersApi({this.empty = false});

  @override
  bool get isApiMode => true;

  @override
  Future<Map<String, dynamic>> getMyProfile() async =>
      (await getWorkerProfile(GpmApiService.demoWorkerId))!;

  @override
  Future<Map<String, dynamic>> getMyFinance() async => {
    'available': empty ? 0 : 12500,
    'transactions': <Map<String, dynamic>>[
      if (!empty)
        {'title': 'Заявка № 018/26', 'amount': 12500, 'status': 'available'},
    ],
  };

  @override
  Future<Map<String, dynamic>> getMyDashboard() async => {
    'profile': {'rating': 1},
    'summary': {
      'active_orders': 4,
      'pending_applications': 2,
      'available_balance': empty ? 0 : 12500,
    },
  };

  @override
  Future<Map<String, dynamic>?> getWorkerProfile(String workerId) async => {
    'display_name': 'Тестовый исполнитель',
    'phone': '+79000000000',
    'payout_method': 'card',
    'card_last4': '1234',
    'rating': 9,
    'success_requests': 8,
    'fail_requests': 1,
    'cities': ['Санкт-Петербург'],
  };
  @override
  Future<List<Map<String, dynamic>>> getOrdersForWorker(
    String workerId,
  ) async => empty
      ? []
      : [
          {
            'id': 'synthetic-gold-order',
            'title': 'Разгрузить коробки на складе',
            'status': 'PROCESSED',
            'created_at': DateTime.now().toIso8601String(),
            'scheduled_at': DateTime.now().toIso8601String(),
            'city': 'Санкт-Петербург',
            'address': 'Тестовый адрес, 1',
            'workers_count': 2,
            'assigned_count': 0,
            'hours': 4,
            'price_per_hour': 650,
          },
        ];
}

class _ChatDemoApi extends GpmApiService {
  @override
  Future<bool> isCompanyLogist() async => true;

  final orders = [
    for (final id in ['018/26', '017/26', '016/26', '015/26'])
      <String, dynamic>{
        'id': id,
        'title': 'Заявка № $id',
        'status': 'IN_PROCESS',
        'assigned_worker_ids': [GpmApiService.demoWorkerId],
        'workers_count': 1,
        'created_at': DateTime.now().subtract(const Duration(hours: 2)).toIso8601String(),
        'scheduled_at': DateTime.now().toIso8601String(),
        'address': 'Тестовый склад',
        'city': 'Москва',
        'hours': 4,
      },
  ];

  @override
  Future<List<Map<String, dynamic>>> getOrders() async => orders;

  @override
  Future<List<Map<String, dynamic>>> getOrdersForWorker(String workerId) async => orders;

  @override
  Future<Map<String, dynamic>?> getOrderById(String leadId) async =>
      orders.firstWhere((order) => order['id'] == leadId);
}

Future<void> captureGold(
  WidgetTester tester,
  GlobalKey key,
  String name,
) async {
  await tester.runAsync(() async {
    final boundary =
        key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
    final image = await boundary.toImage(pixelRatio: 1);
    final data = await image.toByteData(format: ui.ImageByteFormat.png);
    final file = File('build/gold-design-shots/$name.png');
    await file.parent.create(recursive: true);
    await file.writeAsBytes(data!.buffer.asUint8List());
    image.dispose();
  });
}

void main() {
  setUpAll(loadMobileTestFonts);
  registerProfileReview(captureGold);

  for (final (role, width, height, suffix) in [
    (ChatRole.worker, 360.0, 800.0, 'mobile'),
    (ChatRole.worker, 1280.0, 820.0, 'desktop'),
    (ChatRole.logist, 360.0, 800.0, 'logist'),
    (ChatRole.client, 360.0, 800.0, 'client'),
  ]) {
    testWidgets('mint list and conversation with navigation $suffix', (tester) async {
      tester.view.physicalSize = Size(width, height);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
      final api = _ChatDemoApi();
      api.orders.first['title'] = 'Склад на Южной';
      app.gpmApi = api;
      app.chatService = ChatReview(role);
      final key = GlobalKey();
      await tester.pumpWidget(
        RepaintBoundary(
          key: key,
          child: MaterialApp(
            debugShowCheckedModeBanner: false,
            theme: buildGpmTheme(),
            home: Scaffold(
              body: Column(
                children: [
                  app.GpmHeader(
                    menu: OrderPushBell(
                      subscribed: false, assignmentOwner: role != ChatRole.worker, onPressed: () {},
                    ),
                    onSignOut: () {},
                  ),
                  Expanded(
                    child: Center(
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 1120),
                        child: switch (role) {
                          ChatRole.client => const ClientHomeScreen(),
                          ChatRole.logist => const LogistHomeScreen(),
                          _ => const WorkerHomeScreen(),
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
      final nav = find.byType(BottomNavigationBar);
      await tester.tap(find.descendant(of: nav, matching: find.text('Чаты')));
      await tester.pumpAndSettle();
      expect(find.descendant(of: nav, matching: find.byType(GpmLineIcon)),
          findsNWidgets(role == ChatRole.client ? 4 : 5));
      expect(find.text('Непрочитанные · 2'), findsOneWidget);
      expect(find.byTooltip('Отправить сообщение'), findsNothing);
      if (width == 360) {
        for (final size in [320.0, 360.0]) {
          tester.view.physicalSize = Size(size, height);
          await tester.pumpAndSettle();
          if (size == 320) {
            await captureGold(tester, key, 'chat_narrow_$suffix');
          }
          final texts = find.descendant(of: nav, matching: find.byType(RichText));
          for (final label in tester.renderObjectList<RenderParagraph>(texts)) {
            expect(label.didExceedMaxLines, isFalse, reason: '$size ${label.text.toPlainText()}');
          }
          expect(tester.takeException(), isNull);
        }
      }
      await captureGold(tester, key, 'chat_list_$suffix');
      await tester.tap(find.text('Заявка № 018/26'));
      await tester.pumpAndSettle();
      expect(find.byTooltip('Участники'), findsOneWidget);
      expect(find.text('Я у входа. Какой номер ворот?'), findsOneWidget);
      expect(find.byTooltip('Поддержка'), role == ChatRole.logist ? findsNothing : findsOneWidget);
      await captureGold(tester, key, 'chat_room_$suffix');
      final desktop = width >= 960;
      expect(find.text('Заявка № 017/26'), desktop ? findsOneWidget : findsNothing);
      if (desktop) {
        final field = find.byType(TextField).last;
        await tester.enterText(field, 'Для первой заявки');
        await tester.tap(find.text('Заявка № 017/26'));
        await tester.pumpAndSettle();
        expect(find.text('Для первой заявки'), findsNothing);
        await tester.pump(const Duration(seconds: 5));
        await tester.pumpAndSettle();
        expect(find.text('Непрочитанные · 1'), findsOneWidget);
        await tester.tap(find.text('Заявка № 018/26'));
        await tester.pumpAndSettle();
        expect(find.text('Для первой заявки'), findsOneWidget);
        await tester.tap(find.byTooltip('К списку чатов'));
      } else {
        await tester.tap(find.byTooltip('Участники'));
        await tester.pumpAndSettle();
        expect(find.text('Старший бригады'), findsOneWidget);
        final person = find.descendant(of: find.byType(Drawer), matching: find.text('Анна'));
        expect(DefaultTextStyle.of(tester.element(person)).style.fontFamily, 'Manrope');
        if (role == ChatRole.worker) {
          await captureGold(tester, key, 'chat_people_mobile');
        }
        Navigator.of(tester.element(find.text('Участники'))).pop();
        await tester.pumpAndSettle();
        await tester.pageBack();
      }
      await tester.pumpAndSettle();
      expect(find.byTooltip('Отправить сообщение'), findsNothing);
      expect(find.text('Заявка № 018/26'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('demo chat separates support from replies and reads', (tester) async {
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
    final api = _ChatDemoApi();
    app.gpmApi = api;
    final service = ChatService();
    app.chatService = service;
    final threads = await service.getThreadsForRole(
      role: ChatRole.worker, orders: api.orders,
    );
    for (final (index, line) in [
      'Я у входа. Какой номер ворот?',
      'Машина у второго входа',
      'Встречаемся в 12, все в силе',
      'Разгрузку закончили',
    ].indexed) {
      final id = threads.firstWhere((t) => t.orderId == api.orders[index]['id']).id;
      await service.sendMessage(
        threadId: id,
        senderRole: index == 0 ? ChatRole.worker : ChatRole.logist,
        senderName: index == 0 ? 'Иван Петров' : 'Анна',
        text: line,
      );
    }
    final key = GlobalKey();
    Future<void> showChats(bool logist) async {
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpWidget(
        RepaintBoundary(
          key: key,
          child: MaterialApp(
            debugShowCheckedModeBanner: false,
            theme: buildGpmTheme(),
            home: Scaffold(
              body: Column(
                children: [
                  app.GpmHeader(
                    menu: OrderPushBell(
                      subscribed: false, assignmentOwner: logist, onPressed: () {},
                    ),
                    onSignOut: () {},
                  ),
                  Expanded(
                    child: logist ? const LogistHomeScreen() : const WorkerHomeScreen(),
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
      await tester.tap(find.text('Чаты'));
      await tester.pumpAndSettle();
      expect(find.text('Заявка № 018/26'), findsOneWidget);
    }

    await showChats(true);
    expect(find.text('Нужна помощь'), findsNothing);
    await captureGold(tester, key, 'ordinary_logist');
    await showChats(false);
    await tester.tap(find.text('Заявка № 018/26'));
    await tester.pumpAndSettle();
    await captureGold(tester, key, 'ask_worker');
    await tester.tap(find.byTooltip('Поддержка'));
    await tester.pumpAndSettle();
    expect(find.text('Позвать логиста?'), findsOneWidget);
    await captureGold(tester, key, 'ask_confirm');
    await tester.tap(find.text('Отмена'));
    await tester.pumpAndSettle();
    expect(find.byTooltip('Поддержка'), findsOneWidget);
    expect((await service.getConversation(threads.firstWhere((t) => t.orderId == '018/26').id))
        .thread.requiresLogistAttention, isFalse);
    await tester.tap(find.byTooltip('Поддержка'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Позвать логиста'));
    await tester.pumpAndSettle();
    expect(find.byTooltip('Поддержка'), findsNothing);
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.text('Нужна помощь'), findsNothing);
    await tester.pump(const Duration(seconds: 5));
    await tester.pumpAndSettle();
    await captureGold(tester, key, 'after_worker');
    await showChats(true);
    expect(find.text('Нужна помощь'), findsOneWidget);
    expect(find.text('Я у входа. Какой номер ворот?'), findsOneWidget);
    await captureGold(tester, key, 'help_logist');
    await tester.tap(find.text('Заявка № 018/26'));
    await tester.pumpAndSettle();
    await captureGold(tester, key, 'close_logist');
    await tester.tap(find.text('Закрыть запрос помощи'));
    await tester.pumpAndSettle();
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.text('Нужна помощь'), findsNothing);
    expect(find.text('Я у входа. Какой номер ворот?'), findsOneWidget);
    await captureGold(tester, key, 'closed_logist');
    await tester.pumpWidget(const SizedBox.shrink());
  });
  for (final audience in GpmAudience.values) {
    test(
      'enabled controls and selected text remain readable for ${audience.name}',
      () {
        final theme = buildGpmTheme(audience: audience);
        expect(
          theme.chipTheme.labelStyle!.fontFamily,
          theme.textTheme.labelLarge!.fontFamily,
        );
        expect(
          theme.chipTheme.secondaryLabelStyle!.fontFamily,
          theme.textTheme.labelLarge!.fontFamily,
        );
        final button = theme.filledButtonTheme.style!;
        for (final style in [
          button,
          theme.outlinedButtonTheme.style!,
          theme.elevatedButtonTheme.style!,
          theme.textButtonTheme.style!,
        ]) {
          expect(style.minimumSize!.resolve({})!.height, 42);
          expect(style.tapTargetSize, MaterialTapTargetSize.padded);
          expect(style.visualDensity, VisualDensity.standard);
        }
        final bg = button.backgroundColor!.resolve({});
        final fg = button.foregroundColor!.resolve({});
        expect(contrast(bg!, fg!), greaterThanOrEqualTo(4.5));
        final segment = theme.segmentedButtonTheme.style!;
        expect(
          contrast(
            segment.backgroundColor!.resolve({WidgetState.selected})!,
            segment.foregroundColor!.resolve({WidgetState.selected})!,
          ),
          greaterThanOrEqualTo(4.5),
        );
        expect(
          contrast(theme.tabBarTheme.labelColor!, GpmColors.surface),
          greaterThanOrEqualTo(4.5),
        );
        expect(
          contrast(theme.colorScheme.error, GpmColors.surface),
          greaterThanOrEqualTo(4.5),
        );
      },
    );
  }
  for (final config in [
    (320.0, 640.0, 1.0, true),
    (360.0, 800.0, 1.0, true),
    (390.0, 844.0, 1.0, false),
    (412.0, 890.0, 1.2, true),
    (768.0, 1024.0, 1.0, true),
    (1280.0, 800.0, 1.0, true),
    (1280.0, 800.0, 1.0, false),
    (320.0, 700.0, 2.0, false),
  ]) {
    testWidgets(
      'gold worker screen ${config.$1}px text ${config.$3} empty ${config.$4}',
      (tester) async {
        tester.view.physicalSize = Size(config.$1, config.$2);
        tester.view.devicePixelRatio = 1;
        tester.platformDispatcher.textScaleFactorTestValue = config.$3;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
        app.gpmApi = _DesignOrdersApi(empty: config.$4);
        app.chatService = ThreadsService(app.gpmApi);
        final key = GlobalKey();
        await tester.pumpWidget(
          RepaintBoundary(
            key: key,
            child: MaterialApp(
              debugShowCheckedModeBanner: false,
              theme: buildGpmTheme(),
              home: Scaffold(
                body: Column(
                  children: [
                    app.GpmHeader(
                      menu: OrderPushBell(
                        subscribed: !config.$4,
                        assignmentOwner: false,
                        onPressed: () {},
                      ),
                      onSignOut: () {},
                    ),
                    Expanded(
                      child: Center(
                        child: ConstrainedBox(
                          constraints: const BoxConstraints(maxWidth: 1120),
                          child: const WorkerHomeScreen(),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        );
        await tester.runAsync(
          () => precacheImage(
            const AssetImage('assets/images/gpm_logo.png'),
            tester.element(find.byType(GpmLogoImage)),
          ),
        );
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(
          find.byKey(const Key('worker_referral_promo_cta')),
          findsOneWidget,
        );
        if (config.$3 == 1) {
          expect(
            tester
                .getSize(find.byKey(const Key('worker_referral_promo_card')))
                .height,
            inInclusiveRange(48, 60),
          );
        }
        Finder illustration(bool gift) => find.byWidgetPredicate((w) =>
            w is CustomPaint && w.painter is WorkerShortcutPainter &&
            (w.painter! as WorkerShortcutPainter).gift == gift);
        final map = illustration(false);
        final gift = illustration(true);
        expect(map.hitTestable(), findsOneWidget);
        expect(gift.hitTestable(), findsOneWidget);
        expect(tester.getSize(map), tester.getSize(gift));
        final cta = find.byKey(const Key('worker_referral_promo_cta'));
        for (final (label, art) in [
          (find.text('Как начать работу'), map),
          (find.text('Приведи друга'), gift),
          (cta, gift),
        ]) {
          expect(tester.getRect(label).right, lessThanOrEqualTo(tester.getRect(art).left));
        }
        expect(tester.getSize(cta).height, lessThanOrEqualTo(20 * config.$3));
        if (config.$3 == 2) {
          expect(tester.getRect(map).bottom, lessThan(tester.getRect(gift).top));
        } else {
          expect(tester.getCenter(map).dy, closeTo(tester.getCenter(gift).dy, 1));
        }
        if (config.$1 >= 768) {
          expect(tester.getCenter(cta).dy, closeTo(tester.getCenter(find.text('Приведи друга')).dy, 1));
        }
        if (config.$1 == 360) {
          await captureGold(tester, key, 'shortcuts_360');
          await tester.tap(find.text('Все'));
          await tester.pumpAndSettle();
          await tester.tap(find.text('История'));
          await tester.pumpAndSettle();
          expect(find.text('История пуста'), findsOneWidget);
        }
        await captureGold(
          tester,
          key,
          'worker_${config.$1.toInt()}_${config.$3}_${config.$4}',
        );
        final guide = find.text('Как начать работу');
        expect(guide.hitTestable(), findsOneWidget);
        expect(find.text('и получи 5 000 ₽').hitTestable(), findsOneWidget);
        expect(find.byIcon(Icons.help_outline_rounded), findsNothing);
        expect(find.byType(WorkerOrderPushButton), findsNothing);
        expect(find.byType(OrderPushBell), findsOneWidget);
        expect(find.byTooltip('Выйти').hitTestable(), findsOneWidget);
        if (config.$3 == 1) {
          expect(
            tester.getCenter(guide).dy,
            closeTo(
              tester.getCenter(find.byKey(const Key('worker_referral_promo_card'))).dy,
              2,
            ),
          );
        }
        await tester.tap(config.$4 ? map : guide);
        await tester.pumpAndSettle();
        expect(find.text('Проверить документы'), findsOneWidget);
        expect(find.text('Отметить смену'), findsOneWidget);
        expect(tester.takeException(), isNull);
        if (config.$3 == 1) {
          await captureGold(
            tester,
            key,
            'guide_${config.$1.toInt()}_${config.$4}',
          );
        }
        await tester.tap(find.byTooltip('Закрыть'));
        await tester.pumpAndSettle();
        expect(find.text('Отметить смену'), findsNothing);
        // Exercise the actual tabs under the same app width and navigation.
        if (!config.$4 || config.$1 <= 360) {
          final nav = find.byType(BottomNavigationBar);
          await tester.tap(
            find.descendant(of: nav, matching: find.text('Главная')),
          );
          await tester.pumpAndSettle();
          expect(find.text('Кабинет исполнителя'), findsNothing);
          expect(find.text('6'), findsOneWidget);
          expect(find.text(config.$4 ? '0 ₽' : '12 500 ₽'), findsOneWidget);
          if (config.$3 == 1) {
            expect(find.byType(VerticalDivider), findsNWidgets(2));
            final action = find.ancestor(
              of: find.text('Найти смену'),
              matching: find.byWidgetPredicate((w) => w is FilledButton),
            );
            expect(tester.getSize(action).height, inInclusiveRange(48, 50));
          }
          await captureGold(
            tester,
            key,
            'home_${config.$1.toInt()}_${config.$3}',
          );
          expect(tester.takeException(), isNull);
          await tester.tap(
            find.descendant(of: nav, matching: find.text('Финансы')),
          );
          await tester.pumpAndSettle();
          expect(
            find.widgetWithText(HelpLabel, 'Доступно к выводу'),
            findsOneWidget,
          );
          final payout = find.widgetWithText(FilledButton, 'Вывести деньги');
          expect(tester.widget<FilledButton>(payout).onPressed, isNull);
          expect(tester.getSize(payout).height, greaterThanOrEqualTo(48));
          expect(find.text('Вывод средств скоро будет доступен'), findsOneWidget);
          if (config.$3 == 1) {
            final bar = find.byKey(const ValueKey('available-balance'));
            expect(tester.getSize(bar).height, 42);
            expect(tester.getSize(payout).height, 48);
          }
          await captureGold(
            tester,
            key,
            'finance_${config.$1.toInt()}_${config.$3}',
          );
          expect(tester.takeException(), isNull);
          await tester.tap(
            find.descendant(of: nav, matching: find.text('Чаты')),
          );
          await tester.pumpAndSettle();
          expect(find.text('Поиск по всем чатам'), findsOneWidget);
          if (config.$1 > 1000) {
            expect(
              tester.getSize(find.byKey(const ValueKey('chats-split-view'))).width,
              greaterThan(1050),
            );
            expect(tester.getSize(find.byType(TextField)).width, greaterThan(340));
            expect(find.text('Выберите чат'), findsOneWidget);
          }
          await captureGold(
            tester,
            key,
            'chats_${config.$1.toInt()}_${config.$3}',
          );
          expect(tester.takeException(), isNull);
          await tester.tap(
            find.descendant(of: nav, matching: find.text('Профиль')),
          );
          await tester.pumpAndSettle();
          expect(find.text('Кабинет исполнителя'), findsNothing);
          expect(guide.hitTestable(), findsOneWidget);
          await captureGold(
            tester,
            key,
            'guide_profile_${config.$1.toInt()}_${config.$3}',
          );
          await tester.ensureVisible(find.text('Счет (для самозанятых)'));
          await tester.pumpAndSettle();
          await tester.tap(find.text('Счет (для самозанятых)'));
          await tester.pumpAndSettle();
          await tester.ensureVisible(find.text('Счет для выплат'));
          await tester.pumpAndSettle();
          expect(find.textContaining('Самозанятым по умолчанию'), findsNothing);
          await tester.ensureVisible(find.text('Выплаты'));
          await tester.pumpAndSettle();
          final payoutChoices = find.ancestor(
            of: find.text('Счет (для самозанятых)'),
            matching: find.byWidgetPredicate((w) => w is GpmSegmentedButton<String>),
          );
          final choicesRect = tester.getRect(payoutChoices);
          for (final label in ['Счет (для самозанятых)', 'СБП', 'Карта']) {
            final labelRect = tester.getRect(find.text(label));
            expect(labelRect.left, greaterThanOrEqualTo(choicesRect.left));
            expect(labelRect.right, lessThanOrEqualTo(choicesRect.right));
          }
          await captureGold(
            tester,
            key,
            'profile_${config.$1.toInt()}_${config.$3}',
          );
          final save = find.widgetWithText(FilledButton, 'Сохранить профиль');
          final history = find.widgetWithText(
            OutlinedButton,
            'История оценок и обращения',
          );
          await tester.ensureVisible(save);
          await tester.pumpAndSettle();
          for (final action in [history, save]) {
            expect(tester.getSize(action).height, greaterThanOrEqualTo(48));
            if (config.$3 == 1) {
              expect(tester.getSize(action).height, 48);
            }
          }
          expect(tester.getRect(history).bottom, lessThan(tester.getRect(save).top));
          if (config.$3 == 1) {
            final y = tester.getTopLeft(find.text('Рейтинг')).dy;
            for (final caption in ['Успешно', 'Не справился']) {
              expect(tester.getTopLeft(find.text(caption)).dy, closeTo(y, 1));
            }
          }
          await captureGold(
            tester,
            key,
            'profile_end_${config.$1.toInt()}_${config.$3}',
          );
          expect(tester.takeException(), isNull);
          await tester.tap(
            find.descendant(of: nav, matching: find.text('Заявки')),
          );
          await tester.pumpAndSettle();
        }
        await tester.tap(config.$4 ? gift : cta);
        await tester.pumpAndSettle();
        expect(find.text('@GPMHRDaria'), findsOneWidget);
        expect(find.text('@GpmHREkaterina'), findsOneWidget);
        expect(find.byType(WorkerReferralPromoCard), findsOneWidget);
        expect(tester.takeException(), isNull);
        if (config.$3 == 1) {
          await captureGold(
            tester,
            key,
            'referral_${config.$1.toInt()}_${config.$4}',
          );
        }
        await tester.pumpWidget(const SizedBox.shrink());
      },
    );
  }
}
