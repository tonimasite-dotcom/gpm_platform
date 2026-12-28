import 'dart:async';

import 'package:flutter/material.dart';

import '../../main.dart' show gpmApi;
import '../../help/help_topics.dart';
import '../../theme/gpm_theme.dart';
import '../../widgets/context_help.dart';
import '../../utils/order_display.dart';
import '../../utils/order_date_filter.dart';
import '../../utils/order_citizenship.dart';
import '../../utils/order_reviews.dart';
import '../../widgets/worker_rating.dart';
import '../../widgets/rating_action_dialog.dart';
import '../ratings/worker_rating_screen.dart';
import '../../widgets/adaptive_buttons.dart';
import '../../widgets/order_address_link.dart';
import '../attendance/order_attendance.dart';
import 'worker_profile_review_screen.dart';
import 'publication_dates_dialog.dart';
import '../client/client_create_order_screen.dart';
import '../orders/order_draft_edit_screen.dart';
import '../../services/order_push_platform.dart';

class LogistOrdersScreen extends StatefulWidget {
  const LogistOrdersScreen({super.key});

  @override
  State<LogistOrdersScreen> createState() => _LogistOrdersScreenState();
}

class _LogistOrdersScreenState extends State<LogistOrdersScreen> {
  String _selectedFilter = 'Все';
  DateTimeRange? _publicationRange;
  late Future<List<Map<String, dynamic>>> _ordersFuture;
  late Future<bool> _createOrderAccess;

