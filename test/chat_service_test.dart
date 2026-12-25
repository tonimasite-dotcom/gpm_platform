import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/models/chat_models.dart';
import 'package:gpm_platform/services/chat_service.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';

class RecordingChatApi extends GpmApiService {
  int fetches = 0;
  String? requestedId;
  String? sentText;

  @override
  Future<Map<String, dynamic>> getMyChatConversation(String threadId) async {
    fetches++;
    return {
      'thread': {
        'id': threadId,
        'order_id': '001/26',
        'type': 'workerLogist',
        'title': 'Заявка № 001/26',
        'updated_at': '2026-09-08T12:00:00Z',
      },
      'messages': [
        {
          'id': 'server-message',
          'thread_id': threadId,
          'sender_role': 'worker',
          'sender_name': 'Другой исполнитель',
          'text': 'Сообщение',
          'created_at': '2026-09-08T12:00:00Z',
          'is_system': false,
          'is_own': false,
        },
      ],
    };
  }

  @override
  Future<Map<String, dynamic>> sendMyChatMessage(
    String threadId,
    String text, {
    String? clientMessageId,
  }) async {
    requestedId = clientMessageId;
    sentText = text;
    return {
      'message': {
        'id': clientMessageId,
        'thread_id': threadId,
        'sender_role': 'worker',
        'sender_name': 'Я',
        'text': text,
        'is_own': true,
        'created_at': '2026-09-08T12:00:01Z',
      },
    };
  }
}

void main() {
  setUp(() => dotenv.loadFromString(envString: 'GPM_APP_MODE=production\n'));

  test(
    'conversation uses one API call and preserves server ownership',
    () async {
      final api = RecordingChatApi();
      final service = ChatService(api: api);
      final conversation = await service.getConversation(
        'chat-001/26-workerLogist',
      );
      expect(api.fetches, 1);
      expect(conversation.thread.title, 'Заявка № 001/26');
      expect(conversation.messages.single.isOwn, isFalse);
    },
  );

  test(
    'send returns acknowledgment directly and passes stable retry id',
    () async {
      final api = RecordingChatApi();
      final service = ChatService(api: api);
      final id = ChatService.newMessageId();
      final message = await service.sendMessage(
        threadId: 'chat-001/26-workerLogist',
        senderRole: ChatRole.worker,
        senderName: 'Я',
        text: '  Сообщение  ',
        clientMessageId: id,
      );
      expect(api.fetches, 0);
      expect(api.requestedId, id);
      expect(api.sentText, 'Сообщение');
      expect(message.id, id);
      expect(message.isOwn, isTrue);
    },
  );

  test('legacy flags cannot masquerade as help requests', () {
    final old = ChatThread.fromJson({
      'id': 'old',
      'order_id': 'order',
      'type': 'workerLogist',
      'requires_logist_attention': true,
    });
    expect(old.requiresLogistAttention, isFalse);
    expect(old.copyWith(unreadCount: 2).hasLegacyAttention, isTrue);
    expect(old.copyWith(requiresLogistAttention: false).hasLegacyAttention, isFalse);
  });

  test('demo support persists through reads and replies until resolved', () async {
    dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
    final service = ChatService();
    final thread = (await service.getThreadsForRole(
      role: ChatRole.worker,
      orders: [
        {
          'id': 'support-test',
          'assigned_worker_ids': ['worker'],
          'status': 'IN_PROCESS',
        },
      ],
    )).single;
    await service.sendMessage(
      threadId: thread.id,
      senderRole: ChatRole.worker,
      senderName: 'Иван',
      text: 'На месте',
    );
    final first = await service.getConversation(thread.id);
    expect(first.thread.requiresLogistAttention, isFalse);
    for (var i = 0; i < 2; i++) {
      await service.requestLogistSupport(
        sourceThreadId: thread.id,
        requesterName: 'Иван',
      );
    }
    await service.sendMessage(
      threadId: thread.id,
      senderRole: ChatRole.logist,
      senderName: 'Анна',
      text: 'Проверяю',
    );
    final next = await service.getConversation(thread.id);
    expect(next.messages.length, first.messages.length + 2);
    expect(next.thread.requiresLogistAttention, isTrue);
    expect(ChatThread.fromJson(next.thread.toJson()).requiresLogistAttention, isTrue);
    await service.resolveLogistAttention(thread.id);
    expect((await service.getConversation(thread.id)).thread.requiresLogistAttention, isFalse);
  });

  test(
    'outbox ids are unique UUIDs and drafts are separated by thread and role',
    () {
      final ids = List.generate(100, (_) => ChatService.newMessageId());
      expect(ids.toSet().length, ids.length);
      final uuid = RegExp(
        r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
      );
      expect(ids.every(uuid.hasMatch), isTrue);
      final service = ChatService(api: RecordingChatApi());
      service.saveDraft('first', ChatRole.worker, 'Черновик');
      expect(service.draft('first', ChatRole.worker), 'Черновик');
      expect(service.draft('second', ChatRole.worker), isEmpty);
      expect(service.draft('first', ChatRole.logist), isEmpty);
    },
  );
}
