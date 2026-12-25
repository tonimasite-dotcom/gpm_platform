import 'dart:async';
import 'dart:ui' show PointerDeviceKind;

import 'package:flutter/material.dart';
import '../../main.dart' show gpmApi, chatService;
import '../../models/chat_models.dart';
import '../../services/gpm_api_service.dart';
import '../../theme/gpm_theme.dart';
import 'chat_conversation_screen.dart';
import 'chat_style.dart';
import '../../widgets/gpm_line_icon.dart';

class ChatThreadsScreen extends StatefulWidget {
  final ChatRole role;
  const ChatThreadsScreen({super.key, required this.role});
  @override
  State<ChatThreadsScreen> createState() => _ChatThreadsScreenState();
}

class _ChatThreadsScreenState extends State<ChatThreadsScreen>
    with WidgetsBindingObserver {
  List<ChatThread>? _threads;
  final _search = TextEditingController();
  Timer? _timer;
  bool _refreshing = false,
      _active = true,
      _conversationOpen = false,
      _refreshFailed = false;
  String _query = '';
  String? _selectedId;
  _ThreadFilter _filter = _ThreadFilter.active;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _refresh();
    _timer = Timer.periodic(const Duration(seconds: 5), (_) {
      if (mounted &&
          _active &&
          !_conversationOpen &&
          TickerMode.of(context) &&
          ModalRoute.of(context)?.isCurrent == true) {
        _refresh();
      }
    });
  }

  @override
  void dispose() {
    _search.dispose();
    _timer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _active = state == AppLifecycleState.resumed;
    if (_active && mounted && !_conversationOpen) {
      _refresh();
    }
  }

  Future<void> _refresh() async {
    if (_refreshing) return;
    _refreshing = true;
    try {
      // Production thread metadata is self-contained; order discovery must
      // never prevent access to retained conversations and archives.
      final orders = gpmApi.isApiMode
          ? <Map<String, dynamic>>[]
          : widget.role == ChatRole.worker
          ? await gpmApi.getOrdersForWorker(GpmApiService.demoWorkerId)
          : await gpmApi.getOrders();
      final threads = List<ChatThread>.of(
        await chatService.getThreadsForRole(role: widget.role, orders: orders),
      );
      threads.sort((a, b) {
        if (widget.role == ChatRole.logist) {
          final first = !a.isArchived && a.requiresLogistAttention;
          final second = !b.isArchived && b.requiresLogistAttention;
          if (first != second) return first ? -1 : 1;
        }
        return b.updatedAt.compareTo(a.updatedAt);
      });
      if (mounted) {
        setState(() {
          _threads = threads;
          if (!threads.any((thread) => thread.id == _selectedId)) {
            _selectedId = null;
          }
          _refreshFailed = false;
        });
      }
    } catch (_) {
      if (mounted) setState(() => _refreshFailed = true);
    } finally {
      _refreshing = false;
    }
  }

  bool _matches(ChatThread t, _ThreadFilter filter) => switch (filter) {
    _ThreadFilter.active => !t.isArchived,
    _ThreadFilter.unread => !t.isArchived && t.unreadCount > 0,
    _ThreadFilter.archived => t.isArchived,
  };
  @override
  Widget build(BuildContext context) {
    final threads = _threads ?? [];
    final visible = threads
        .where(
          (t) => _query.isNotEmpty
              ? '${t.title} ${t.orderId} ${t.subtitle}'.toLowerCase().contains(
                  _query,
                )
              : _matches(t, _filter),
        )
        .toList();
    return ChatBackdrop(
      inbox: true,
      child: LayoutBuilder(builder: (context, bounds) {
        final split = bounds.maxWidth >= 960;
        final selected = _selectedId;
        final inbox = _inbox(context, threads, visible, split);
        if (!split && selected == null) {
          return Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 1120),
              child: inbox,
            ),
          );
        }
        // Open a conversation only after a click. Merely visiting the tab
        // must never mark the first unread thread as read.
        return Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 1360),
            child: Row(
              key: const ValueKey('chats-split-view'),
              children: [
                if (split) ...[
                  SizedBox(width: 380, child: inbox),
                  const VerticalDivider(width: 1, color: ChatColors.line),
                ],
                Expanded(
                  child: selected == null
                      ? const _ChooseThread()
                      : ChatConversationScreen(
                          key: ValueKey(selected),
                          role: widget.role,
                          threadId: selected,
                          onClose: () {
                            setState(() => _selectedId = null);
                            _refresh();
                          },
                        ),
                ),
              ],
            ),
          ),
        );
      }),
    );
  }

  Widget _inbox(
    BuildContext context,
    List<ChatThread> threads,
    List<ChatThread> visible,
    bool split,
  ) {
    final scroll = ScrollConfiguration.of(context);
    return RefreshIndicator(
      onRefresh: _refresh,
      child: ListView(
        key: PageStorageKey('chat-threads-${widget.role.name}'),
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(10, 11, 10, 20),
        children: [
          TextField(
            controller: _search,
            textInputAction: TextInputAction.search,
            cursorColor: ChatColors.teal,
            style: const TextStyle(fontSize: 14, color: ChatColors.ink),
            decoration: InputDecoration(
              isDense: true,
              hintText: 'Поиск по всем чатам',
              hintStyle: const TextStyle(fontSize: 13, color: ChatColors.muted),
              enabledBorder: ChatColors.border,
              focusedBorder: ChatColors.focusBorder,
              filled: true,
              fillColor: Colors.white,
              prefixIcon: const Icon(Icons.search_rounded, size: 20),
              prefixIconConstraints: const BoxConstraints(
                minWidth: 42,
                minHeight: 40,
              ),
              suffixIconConstraints: const BoxConstraints.tightFor(
                width: 42,
                height: 40,
              ),
              suffixIcon: _query.isEmpty
                  ? null
                  : IconButton(
                      tooltip: 'Очистить поиск',
                      icon: const Icon(Icons.close, size: 18),
                      style: IconButton.styleFrom(
                        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      ),
                      onPressed: () => setState(() {
                        _search.clear();
                        _query = '';
                      }),
                    ),
              contentPadding: const EdgeInsets.symmetric(
                horizontal: 12,
                vertical: 8,
              ),
            ),
            onChanged: (value) =>
                setState(() => _query = value.trim().toLowerCase()),
          ),
          const SizedBox(height: 3),
          ScrollConfiguration(
            behavior: scroll.copyWith(
              dragDevices: {...scroll.dragDevices, PointerDeviceKind.mouse},
            ),
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  for (final filter in _ThreadFilter.values)
                    _filterChip(filter, threads),
                ],
              ),
            ),
          ),
          if (_query.isNotEmpty)
            const Padding(
              padding: EdgeInsets.only(top: 8),
              child: Text(
                'Результаты во всех чатах, включая архив',
                style: TextStyle(color: GpmColors.muted, fontSize: 12),
              ),
            ),
          if (_refreshFailed)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 12),
              child: Row(
                children: [
                  const Expanded(
                    child: Text(
                      'Не удалось обновить чаты. Переписка сохранена.',
                    ),
                  ),
                  TextButton(
                    onPressed: _refresh,
                    child: const Text('Повторить'),
                  ),
                ],
              ),
            ),
          const SizedBox(height: 3),
          if (_threads == null && !_refreshFailed)
            const Padding(
              padding: EdgeInsets.all(48),
              child: Center(child: CircularProgressIndicator()),
            )
          else if (visible.isEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(
                vertical: 48,
                horizontal: 20,
              ),
              child: Column(
                children: [
                  Icon(
                    _filter == _ThreadFilter.archived
                        ? Icons.archive_outlined
                        : Icons.forum_outlined,
                    color: GpmColors.muted,
                    size: 36,
                  ),
                  const SizedBox(height: 12),
                  Text(
                    _emptyText,
                    textAlign: TextAlign.center,
                    style: const TextStyle(color: GpmColors.muted),
                  ),
                ],
              ),
            )
          else
            Material(
              color: GpmColors.surface,
              borderRadius: BorderRadius.circular(18),
              clipBehavior: Clip.antiAlias,
              child: Column(
                children: [
                  for (var i = 0; i < visible.length; i++) ...[
                    if (i > 0) const Divider(height: 1, color: ChatColors.line),
                    _ThreadRow(
                      thread: visible[i],
                      role: widget.role,
                      selected: visible[i].id == _selectedId,
                      onTap: () {
                        if (split) {
                          FocusScope.of(context).unfocus();
                          setState(() => _selectedId = visible[i].id);
                        } else {
                          _open(visible[i]);
                        }
                      },
                    ),
                  ],
                ],
              ),
            ),
        ],
      ),
    );
  }

  Widget _filterChip(_ThreadFilter filter, List<ChatThread> threads) {
    final selected = _query.isEmpty && _filter == filter;
    final count = threads.where((thread) => _matches(thread, filter)).length;
    return Semantics(
      selected: selected,
      button: true,
      child: Material(
        type: MaterialType.transparency,
        child: InkWell(
          borderRadius: BorderRadius.circular(12),
          onTap: () => setState(() {
            _filter = filter;
            _query = '';
            _search.clear();
          }),
          child: Container(
            margin: const EdgeInsets.symmetric(vertical: 6),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
            decoration: BoxDecoration(
              color: selected ? ChatColors.teal : null,
              borderRadius: BorderRadius.circular(10),
            ),
            child: Text(
              '${filter.label} · $count',
              style: TextStyle(
                color: selected ? Colors.white : ChatColors.muted,
                fontSize: 12,
                fontWeight: selected ? FontWeight.w800 : FontWeight.w600,
              ),
            ),
          ),
        ),
      ),
    );
  }

  Future<void> _open(ChatThread thread) async {
    _conversationOpen = true;
    await Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) =>
            ChatConversationScreen(threadId: thread.id, role: widget.role),
      ),
    );
    _conversationOpen = false;
    if (mounted) await _refresh();
  }

  String get _emptyText {
    if (_query.isNotEmpty) {
      return 'Ничего не найдено. Попробуйте номер заявки или другое слово.';
    }
    return switch (_filter) {
      _ThreadFilter.archived =>
        'Здесь останутся чаты завершенных и отмененных заявок. История доступна для чтения.',
      _ThreadFilter.unread => 'Все сообщения прочитаны.',
      _ThreadFilter.active =>
        'Чаты появятся после назначения исполнителя на заявку. Закрытые чаты остаются в архиве.',
    };
  }
}

