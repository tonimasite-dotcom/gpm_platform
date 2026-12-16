import 'package:flutter/material.dart';

import '../../main.dart' show gpmApi;
import '../../services/gpm_api_service.dart';
import '../../help/help_topics.dart';
import '../../theme/gpm_theme.dart';
import '../../widgets/context_help.dart';

class WorkerFinanceScreen extends StatefulWidget {
  const WorkerFinanceScreen({super.key});

  @override
  State<WorkerFinanceScreen> createState() => _WorkerFinanceScreenState();
}

class _WorkerFinanceScreenState extends State<WorkerFinanceScreen> {
  late Future<Map<String, dynamic>> _future;

  @override
  void initState() {
    super.initState();
    _future = _loadFinance();
  }

  Future<Map<String, dynamic>> _loadFinance() async {
    if (gpmApi.isApiMode) return gpmApi.getMyFinance();

    final orders = await gpmApi.getOrdersForWorker(GpmApiService.demoWorkerId);
    final transactions = orders
        .where(
          (order) =>
              order['is_assigned_to_worker'] == true &&
              const {'DONE_PENDING', 'CONVERTED'}.contains(order['status']),
        )
        .map(
          (order) => {
            'id': 'demo-${order['id']}',
            'title': order['title'] ?? 'Выполненный заказ',
            'amount': _orderAmount(order),
            'status': order['status'] == 'CONVERTED' ? 'available' : 'pending',
            'date': order['scheduled_at'] ?? order['created_at'],
          },
        )
        .toList();
    final available = transactions
        .where((item) => item['status'] == 'available')
        .fold<int>(0, (sum, item) => sum + _asInt(item['amount']));
    return {'available': available, 'transactions': transactions};
  }

  Future<void> _reload() async {
    setState(() => _future = _loadFinance());
    await _future;
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<Map<String, dynamic>>(
      future: _future,
      builder: (context, snapshot) {
        if (snapshot.connectionState == ConnectionState.waiting) {
          return const Center(child: CircularProgressIndicator());
        }
        if (snapshot.hasError) {
          return Center(
            child: OutlinedButton(
              onPressed: _reload,
              child: const Text('Не удалось загрузить. Повторить'),
            ),
          );
        }

        final data = snapshot.data ?? const <String, dynamic>{};
        final controlHeight =
            (56 * MediaQuery.textScalerOf(context).scale(26) / 26)
                .clamp(56.0, double.infinity)
                .toDouble();
        final transactions = (data['transactions'] as List? ?? const [])
            .whereType<Map>()
            .map(
              (item) =>
                  item.map((key, value) => MapEntry(key.toString(), value)),
            )
            .toList();
        final completedCount = transactions
            .where((item) => item['status'] == 'available')
            .length;
        final pendingAmount = transactions
            .where((item) => item['status'] != 'available')
            .fold<int>(0, (sum, item) => sum + _asInt(item['amount']));
        final totalEarned = transactions.fold<int>(
          0,
          (sum, item) => sum + _asInt(item['amount']),
        );

        return RefreshIndicator(
          onRefresh: _reload,
          child: ListView(
            padding: const EdgeInsets.only(bottom: 32),
            children: [
              Container(
                width: double.infinity,
                margin: const EdgeInsets.all(14),
                padding: const EdgeInsets.all(18),
                decoration: BoxDecoration(
                  color: GpmColors.surface,
                  borderRadius: BorderRadius.circular(16),
                  border: Border.all(color: GpmColors.line),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const HelpLabel(
                      label: Text(
                        'Доступно к выводу',
                        style: TextStyle(
                          color: GpmColors.graphite,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      topic: HelpTopics.workerFinance,
                    ),
                    const SizedBox(height: 10),
                    Container(
                      width: double.infinity,
                      height: controlHeight,
                      alignment: Alignment.centerRight,
                      padding: const EdgeInsets.symmetric(horizontal: 14),
                      decoration: BoxDecoration(
                        color: GpmColors.yellowSoft,
                        borderRadius: BorderRadius.circular(16),
                        border: Border.all(color: GpmColors.softLine),
                      ),
                      child: Text(
                        '${_formatMoney(_asInt(data['available']))} ₽',
                        textAlign: TextAlign.right,
                        style: const TextStyle(
                          color: GpmColors.black,
                          fontSize: 26,
                          fontWeight: FontWeight.w900,
                        ),
                      ),
                    ),
                    const SizedBox(height: 12),
                    _BreakdownRow(
                      label: 'На подтверждении',
                      value: '${_formatMoney(pendingAmount)} ₽',
                    ),
                    const SizedBox(height: 6),
                    _BreakdownRow(
                      label: 'Всего заработано',
                      value: '${_formatMoney(totalEarned)} ₽',
                    ),
                    const SizedBox(height: 6),
                    _BreakdownRow(
                      label: 'Завершенных заказов',
                      value: '$completedCount',
                    ),
                    const SizedBox(height: 14),
                    SizedBox(
                      width: double.infinity,
                      height: controlHeight,
                      child: const FilledButton(
                        onPressed: null,
                        child: Text('Вывести деньги'),
                      ),
                    ),
                    const SizedBox(height: 6),
                    const Text(
                      'Вывод средств скоро будет доступен',
                      style: TextStyle(color: GpmColors.graphite, fontSize: 12),
                    ),
                  ],
                ),
              ),
              const Padding(
                padding: EdgeInsets.fromLTRB(14, 14, 14, 8),
                child: Text(
                  'История начислений',
                  style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                ),
              ),
              if (transactions.isEmpty)
                const SizedBox(
                  height: 240,
                  child: Center(child: Text('Начислений пока нет')),
                )
              else
                ...transactions.map(
                  (transaction) => _TransactionTile(transaction: transaction),
                ),
            ],
          ),
        );
      },
    );
  }
}

class _BreakdownRow extends StatelessWidget {
  final String label;
  final String value;

