import 'dart:async';

import 'package:flutter/material.dart';

import '../../main.dart' show gpmApi;
import '../../services/gpm_api_service.dart';
import '../../services/order_push_platform.dart';
import '../../help/help_topics.dart';
import '../../theme/gpm_theme.dart';
import '../../widgets/context_help.dart';
import '../../utils/order_display.dart';
import '../../utils/order_date_filter.dart';
import '../../utils/order_citizenship.dart';
import '../attendance/order_attendance.dart';
import '../../widgets/adaptive_buttons.dart';
import '../../widgets/order_address_link.dart';
import 'worker_order_push_button.dart';
import 'worker_quick_start_guide.dart';

class WorkerOrdersScreen extends StatefulWidget {
  const WorkerOrdersScreen({
    super.key,
    this.onPendingChangesCount,
    this.initialOrderChangeId,
  });

  final ValueChanged<int>? onPendingChangesCount;
  final String? initialOrderChangeId;

  @override
  State<WorkerOrdersScreen> createState() => _WorkerOrdersScreenState();
}

class _WorkerOrdersScreenState extends State<WorkerOrdersScreen> {
  bool isLoading = true;
  WorkerOrderDay _dayFilter = WorkerOrderDay.today;
  List<Map<String, dynamic>> availableOrders = [];
  List<Map<String, dynamic>> activeOrders = [];
  List<Map<String, dynamic>> historyOrders = [];
  List<Map<String, dynamic>> pendingResponses = [];
  final _snapshot = ValueNotifier<List<Map<String, dynamic>>>([]);
  Timer? _poll;
  Future<void>? _loading;
  String? _linkedOrderId;

  @override
  void initState() {
    super.initState();
    _linkedOrderId = widget.initialOrderChangeId ?? takeOrderChangeLink();
    loadOrders();
    if (gpmApi.isApiMode) {
      _poll = Timer.periodic(const Duration(seconds: 30), (_) {
        unawaited(loadOrders(silent: true));
      });
    }
  }

  @override
  void dispose() {
    _poll?.cancel();
    _snapshot.dispose();
    super.dispose();
  }

  Future<void> loadOrders({bool silent = false}) {
    return _loading ??= _fetchOrders(silent).whenComplete(() => _loading = null);
  }