class _ChooseThread extends StatelessWidget {
  const _ChooseThread();

  @override
  Widget build(BuildContext context) => const ChatBackdrop(
    child: Center(
      child: SingleChildScrollView(
        padding: EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            CircleAvatar(
              radius: 36,
              backgroundColor: Colors.white,
              child: GpmLineIcon(GpmGlyph.messages, size: 33, color: ChatColors.teal),
            ),
            SizedBox(height: 14),
            Text(
              'Выберите чат',
              textAlign: TextAlign.center,
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800, color: ChatColors.ink),
            ),
            SizedBox(height: 4),
            Text(
              'Здесь появится переписка по заявке',
              textAlign: TextAlign.center,
              style: TextStyle(fontSize: 14, color: ChatColors.muted),
            ),
          ],
        ),
      ),
    ),
  );
}

enum _ThreadFilter {
  active('Активные'),
  unread('Непрочитанные'),
  archived('Архив');

  final String label;
  const _ThreadFilter(this.label);
}

class _ThreadRow extends StatelessWidget {
  final ChatThread thread;
  final VoidCallback onTap;
  final bool selected;
  final ChatRole role;

  const _ThreadRow({
    required this.thread,
    required this.onTap,
    required this.selected,
    required this.role,
  });

  bool get _helpRequested =>
      role == ChatRole.logist &&
      !thread.isArchived &&
      thread.requiresLogistAttention;