  const _BreakdownRow({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Expanded(
          child: Text(label, style: const TextStyle(color: GpmColors.graphite)),
        ),
        const SizedBox(width: 12),
        Padding(
          // Align with the amount panel's 14 px inset and 1 px border.
          padding: const EdgeInsets.only(right: 15),
          child: Text(
            value,
            textAlign: TextAlign.right,
            style: const TextStyle(
              color: GpmColors.black,
              fontWeight: FontWeight.w700,
            ),
          ),
        ),
      ],
    );
  }
}

class _TransactionTile extends StatelessWidget {
  final Map<String, dynamic> transaction;

  const _TransactionTile({required this.transaction});

  @override
  Widget build(BuildContext context) {
    final available = transaction['status'] == 'available';
    return Card(
      margin: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
      child: ListTile(
        leading: CircleAvatar(
          backgroundColor: (available ? Colors.green : Colors.orange)
              .withValues(alpha: 0.1),
          child: Icon(
            available ? Icons.arrow_downward : Icons.schedule,
            color: available ? Colors.green : Colors.orange,
            size: 18,
          ),
        ),
        title: Text(transaction['title']?.toString() ?? 'Начисление'),
        subtitle: Text(available ? 'Доступно к выводу' : 'На подтверждении'),
        trailing: Text(
          '+${_formatMoney(_asInt(transaction['amount']))} ₽',
          style: const TextStyle(
            color: Colors.green,
            fontWeight: FontWeight.bold,
          ),
        ),
      ),
    );
  }
}

int _orderAmount(Map<String, dynamic> order) {
  // Shift rates are paid once per performer. Hourly rates guarantee the
  // minimum payable time; legacy total budgets are shared between worker slots.
  final statedHours = _asInt(order['hours']);
  final minimumHours = _asInt(order['min_time']);
  final hours = statedHours > minimumHours ? statedHours : minimumHours;
  final hourlyRate = _asInt(order['price_per_hour']);
  final stateRate = _asInt(order['price_state']);
  var rate = hourlyRate;
  if (rate == 0) rate = stateRate;
  if (rate == 0) rate = _asInt(order['price_regular']);
  if (rate > 0) return order['work_mode'] == 'shift' ? rate : rate * hours;

  final totalBudget = _asInt(order['individual_price']) != 0
      ? _asInt(order['individual_price'])
      : _asInt(order['legal_price']);
  final workersCount = _asInt(order['workers_count']) > 0
      ? _asInt(order['workers_count'])
      : 1;
  return totalBudget ~/ workersCount;
}

int _asInt(dynamic value) {
  if (value is int) return value;
  if (value is num) return value.round();
  return int.tryParse(value?.toString() ?? '') ?? 0;
}

String _formatMoney(int value) {
  return value.toString().replaceAllMapped(
    RegExp(r'\B(?=(\d{3})+(?!\d))'),
    (_) => ' ',
  );
}
