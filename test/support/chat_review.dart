import 'package:gpm_platform/models/chat_models.dart';
import 'package:gpm_platform/services/chat_service.dart';

/// Synthetic threads for the visual regression suite. No network or live data.
class ChatReview extends ChatService {
  final ChatRole viewer;
  ChatReview(this.viewer);

  static const _previews = [
    ('018/26', 'Отлично, все на месте', 10, 24, 0),
    ('017/26', 'Машина у второго входа', 10, 6, 2),
    ('016/26', 'Встречаемся в 12, все в силе', 9, 41, 1),
    ('015/26', 'Разгрузку закончили', 17, 15, 0),
    ('014/26', 'Подъезд 2, лифт работает', 13, 30, 0),
    ('013/26', 'Спасибо за работу!', 12, 0, 0),
  ];
  static const _crew = [
    ChatParticipant(name: 'Анна', role: ChatRole.logist),
    ChatParticipant(name: 'Максим', role: ChatRole.worker, isLeader: true),
    ChatParticipant(name: 'Иван', role: ChatRole.worker),
  ];
  final _opened = <String>{};

  DateTime _time(int h, int m, [int ago = 0]) {
    final now = DateTime.now();
    return DateTime(now.year, now.month, now.day - ago, h, m);
  }

  ChatThread _thread(int index) {
    final (id, text, hour, minute, unread) = _previews[index];
    return ChatThread(
      id: 'demo-$id',
      orderId: id,
      type: ChatThreadType.clientWorker,
      title: 'Заявка № $id',
      subtitle: text,
      isArchived: index == 5,
      requiresLogistAttention: false,
      unreadCount: _opened.contains(id) ? 0 : unread,
      updatedAt: _time(hour, minute, index < 3 ? 0 : index - 2),
      participants: [
        ..._crew,
        if (viewer == ChatRole.client)
          const ChatParticipant(name: 'Ирина', role: ChatRole.client),
      ],
    );
  }

  @override
  Future<List<ChatThread>> getThreadsForRole({
    required ChatRole role,
    required List<Map<String, dynamic>> orders,
  }) async => List.generate(_previews.length, _thread);

  @override
  Future<ChatConversation> getConversation(String threadId) async {
    final i = _previews.indexWhere((row) => 'demo-${row.$1}' == threadId);
    final thread = _thread(i);
    _opened.add(thread.orderId);
    final lines = i == 0 ? const [
      (0, 'Доброе утро! Встречаемся у склада к десяти.', 9, 36),
      (2, 'Я у входа. Какой номер ворот?', 10, 17),
      (1, 'Ворота № 4, справа от шлагбаума. Я встречу.', 10, 19),
      (2, 'Вижу вас, уже иду', 10, 22),
      (0, 'Отлично, все на месте', 10, 24),
    ] : [(0, thread.subtitle, thread.updatedAt.hour, thread.updatedAt.minute)];
    return ChatConversation(
      thread: thread,
      messages: [
        for (final (index, line) in lines.indexed)
          ChatMessage(
            id: '$threadId-$index',
            threadId: threadId,
            senderRole: _crew[line.$1].role,
            senderName: _crew[line.$1].name,
            text: line.$2,
            createdAt: i == 0 ? _time(line.$3, line.$4) : thread.updatedAt,
            isSystem: false,
            isOwn: _crew[line.$1].role == viewer && !_crew[line.$1].isLeader,
          ),
      ],
    );
  }
}
