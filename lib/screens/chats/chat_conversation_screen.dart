import 'dart:async';

import 'package:flutter/material.dart';
import '../../widgets/gpm_surface.dart';
import '../../widgets/adaptive_buttons.dart';
import 'package:flutter/services.dart';

import '../../main.dart' show gpmApi, chatService;
import '../../models/chat_models.dart';
import '../../services/chat_service.dart';
import '../../theme/gpm_theme.dart';
import '../../widgets/gpm_line_icon.dart';
import 'chat_style.dart';

class ChatConversationScreen extends StatefulWidget {
  final String threadId;
  final ChatRole role;
  final VoidCallback? onClose;

  const ChatConversationScreen({
    super.key,
    required this.threadId,
    this.onClose,
    required this.role,
  });

  @override
  State<ChatConversationScreen> createState() => _ChatConversationScreenState();
}

class _ChatConversationScreenState extends State<ChatConversationScreen>
    with WidgetsBindingObserver {
  final _controller = TextEditingController();
  final _focus = FocusNode();
  final _scroll = ScrollController();
  late final List<PendingChatMessage> _pending;
  late final String _sessionScope;
  Timer? _timer;
  _ConversationData? _data;
  DateTime? _orderLoadedAt;
  bool _loading = false;
  bool _loadFailed = false;
  bool _actionBusy = false;
  bool _active = true;
  bool _hasNewMessages = false;
  final Set<String> _deferredIds = {};
  bool _searching = false;
  String _query = '';
  int _revision = 0;

  bool get _isSending =>
      _pending.any((item) => item.delivery == ChatDelivery.sending);
  bool get _nearBottom => !_scroll.hasClients || _scroll.offset < 80;
  bool get _sameSession => _sessionScope == chatService.sessionScope;

  @override
  void initState() {
    super.initState();
    _sessionScope = chatService.sessionScope;
    _controller.text = chatService.draft(widget.threadId, widget.role);
    _pending = chatService.outbox(widget.threadId, widget.role);
    _controller.addListener(_saveDraft);
    _scroll.addListener(_onScroll);
    WidgetsBinding.instance.addObserver(this);
    _refresh();
    _timer = Timer.periodic(const Duration(seconds: 3), (_) {
      if (_active &&
          mounted &&
          _sameSession &&
          TickerMode.of(context) &&
          ModalRoute.of(context)?.isCurrent == true) {
        _refresh();
      }
    });
  }

  void _saveDraft() {
    if (_sameSession) {
      chatService.saveDraft(widget.threadId, widget.role, _controller.text);
    }
  }

  void _onScroll() {
    if (_nearBottom && _hasNewMessages) {
      _goToLatest();
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _active = state == AppLifecycleState.resumed;
    if (_active && mounted && TickerMode.of(context) &&
        ModalRoute.of(context)?.isCurrent == true) {
      _refresh();
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    _controller.dispose();
    _focus.dispose();
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _refresh() async {
    if (_loading || !_sameSession) return;
    _loading = true;
    final revision = _revision;
    try {
      final conversation = await chatService.getConversation(widget.threadId);
      var order = _data?.order;
      if (_orderLoadedAt == null ||
          DateTime.now().difference(_orderLoadedAt!) >
              const Duration(seconds: 30)) {
        try {
          order = await gpmApi.getOrderById(conversation.thread.orderId);
          _orderLoadedAt = DateTime.now();
        } catch (_) {
          // Order context is supplementary; a failed request must not hide chat.
        }
      }
      if (!mounted || !_sameSession || revision != _revision) return;
      final wasNearBottom = _nearBottom;
      final known = {
        ...?_data?.messages.map((item) => item.id),
        ..._pending.map((item) => item.message.id),
      };
      final hasIncoming =
          _data != null &&
          conversation.messages.any((item) => !known.contains(item.id));
      final ids = conversation.messages.map((item) => item.id).toSet();
      setState(() {
        _pending.removeWhere((item) => ids.contains(item.message.id));
        _data = _ConversationData(
          thread: conversation.thread,
          messages: conversation.messages,
          order: order,
        );
        _loadFailed = false;
        if (hasIncoming && !wasNearBottom) {
          // Buffer incoming items while reading history: inserting below a
          // reversed lazy list would otherwise move the visible messages.
          _deferredIds.addAll(ids.difference(known));
          _hasNewMessages = true;
        }
      });
      if (wasNearBottom) {
        _goToLatest(animate: false);
      }
    } catch (_) {
      if (mounted && _sameSession) setState(() => _loadFailed = true);
    } finally {
      _loading = false;
    }
  }

  void _goToLatest({bool animate = true}) {
    if (_hasNewMessages) {
      setState(() {
        _deferredIds.clear();
        _hasNewMessages = false;
      });
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_scroll.hasClients) return;
      if (animate) {
        _scroll.animateTo(
          0,
          duration: const Duration(milliseconds: 200),
          curve: Curves.easeOut,
        );
      } else {
        _scroll.jumpTo(0);
      }
    });
  }

  Future<void> _sendMessage([String? quickText]) async {
    final text = (quickText ?? _controller.text).trim();
    if (text.isEmpty ||
        _isSending ||
        _data?.thread.isArchived != false ||
        !_sameSession) {
      return;
    }
    if (text.length > 2000) {
      _showError('Максимальная длина сообщения — 2000 символов.');
      return;
    }
    final pending = PendingChatMessage(
      ChatMessage(
        id: ChatService.newMessageId(),
        threadId: widget.threadId,
        senderRole: widget.role,
        senderName: _senderName,
        text: text,
        createdAt: DateTime.now(),
        isSystem: false,
        isOwn: true,
      ),
    );
    setState(() => _pending.add(pending));
    if (quickText == null) {
      _controller.clear();
      _focus.requestFocus();
    }
    _goToLatest();
    await _deliver(pending);
  }

  Future<void> _deliver(PendingChatMessage pending) async {
    if (!_sameSession) return;
    setState(() => pending.delivery = ChatDelivery.sending);
    try {
      final message = await chatService.sendMessage(
        threadId: widget.threadId,
        senderRole: widget.role,
        senderName: _senderName,
        text: pending.message.text,
        clientMessageId: pending.message.id,
      );
      if (!_sameSession) return;
      pending.message = message;
      pending.delivery = ChatDelivery.sent;
      // The outbox survives navigation until a fetch observes the acknowledgment.
      if (!mounted) {
        return;
      }
      _revision++;
      setState(() {
        _pending.remove(pending);
        final data = _data!;
        final messages =
            [...data.messages.where((item) => item.id != message.id), message]
              ..sort((a, b) {
                final time = a.createdAt.compareTo(b.createdAt);
                return time == 0 ? a.id.compareTo(b.id) : time;
              });
        _data = _ConversationData(
          thread: data.thread,
          messages: messages,
          order: data.order,
        );
      });
    } catch (_) {
      pending.delivery = ChatDelivery.failed;
      if (mounted && _sameSession) setState(() {});
    }
  }

  void _showError(String text) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  Future<void> _performAction(
    Future<void> Function() action, {
    String? success,
  }) async {
    if (_actionBusy || !_sameSession) return;
    setState(() => _actionBusy = true);
    try {
      await action();
      if (!mounted || !_sameSession) return;
      if (success != null) _showError(success);
      await _refresh();
    } catch (_) {
      _showError(
        'Не удалось выполнить действие. Проверьте соединение и повторите.',
      );
    } finally {
      if (mounted) setState(() => _actionBusy = false);
    }
  }

  Future<void> _requestSupport() async {
    if (_actionBusy || !_sameSession) return;
    final confirm = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Позвать логиста?'),
        content: const Text(
          'Логист увидит запрос помощи. В чате появится сообщение для всех участников.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Отмена'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: ChatColors.teal),
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Позвать логиста'),
          ),
        ],
      ),
    );
    if (!mounted || confirm != true || !_sameSession ||
        _data == null || !_canRequestSupport(_data!.thread)) {
      return;
    }
    await _performAction(
      () => chatService.requestLogistSupport(
        sourceThreadId: widget.threadId,
        requesterName: widget.role.label,
      ),
      success: 'Логисту отправлен запрос на подключение',
    );
  }

  Future<void> _resolveAttention() =>
      _performAction(() => chatService.resolveLogistAttention(widget.threadId));

  @override
  Widget build(BuildContext context) {
    final data = _data;
    final participants = _sameSession && !_loadFailed
        ? data?.thread.participants ?? const <ChatParticipant>[]
        : const <ChatParticipant>[];
    final wide = widget.onClose == null && MediaQuery.sizeOf(context).width >= 930;
    final hasParticipants = participants.isNotEmpty;
    final showCount = hasParticipants && MediaQuery.textScalerOf(context).scale(12) <= 16;
    return Scaffold(
      backgroundColor: ChatColors.room,
      endDrawer: !wide && hasParticipants
          ? Drawer(
              backgroundColor: ChatColors.inbox,
              surfaceTintColor: Colors.transparent,
              child: SafeArea(
                child: _ChatParticipantsPanel(participants: participants),
              ),
            )
          : null,
      appBar: AppBar(
        leading: widget.onClose == null ? null : IconButton(
          tooltip: 'К списку чатов',
          onPressed: widget.onClose,
          icon: const Icon(Icons.arrow_back_rounded),
        ),
        centerTitle: false,
        toolbarHeight: 60,
        leadingWidth: 48,
        titleSpacing: 4,
        title: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              data?.thread.title ?? 'Чат',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15, color: ChatColors.ink),
            ),
            if (showCount)
              Text(
                _participantCount(participants.length),
                style: const TextStyle(
                  color: ChatColors.muted, fontWeight: FontWeight.w600, fontSize: 11,
                ),
              ),
          ],
        ),
        actions: [
          if (!wide && hasParticipants)
            Builder(
              builder: (context) => IconButton(
                tooltip: 'Участники',
                icon: const GpmLineIcon(GpmGlyph.team),
                onPressed: Scaffold.of(context).openEndDrawer,
              ),
            ),
          IconButton(
            tooltip: _searching ? 'Закрыть поиск' : 'Поиск в переписке',
            icon: Icon(_searching ? Icons.close_rounded : Icons.search_rounded),
            onPressed: () => setState(() {
              _searching = !_searching;
              _query = '';
            }),
          ),
        ],
      ),
      body: data == null
          ? _loadFailed
                ? Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Text('Не удалось загрузить чат.'),
                        TextButton(
                          onPressed: _refresh,
                          child: const Text('Повторить'),
                        ),
                      ],
                    ),
                  )
                : const Center(child: CircularProgressIndicator())
          : Center(
              child: ConstrainedBox(
                constraints: BoxConstraints(
                  maxWidth: wide && hasParticipants ? 1140 : 900,
                ),
                child: Row(
                  children: [
                    if (wide && hasParticipants) ...[
                      SizedBox(
                        width: 240,
                        child: ColoredBox(
                          color: Colors.white,
                          child: _ChatParticipantsPanel(participants: participants),
                        ),
                      ),
                      const VerticalDivider(width: 1),
                    ],
                    Expanded(
                      child: ChatBackdrop(
                        child: _buildConversation(data, participants),
                      ),
                    ),
                  ],
                ),
              ),
            ),
    );
  }

  Widget _buildConversation(
    _ConversationData data,
    List<ChatParticipant> participants,
  ) {
    final messages =
        [
              ...data.messages,
              ..._pending
                  .where(
                    (pending) => !data.messages.any(
                      (item) => item.id == pending.message.id,
                    ),
                  )
                  .map((pending) => pending.message),
            ]
            .where(
              (message) =>
                  (_searching || !_deferredIds.contains(message.id)) &&
                  message.text.toLowerCase().contains(_query),
            )
            .toList();
    return Column(
      children: [
        if (data.order != null)
          _OrderContextCard(
            order: data.order!,
            thread: data.thread,
            showDetails: widget.role != ChatRole.worker,
            participants: participants,
          ),
        if (_searching)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: TextField(
              autofocus: true,
              decoration: const InputDecoration(
                hintText: 'Поиск в переписке',
                prefixIcon: Icon(Icons.search),
                filled: true,
                fillColor: Colors.white,
                isDense: true,
                enabledBorder: ChatColors.border,
                focusedBorder: ChatColors.focusBorder,
                contentPadding: EdgeInsets.symmetric(vertical: 10),
              ),
              onChanged: (value) =>
                  setState(() => _query = value.trim().toLowerCase()),
            ),
          ),
        if (_loadFailed)
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              const Flexible(
                child: Text('Нет обновлений. Проверяем соединение…'),
              ),
              TextButton(onPressed: _refresh, child: const Text('Повторить')),
            ],
          ),
        Expanded(
          child: Stack(
            children: [
              if (messages.isEmpty)
                Center(
                  child: Text(
                    _query.isNotEmpty
                        ? 'Сообщения не найдены.'
                        : 'Сообщений пока нет. Напишите первым.',
                  ),
                )
              else
                ListView.builder(
                  key: const PageStorageKey('chat-messages'),
                  controller: _scroll,
                  reverse: true,
                  padding: const EdgeInsets.fromLTRB(12, 12, 12, 18),
                  itemCount: messages.length,
                  itemBuilder: (context, index) {
                    final position = messages.length - index - 1;
                    final message = messages[position];
                    final pending = _pending
                        .where((item) => item.message.id == message.id)
                        .firstOrNull;
                    final localDate = DateUtils.dateOnly(
                      message.createdAt.toLocal(),
                    );
                    final showDate =
                        position == 0 ||
                        localDate !=
                            DateUtils.dateOnly(
                              messages[position - 1].createdAt.toLocal(),
                            );
                    return Column(
                      key: ValueKey(message.id),
                      children: [
                        if (showDate)
                          Container(
                            margin: const EdgeInsets.symmetric(vertical: 8),
                            padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 4),
                            decoration: BoxDecoration(
                              color: Colors.white,
                              borderRadius: BorderRadius.circular(14),
                            ),
                            child: Text(
                              DateUtils.isSameDay(localDate, DateTime.now())
                                  ? 'Сегодня'
                                  : '${localDate.day.toString().padLeft(2, '0')}.'
                                    '${localDate.month.toString().padLeft(2, '0')}.'
                                    '${localDate.year}',
                              style: const TextStyle(
                                fontSize: 11, color: ChatColors.muted, fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
                        _MessageBubble(
                          message: message,
                          isOwn:
                              message.isOwn ??
                              (!gpmApi.isApiMode &&
                                  message.senderRole == widget.role),
                          delivery: pending?.delivery,
                          onRetry:
                              pending?.delivery == ChatDelivery.failed &&
                                  !_isSending &&
                                  !data.thread.isArchived
                              ? () => _deliver(pending!)
                              : null,
                        ),
                      ],
                    );
                  },
                ),
              if (_hasNewMessages)
                Positioned(
                  bottom: 8,
                  right: 12,
                  child: FilledButton(
                    onPressed: _goToLatest,
                    child: const GpmButtonContent(
                      icon: Icon(Icons.arrow_downward),
                      label: Text('Новые сообщения'),
                    ),
                  ),
                ),
            ],
          ),
        ),
        if (!data.thread.isArchived)
          Padding(
            padding: const EdgeInsets.fromLTRB(10, 0, 10, 10),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (MediaQuery.viewInsetsOf(context).bottom == 0)
                  IgnorePointer(
                    ignoring: _actionBusy || _isSending,
                    child: _QuickActions(
                      role: widget.role,
                      thread: data.thread,
                      order: data.order,
                      onQuickMessage: _sendMessage,
                      onResolveAttention: _resolveAttention,
                    ),
                  ),
                _Composer(
                  controller: _controller,
                  focusNode: _focus,
                  isSending: _isSending,
                  onSend: _sendMessage,
                  onSupport: _canRequestSupport(data.thread) && !_actionBusy && !_isSending
                      ? _requestSupport : null,
                ),
              ],
            ),
          )
        else
          const _ArchivedFooter(),
      ],
    );
  }

  bool _canRequestSupport(ChatThread thread) =>
      !thread.isArchived &&
      widget.role != ChatRole.logist &&
      thread.type != ChatThreadType.support &&
      !thread.requiresLogistAttention &&
      (!gpmApi.isApiMode ||
          thread.participants.any((person) => person.role == ChatRole.logist));

  String get _senderName {
    if (gpmApi.isApiMode && gpmApi.currentUsername.isNotEmpty) {
      return gpmApi.currentUsername;
    }
    return switch (widget.role) {
      ChatRole.client => 'Клиент',
      ChatRole.worker => 'Иван Петров',
      ChatRole.logist => 'Логист GPM',
      ChatRole.system => 'GPM',
    };
  }
}

