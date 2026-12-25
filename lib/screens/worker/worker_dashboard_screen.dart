import 'package:flutter/material.dart';

import '../../main.dart' show gpmApi;
import '../../services/gpm_api_service.dart';
import '../../theme/gpm_theme.dart';

class WorkerDashboardScreen extends StatefulWidget {
  final VoidCallback? onOpenOrders;
  const WorkerDashboardScreen({super.key, this.onOpenOrders});

  @override
  State<WorkerDashboardScreen> createState() => _WorkerDashboardScreenState();
}

class _WorkerDashboardScreenState extends State<WorkerDashboardScreen> {
  late Future<Map<String, dynamic>> _future;

  @override
  void initState() {
    super.initState();
    _future = _loadDashboard();
  }

  Future<Map<String, dynamic>> _loadDashboard() async {
    if (gpmApi.isApiMode) return gpmApi.getMyDashboard();

    final orders = await gpmApi.getOrdersForWorker(GpmApiService.demoWorkerId);
    final profile =
        await gpmApi.getWorkerProfile(GpmApiService.demoWorkerId) ?? {};
    return {
      'profile': profile,
      'summary': {
        'pending_applications': orders
            .where((order) => order['worker_application_status'] == 'PENDING')
            .length,
        'active_orders': orders
            .where(
              (order) =>
                  order['is_assigned_to_worker'] == true &&
                  const {
                    'PROCESSED',
                    'IN_PROCESS',
                    'DONE_PENDING',
                  }.contains(order['status']),
            )
            .length,
        'available_balance': 0,
      },
    };
  }

  Future<void> _reload() async {
    final request = _loadDashboard();
    setState(() {
      _future = request;
    });
    await request;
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
          return _DashboardError(onRetry: _reload);
        }

        final data = snapshot.data ?? const <String, dynamic>{};
        final summary = _asMap(data['summary']);
        final profile = _asMap(data['profile']);
        final activeApplications =
            _asInt(summary['active_orders']) +
            _asInt(summary['pending_applications']);

        final stats = _DashboardSummary(
          active: activeApplications,
          rating: _asInt(profile['rating']),
          balance: _asInt(summary['available_balance']),
        );
        final findShift = FilledButton.icon(
          onPressed: widget.onOpenOrders,
          style: FilledButton.styleFrom(
            minimumSize: const Size(48, 42),
            tapTargetSize: MaterialTapTargetSize.padded,
            visualDensity: VisualDensity.standard,
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
            textStyle: const TextStyle(
              fontFamily: 'Manrope',
              fontSize: 14,
              fontWeight: FontWeight.w700,
            ),
          ),
          icon: const Icon(Icons.search_rounded, size: 19),
          label: const Text('Найти смену'),
        );

        return RefreshIndicator(
          onRefresh: _reload,
          child: ListView(
            padding: const EdgeInsets.fromLTRB(14, 12, 14, 32),
            children: [
              LayoutBuilder(
                builder: (context, constraints) {
                  final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
                  if (constraints.maxWidth >= 700 * scale) {
                    return Row(
                      children: [
                        Expanded(child: stats),
                        const SizedBox(width: 16),
                        SizedBox(width: 180 * scale, child: findShift),
                      ],
                    );
                  }
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [stats, const SizedBox(height: 8), findShift],
                  );
                },
              ),
            ],
          ),
        );
      },
    );
  }
}

class _DashboardSummary extends StatelessWidget {
  const _DashboardSummary({
    required this.active,
    required this.rating,
    required this.balance,
  });

  final int active;
  final int rating;
  final int balance;

  @override
  Widget build(BuildContext context) {
    final stats = [
      _DashboardStat(
        icon: Icons.assignment_outlined,
        accent: GpmColors.redInk,
        label: 'Активные заявки',
        value: '$active',
      ),
      _DashboardStat(
        icon: Icons.star_rounded,
        accent: const Color(0xFFCA8100),
        label: 'Рейтинг',
        value: '$rating',
      ),
      _DashboardStat(
        icon: Icons.account_balance_wallet_outlined,
        accent: GpmColors.business,
        label: 'Выплаты',
        value: '${_formatMoney(balance)} ₽',
      ),
    ];
    return LayoutBuilder(
      builder: (context, constraints) {
        final scale = MediaQuery.textScalerOf(context).scale(12) / 12;
        final width = constraints.maxWidth / scale;
        // Keep large type and long amounts readable without clipping digits.
        final stacked = width < 280 || (width < 440 && balance.abs() >= 100000);
        return DecoratedBox(
          decoration: BoxDecoration(
            color: GpmColors.surface,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: GpmColors.softLine),
          ),
          child: stacked
              ? Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 12),
                  child: Column(
                    children: [
                      for (final (index, stat) in stats.indexed) ...[
                        if (index > 0)
                          const Divider(height: 1, color: GpmColors.softLine),
                        stat.row(),
                      ],
                    ],
                  ),
                )
              : Padding(
                  padding: const EdgeInsets.symmetric(vertical: 12),
                  child: IntrinsicHeight(
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        for (final (index, stat) in stats.indexed) ...[
                          if (index > 0)
                            const VerticalDivider(
                              width: 1,
                              color: GpmColors.softLine,
                            ),
                          Expanded(
                            flex: index == 1 ? 4 : 7,
                            child: stat.column(),
                          ),
                        ],
                      ],
                    ),
                  ),
                ),
        );
      },
    );
  }
}

class _DashboardStat {
  const _DashboardStat({
    required this.icon,
    required this.accent,
    required this.label,
    required this.value,
  });

  final IconData icon;
  final Color accent;
  final String label;
  final String value;

  Widget get _icon => Icon(icon, color: accent, size: 18);

  Widget get _number => Text(
    value,
    style: const TextStyle(
      color: GpmColors.black,
      fontSize: 18,
      fontWeight: FontWeight.w800,
      height: 1.2,
    ),
  );

  Widget get _caption => Text(
    label,
    textAlign: TextAlign.center,
    style: const TextStyle(
      color: GpmColors.graphite,
      fontSize: 12,
      letterSpacing: 0,
      fontWeight: FontWeight.w600,
      height: 1.25,
    ),
  );

  Widget column() => MergeSemantics(
    child: Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4),
      child: Column(
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              _icon,
              const SizedBox(width: 5),
              Flexible(child: FittedBox(fit: BoxFit.scaleDown, child: _number)),
            ],
          ),
          const SizedBox(height: 4),
          _caption,
        ],
      ),
    ),
  );

  Widget row() => MergeSemantics(
    child: Padding(
      padding: const EdgeInsets.symmetric(vertical: 10),
      child: Row(
        children: [
          _icon,
          const SizedBox(width: 8),
          Expanded(
            child: Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 8,
              runSpacing: 4,
              children: [_caption, _number],
            ),
          ),
        ],
      ),
    ),
  );
}

class _DashboardError extends StatelessWidget {
  final Future<void> Function() onRetry;

  const _DashboardError({required this.onRetry});

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          const Text('Не удалось загрузить кабинет исполнителя'),
          const SizedBox(height: 12),
          OutlinedButton(onPressed: onRetry, child: const Text('Повторить')),
        ],
      ),
    );
  }
}

Map<String, dynamic> _asMap(dynamic value) {
  if (value is Map<String, dynamic>) return value;
  if (value is Map) {
    return value.map((key, item) => MapEntry(key.toString(), item));
  }
  return <String, dynamic>{};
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
