enum ChatRole {
  client,
  worker,
  logist,
  system;

  String get label => switch (this) {
    ChatRole.client => 'Клиент',
    ChatRole.worker => 'Исполнитель',
    ChatRole.logist => 'Логист',
    ChatRole.system => 'Система',
  };
}

class ChatParticipant {
  final String name;
  final ChatRole role;
  final bool isLeader;

  const ChatParticipant({
    required this.name,
    required this.role,
    this.isLeader = false,
  });

  String get roleLabel => isLeader && role == ChatRole.worker
      ? 'Старший бригады'
      : role.label;

  Map<String, dynamic> toJson() => {
    'name': name,
    'role': role.name,
    'is_leader': isLeader,
  };

  static List<ChatParticipant> parseList(Object? value) {
    if (value is! List) return const [];
    return [
      for (final item in value.whereType<Map>())
        if (_parseRole(item['role']) case final role?)
          ChatParticipant(
            name: item['name']?.toString().trim() ?? '',
            role: role,
            isLeader: item['is_leader'] == true,
          ),
    ];
  }

  static ChatRole? _parseRole(Object? value) => switch (value) {
    'client' => ChatRole.client,
    'worker' => ChatRole.worker,
    'logist' => ChatRole.logist,
    _ => null,
  };
}

enum ChatThreadType { clientLogist, workerLogist, clientWorker, support }

class ChatThread {
  final String id;
  final String orderId;
  final ChatThreadType type;
  final String title;
  final String subtitle;
  final bool isArchived;
  final bool requiresLogistAttention;
  final bool hasLegacyAttention;
  final int unreadCount;
  final DateTime updatedAt;
  final List<ChatParticipant> participants;

  const ChatThread({
    required this.id,
    required this.orderId,
    required this.type,
    required this.title,
    required this.subtitle,
    required this.isArchived,
    required this.requiresLogistAttention,
    this.hasLegacyAttention = false,
    this.unreadCount = 0,
    required this.updatedAt,
    this.participants = const [],
  });

  bool isVisibleFor(ChatRole role) {
    if (role == ChatRole.logist) return true;

    return switch (type) {
      ChatThreadType.clientLogist => role == ChatRole.client,
      ChatThreadType.workerLogist => role == ChatRole.worker,
      ChatThreadType.clientWorker =>
        role == ChatRole.client || role == ChatRole.worker,
      ChatThreadType.support =>
        role == ChatRole.client || role == ChatRole.worker,
    };
  }

  String get typeLabel {
    return switch (type) {
      ChatThreadType.clientLogist => 'Клиент - логист',
      ChatThreadType.workerLogist => 'Исполнитель - логист',
      ChatThreadType.clientWorker => 'Клиент - исполнитель',
      ChatThreadType.support => 'Поддержка GPM',
    };
  }

  Map<String, dynamic> toJson() {
    return {
      'id': id,
      'order_id': orderId,
      'type': type.name,
      'title': title,
      'subtitle': subtitle,
      'is_archived': isArchived,
      'requires_logist_attention': requiresLogistAttention || hasLegacyAttention,
      'support_requested': requiresLogistAttention,
      'unread_count': unreadCount,
      'updated_at': updatedAt.toUtc().toIso8601String(),
      if (participants.isNotEmpty)
        'participants': participants.map((item) => item.toJson()).toList(),
    };
  }

  factory ChatThread.fromJson(Map<String, dynamic> json) {
    return ChatThread(
      id: json['id'].toString(),
      orderId: json['order_id'].toString(),
      type: ChatThreadType.values.firstWhere(
        (type) => type.name == json['type'],
        orElse: () => ChatThreadType.clientLogist,
      ),
      title: json['title']?.toString() ?? 'Чат по заказу',
      subtitle: json['subtitle']?.toString() ?? '',
      isArchived: json['is_archived'] == true,
      // Older versions also raised attention for ordinary messages.
      requiresLogistAttention: json['support_requested'] == true,
      hasLegacyAttention: json['requires_logist_attention'] == true &&
          json['support_requested'] != true,
      unreadCount: (json['unread_count'] as int?) ?? 0,
      participants: ChatParticipant.parseList(json['participants']),
      updatedAt:
          DateTime.tryParse(json['updated_at']?.toString() ?? '') ??
          DateTime.now(),
    );
  }

  ChatThread copyWith({
    String? title,
    String? subtitle,
    bool? isArchived,
    bool? requiresLogistAttention,
    int? unreadCount,
    DateTime? updatedAt,
  }) {
    return ChatThread(
      id: id,
      orderId: orderId,
      type: type,
      title: title ?? this.title,
      subtitle: subtitle ?? this.subtitle,
      isArchived: isArchived ?? this.isArchived,
      requiresLogistAttention:
          requiresLogistAttention ?? this.requiresLogistAttention,
      hasLegacyAttention: requiresLogistAttention == null && hasLegacyAttention,
      unreadCount: unreadCount ?? this.unreadCount,
      updatedAt: updatedAt ?? this.updatedAt,
      participants: participants,
    );
  }
}

class ChatMessage {
  final String id;
  final String threadId;
  final ChatRole senderRole;
  final String senderName;
  final String text;
  final DateTime createdAt;
  final bool isSystem;

  /// Set by the server for the authenticated account, never inferred from role.
  final bool? isOwn;

  const ChatMessage({
    required this.id,
    required this.threadId,
    required this.senderRole,
    required this.senderName,
    required this.text,
    required this.createdAt,
    required this.isSystem,
    this.isOwn,
  });

  Map<String, dynamic> toJson() {
    return {
      'id': id,
      'thread_id': threadId,
      'sender_role': senderRole.name,
      'sender_name': senderName,
      'text': text,
      'created_at': createdAt.toUtc().toIso8601String(),
      'is_system': isSystem,
      if (isOwn != null) 'is_own': isOwn,
    };
  }

  factory ChatMessage.fromJson(Map<String, dynamic> json) {
    return ChatMessage(
      id: json['id'].toString(),
      threadId: json['thread_id'].toString(),
      senderRole: ChatRole.values.firstWhere(
        (role) => role.name == json['sender_role'],
        orElse: () => ChatRole.system,
      ),
      senderName: json['sender_name']?.toString() ?? 'GPM',
      text: json['text']?.toString() ?? '',
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ??
          DateTime.now(),
      isSystem: json['is_system'] == true,
      isOwn: json['is_own'] as bool?,
    );
  }
}

class ChatConversation {
  final ChatThread thread;
  final List<ChatMessage> messages;

  const ChatConversation({required this.thread, required this.messages});
}

enum ChatDelivery { sending, failed, sent }

class PendingChatMessage {
  ChatMessage message;
  ChatDelivery delivery;

  PendingChatMessage(this.message, {this.delivery = ChatDelivery.sending});
}