  Future<void> _fetchOrders(bool silent) async {
    try {
      final orders = await gpmApi.getOrdersForWorker(
        GpmApiService.demoWorkerId,
      );

      if (!mounted) return;
      final previousCount = pendingResponses.length;
      setState(() {
        pendingResponses = orders.where((order) =>
            order['worker_order_change'] is Map ||
            order['worker_assignment_confirmation'] is Map).toList();
        availableOrders = orders.where(_isAvailableForWorker).toList();
        activeOrders = orders.where(_isActiveForWorker).toList();
        historyOrders = orders.where(_isHistoryForWorker).toList();
        isLoading = false;
      });
      _snapshot.value = orders;
      if (previousCount != pendingResponses.length) {
        widget.onPendingChangesCount?.call(pendingResponses.length);
      }
      final linkedOrderId = _linkedOrderId;
      if (linkedOrderId != null) {
        _linkedOrderId = null;
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) unawaited(_openLinkedOrder(linkedOrderId));
        });
      }
    } catch (e) {
      if (!mounted) return;
      setState(() => isLoading = false);
      if (!silent) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Ошибка загрузки: $e')));
      }
    }
  }

  Future<void> _openPendingResponses() async {
    final selected = await showModalBottomSheet<Map<String, dynamic>>(
      context: context,
      builder: (context) => SafeArea(
        child: ListView(
          shrinkWrap: true,
          children: [
            for (final order in pendingResponses)
              ListTile(
                title: Text((order['title'] ?? order['description'] ?? 'Заявка').toString()),
                subtitle: Text(
                  order['worker_order_change'] is Map
                      ? 'Изменились условия'
                      : 'Подтвердите выход',
                ),
                trailing: const Icon(Icons.chevron_right),
                onTap: () => Navigator.pop(context, order),
              ),
          ],
        ),
      ),
    );
    if (!mounted || selected == null) return;
    await _openOrderDetails(selected);
  }

  Future<void> _openLinkedOrder(String id) async {
    for (final order in _snapshot.value) {
      if (order['id'].toString() == id) {
        await _openOrderDetails(order);
        return;
      }
    }
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Заявка больше недоступна')),
    );
  }

  Future<void> _openOrderDetails(Map<String, dynamic> order) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) => WorkerOrderDetailsScreen(order: order, snapshot: _snapshot),
      ),
    );
    if (mounted) await loadOrders();
  }

  bool _isAvailableForWorker(Map<String, dynamic> order) {
    final status = order['status'];
    final applicationStatus = order['worker_application_status'];
    return status == 'PROCESSED' &&
        applicationStatus == null &&
        _matchesNationalityRequirement(order);
  }

  bool _matchesNationalityRequirement(Map<String, dynamic> order) {
    // The authenticated API already applies the current server profile.
    if (gpmApi.isApiMode) return true;
    final worker = gpmApi.getWorkerProfileSync(GpmApiService.demoWorkerId);
    return !orderRequiresRussianCitizenship(order) ||
        worker?['nationality'] == true;
  }

  bool _isActiveForWorker(Map<String, dynamic> order) {
    final status = order['status'];
    final applicationStatus = order['worker_application_status'];
    final isAssigned = order['is_assigned_to_worker'] == true;
    return applicationStatus == 'PENDING' ||
        (isAssigned &&
            (status == 'PROCESSED' ||
                status == 'IN_PROCESS' ||
                status == 'DONE_PENDING'));
  }

  bool _isHistoryForWorker(Map<String, dynamic> order) {
    final status = order['status'];
    return order['is_assigned_to_worker'] == true && status == 'CONVERTED';
  }

  List<Map<String, dynamic>> _filterByDay(List<Map<String, dynamic>> orders) {
    final now = DateTime.now();
    return orders
        .where(
          (order) => matchesWorkerOrderDay(
            order['scheduled_at'],
            _dayFilter,
            now: now,
          ),
        )
        .toList();
  }

  String _emptyText(String original) => _dayFilter == WorkerOrderDay.all
      ? original
      : 'На эту дату заявок нет';

  @override
  Widget build(BuildContext context) {
    if (isLoading) {
      return const Center(child: CircularProgressIndicator());
    }

    return DefaultTabController(
      length: 3,
      child: Column(
        children: [
          const WorkerOrderPushButton(),
          if (pendingResponses.isNotEmpty)
            Semantics(
              liveRegion: true,
              child: Card(
                margin: const EdgeInsets.fromLTRB(12, 8, 12, 4),
                child: ListTile(
                  leading: const Icon(Icons.notifications_active_outlined),
                  title: Text(
                    pendingResponses.any((order) => order['worker_assignment_confirmation'] is Map)
                        ? 'Заявки ждут ответа: ${pendingResponses.length}'
                        : 'Логист изменил заявки: ${pendingResponses.length}',
                  ),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: _openPendingResponses,
                ),
              ),
            ),
          const Padding(
            padding: EdgeInsets.fromLTRB(12, 10, 12, 2),
            child: WorkerOrderShortcuts(),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 4),
            child: Row(
              children: [
                Expanded(
                  child: Wrap(
                    spacing: 8,
                    runSpacing: 4,
                    children: [
                      for (final day in WorkerOrderDay.values)
                        ChoiceChip(
                          label: Text(day.label),
                          selected: _dayFilter == day,
                          showCheckmark: false,
                          onSelected: (_) => setState(() => _dayFilter = day),
                        ),
                    ],
                  ),
                ),
                const ContextHelpButton(topic: HelpTopics.workerOrders),
              ],
            ),
          ),
          LayoutBuilder(
            builder: (context, constraints) {
              final scale = MediaQuery.textScalerOf(context).scale(15) / 15;
              final scroll = constraints.maxWidth < 296 * scale;
              return TabBar(
                isScrollable: scroll,
                tabAlignment: scroll ? TabAlignment.start : TabAlignment.fill,
                labelPadding: const EdgeInsets.symmetric(horizontal: 6),
                tabs: const [
                  Tab(text: 'Доступные'),
                  Tab(text: 'Мои'),
                  Tab(text: 'История'),
                ],
              );
            },
          ),
          Expanded(
            child: TabBarView(
              children: [
                RefreshIndicator(
                  onRefresh: loadOrders,
                  child: OrdersList(
                    orders: _filterByDay(availableOrders),
                    emptyText: _emptyText('Нет доступных заказов'),
                    onChanged: loadOrders,
                    snapshot: _snapshot,
                  ),
                ),
                RefreshIndicator(
                  onRefresh: loadOrders,
                  child: OrdersList(
                    orders: _filterByDay(activeOrders),
                    emptyText: _emptyText('Нет активных откликов и заказов'),
                    onChanged: loadOrders,
                    snapshot: _snapshot,
                  ),
                ),
                RefreshIndicator(
                  onRefresh: loadOrders,
                  child: OrdersList(
                    orders: _filterByDay(historyOrders),
                    emptyText: _emptyText('История пуста'),
                    onChanged: loadOrders,
                    snapshot: _snapshot,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class OrdersList extends StatelessWidget {
  final List<Map<String, dynamic>> orders;
  final String emptyText;
  final VoidCallback onChanged;
  final ValueNotifier<List<Map<String, dynamic>>>? snapshot;

  const OrdersList({
    super.key,
    required this.orders,
    required this.emptyText,
    required this.onChanged,
    this.snapshot,
  });

  @override
  Widget build(BuildContext context) {
    if (orders.isEmpty) {
      return ListView(
        children: [
          Container(
            constraints: BoxConstraints(
              minHeight: MediaQuery.sizeOf(context).height * 0.38,
            ),
            padding: const EdgeInsets.all(20),
            alignment: Alignment.center,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const CircleAvatar(
                  radius: 25,
                  backgroundColor: GpmColors.surface,
                  foregroundColor: GpmColors.muted,
                  child: Icon(Icons.event_note_rounded),
                ),
                const SizedBox(height: 12),
                Text(
                  emptyText,
                  textAlign: TextAlign.center,
                  style: Theme.of(context).textTheme.titleMedium,
                ),
              ],
            ),
          ),
        ],
      );
    }

    return ListView.builder(
      padding: const EdgeInsets.all(8),
      itemCount: orders.length,
      itemBuilder: (context, index) {
        final order = orders[index];
        final statusText = _workerStatusText(order);
        final color = _workerStatusColor(order);

        return Card(
          shape: orderCardShape,
          elevation: 0,
          margin: const EdgeInsets.symmetric(vertical: 6),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              ListTile(
                title: Wrap(
                  alignment: WrapAlignment.spaceBetween,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  spacing: 8,
                  runSpacing: 4,
                  children: [
                    Text(
                      order['title'] ?? order['description'] ?? 'Заказ',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    OrderStatusPill(text: statusText, color: color),
                  ],
                ),
                subtitle: Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: LayoutBuilder(
                    builder: (context, constraints) {
                      final details = Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          _LocationLine(order: order),
                          const SizedBox(height: 4),
                          OrderMeta(
                            Icons.calendar_today_outlined,
                            Text(formatOrderSchedule(order['scheduled_at'])),
                          ),
                          const SizedBox(height: 4),
                          OrderMeta(
                            Icons.groups_outlined,
                            Text(
                              _isRecruitmentClosedForWorker(order)
                                  ? 'Набор исполнителей завершен'
                                  : '${order['assigned_count'] ?? 0}/${order['workers_count']} чел. × ${order['hours']} ч',
                            ),
                          ),
                        ],
                      );
                      final payment = Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            workerRateText(order),
                            style: const TextStyle(
                              fontWeight: FontWeight.w800,
                              color: GpmColors.graphite,
                            ),
                          ),
                          for (final line in workerPaymentLines(order).skip(1)) ...[
                            const SizedBox(height: 4),
                            Text(line),
                          ],
                          const SizedBox(height: 6),
                          OrderPublishedAtMarker(
                            createdAt: order['created_at'],
                            changedAt: order['terms_changed_at'],
                          ),
                        ],
                      );
                      final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
                      if (constraints.maxWidth >= 630 * scale) {
                        return Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Expanded(child: details),
                            const SizedBox(width: 16),
                            Expanded(child: payment),
                          ],
                        );
                      }
                      return Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [details, const SizedBox(height: 8), payment],
                      );
                    },
                  ),
                ),
                trailing: const Icon(Icons.chevron_right),
                onTap: () async {
                  await Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) => WorkerOrderDetailsScreen(order: order, snapshot: snapshot),
                    ),
                  );
                  onChanged();
                },
              ),
              if (order['status'] == 'PROCESSED' &&
                  order['worker_application_status'] == null &&
                  order['is_assigned_to_worker'] != true)
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 0, 16, 14),
                  child: Align(
                    alignment: Alignment.centerRight,
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 420),
                      child: _WorkerOrderApplyButton(
                        key: ValueKey(order['id']),
                        order: order,
                        onChanged: onChanged,
                      ),
                    ),
                  ),
                ),
            ],
          ),
        );
      },
    );
  }

  String _workerStatusText(Map<String, dynamic> order) {
    final orderStatus = order['status']?.toString();
    if (order['worker_order_change'] is Map) return 'Условия изменились';
    if (order['worker_assignment_confirmation'] is Map) return 'Подтвердите выход';
    if (order['assignment_confirmation_status'] == 'CONFIRMED' &&
        const {'PROCESSED', 'IN_PROCESS'}.contains(orderStatus)) {
      return 'Выход подтвержден';
    }
    if (orderStatus == 'DONE_PENDING' || orderStatus == 'CONVERTED') {
      return orderStatusText(orderStatus);
    }

    final applicationStatus = order['worker_application_status'];
    if (applicationStatus == 'PENDING') return 'Отклик на рассмотрении';
    if (applicationStatus == 'APPROVED') return 'Вы назначены';
    if (applicationStatus == 'REJECTED') return 'Отклик отклонен';
    return orderStatusText(order['status']?.toString());
  }

  Color _workerStatusColor(Map<String, dynamic> order) {
    final orderStatus = order['status']?.toString();
    if (orderStatus == 'DONE_PENDING' || orderStatus == 'CONVERTED') {
      return orderStatusColor(orderStatus);
    }

    final applicationStatus = order['worker_application_status'];
    if (applicationStatus == 'PENDING') return Colors.orange;
    if (applicationStatus == 'APPROVED') return Colors.green;
    if (applicationStatus == 'REJECTED') return Colors.red;
    return orderStatusColor(order['status']?.toString());
  }
}