  @override
  Widget build(BuildContext context) => Semantics(
    selected: selected,
    child: Ink(
      color: selected ? ChatColors.selected : Colors.white,
      child: InkWell(
        onTap: onTap,
        hoverColor: ChatColors.inbox,
        child: Container(
          constraints: const BoxConstraints(minHeight: 74),
          padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 12),
          child: Row(
            children: [
              if (_helpRequested)
                const Tooltip(
                  message: 'Запрошена помощь логиста',
                  child: CircleAvatar(
                    radius: 22,
                    backgroundColor: ChatColors.teal,
                    child: Icon(Icons.support_agent_rounded, color: Colors.white),
                  ),
                )
              else if (thread.isArchived)
                const CircleAvatar(
                  radius: 22,
                  backgroundColor: ChatColors.inbox,
                  child: Icon(Icons.archive_outlined, color: ChatColors.muted),
                )
              else
                ThreadAvatar(thread.orderId),
              const SizedBox(width: 11),
              Expanded(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            thread.title,
                            maxLines: MediaQuery.textScalerOf(context).scale(14) > 18 ? 3 : 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              color: ChatColors.ink,
                              fontSize: 14,
                              fontWeight: thread.unreadCount > 0
                                  ? FontWeight.w800 : FontWeight.w700,
                            ),
                          ),
                        ),
                        const SizedBox(width: 6),
                        Text(
                          _time(thread.updatedAt),
                          style: const TextStyle(color: ChatColors.muted, fontSize: 11),
                        ),
                      ],
                    ),
                    if (_helpRequested)
                      const Text(
                        'Нужна помощь',
                        style: TextStyle(
                          color: ChatColors.teal,
                          fontSize: 12,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    const SizedBox(height: 5),
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            thread.subtitle.isEmpty ? 'Сообщений пока нет' : thread.subtitle,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(color: ChatColors.muted, fontSize: 12),
                          ),
                        ),
                        const SizedBox(width: 5),
                        if (thread.unreadCount > 0)
                          Badge(
                            label: Text('${thread.unreadCount}'),
                            largeSize: 19,
                            backgroundColor: ChatColors.teal,
                            textColor: Colors.white,
                          )
                        else if (thread.isArchived)
                          const Text(
                            'Архив',
                            style: TextStyle(fontSize: 11, color: ChatColors.muted),
                          ),
                      ],
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    ),
  );

  String _time(DateTime time) {
    final local = time.toLocal();
    return DateUtils.isSameDay(local, DateTime.now())
        ? '${local.hour.toString().padLeft(2, '0')}:${local.minute.toString().padLeft(2, '0')}'
        : '${local.day.toString().padLeft(2, '0')}.${local.month.toString().padLeft(2, '0')}';
  }
}
