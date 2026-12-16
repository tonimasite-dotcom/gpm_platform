import 'package:flutter/material.dart';

import '../../main.dart' show gpmApi;
import '../../services/gpm_api_service.dart';
import '../../help/help_topics.dart';
import '../../theme/gpm_theme.dart';
import '../../widgets/context_help.dart';
import '../../utils/order_display.dart';
import '../../utils/order_date_filter.dart';
import '../../utils/order_citizenship.dart';
import '../attendance/order_attendance.dart';
import '../../widgets/adaptive_buttons.dart';
import '../../widgets/order_address_link.dart';
import 'worker_referral_promo.dart';

class WorkerOrdersScreen extends StatefulWidget {
  const WorkerOrdersScreen({super.key});

  @override
  State<WorkerOrdersScreen> createState() => _WorkerOrdersScreenState();
}

class _WorkerOrdersScreenState extends State<WorkerOrdersScreen> {
  bool isLoading = true;
  WorkerOrderDay _dayFilter = WorkerOrderDay.today;
  List<Map<String, dynamic>> availableOrders = [];
  List<Map<String, dynamic>> activeOrders = [];
  List<Map<String, dynamic>> historyOrders = [];

  @override
  void initState() {
    super.initState();
    loadOrders();
  }

  Future<void> loadOrders() async {
    setState(() => isLoading = true);

    try {
      final orders = await gpmApi.getOrdersForWorker(
        GpmApiService.demoWorkerId,
      );

      if (!mounted) return;
      setState(() {
        availableOrders = orders.where(_isAvailableForWorker).toList();
        activeOrders = orders.where(_isActiveForWorker).toList();
        historyOrders = orders.where(_isHistoryForWorker).toList();
        isLoading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => isLoading = false);
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('Ошибка загрузки: $e')));
    }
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
      : 'На выбранную дату заказов в этой вкладке нет';

  @override
  Widget build(BuildContext context) {
    if (isLoading) {
      return const Center(child: CircularProgressIndicator());
    }

    return DefaultTabController(
      length: 3,
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 4),
            child: WorkerReferralPromoCard(
              onTap: () => showWorkerReferralPromo(context),
            ),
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
          const TabBar(
            tabs: [
              Tab(text: 'Доступные'),
              Tab(text: 'Мои'),
              Tab(text: 'История'),
            ],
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
                  ),
                ),
                RefreshIndicator(
                  onRefresh: loadOrders,
                  child: OrdersList(
                    orders: _filterByDay(activeOrders),
                    emptyText: _emptyText('Нет активных откликов и заказов'),
                    onChanged: loadOrders,
                  ),
                ),
                RefreshIndicator(
                  onRefresh: loadOrders,
                  child: OrdersList(
                    orders: _filterByDay(historyOrders),
                    emptyText: _emptyText('История пуста'),
                    onChanged: loadOrders,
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

  const OrdersList({
    super.key,
    required this.orders,
    required this.emptyText,
    required this.onChanged,
  });

  @override
  Widget build(BuildContext context) {
    if (orders.isEmpty) {
      return ListView(
        children: [
          SizedBox(
            height: MediaQuery.sizeOf(context).height * 0.45,
            child: Center(child: Text(emptyText)),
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
                title: Text(order['title'] ?? order['description'] ?? 'Заказ'),
                subtitle: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const SizedBox(height: 4),
                    _LocationLine(order: order),
                    const SizedBox(height: 4),
                    Text('🗓 ${formatOrderSchedule(order['scheduled_at'])}'),
                    const SizedBox(height: 4),
                    Text(
                      _isRecruitmentClosedForWorker(order)
                          ? '👷 Набор исполнителей завершен'
                          : '👷 ${order['assigned_count'] ?? 0}/${order['workers_count']} чел. × ${order['hours']} ч',
                    ),
                    const SizedBox(height: 4),
                    _StatusPill(text: statusText, color: color),
                    const SizedBox(height: 4),
                    Text(
                      workerRateText(order),
                      style: const TextStyle(fontWeight: FontWeight.w600),
                    ),
                    for (final line in workerPaymentLines(order).skip(1)) ...[
                      const SizedBox(height: 4),
                      Text(line),
                    ],
                    const SizedBox(height: 5),
                    OrderPublishedAtMarker(createdAt: order['created_at']),
                  ],
                ),
                trailing: const Icon(Icons.chevron_right),
                onTap: () async {
                  await Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) => WorkerOrderDetailsScreen(order: order),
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
                  child: _WorkerOrderApplyButton(
                    key: ValueKey(order['id']),
                    order: order,
                    onChanged: onChanged,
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
          OrderAddressLink(order: order, prefix: '📍 '),
        if (address.isNotEmpty && metro.isNotEmpty) const SizedBox(height: 4),
        if (metro.isNotEmpty) Text('🚇 $metro'),
      ],
    );
  }
}

class WorkerOrderDetailsScreen extends StatefulWidget {
  final Map<String, dynamic> order;

  const WorkerOrderDetailsScreen({super.key, required this.order});

  @override
  State<WorkerOrderDetailsScreen> createState() =>
      _WorkerOrderDetailsScreenState();
}

class _WorkerOrderDetailsScreenState extends State<WorkerOrderDetailsScreen> {
  late Map<String, dynamic> order;
  bool isApplying = false;

  @override
  void initState() {
    super.initState();
    order = Map<String, dynamic>.from(widget.order);
  }

  Future<void> applyToOrder() async {
    setState(() => isApplying = true);

    try {
      final result = await gpmApi.applyToOrder(
        orderId: order['id'].toString(),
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
    final fresh = await gpmApi.getOrderById(order['id'].toString());
    if (mounted && fresh != null) {
      setState(() => order = Map<String, dynamic>.from(fresh));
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

    return Scaffold(
      appBar: AppBar(title: Text('Заявка № $orderNumber')),
      body: Padding(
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
                    const SizedBox(height: 16),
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
                    _StatusPill(
                      text: _workerStatusText(order),
                      color: _workerStatusColor(order),
                    ),
                    if (isAssigned) ...[
                      const SizedBox(height: 20),
                      WorkerAttendancePanel(
                        orderId: order['id'].toString(),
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