class _WorkerOrderApplyButton extends StatefulWidget {
  final Map<String, dynamic> order;
  final VoidCallback onChanged;
  const _WorkerOrderApplyButton({
    super.key,
    required this.order,
    required this.onChanged,
  });
  @override
  State<_WorkerOrderApplyButton> createState() =>
      _WorkerOrderApplyButtonState();
}

class _WorkerOrderApplyButtonState extends State<_WorkerOrderApplyButton> {
  bool _sending = false;
  bool _sent = false;
  Future<void> _apply() async {
    if (_sending || _sent) return;
    setState(() => _sending = true);
    try {
      final result = await gpmApi.applyToOrder(
        orderId: widget.order['id'].toString(),
        termsRevision: widget.order['terms_revision'] as String?,
        workerId: GpmApiService.demoWorkerId,
        workerName: GpmApiService.demoWorkerName,
      );
      if (!mounted) return;
      if (result['success'] == true) {
        setState(() => _sent = true);
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Отклик отправлен логисту')),
        );
        widget.onChanged();
      } else {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              result['error']?.toString() ?? 'Не удалось отправить отклик',
            ),
          ),
        );
      }
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Не удалось отправить отклик. Повторите попытку'),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) => FilledButton(
    key: ValueKey('worker_apply_${widget.order['id']}'),
    onPressed: _sending || _sent ? null : _apply,
    style: FilledButton.styleFrom(
      minimumSize: const Size.fromHeight(46),
      backgroundColor: GpmColors.redAction,
      foregroundColor: Colors.white,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
    ),
    child: GpmButtonContent(
      icon: _sending
          ? const SizedBox.square(
              dimension: 18,
              child: CircularProgressIndicator(strokeWidth: 2),
            )
          : Icon(
              _sent ? Icons.check_circle_outline : Icons.front_hand_outlined,
              size: 20,
            ),
      label: Text(
        _sent
            ? 'Отклик отправлен'
            : _sending
            ? 'Отправляем отклик...'
            : 'Откликнуться на заказ',
      ),
    ),
  );
}