String _participantCount(int count) {
  final label = switch (count % 100) {
    >= 11 && <= 14 => 'участников',
    _ => switch (count % 10) {
      1 => 'участник',
      2 || 3 || 4 => 'участника',
      _ => 'участников',
    },
  };
  return '$count $label';
}

class _ConversationData {
  final ChatThread thread;
  final List<ChatMessage> messages;
  final Map<String, dynamic>? order;

  const _ConversationData({
    required this.thread,
    required this.messages,
    required this.order,
  });
}

class _ChatParticipantsPanel extends StatelessWidget {
  final List<ChatParticipant> participants;

  const _ChatParticipantsPanel({required this.participants});

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 4),
          child: Text(
            'Участники',
            style: Theme.of(context).textTheme.titleMedium,
          ),
        ),
        Expanded(
          child: ListView.builder(
            padding: const EdgeInsets.only(bottom: 12),
            primary: false,
            itemCount: participants.length,
            itemBuilder: (context, index) {
              final participant = participants[index];
              final name = participant.name.trim();
              final isLeader =
                  participant.isLeader && participant.role == ChatRole.worker;
              if (isLeader) {
                return Container(
                  margin: const EdgeInsets.fromLTRB(8, 4, 8, 4),
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: ChatColors.selected,
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(color: const Color(0xffabdcd0)),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        participant.roleLabel,
                        style: Theme.of(context).textTheme.labelLarge?.copyWith(
                          color: ChatColors.teal,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        name.isEmpty ? 'Имя не указано' : name,
                        softWrap: true,
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                    ],
                  ),
                );
              }
              return ListTile(
                dense: true,
                contentPadding: const EdgeInsets.symmetric(horizontal: 20),
                titleTextStyle: Theme.of(context).textTheme.bodyMedium?.copyWith(
                  color: ChatColors.ink, fontSize: 14, fontWeight: FontWeight.w700,
                ),
                subtitleTextStyle: Theme.of(context).textTheme.bodySmall?.copyWith(
                  color: ChatColors.muted, fontSize: 12,
                ),
                title: Text(name.isEmpty ? participant.roleLabel : name),
                subtitle: name.isEmpty ? null : Text(participant.roleLabel),
              );
            },
          ),
        ),
      ],
    );
  }
}