  @override
  void initState() {
    super.initState();
    _ordersFuture = _loadOrders();
    _createOrderAccess = _loadCreateOrderAccess();
    final linkedOrder = takeAssignmentOrderLink();
    if (linkedOrder != null && gpmApi.requiresAuth) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) unawaited(_openAssignmentOrder(linkedOrder));
      });
    }
  }

  Future<void> _openAssignmentOrder(String id) async {
    final session = gpmApi.sessionRevision;
    try {
      final order = await gpmApi.getOrderById(id);
      if (!mounted || session != gpmApi.sessionRevision) return;
      if (order != null) {
        await Navigator.of(context).push<void>(
          MaterialPageRoute(
            builder: (_) => LogistOrderDetailsScreen(order: order, onUpdate: _refresh),
          ),
        );
        if (mounted && session == gpmApi.sessionRevision) _refresh();
        return;
      }
    } catch (_) {
      // The order may be stale or no longer accessible to this session.
    }
    if (mounted && session == gpmApi.sessionRevision) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Заявка больше недоступна')),
      );
    }
  }

  Future<bool> _loadCreateOrderAccess() async => !await gpmApi.isCompanyLogist();

  Future<List<Map<String, dynamic>>> _loadOrders() async {
    final orders = await gpmApi.getOrders();
    final result = <Map<String, dynamic>>[];

    for (final order in orders) {
      final applications = await gpmApi.getApplicationsForOrder(
        order['id'].toString(),
      );
      final copy = Map<String, dynamic>.from(order);
      final assignedIds = copy['assigned_worker_ids'];
      copy['applications_count'] = applications.length;
      copy['pending_applications_count'] = applications
          .where((application) => application['status'] == 'PENDING')
          .length;
      copy['assigned_count'] = assignedIds is List ? assignedIds.length : 0;
      result.add(copy);
    }

    result.sort(
      (a, b) => (b['created_at'] ?? '').toString().compareTo(
        (a['created_at'] ?? '').toString(),
      ),
    );
    return result;
  }

  void _refresh() {
    setState(() {
      _ordersFuture = _loadOrders();
      _createOrderAccess = _loadCreateOrderAccess();
    });
  }

  Future<void> _openCreateOrder() async {
    final created = await Navigator.push<bool>(
      context,
      MaterialPageRoute(
        builder: (_) => const ClientCreateOrderScreen(
          publishImmediately: false,
          closeOnSuccess: true,
          title: 'Новая заявка',
          submitText: 'Создать черновик',
        ),
      ),
    );

    if (mounted && created == true) {
      _refresh();
    }
  }

  Future<void> _pickPublicationDates() async {
    final picked = await showDialog<DateTimeRange>(
      context: context,
      builder: (_) => PublicationDatesDialog(initial: _publicationRange),
    );
    if (!mounted || picked == null) return;
    setState(() => _publicationRange = picked);
  }

  String get _publicationDateLabel {
    final range = _publicationRange;
    if (range == null) return 'Дата публикации';
    String date(DateTime value) =>
        '${value.day.toString().padLeft(2, '0')}.'
        '${value.month.toString().padLeft(2, '0')}.${value.year}';
    return 'Дата публикации: ${date(range.start)} — ${date(range.end)}';
  }

  List<Map<String, dynamic>> _filterOrders(List<Map<String, dynamic>> orders) {
    final range = _publicationRange;
    return _filterOrdersByStatus(
      range == null
          ? orders
          : orders
                .where(
                  (order) => matchesOrderDateRange(
                    order['created_at'],
                    from: range.start,
                    to: range.end,
                  ),
                )
                .toList(),
    );
  }

  List<Map<String, dynamic>> _filterOrdersByStatus(
    List<Map<String, dynamic>> orders,
  ) {
    if (_selectedFilter == 'Все') return orders;
    if (_selectedFilter == 'Без оценки') {
      return orders.where((order) {
        if (!{'DONE_PENDING', 'CONVERTED'}.contains(order['status'])) {
          return false;
        }
        return unratedOrderWorkers(order).isNotEmpty;
      }).toList();
    }
    if (_selectedFilter == 'Оспоренные') {
      return orders.where((order) {
        final reviews = order['worker_reviews'] is Map
            ? (order['worker_reviews'] as Map).values
            : const <Object?>[];
        return reviews.whereType<Map>().any(
          (review) => (review['appeals'] as List? ?? const [])
              .whereType<Map>()
              .any((appeal) => appeal['status'] == 'open'),
        );
      }).toList();
    }
    return orders
        .where((order) => orderStatusText(order['status']) == _selectedFilter)
        .toList();
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        FutureBuilder<bool>(
          future: _createOrderAccess,
          builder: (context, snapshot) {
            if (snapshot.hasError) {
              return TextButton(
                onPressed: () => setState(() {
                  _createOrderAccess = _loadCreateOrderAccess();
                }),
                child: const Text('Проверить доступ к созданию заявки'),
              );
            }
            if (snapshot.data != true) return const SizedBox.shrink();
            return Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
              child: FilledButton(
                onPressed: _openCreateOrder,
                child: const GpmButtonContent(
                  icon: Icon(Icons.add),
                  label: Text('Создать'),
                ),
              ),
            );
          },
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
          child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                _FilterChip(
                  label: 'Все',
                  isSelected: _selectedFilter == 'Все',
                  onTap: () => setState(() => _selectedFilter = 'Все'),
                ),
                const SizedBox(width: 8),
                _FilterChip(
                  label: 'Без оценки',
                  isSelected: _selectedFilter == 'Без оценки',
                  onTap: () => setState(() => _selectedFilter = 'Без оценки'),
                ),
                const SizedBox(width: 8),
                _FilterChip(
                  label: 'Оспоренные',
                  isSelected: _selectedFilter == 'Оспоренные',
                  onTap: () => setState(() => _selectedFilter = 'Оспоренные'),
                ),
                const SizedBox(width: 8),
                _FilterChip(
                  label: 'На модерации',
                  isSelected: _selectedFilter == 'На модерации',
                  onTap: () => setState(() => _selectedFilter = 'На модерации'),
                ),
                const SizedBox(width: 8),
                _FilterChip(
                  label: 'Одобрен',
                  isSelected: _selectedFilter == 'Одобрен',
                  onTap: () => setState(() => _selectedFilter = 'Одобрен'),
                ),
                const SizedBox(width: 8),
                _FilterChip(
                  label: 'В работе',
                  isSelected: _selectedFilter == 'В работе',
                  onTap: () => setState(() => _selectedFilter = 'В работе'),
                ),
                const SizedBox(width: 8),
                _FilterChip(
                  label: 'На подтверждении',
                  isSelected: _selectedFilter == 'На подтверждении',
                  onTap: () =>
                      setState(() => _selectedFilter = 'На подтверждении'),
                ),
                const SizedBox(width: 8),
                _FilterChip(
                  label: 'Завершен',
                  isSelected: _selectedFilter == 'Завершен',
                  onTap: () => setState(() => _selectedFilter = 'Завершен'),
                ),
              ],
            ),
          ),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
          child: Wrap(
            spacing: 8,
            runSpacing: 4,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              OutlinedButton(
                key: const Key('logist_publication_dates'),
                onPressed: _pickPublicationDates,
                child: GpmButtonContent(
                  icon: const Icon(Icons.date_range_outlined),
                  label: Wrap(
                    spacing: 4,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Text(_publicationDateLabel),
                      const Icon(Icons.expand_more, size: 20),
                    ],
                  ),
                ),
              ),
              if (_publicationRange != null)
                TextButton(
                  onPressed: () => setState(() => _publicationRange = null),
                  child: const Text('Сбросить даты'),
                ),
              FutureBuilder<bool>(
                future: _createOrderAccess,
                builder: (context, snapshot) {
                  if (snapshot.data != true) return const SizedBox.shrink();
                  return const ContextHelpButton(topic: HelpTopics.appOrders);
                },
              ),
            ],
          ),
        ),
        Expanded(
          child: FutureBuilder<List<Map<String, dynamic>>>(
            future: _ordersFuture,
            builder: (context, snapshot) {
              if (snapshot.connectionState == ConnectionState.waiting) {
                return const Center(child: CircularProgressIndicator());
              }

              if (snapshot.hasError) {
                return Center(child: Text('Ошибка: ${snapshot.error}'));
              }

              final orders = _filterOrders(snapshot.data ?? []);

              if (orders.isEmpty) {
                return Center(
                  child: Text(
                    _publicationRange != null
                        ? 'Нет заказов по выбранным фильтрам'
                        : _selectedFilter == 'Все'
                        ? 'Заказов пока нет'
                        : 'Нет заказов со статусом "$_selectedFilter"',
                    textAlign: TextAlign.center,
                  ),
                );
              }

              return FutureBuilder<bool>(
                future: _createOrderAccess,
                builder: (context, access) {
                  final canEditOrder =
                      access.connectionState == ConnectionState.done &&
                      access.data == true;
                  return RefreshIndicator(
                    onRefresh: () async => _refresh(),
                    child: ListView.builder(
                      padding: const EdgeInsets.all(8),
                      itemCount: orders.length,
                      itemBuilder: (context, index) {
                        final order = orders[index];
                        return LogistOrderCard(
                          order: order,
                          onUpdate: _refresh,
                          canEditOrder: canEditOrder,
                        );
                      },
                    ),
                  );
                },
              );
            },
          ),
        ),
      ],
    );
  }
}

class _FilterChip extends StatelessWidget {
  final String label;
  final bool isSelected;
  final VoidCallback onTap;