class _LocationLine extends StatelessWidget {
  final Map<String, dynamic> order;

  const _LocationLine({required this.order});

  @override
  Widget build(BuildContext context) {
    final address = order['address']?.toString().trim() ?? '';
    final metro = order['metro']?.toString().trim() ?? '';

    if (address.isEmpty && metro.isEmpty) return const SizedBox.shrink();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (address.isNotEmpty)
          OrderMeta(Icons.place_outlined, OrderAddressLink(order: order)),
        if (address.isNotEmpty && metro.isNotEmpty) const SizedBox(height: 4),
        if (metro.isNotEmpty) OrderMeta(Icons.subway_outlined, Text(metro)),
      ],
    );
  }
}

class WorkerOrderDetailsScreen extends StatefulWidget {
  final Map<String, dynamic> order;

  final ValueNotifier<List<Map<String, dynamic>>>? snapshot;

  const WorkerOrderDetailsScreen({super.key, required this.order, this.snapshot});

  @override
  State<WorkerOrderDetailsScreen> createState() =>
      _WorkerOrderDetailsScreenState();
}

class _WorkerOrderDetailsScreenState extends State<WorkerOrderDetailsScreen> {
  late Map<String, dynamic> order;
  bool isApplying = false;
  bool _unavailable = false;

  @override
  void initState() {
    super.initState();
    order = Map<String, dynamic>.from(widget.order);
    widget.snapshot?.addListener(_onOrdersUpdated);
  }