class _OrderContextCard extends StatelessWidget {
  final Map<String, dynamic> order;
  final ChatThread thread;
  final bool showDetails;
  final List<ChatParticipant> participants;

  const _OrderContextCard({
    required this.order,
    required this.thread,
    required this.showDetails,
    required this.participants,
  });

  @override
  Widget build(BuildContext context) {
    final title = Text(
      order['title']?.toString() ?? 'Заявка',
      maxLines: 1,
      overflow: TextOverflow.ellipsis,
      style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: ChatColors.ink),
    );
    const leading = GpmLineIcon(GpmGlyph.pin, color: ChatColors.teal, size: 19);
    if (!showDetails) {
      return Container(
        margin: const EdgeInsets.fromLTRB(10, 10, 10, 0),
        padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 10),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(14),
          boxShadow: const [ChatColors.shadow],
        ),
        child: Row(
          children: [
            leading,
            const SizedBox(width: 8),
            Expanded(child: title),
            if (participants.isNotEmpty) _Initials(participants: participants),
          ],
        ),
      );
    }
    final status = _orderStatusText(order['status']);
    final statusColor = _orderStatusColor(order['status']);
    final scheduledAt = _formatScheduledAt(order['scheduled_at']);
    final address = order['address']?.toString() ?? 'Адрес не указан';
    final workers = order['workers_count']?.toString() ?? '';
    final hours = order['hours']?.toString() ?? '';

    return GpmSurface(
      margin: const EdgeInsets.fromLTRB(12, 8, 12, 0),
      child: ExpansionTile(
        key: ValueKey('chat-order-${thread.id}'),
        shape: const Border(),
        collapsedShape: const Border(),
        dense: true,
        tilePadding: const EdgeInsets.symmetric(horizontal: 12),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
        leading: leading,
        title: title,
        subtitle: Text(
          status,
          style: TextStyle(color: statusColor, fontSize: 12),
        ),
        children: [
          Align(
            alignment: Alignment.centerLeft,
            child: Wrap(
              spacing: 10,
              runSpacing: 8,
              children: [
                _SmallPill(text: status, color: statusColor),
                _FactIcon(icon: Icons.place_outlined, text: address),
                if (scheduledAt.isNotEmpty)
                  _FactIcon(icon: Icons.schedule, text: scheduledAt),
                if (workers.isNotEmpty || hours.isNotEmpty)
                  _FactIcon(
                    icon: Icons.engineering,
                    text: [
                      if (workers.isNotEmpty) '$workers исполн.',
                      if (hours.isNotEmpty) '$hours ч',
                    ].join(' · '),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _Initials extends StatelessWidget {
  final List<ChatParticipant> participants;
  const _Initials({required this.participants});

  static const _colors = [
    (Color(0xffffded1), Color(0xff813b21)),
    (Color(0xffc9e6ff), Color(0xff1c4478)),
    (Color(0xffdbf4ea), Color(0xff215b4a)),
  ];

  @override
  Widget build(BuildContext context) {
    final names = participants.map((p) => p.name.trim()).where((s) => s.isNotEmpty).take(3).toList();
    if (names.isEmpty) return const SizedBox.shrink();
    return ExcludeSemantics(
      child: SizedBox(
        width: 12.0 + 19 * names.length,
        height: 26,
        child: Stack(
          children: [
            for (var i = 0; i < names.length; i++)
              Positioned(
                right: (names.length - 1 - i) * 19.0,
                child: Container(
                  width: 26,
                  height: 26,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    border: Border.all(color: Colors.white, width: 2),
                    color: _colors[i].$1,
                  ),
                  child: FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Text(
                      names[i].characters.first.toUpperCase(),
                      style: TextStyle(color: _colors[i].$2, fontSize: 11, fontWeight: FontWeight.w800),
                    ),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _QuickActions extends StatelessWidget {
  final ChatRole role;
  final ChatThread thread;
  final Map<String, dynamic>? order;
  final ValueChanged<String> onQuickMessage;
  final VoidCallback onResolveAttention;

  const _QuickActions({
    required this.role,
    required this.thread,
    required this.order,
    required this.onQuickMessage,
    required this.onResolveAttention,
  });

  @override
  Widget build(BuildContext context) {
    final actions = <Widget>[];

    if (role == ChatRole.client && order?['status'] == 'DONE_PENDING') {
      actions.add(
        _ActionButton(
          icon: Icons.payments_outlined,
          label: 'Оплатить',
          onTap: () => onQuickMessage('Готов оплатить заказ.'),
        ),
      );
    }

    if (role == ChatRole.logist &&
        (thread.requiresLogistAttention || thread.hasLegacyAttention)) {
      actions.add(
        _ActionButton(
          icon: Icons.check_circle_outline,
          label: thread.requiresLogistAttention
              ? 'Закрыть запрос помощи'
              : 'Снять прежнюю отметку',
          onTap: onResolveAttention,
        ),
      );
    }

    if (actions.isEmpty) return const SizedBox.shrink();

    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 8, 12, 0),
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(children: actions),
      ),
    );
  }
}

class _ActionButton extends StatelessWidget {
  final IconData icon;
  final String label;
  final VoidCallback onTap;

  const _ActionButton({
    required this.icon,
    required this.label,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(right: 8, bottom: 8),
      child: OutlinedButton(
        onPressed: onTap,
        style: OutlinedButton.styleFrom(
          backgroundColor: Colors.white,
          foregroundColor: ChatColors.teal,
          side: const BorderSide(color: ChatColors.line),
        ),
        child: GpmButtonContent(icon: Icon(icon, size: 18), label: Text(label)),
      ),
    );
  }
}

class _FactIcon extends StatelessWidget {
  final IconData icon;
  final String text;

  const _FactIcon({required this.icon, required this.text});

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, size: 16, color: GpmColors.graphite),
        const SizedBox(width: 4),
        ConstrainedBox(
          constraints: BoxConstraints(
            maxWidth: (MediaQuery.sizeOf(context).width - 80)
                .clamp(120, 320)
                .toDouble(),
          ),
          child: Text(
            text,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: const TextStyle(
              color: GpmColors.graphite,
              fontSize: 12,
              fontWeight: FontWeight.w600,
            ),
          ),
        ),
      ],
    );
  }
}

class _SmallPill extends StatelessWidget {
  final String text;
  final Color color;

  const _SmallPill({required this.text, required this.color});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(8),
      ),
      child: Text(
        text,
        style: TextStyle(
          color: color,
          fontSize: 11,
          fontWeight: FontWeight.w800,
        ),
      ),
    );
  }
}

class _MessageBubble extends StatelessWidget {
  final ChatMessage message;
  final bool isOwn;
  final ChatDelivery? delivery;
  final VoidCallback? onRetry;

  const _MessageBubble({
    required this.message,
    required this.isOwn,
    this.delivery,
    this.onRetry,
  });

  @override
  Widget build(BuildContext context) {
    if (message.isSystem) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Center(
          child: Container(
            constraints: const BoxConstraints(maxWidth: 520),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            decoration: BoxDecoration(
              color: Colors.white.withValues(alpha: .85),
              borderRadius: BorderRadius.circular(14),
            ),
            child: Text(
              message.text,
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 12, color: GpmColors.graphite),
            ),
          ),
        ),
      );
    }

    final background = isOwn ? ChatColors.outgoing : Colors.white;
    const foreground = GpmColors.black;
    final roleLabel = message.senderRole.label;

    return Align(
      alignment: isOwn ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        constraints: BoxConstraints(
          minWidth: 107,
          maxWidth: (MediaQuery.sizeOf(context).width * .84).clamp(107, 520).toDouble(),
        ),
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.fromLTRB(12, 9, 12, 7),
        decoration: BoxDecoration(
          color: background,
          borderRadius: BorderRadius.only(
            topLeft: const Radius.circular(16),
            topRight: const Radius.circular(16),
            bottomLeft: Radius.circular(isOwn ? 16 : 4),
            bottomRight: Radius.circular(isOwn ? 4 : 16),
          ),
          boxShadow: const [ChatColors.shadow],
        ),
        child: IntrinsicWidth(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (!isOwn) ...[
                Wrap(
                  spacing: 7,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Text(
                      message.senderName,
                      style: TextStyle(
                        color: message.senderRole == ChatRole.worker
                            ? ChatColors.colleague : ChatColors.teal,
                        fontSize: 12,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                    Text(
                      roleLabel,
                      style: const TextStyle(
                        color: ChatColors.muted, fontSize: 11, fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 3),
              ],
              SelectableText(
                message.text,
                style: const TextStyle(color: foreground, fontSize: 14, height: 1.4),
              ),
              const SizedBox(height: 2),
              Wrap(
                alignment: WrapAlignment.end,
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: 4,
                children: [
                  Text(
                    _formatTime(message.createdAt.toLocal()),
                    style: const TextStyle(color: Color(0xff455f64), fontSize: 10.5),
                  ),
                  if (isOwn && delivery == ChatDelivery.failed)
                    const Text('Не отправлено', style: TextStyle(color: GpmColors.redInk, fontSize: 11))
                  else if (isOwn && delivery == ChatDelivery.sending)
                    const Text('Отправляется…', style: TextStyle(color: ChatColors.muted, fontSize: 11))
                  else if (isOwn)
                    const Tooltip(
                      message: 'Отправлено',
                      child: Icon(Icons.check_rounded, color: ChatColors.teal, size: 15),
                    ),
                  if (onRetry != null)
                    TextButton(
                      onPressed: onRetry,
                      style: TextButton.styleFrom(foregroundColor: foreground),
                      child: const Text('Повторить'),
                    ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  String _formatTime(DateTime value) {
    return '${value.hour.toString().padLeft(2, '0')}:'
        '${value.minute.toString().padLeft(2, '0')}';
  }
}

class _Composer extends StatelessWidget {
  final TextEditingController controller;
  final FocusNode focusNode;
  final bool isSending;
  final VoidCallback onSend;
  final VoidCallback? onSupport;

  const _Composer({
    required this.controller,
    required this.focusNode,
    required this.isSending,
    required this.onSend,
    required this.onSupport,
  });

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      top: false,
      child: Container(
        padding: const EdgeInsets.all(3),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(26),
          boxShadow: const [ChatColors.shadow],
        ),
        child: Row(
          children: [
            if (onSupport != null)
              IconButton(
                tooltip: 'Поддержка',
                onPressed: onSupport,
                icon: const GpmLineIcon(GpmGlyph.support, color: ChatColors.muted, size: 20),
              )
            else
              const SizedBox(width: 14),
            Expanded(
              child: Focus(
                onKeyEvent: (_, event) {
                  if (event is KeyDownEvent &&
                      (event.logicalKey == LogicalKeyboardKey.enter ||
                          event.logicalKey == LogicalKeyboardKey.numpadEnter) &&
                      !HardwareKeyboard.instance.isShiftPressed &&
                      controller.value.composing.isCollapsed) {
                    if (!isSending) onSend();
                    return KeyEventResult.handled;
                  }
                  return KeyEventResult.ignored;
                },
                child: TextField(
                  controller: controller,
                  focusNode: focusNode,
                  minLines: 1,
                  maxLines: 4,
                  cursorColor: ChatColors.teal,
                  style: const TextStyle(fontSize: 15, color: ChatColors.ink),
                  textInputAction: TextInputAction.newline,
                  decoration: const InputDecoration(
                    hintText: 'Сообщение',
                    hintStyle: TextStyle(color: ChatColors.muted, fontSize: 14),
                    border: InputBorder.none,
                    enabledBorder: InputBorder.none,
                    focusedBorder: InputBorder.none,
                    isDense: true,
                    filled: false,
                    contentPadding: EdgeInsets.symmetric(horizontal: 2, vertical: 10),
                  ),
                ),
              ),
            ),
            const SizedBox(width: 8),
            Tooltip(
              message: 'Отправить сообщение',
              child: ValueListenableBuilder<TextEditingValue>(
                valueListenable: controller,
                builder: (context, value, _) => FilledButton(
                  style: FilledButton.styleFrom(
                    minimumSize: const Size(42, 42),
                    padding: const EdgeInsets.all(8),
                    backgroundColor: ChatColors.teal,
                    foregroundColor: Colors.white,
                    disabledBackgroundColor: const Color(0xffc7e9e1),
                    disabledForegroundColor: const Color(0xff397067),
                    shape: const CircleBorder(),
                  ),
                  onPressed: isSending || value.text.trim().isEmpty
                      ? null
                      : onSend,
                  child: isSending
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const GpmLineIcon(GpmGlyph.send, size: 20),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ArchivedFooter extends StatelessWidget {
  const _ArchivedFooter();

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      top: false,
      child: GpmSurface(
        width: double.infinity,
        margin: const EdgeInsets.fromLTRB(12, 0, 12, 8),
        padding: const EdgeInsets.all(14),
        child: const Text(
          'Заявка закрыта. Чат сохранен в архиве и доступен только для чтения.',
          textAlign: TextAlign.center,
          style: TextStyle(fontWeight: FontWeight.w600),
        ),
      ),
    );
  }
}

String _orderStatusText(dynamic status) {
  return switch (status?.toString()) {
    'NEW' => 'Ищем исполнителей',
    'PROCESSED' => 'Исполнители найдены',
    'IN_PROCESS' => 'В работе',
    'DONE_PENDING' => 'Ждет подтверждения',
    'CONVERTED' => 'Завершен',
    'JUNK' => 'Отменен',
    _ => 'Статус уточняется',
  };
}

Color _orderStatusColor(dynamic status) {
  return switch (status?.toString()) {
    'NEW' => Colors.orange,
    'PROCESSED' => Colors.blue,
    'IN_PROCESS' => ChatColors.teal,
    'DONE_PENDING' => Colors.deepOrange,
    'CONVERTED' => Colors.grey,
    'JUNK' => Colors.red,
    _ => Colors.grey,
  };
}

String _formatScheduledAt(dynamic value) {
  final parsed = DateTime.tryParse(value?.toString() ?? '');
  if (parsed == null) return '';
  final local = parsed.toLocal();
  return '${local.day.toString().padLeft(2, '0')}.'
      '${local.month.toString().padLeft(2, '0')} '
      '${local.hour.toString().padLeft(2, '0')}:'
      '${local.minute.toString().padLeft(2, '0')}';
}