  const _FilterChip({
    required this.label,
    required this.isSelected,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return ChoiceChip(
      label: Text(label),
      selected: isSelected,
      showCheckmark: false,
      selectedColor: GpmColors.brandSoft,
      labelStyle: TextStyle(
        color: isSelected ? GpmColors.redInk : GpmColors.muted,
      ),
      onSelected: (_) => onTap(),
    );
  }
}

class LogistOrderCard extends StatefulWidget {
  final Map<String, dynamic> order;
  final VoidCallback onUpdate;

  final bool canEditOrder;

  const LogistOrderCard({
    super.key,
    required this.order,
    required this.onUpdate,
    this.canEditOrder = false,
  });

  @override
  State<LogistOrderCard> createState() => _LogistOrderCardState();
}

class _LogistOrderCardState extends State<LogistOrderCard> {
  late Map<String, dynamic> order;

  @override
  void initState() {
    super.initState();
    order = Map<String, dynamic>.from(widget.order);
  }

  @override
  void didUpdateWidget(covariant LogistOrderCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.order, widget.order)) {
      order = Map<String, dynamic>.from(widget.order);
    }
  }

  Future<void> _updateOrderStatus(
    BuildContext context,
    String status,
    String successText,
  ) async {
    final success = await gpmApi.updateOrderStatus(
      order['id'].toString(),
      status,
    );

    if (!context.mounted) return;

    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(success ? successText : 'Не удалось обновить заказ'),
        backgroundColor: success ? Colors.green : Colors.red,
      ),
    );

    if (success) {
      setState(() => order['status'] = status);
      widget.onUpdate();
    }
  }

  Future<void> _refreshOrderSnapshot() async {
    final freshOrder = await gpmApi.getOrderById(order['id'].toString());
    final applications = await gpmApi.getApplicationsForOrder(
      order['id'].toString(),
    );

    if (!mounted || freshOrder == null) return;

    setState(() {
      order = Map<String, dynamic>.from(freshOrder);
      final assignedIds = order['assigned_worker_ids'];
      order['applications_count'] = applications.length;
      order['pending_applications_count'] = applications
          .where((application) => application['status'] == 'PENDING')
          .length;
      order['assigned_count'] = assignedIds is List ? assignedIds.length : 0;
    });
  }

  Future<void> _editOrder() async {
    if (!widget.canEditOrder) return;
    final updated = await Navigator.push<bool>(
      context,
      MaterialPageRoute(
        builder: (_) => OrderDraftEditScreen(order: order, isLogist: true),
      ),
    );
    if (updated == true) {
      await _refreshOrderSnapshot();
      widget.onUpdate();
    }
  }

  @override
  Widget build(BuildContext context) {
    final status = orderStatusText(order['status']);
    final color = orderStatusColor(order['status']);
    final pendingCount = order['pending_applications_count'] ?? 0;
    final assignedCount = order['assigned_count'] ?? 0;
    final accruals = _completedAccruals(order);

    return Card(
      shape: orderCardShape,
      elevation: 2,
      margin: const EdgeInsets.symmetric(vertical: 6, horizontal: 8),
      child: Column(
        children: [
          ListTile(
            title: Row(
              children: [
                Expanded(
                  child: Text(
                    order['title'] ?? 'Заказ',
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                ),
                _StatusPill(text: status, color: color),
              ],
            ),
            subtitle: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const SizedBox(height: 4),
                if (order['status'] == 'NEW' && order['has_published_copy'] == true)
                  Container(
                    margin: const EdgeInsets.symmetric(vertical: 6),
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
                    decoration: BoxDecoration(
                      color: GpmColors.yellowSoft,
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: const Text(
                      'Есть опубликованная копия',
                      style: TextStyle(
                        color: GpmColors.yellowInk,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                OrderAddressLink(order: order),
                const SizedBox(height: 2),
                Text('🗓 ${formatOrderSchedule(order['scheduled_at'])}'),
                const SizedBox(height: 2),
                Text(
                  '$assignedCount/${order['workers_count']} грузчиков × ${order['hours']} ч',
                ),
                const SizedBox(height: 2),
                Text(
                  pendingCount == 0
                      ? 'Новых откликов нет'
                      : 'Новых откликов: $pendingCount',
                  style: TextStyle(
                    color: pendingCount == 0 ? Colors.grey[600] : Colors.orange,
                    fontWeight: pendingCount == 0
                        ? FontWeight.normal
                        : FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  workerRateText(order),
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                if (accruals.isNotEmpty) ...[
                  const SizedBox(height: 4),
                  Text(
                    'Начислено: ${formatOrderAmount(_totalAccrued(accruals))} ₽',
                    style: const TextStyle(
                      color: GpmColors.business,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ],
                const SizedBox(height: 5),
                OrderPublishedAtMarker(
                  createdAt: order['created_at'],
                  changedAt: order['terms_changed_at'],
                ),
              ],
            ),
            trailing: const Icon(Icons.chevron_right),
            onTap: () async {
              await Navigator.push(
                context,
                MaterialPageRoute(
                  builder: (_) => LogistOrderDetailsScreen(
                    order: order,
                    onUpdate: widget.onUpdate,
                  ),
                ),
              );
              await _refreshOrderSnapshot();
              widget.onUpdate();
            },
          ),
          if (order['status'] == 'NEW')
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
              child: Column(
                children: [
                  if (widget.canEditOrder) ...[
                    SizedBox(
                      width: double.infinity,
                      child: OutlinedButton(
                        onPressed: _editOrder,
                        child: const GpmButtonContent(
                          icon: Icon(Icons.edit_outlined),
                          label: Text('Редактировать'),
                        ),
                      ),
                    ),
                    const SizedBox(height: 8),
                  ],
                  GpmActionButtons(
                    children: [
                      OutlinedButton(
                        onPressed: () async {
                          await _updateOrderStatus(
                            context,
                            'JUNK',
                            'Заказ отклонен',
                          );
                        },
                        style: OutlinedButton.styleFrom(
                          foregroundColor: Colors.red,
                        ),
                        child: const Text('Отклонить'),
                      ),
                      ElevatedButton(
                        onPressed: () async {
                          await _updateOrderStatus(
                            context,
                            'PROCESSED',
                            'Заказ одобрен и доступен исполнителям',
                          );
                        },
                        child: const Text('Опубликовать'),
                      ),
                    ],
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

class LogistOrderDetailsScreen extends StatefulWidget {
  final Map<String, dynamic> order;
  final VoidCallback onUpdate;

  const LogistOrderDetailsScreen({
    super.key,
    required this.order,
    required this.onUpdate,
  });

  @override
  State<LogistOrderDetailsScreen> createState() =>
      _LogistOrderDetailsScreenState();
}

class _LogistOrderDetailsScreenState extends State<LogistOrderDetailsScreen> {
  late Future<List<Map<String, dynamic>>> _applicationsFuture;
  late Map<String, dynamic> order;
  bool _isUpdating = false;
  bool _companyWorkerAccess = false;
  bool _canEditOrder = false;
  Timer? _assignmentPoll;

  @override
  void initState() {
    super.initState();
    order = Map<String, dynamic>.from(widget.order);
    _applicationsFuture = _loadApplications();
    _loadWorkerAccess();
    _watchAssignmentReplies();
  }

  @override
  void dispose() {
    _assignmentPoll?.cancel();
    super.dispose();
  }

  void _watchAssignmentReplies() {
    _assignmentPoll?.cancel();
    final applications = (order['applications'] as List? ?? const []).whereType<Map>();
    if (!gpmApi.isApiMode ||
        !applications.any((application) => application['assignment_confirmation_status'] == 'PENDING')) {
      return;
    }
    _assignmentPoll = Timer(const Duration(seconds: 30), _pollAssignmentReplies);
  }

  Future<void> _pollAssignmentReplies() async {
    if (!mounted) return;
    try {
      if (!_isUpdating && ModalRoute.of(context)?.isCurrent == true) {
        await _refreshDetails(notifyList: false);
      }
    } catch (_) {
      // Retry while the order still has unanswered assignments.
    } finally {
      if (mounted) _watchAssignmentReplies();
    }
  }

  Future<void> _loadWorkerAccess() async {
    try {
      final allowed = await gpmApi.isCompanyLogist();
      if (mounted) {
        setState(() {
          _companyWorkerAccess = allowed;
          _canEditOrder = !allowed;
        });
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _companyWorkerAccess = false;
          _canEditOrder = false;
        });
      }
    }
  }

  Future<List<Map<String, dynamic>>> _loadApplications() {
    return gpmApi.getApplicationsForOrder(order['id'].toString());
  }

  Future<void> _refreshDetails({bool notifyList = true}) async {
    final freshOrder = await gpmApi.getOrderById(order['id'].toString());
    final applications = await gpmApi.getApplicationsForOrder(
      order['id'].toString(),
    );

    if (!mounted || (!notifyList && _isUpdating)) return;

    setState(() {
      if (freshOrder != null) {
        order = Map<String, dynamic>.from(freshOrder);
        final assignedIds = order['assigned_worker_ids'];
        order['assigned_count'] = assignedIds is List ? assignedIds.length : 0;
        order['pending_applications_count'] = applications
            .where((application) => application['status'] == 'PENDING')
            .length;
      }
      _applicationsFuture = Future.value(applications);
    });
    _watchAssignmentReplies();
    if (notifyList) widget.onUpdate();
  }

  Future<void> _editDraft() async {
    if (!_canEditOrder) return;
    final updated = await Navigator.push<bool>(
      context,
      MaterialPageRoute(
        builder: (_) => OrderDraftEditScreen(order: order, isLogist: true),
      ),
    );
    if (updated == true) {
      await _refreshDetails();
    }
  }

  Future<void> _openWorkerProfile(String workerId) async {
    final changed = await Navigator.push<bool>(
      context,
      MaterialPageRoute(
        builder: (_) => WorkerProfileReviewScreen(workerId: workerId),
      ),
    );
    if (changed == true) await _refreshDetails();
  }

  Future<void> _approve(String applicationId) async {
    await _runAction(
      () => gpmApi.approveApplication(
        orderId: order['id'].toString(),
        applicationId: applicationId,
      ),
      'Исполнитель подтвержден',
    );
  }

  Future<void> _reject(String applicationId) async {
    await _runAction(
      () => gpmApi.rejectApplication(
        applicationId,
        orderId: order['id'].toString(),
      ),
      'Отклик отклонен',
    );
  }

  Future<void> _closeRecruitment() async {
    final assignedCount = (order['assigned_worker_ids'] as List?)?.length ?? 0;
    final requiredCount =
        int.tryParse(order['workers_count']?.toString() ?? '') ?? 1;
    final pendingCount =
        int.tryParse(order['pending_applications_count']?.toString() ?? '') ??
        0;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Завершить поиск исполнителей?'),
        content: Text(
          'Подтверждено $assignedCount из $requiredCount. '
          'Новые отклики станут недоступны'
          '${pendingCount > 0 ? ', а необработанные отклики ($pendingCount) будут отклонены' : ''}. '
          'Подтвержденные исполнители продолжат работу по заявке.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Отмена'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Завершить поиск'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;

    await _runAction(
      () => gpmApi.closeOrderRecruitment(order['id'].toString()),
      'Поиск завершен, заявка остается в работе',
    );
  }

  Future<void> _cancelOrder() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(order['moderation_parent_id'] != null
            ? 'Отклонить новую версию?'
            : 'Отменить заявку?'),
        content: Text(order['moderation_parent_id'] != null
            ? 'Опубликованная версия останется доступна исполнителям.'
            : 'Исполнители потеряют доступ к отметкам прихода и ухода. Начисление по отмененной заявке не создается.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Назад'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Отменить заявку'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    await _runAction(() async {
      final success = await gpmApi.updateOrderStatus(
        order['id'].toString(),
        'JUNK',
      );
      return {'success': success};
    }, order['moderation_parent_id'] != null
        ? 'Новая версия отклонена, опубликованная сохранена'
        : 'Заявка отменена');
  }

  Future<void> _finishOrder() async {
    final accepted = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Принять выполненную работу?'),
        content: const SingleChildScrollView(
          child: Text(
            'Заявка будет завершена, а начисления по ней станут доступными.',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Отмена'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Принять работу'),
          ),
        ],
      ),
    );
    if (accepted != true || !mounted) return;
    await _runAction(
      () async => {
        'success': await gpmApi.updateOrderStatus(
          order['id'].toString(),
          'CONVERTED',
        ),
      },
      'Работа принята',
    );
  }

  Future<void> _openWorkerRating(String workerId, String name) async {
    await Navigator.push<void>(
      context,
      MaterialPageRoute(
        builder: (_) => WorkerRatingScreen(
          workerId: workerId,
          workerName: name,
          orderId: order['id'].toString(),
        ),
      ),
    );
    if (!mounted) return;
    await _refreshDetails();
    widget.onUpdate();
  }

  Future<void> _confirmCompletion(
    String workerId,
    String result,
    String workerName,
  ) async {
    if (_isUpdating) return;
    setState(() => _isUpdating = true);
    try {
      final saved = await showRatingActionDialog(
        context: context,
        title: 'Сохранить оценку?',
        submitLabel: 'Сохранить оценку',
        initialResult: result,
        requireReason: false,
        description: workerName,
        save: (_, reason, requestId) async {
          final response = await gpmApi.completeOrderWithResult(
            orderId: order['id'].toString(),
            workerId: workerId,
            result: result,
            reason: reason,
          );
          if (response['success'] != true) {
            throw Exception(response['error'] ?? 'Не удалось сохранить оценку');
          }
        },
      );
      if (!mounted) return;
      if (saved == true) {
        await _refreshDetails();
        widget.onUpdate();
      }
    } finally {
      if (mounted) setState(() => _isUpdating = false);
    }
  }

  Future<void> _runAction(
    Future<Map<String, dynamic>> Function() action,
    String successText,
  ) async {
    setState(() => _isUpdating = true);
    final result = await action();

    if (!mounted) return;
    setState(() => _isUpdating = false);

    if (result['success'] == true) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(successText), backgroundColor: Colors.green),
      );
      await _refreshDetails();
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(result['error']?.toString() ?? 'Ошибка действия'),
          backgroundColor: Colors.red,
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final status = orderStatusText(order['status']);
    final color = orderStatusColor(order['status']);
    final hasPendingRatings = unratedOrderWorkers(order).isNotEmpty;
    final accruals = _completedAccruals(order);
    final isExternalOrder = gpmApi.isExternalOrder(order);
    final orderNumber =
        order['published_copy_id'] ?? order['external_order_id'] ?? order['id'];
    final title = isExternalOrder
        ? 'Заявка № $orderNumber'
        : order['title'] ?? 'Заказ';

    return Scaffold(
      appBar: AppBar(title: const Text('Детали заказа')),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              title,
              style: const TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
            ),
            if (formatOrderPublishedAt(order['terms_changed_at']) != null) ...[
              const SizedBox(height: 8),
              OrderPublishedAtMarker(
                createdAt: null,
                changedAt: order['terms_changed_at'],
              ),
            ],
            const SizedBox(height: 16),
            _OrderFact(label: 'Город', value: order['city']),
            _OrderFact(label: 'Номер заказа', value: orderNumber),
            _OrderFact(
              label: 'Дата и время выполнения работ',
              value: formatOrderSchedule(order['scheduled_at']),
            ),
            _OrderFact(label: 'Кол-во людей', value: order['workers_count']),
            _OrderFact(
              label: 'Гражданство исполнителя',
              value: orderCitizenshipText(order),
            ),
            _OrderFact(label: 'Режим работы', value: _workModeText(order)),
            _OrderFact(label: 'Метро', value: order['metro']),
            OrderAddressLink(order: order, prefix: 'Адрес: '),
            _OrderFact(
              label: 'Стоимость для физлиц',
              value: _priceText(order['individual_price']),
            ),
            _OrderFact(
              label: 'Стоимость для юрлиц',
              value: _priceText(order['legal_price']),
            ),
            if (order['work_mode'] == 'shift') ...[
              _OrderFact(
                label: 'Ставка исполнителя за смену',
                value: _priceText(order['price_per_hour']),
              ),
              _OrderFact(
                label: 'Описание смены',
                value: order['shift_description'],
              ),
            ] else ...[
              _OrderFact(
                label: 'Ставка (штатный постоянного графика)',
                value: order['price_regular'],
              ),
              _OrderFact(
                label: 'Ставка (штатный свободного графика)',
                value: order['price_state'],
              ),
              _OrderFact(
                label: 'Ставка (наемник)',
                value: order['price_per_hour'],
              ),
              _OrderFact(
                label: 'Минимальная оплата',
                value: _minPayText(order),
              ),
            ],
            const SizedBox(height: 8),
            const SizedBox(height: 8),
            _StatusPill(text: status, color: color),
            if (accruals.isNotEmpty) ...[
              const SizedBox(height: 16),
              _AccrualSummary(order: order, amounts: accruals),
            ],
            const SizedBox(height: 20),
            if (order['moderation_parent_id'] == null)
              OrderAttendancePanel(orderId: order['id'].toString()),
            if (order['status'] == 'NEW' && order['has_published_copy'] == true)
              const Text(
                'Есть опубликованная копия',
                style: TextStyle(
                  color: GpmColors.yellowInk,
                  fontWeight: FontWeight.w600,
                ),
              ),
            if (const {
              'NEW',
              'PROCESSED',
              'IN_PROCESS',
              'DONE_PENDING',
            }.contains(order['status'])) ...[
              const SizedBox(height: 16),
              if (_canEditOrder) ...[
                SizedBox(
                  width: double.infinity,
                  child: OutlinedButton(
                    onPressed: _isUpdating ? null : _editDraft,
                    child: const GpmButtonContent(
                      icon: Icon(Icons.edit_outlined),
                      label: Text('Редактировать заявку'),
                    ),
                  ),
                ),
                const SizedBox(height: 8),
              ] else if (_companyWorkerAccess) ...[
                const Text('Условия заявки редактируются в CRM.'),
                const SizedBox(height: 8),
              ],
              OutlinedButton(
                onPressed: _isUpdating ? null : _cancelOrder,
                child: GpmButtonContent(
                  icon: const Icon(Icons.cancel_outlined),
                  label: Text(order['moderation_parent_id'] != null
                      ? 'Отклонить новую версию'
                      : 'Отменить заявку'),
                ),
              ),
            ],
            if (order['status'] == 'PROCESSED' &&
                (order['assigned_worker_ids'] as List?)?.isNotEmpty ==
                    true) ...[
              const SizedBox(height: 16),
              SizedBox(
                width: double.infinity,
                child: OutlinedButton(
                  onPressed: _isUpdating ? null : _closeRecruitment,
                  child: const GpmButtonContent(
                    icon: Icon(Icons.person_search_outlined),
                    label: Text('Завершить поиск исполнителей'),
                  ),
                ),
              ),
            ],
            const SizedBox(height: 16),
            const Divider(),
            const SizedBox(height: 16),
            const Text(
              'Описание:',
              style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 8),
            Text(order['description'] ?? 'Нет описания'),
            const SizedBox(height: 24),
            const HelpLabel(
              label: Text(
                'Отклики исполнителей',
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
              ),
              topic: HelpTopics.recruitment,
            ),
            const SizedBox(height: 8),
            FutureBuilder<List<Map<String, dynamic>>>(
              future: _applicationsFuture,
              builder: (context, snapshot) {
                if (snapshot.connectionState == ConnectionState.waiting) {
                  return const Padding(
                    padding: EdgeInsets.all(24),
                    child: Center(child: CircularProgressIndicator()),
                  );
                }

                final applications = snapshot.data ?? [];
                final assignedWithoutApplication = [
                  if (!_companyWorkerAccess)
                    for (final worker
                        in (order['assigned_workers'] as List? ?? const []).whereType<Map>())
                      if (!applications.any((application) => application['worker_id'] == worker['id']))
                        Map<String, dynamic>.from(worker),
                ];

                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (applications.isEmpty)
                      const Padding(
                        padding: EdgeInsets.symmetric(vertical: 12),
                        child: Text('Откликов пока нет'),
                      ),
                    for (final application in applications)
                      _ApplicationCard(
                        application: application,
                        onProfile: _companyWorkerAccess
                            ? () => _openWorkerProfile(application['worker_id'].toString())
                            : null,
                        isUpdating: _isUpdating,
                        onApprove: () => _approve(application['id'].toString()),
                        onReject: () => _reject(application['id'].toString()),
                      ),
                    if (assignedWithoutApplication.isNotEmpty)
                      const Padding(
                        padding: EdgeInsets.symmetric(vertical: 8),
                        child: Text('Назначенные исполнители'),
                      ),
                    for (final worker in assignedWithoutApplication)
                      Card(
                        child: ListTile(
                          title: Text((worker['display_name'] ?? worker['full_name'] ?? 'Исполнитель').toString()),
                          subtitle: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              WorkerVerificationBadges(worker: worker),
                              WorkerPublicRating(worker: worker),
                            ],
                          ),
                        ),
                      ),
                  ],
                );
              },
            ),
            if (order['status'] == 'DONE_PENDING' ||
                order['status'] == 'CONVERTED' ||
                (order['worker_reviews'] is Map &&
                    (order['worker_reviews'] as Map).isNotEmpty)) ...[
              const SizedBox(height: 24),
              const HelpLabel(
                label: Text(
                  'Оценка исполнителей',
                  style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                ),
                topic: HelpTopics.acceptance,
              ),
              const SizedBox(height: 8),
              FutureBuilder<List<Map<String, dynamic>>>(
                future: _applicationsFuture,
                builder: (context, snapshot) {
                  final applications = snapshot.data ?? [];
                  final assigned = List<String>.from(
                    order['assigned_worker_ids'] ?? [],
                  );
                  final reviews = order['worker_reviews'] is Map
                      ? Map<String, dynamic>.from(order['worker_reviews'])
                      : <String, dynamic>{};
                  final names = <String, String>{
                    for (final application in applications)
                      if (application['worker'] is Map)
                        application['worker_id'].toString():
                            (application['worker']['display_name'] ??
                                    application['worker']['full_name'] ??
                                    '')
                                .toString(),
                  };
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      for (var index = 0; index < assigned.length; index++) ...[
                        Text(
                          names[assigned[index]]?.isNotEmpty == true
                              ? names[assigned[index]]!
                              : 'Исполнитель ${index + 1}',
                        ),
                        const SizedBox(height: 8),
                        if (reviews[assigned[index]] is Map)
                          Text(
                            'Оценка: ${workerRatingResultLabel(reviews[assigned[index]]['result'])}',
                          )
                        else if (order['status'] == 'DONE_PENDING' ||
                            order['status'] == 'CONVERTED')
                          _WorkerResultButtons(
                            enabled: !_isUpdating,
                            onResult: (result) => _confirmCompletion(
                              assigned[index],
                              result,
                              names[assigned[index]]?.isNotEmpty == true
                                  ? names[assigned[index]]!
                                  : 'Исполнитель ${index + 1}',
                            ),
                          ),
                        TextButton(
                          onPressed: _isUpdating
                              ? null
                              : () => _openWorkerRating(
                                  assigned[index],
                                  names[assigned[index]]?.isNotEmpty == true
                                      ? names[assigned[index]]!
                                      : 'Исполнитель ${index + 1}',
                                ),
                          child: const Text('История оценки и обращения'),
                        ),
                        const SizedBox(height: 16),
                      ],
                    ],
                  );
                },
              ),
              const WorkerRatingRules(),
            ],
            if (order['status'] == 'DONE_PENDING') ...[
              const SizedBox(height: 24),
              if (hasPendingRatings) ...[
                const Text('Поставьте оценки всем исполнителям перед приемкой.'),
                const SizedBox(height: 8),
              ],
              SizedBox(
                width: double.infinity,
                child: FilledButton(
                  onPressed: _isUpdating || hasPendingRatings
                      ? null
                      : _finishOrder,
                  child: const Text('Принять выполненную работу'),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _WorkerResultButtons extends StatelessWidget {
  final bool enabled;
  final ValueChanged<String> onResult;

  const _WorkerResultButtons({required this.enabled, required this.onResult});

  @override
  Widget build(BuildContext context) => Wrap(
    spacing: 8,
    runSpacing: 8,
    children: [
      FilledButton(
        onPressed: enabled ? () => onResult('success') : null,
        child: const GpmButtonContent(
          icon: Icon(Icons.thumb_up_alt_outlined),
          label: Text('Справился'),
        ),
      ),
      OutlinedButton(
        onPressed: enabled ? () => onResult('fail') : null,
        child: const GpmButtonContent(
          icon: Icon(Icons.thumb_down_alt_outlined),
          label: Text('Не справился'),
        ),
      ),
      OutlinedButton(
        onPressed: enabled ? () => onResult('excellent') : null,
        child: const GpmButtonContent(
          icon: Icon(Icons.thumb_up_alt_outlined),
          label: Text('Справился хорошо'),
        ),
      ),
      OutlinedButton(
        onPressed: enabled ? () => onResult('good') : null,
        child: const GpmButtonContent(
          icon: Icon(Icons.report_gmailerrorred_outlined),
          label: Text('С нареканиями'),
        ),
      ),
    ],
  );
}

class _ApplicationCard extends StatelessWidget {
  final VoidCallback? onProfile;
  final Map<String, dynamic> application;
  final bool isUpdating;
  final VoidCallback onApprove;
  final VoidCallback onReject;

  const _ApplicationCard({
    required this.onProfile,
    required this.application,
    required this.isUpdating,
    required this.onApprove,
    required this.onReject,
  });

  @override
  Widget build(BuildContext context) {
    final status = application['status']?.toString();
    final isPending = status == 'PENDING';
    final confirmation = application['assignment_confirmation_status'];
    final confirmationText = switch (confirmation) {
      'PENDING' => 'Ждет ответа',
      'CONFIRMED' => 'Подтвердил выход',
      'DECLINED' => 'Отказался от выхода',
      _ => null,
    };
    final worker = application['worker'] is Map
        ? Map<String, dynamic>.from(application['worker'])
        : <String, dynamic>{};
    final showStaffDetails = onProfile != null &&
        worker.containsKey('identity_status') &&
        worker.containsKey('npd_status');
    final priorityGroup = worker['priority_group'] is int
        ? worker['priority_group'] as int
        : 0;
    final hasPassport = worker['identity_status'] == 'verified';
    final hasInn = worker['npd_status'] == 'verified';

    return Card(
      margin: const EdgeInsets.symmetric(vertical: 6),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const CircleAvatar(child: Icon(Icons.person)),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    worker['full_name'] ??
                        worker['display_name'] ??
                        application['worker_name'] ??
                        'Исполнитель',
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                ),
                _StatusPill(
                  text: confirmationText ?? _applicationStatusText(status),
                  color: confirmation == 'PENDING' ? Colors.orange : _applicationStatusColor(status),
                ),
              ],
            ),
            const SizedBox(height: 8),
            if (showStaffDetails) ...[
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: [
                  _StatusPill(
                    text: 'Группа $priorityGroup',
                    color: _priorityColor(priorityGroup),
                  ),
                  _StatusPill(
                    text: worker['employment_type'] == 'state'
                        ? 'Штатный'
                        : 'Наемник',
                    color: worker['employment_type'] == 'state'
                        ? Colors.purple
                        : Colors.blue,
                  ),
                  _StatusPill(
                    text: worker['nationality'] == null
                        ? 'Гражданство не указано'
                        : worker['nationality'] == true
                        ? 'РФ'
                        : 'Не РФ',
                    color: worker['nationality'] == true
                        ? Colors.green
                        : Colors.orange,
                  ),
                  _StatusPill(
                    text: hasPassport
                        ? 'Паспорт подтвержден'
                        : 'Паспорт не подтвержден',
                    color: hasPassport ? Colors.green : Colors.orange,
                  ),
                  _StatusPill(
                    text: hasInn ? 'Самозанятый' : 'Без ИНН',
                    color: hasInn ? Colors.green : Colors.grey,
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Text(
                '${worker['phone_number'] ?? ''} · ${worker['telegram'] ?? ''}',
                style: TextStyle(color: Colors.grey[700]),
              ),
              const SizedBox(height: 4),
              Text(
                workerRatingSummary(worker),
                style: TextStyle(color: Colors.grey[700]),
              ),
              const SizedBox(height: 12),
              SizedBox(
                width: double.infinity,
                child: OutlinedButton(
                  onPressed: isUpdating ? null : onProfile,
                  child: const GpmButtonContent(
                    icon: Icon(Icons.manage_accounts_outlined),
                    label: Text('Профиль и данные'),
                  ),
                ),
              ),
              const SizedBox(height: 4),
              const Text(
                'Гражданство и тип занятости',
                style: TextStyle(fontSize: 12, color: Colors.grey),
              ),
            ] else ...[
              WorkerVerificationBadges(worker: worker),
              WorkerPublicRating(worker: worker),
            ],
            if (isPending) ...[
              const SizedBox(height: 12),
              GpmActionButtons(
                children: [
                  OutlinedButton(
                    onPressed: isUpdating ? null : onReject,
                    style: OutlinedButton.styleFrom(
                      foregroundColor: Colors.red,
                    ),
                    child: const Text('Отклонить'),
                  ),
                  ElevatedButton(
                    onPressed: isUpdating ? null : onApprove,
                    child: const Text('Подтвердить'),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

Map<String, int> _completedAccruals(Map<String, dynamic> order) {
  final amounts = order['worker_accruals'];
  if (order['status'] != 'CONVERTED' || amounts is! Map) return const {};
  return {
    for (final entry in amounts.entries)
      if (entry.value is int) entry.key.toString(): entry.value as int,
  };
}

int _totalAccrued(Map<String, int> amounts) =>
    amounts.values.fold(0, (total, amount) => total + amount);

class _AccrualSummary extends StatelessWidget {
  final Map<String, dynamic> order;
  final Map<String, int> amounts;

  const _AccrualSummary({required this.order, required this.amounts});

  @override
  Widget build(BuildContext context) {
    final names = <String, String>{};
    for (final application in (order['applications'] as List? ?? const []).whereType<Map>()) {
      final name = application['worker_name']?.toString().trim() ?? '';
      if (name.isNotEmpty) names[application['worker_id'].toString()] = name;
    }
    for (final worker in (order['assigned_workers'] as List? ?? const []).whereType<Map>()) {
      final name = (worker['display_name'] ?? worker['full_name'])?.toString().trim() ?? '';
      if (name.isNotEmpty) names[worker['id'].toString()] = name;
    }
    final rows = amounts.entries.toList();
    return Card(
      shape: orderCardShape,
      margin: EdgeInsets.zero,
      elevation: 0,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Начисления исполнителям',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: 8),
            for (var index = 0; index < rows.length; index++)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 4),
                child: Row(
                  children: [
                    Expanded(
                      child: Text(names[rows[index].key] ?? 'Исполнитель ${index + 1}'),
                    ),
                    const SizedBox(width: 12),
                    Text(
                      '${formatOrderAmount(rows[index].value)} ₽',
                      style: const TextStyle(fontWeight: FontWeight.w600),
                    ),
                  ],
                ),
              ),
            const Divider(height: 20),
            Text(
              'Итого: ${formatOrderAmount(_totalAccrued(amounts))} ₽',
              style: const TextStyle(
                color: GpmColors.business,
                fontWeight: FontWeight.w700,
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

class _StatusPill extends StatelessWidget {
  final String text;
  final Color color;

  const _StatusPill({required this.text, required this.color});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(3),
      ),
      child: Text(text, style: TextStyle(fontSize: 11, color: color)),
    );
  }
}

String _minPayText(Map<String, dynamic> order) {
  return hoursText(order['min_time'] ?? order['hours']);
}

String _priceText(dynamic value) {
  final price = int.tryParse(value?.toString() ?? '');
  if (price == null) return '';
  return '$price ₽';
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

String _applicationStatusText(String? status) {
  switch (status) {
    case 'PENDING':
      return 'Новый';
    case 'APPROVED':
      return 'Подтвержден';
    case 'REJECTED':
      return 'Отклонен';
    default:
      return 'Неизвестно';
  }
}

Color _applicationStatusColor(String? status) {
  switch (status) {
    case 'PENDING':
      return Colors.orange;
    case 'APPROVED':
      return Colors.green;
    case 'REJECTED':
      return Colors.red;
    default:
      return Colors.grey;
  }
}

Color _priorityColor(int group) {
  if (group == 1) return Colors.purple;
  if (group >= 2 && group <= 4) return Colors.green;
  if (group >= 5 && group <= 7) return Colors.blue;
  if (group == 8) return Colors.orange;
  return Colors.grey;
}