  @override
  void dispose() {
    widget.snapshot?.removeListener(_onOrdersUpdated);
    super.dispose();
  }

  void _onOrdersUpdated() {
    if (isApplying) return;
    for (final fresh in widget.snapshot!.value) {
      if (fresh['id'] == order['id']) {
        setState(() {
          order = fresh;
          _unavailable = false;
        });
        return;
      }
    }
    setState(() => _unavailable = true);
  }

  Future<void> _respondToOrder(
    String revision,
    bool accepted, {
    bool assignment = false,
  }) async {
    if (isApplying) return;
    if (!accepted) {
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text(assignment ? 'Отказаться от выхода?' : 'Отклонить изменения?'),
          content: Text(
            assignment
                ? 'Назначение будет снято. Логист увидит ваш отказ.'
                : 'Вы откажетесь от заявки. Рейтинг сохранится.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('Назад'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: Text(assignment ? 'Не буду' : 'Отклонить'),
            ),
          ],
        ),
      );
      if (!mounted || confirmed != true) return;
    }
    setState(() => isApplying = true);
    try {
      final decide = assignment ? gpmApi.decideOrderAssignment : gpmApi.decideOrderChanges;
      final response = await decide(
        orderId: order['id'].toString(),
        revision: revision,
        accepted: accepted,
      );
      if (!mounted) return;
      final message = assignment
          ? (accepted ? 'Вы подтвердили выход' : 'Вы отказались от выхода')
          : (accepted ? 'Вы приняли изменения' : 'Вы отказались от заявки. Рейтинг сохранен.');
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
      final fresh = response['order'];
      if (accepted && fresh is Map &&
          (assignment || fresh['worker_assignment_confirmation'] is Map)) {
        setState(() => order = Map<String, dynamic>.from(fresh));
      } else {
        Navigator.pop(context);
      }
    } catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(error.toString())),
      );
      await _refreshOrder();
    } finally {
      if (mounted) setState(() => isApplying = false);
    }
  }

  Future<void> applyToOrder() async {
    setState(() => isApplying = true);

    try {
      final result = await gpmApi.applyToOrder(
        orderId: order['id'].toString(),
        termsRevision: order['terms_revision'] as String?,
        workerId: GpmApiService.demoWorkerId,
        workerName: GpmApiService.demoWorkerName,
      );

      if (!mounted) return;

      if (result['success'] == true) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Отклик отправлен логисту'),
            backgroundColor: Colors.green,
          ),
        );
        Navigator.pop(context);
      } else {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(result['error']?.toString() ?? 'Ошибка отклика'),
            backgroundColor: Colors.red,
          ),
        );
      }
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Ошибка: $e'), backgroundColor: Colors.red),
      );
    } finally {
      if (mounted) setState(() => isApplying = false);
    }
  }

  Future<void> _refreshOrder() async {
    try {
      final fresh = await gpmApi.getOrderById(order['id'].toString());
      if (!mounted) return;
      setState(() {
        if (fresh != null) order = fresh;
        _unavailable = fresh == null;
      });
    } catch (_) {
      // Keep the displayed terms until the next successful refresh.
    }
  }

  @override
  Widget build(BuildContext context) {
    final orderNumber =
        (order['external_order_id'] ?? order['id'])?.toString() ?? '';
    final applicationStatus = order['worker_application_status'];
    final canApply =
        applicationStatus == null && order['status'] == 'PROCESSED';
    final isAssigned = order['is_assigned_to_worker'] == true;
    final change = order['worker_order_change'];
    final revision = change is Map ? change['revision'] as String? : null;
    final assignment = order['worker_assignment_confirmation'];
    final assignmentRevision = assignment is Map ? assignment['revision'] as String? : null;
    final awaitingReply = revision != null || assignmentRevision != null;

    return Scaffold(
      appBar: AppBar(title: Text('Заявка № $orderNumber')),
      body: _unavailable
          ? const Center(child: Text('Заявка больше недоступна'))
          : Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: SingleChildScrollView(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      order['title'] ?? order['description'] ?? 'Заказ',
                      style: const TextStyle(
                        fontSize: 20,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    if (formatOrderPublishedAt(order['terms_changed_at']) != null) ...[
                      const SizedBox(height: 8),
                      OrderPublishedAtMarker(
                        createdAt: null,
                        changedAt: order['terms_changed_at'],
                      ),
                    ],
                    const SizedBox(height: 16),
                    if (revision != null)
                      _WorkerOrderChangeSummary(changes: change['changes'] as List),
                    if (revision == null && assignmentRevision != null)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 16),
                        child: Text(
                          'Вы назначены на заявку. Подтвердите выход.',
                          style: Theme.of(context).textTheme.titleMedium,
                        ),
                      ),
                    _OrderFact(label: 'Город', value: order['city']),
                    _OrderFact(
                      label: 'Номер заказа',
                      value: order['external_order_id'] ?? order['id'],
                    ),
                    _OrderFact(
                      label: 'Дата и время выполнения работ',
                      value: formatOrderSchedule(order['scheduled_at']),
                    ),
                    if (_isRecruitmentClosedForWorker(order))
                      const _OrderFact(
                        label: 'Набор исполнителей',
                        value: 'завершен',
                      )
                    else
                      _OrderFact(
                        label: 'Кол-во людей',
                        value: order['workers_count'],
                      ),
                    _OrderFact(
                      label: 'Режим работы',
                      value: _workModeText(order),
                    ),
                    _OrderFact(label: 'Метро', value: order['metro']),
                    OrderAddressLink(order: order, prefix: 'Адрес: '),
                    for (final line in workerPaymentLines(order)) Text(line),
                    if (order['work_mode'] == 'shift')
                      _OrderFact(
                        label: 'Описание смены',
                        value: order['shift_description'],
                      ),
                    const SizedBox(height: 8),
                    OrderStatusPill(
                      text: _workerStatusText(order),
                      color: _workerStatusColor(order),
                    ),
                    if (isAssigned && !awaitingReply) ...[
                      const SizedBox(height: 20),
                      WorkerAttendancePanel(
                        orderId: order['id'].toString(),
                        scheduledAt: order['scheduled_at']?.toString(),
                        onChanged: _refreshOrder,
                      ),
                    ],
                    const SizedBox(height: 16),
                    const Divider(),
                    const SizedBox(height: 16),
                    const Text(
                      'Описание:',
                      style: TextStyle(
                        fontSize: 16,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text(order['description'] ?? 'Нет описания'),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 12),
            if (revision != null)
              GpmActionButtons(
                children: [
                  OutlinedButton(
                    onPressed: isApplying ? null : () => _respondToOrder(revision, false),
                    child: const Text('Отклонить'),
                  ),
                  FilledButton(
                    onPressed: isApplying ? null : () => _respondToOrder(revision, true),
                    child: const Text('Принять'),
                  ),
                ],
              )
            else if (assignmentRevision != null)
              GpmActionButtons(
                children: [
                  OutlinedButton(
                    onPressed: isApplying
                        ? null
                        : () => _respondToOrder(assignmentRevision, false, assignment: true),
                    child: const Text('Не буду'),
                  ),
                  FilledButton(
                    onPressed: isApplying
                        ? null
                        : () => _respondToOrder(assignmentRevision, true, assignment: true),
                    child: const Text('Буду'),
                  ),
                ],
              )
            else
              SizedBox(
                width: double.infinity,
                child: ElevatedButton(
                  onPressed: _primaryAction(canApply),
                style: ElevatedButton.styleFrom(
                  padding: const EdgeInsets.symmetric(vertical: 16),
                ),
                child: isApplying
                    ? const SizedBox(
                        height: 20,
                        width: 20,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: Colors.white,
                        ),
                      )
                    : Text(_primaryActionText(canApply)),
              ),
            ),
          ],
        ),
      ),
    );
  }

  VoidCallback? _primaryAction(bool canApply) {
    if (canApply && !isApplying) return applyToOrder;
    return null;
  }

  String _primaryActionText(bool canApply) {
    if (canApply) return 'Откликнуться на заказ';
    if (order['is_assigned_to_worker'] == true &&
        const {'PROCESSED', 'IN_PROCESS'}.contains(order['status'])) {
      return 'Завершение через отметку ухода';
    }
    if (order['status'] == 'DONE_PENDING') {
      return 'Ждет подтверждения логиста';
    }
    if (order['status'] == 'CONVERTED') return 'Заказ завершен';
    return 'Отклик уже создан';
  }
}

