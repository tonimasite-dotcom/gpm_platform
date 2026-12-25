import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/models/chat_models.dart';
import 'package:gpm_platform/screens/chats/chat_threads_screen.dart';

import 'chat_conversation_screen_test.dart' show FakeApi, FakeChatService;

class ThreadsApi extends FakeApi {
  @override
  Future<List<Map<String, dynamic>>> getOrdersForWorker(
    String workerId,
  ) async => [
    {'id': '001/26', 'address': 'Тестовый адрес', 'status': 'IN_PROCESS'},
  ];
}

class ThreadsService extends FakeChatService {
  ThreadsService(super.api);

  String preview = 'Последнее сообщение';
  bool fail = false;
  bool help = false;
  int unread = 2;

  @override
  Future<List<ChatThread>> getThreadsForRole({
    required ChatRole role,
    required List<Map<String, dynamic>> orders,
  }) async {
    if (fail) throw StateError('offline');
    return [
      ChatThread(
        id: 'chat-001/26-workerLogist',
        orderId: '001/26',
        type: ChatThreadType.workerLogist,
        title: 'Заявка № 001/26',
        subtitle: preview,
        isArchived: false,
        requiresLogistAttention: help,
        unreadCount: unread,
        updatedAt: DateTime.now(),
      ),
    ];
  }
}

void main() {
  late ThreadsService service;

  setUp(() {
    dotenv.loadFromString(envString: 'GPM_APP_MODE=production\n');
    app.gpmApi = ThreadsApi();
    service = ThreadsService(app.gpmApi);
    app.chatService = service;
  });

  Future<void> open(WidgetTester tester, [ChatRole role = ChatRole.worker]) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: ChatThreadsScreen(role: role)),
      ),
    );
    await tester.pumpAndSettle();
  }

  for (final role in [ChatRole.worker, ChatRole.client, ChatRole.logist]) {
    testWidgets('help and unread badges are independent for ${role.name}', (tester) async {
      await open(tester, role);
      final help = find.byTooltip('Запрошена помощь логиста');
      expect(help, findsNothing);
      service.help = true;
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(find.byType(Badge), findsOneWidget);
      expect(help, role == ChatRole.logist ? findsOneWidget : findsNothing);
      service.unread = 0;
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(find.byType(Badge), findsNothing);
      expect(find.byIcon(Icons.priority_high), findsNothing);
      expect(help, role == ChatRole.logist ? findsOneWidget : findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('list shows last message and polling preserves search', (
    tester,
  ) async {
    await open(tester);
    expect(find.text('Последнее сообщение'), findsOneWidget);
    expect(find.text('Тестовый адрес'), findsNothing);
    await tester.enterText(find.byType(TextField), '001/26');
    service.preview = 'Новое сообщение';
    await tester.pump(const Duration(seconds: 5));
    await tester.pumpAndSettle();
    expect(find.text('Новое сообщение'), findsOneWidget);
    expect(find.text('001/26'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
    'refresh failure retains conversations and automatically recovers',
    (tester) async {
      await open(tester);
      service.fail = true;
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(find.text('Заявка № 001/26'), findsOneWidget);
      expect(find.textContaining('Не удалось обновить чаты'), findsOneWidget);
      service.fail = false;
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(find.textContaining('Не удалось обновить чаты'), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
}