class _WorkerOrderChangeSummary extends StatelessWidget {
  const _WorkerOrderChangeSummary({required this.changes});

  final List<dynamic> changes;

  static const _labels = {
    'title': 'Название',
    'description': 'Описание',
    'scheduled_at': 'Дата и время',
    'city': 'Город',
    'address': 'Адрес',
    'metro': 'Метро',
    'workers_count': 'Число исполнителей',
    'work_mode': 'Режим работы',
    'hours': 'Продолжительность',
    'min_time': 'Минимальное оплачиваемое время',
    'shift_description': 'Описание смены',
    'performer_rate': 'Ставка',
    'national': 'Требование к гражданству',
    'worker_category': 'Категория исполнителя',
    'additional_info': 'Дополнительная информация',
  };

  String _value(String field, dynamic value) {
    if (value == null || value.toString().isEmpty) return 'Не указано';
    return switch (field) {
      'scheduled_at' => formatOrderSchedule(value),
      'work_mode' => _workModeText({'work_mode': value}),
      'hours' || 'min_time' => '$value ч',
      'performer_rate' => '$value ₽',
      'national' => switch (value) {
        'yes' => 'Только РФ',
        'no' => 'Без гражданства РФ',
        _ => 'Любое',
      },
      _ => value.toString(),
    };
  }

  @override
  Widget build(BuildContext context) {
    return Card(
      margin: const EdgeInsets.only(bottom: 16),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Логист изменил заявку', style: Theme.of(context).textTheme.titleMedium),
            for (final change in changes.whereType<Map>())
              if (_labels.containsKey(change['field']))
                Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(_labels[change['field']]!, style: const TextStyle(fontWeight: FontWeight.w600)),
                      Text('Было: ${_value(change['field'] as String, change['before'])}'),
                      Text('Стало: ${_value(change['field'] as String, change['after'])}'),
                    ],
                  ),
                ),
          ],
        ),
      ),
    );
  }
}


class _OrderFact extends StatelessWidget {
  final String label;
  final dynamic value;

  const _OrderFact({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    final text = value?.toString().trim() ?? '';
    if (text.isEmpty) return const SizedBox.shrink();

    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Text('$label: $text'),
    );
  }
}

bool _isRecruitmentClosedForWorker(Map<String, dynamic> order) {
  return order['worker_application_status'] != null ||
      order['is_assigned_to_worker'] == true;
}

String _workModeText(Map<String, dynamic> order) {
  switch (order['work_mode']?.toString()) {
    case 'rate':
      return 'Ставка';
    case 'shift':
      return 'Смена';
    default:
      return '';
  }
}

String _workerStatusText(Map<String, dynamic> order) {
  final orderStatus = order['status']?.toString();
  if (orderStatus == 'DONE_PENDING' || orderStatus == 'CONVERTED') {
    return orderStatusText(orderStatus);
  }

  if (order['worker_assignment_confirmation'] is Map) return 'Ждет подтверждения выхода';
  if (order['assignment_confirmation_status'] == 'CONFIRMED') return 'Выход подтвержден';
  final applicationStatus = order['worker_application_status'];
  if (applicationStatus == 'PENDING') return 'Отклик на рассмотрении';
  if (applicationStatus == 'APPROVED') return 'Вы назначены';
  if (applicationStatus == 'REJECTED') return 'Отклик отклонен';
  return orderStatusText(order['status']?.toString());
}

Color _workerStatusColor(Map<String, dynamic> order) {
  final orderStatus = order['status']?.toString();
  if (orderStatus == 'DONE_PENDING' || orderStatus == 'CONVERTED') {
    return orderStatusColor(orderStatus);
  }

  if (order['worker_assignment_confirmation'] is Map) return Colors.orange;
  final applicationStatus = order['worker_application_status'];
  if (applicationStatus == 'PENDING') return Colors.orange;
  if (applicationStatus == 'APPROVED') return Colors.green;
  if (applicationStatus == 'REJECTED') return Colors.red;
  return orderStatusColor(order['status']?.toString());
}
