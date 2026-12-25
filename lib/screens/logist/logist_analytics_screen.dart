import 'package:flutter/material.dart';

import '../../main.dart' show gpmApi;
import '../../theme/gpm_theme.dart';
import '../../utils/order_display.dart';
import '../../widgets/gpm_line_icon.dart';

class LogistAnalyticsScreen extends StatefulWidget {
  const LogistAnalyticsScreen({super.key});

  @override
  State<LogistAnalyticsScreen> createState() => _LogistAnalyticsScreenState();
}

class _LogistAnalyticsScreenState extends State<LogistAnalyticsScreen> {
  late Future<_AnalyticsData> _future;

  @override
  void initState() {
    super.initState();
    _future = _load();
  }

  Future<_AnalyticsData> _load() async {
    final orders = await gpmApi.getOrders();
    var totalApplications = 0;
    var pendingApplications = 0;

    for (final order in orders) {
      final id = order['id']?.toString() ?? '';
      if (id.isEmpty) continue;
      final applications = await gpmApi.getApplicationsForOrder(id);
      totalApplications += applications.length;
      pendingApplications += applications
          .where((application) => application['status'] == 'PENDING')
          .length;
    }

    return _AnalyticsData(
      orders: orders,
      totalApplications: totalApplications,
      pendingApplications: pendingApplications,
    );
  }

  Future<void> _refresh() async {
    final request = _load();
    setState(() {
      _future = request;
    });
    try {
      await request;
    } catch (_) {
      // The FutureBuilder shows the retry action for this request.
    }
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<_AnalyticsData>(
      future: _future,
      builder: (context, snapshot) {
        if (snapshot.connectionState == ConnectionState.waiting && !snapshot.hasData) {
          return const Center(child: CircularProgressIndicator());
        }
        if (snapshot.hasError || !snapshot.hasData) {
          return Center(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Text('Не удалось загрузить аналитику'),
                TextButton(onPressed: _refresh, child: const Text('Повторить')),
              ],
            ),
          );
        }
        final data = snapshot.requireData;
        return LayoutBuilder(
          builder: (context, constraints) {
            final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
            final wide = constraints.maxWidth >= 800 && scale <= 1.4;
            final compact = constraints.maxWidth < 345 || scale > 1.1;
            final staffing = _Staffing(data);
            final highlights = _Highlights(data, compact: compact);
            final statuses = _Statuses(data);
            final modes = _WorkModes(data);
            final upcoming = _UpcomingOrders(data);
            return RefreshIndicator(
              onRefresh: _refresh,
              child: ListView(
                physics: const AlwaysScrollableScrollPhysics(),
                padding: EdgeInsets.fromLTRB(wide ? 24 : 14, 6, wide ? 24 : 14, 24),
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          'Аналитика',
                          style: Theme.of(context).textTheme.titleLarge,
                        ),
                      ),
                      IconButton(
                        tooltip: 'Обновить',
                        onPressed: snapshot.connectionState == ConnectionState.waiting
                            ? null
                            : _refresh,
                        icon: const Icon(Icons.refresh_rounded, color: GpmColors.business),
                      ),
                    ],
                  ),
                  const SizedBox(height: 4),
                  if (wide) ...[
                    IntrinsicHeight(
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Expanded(flex: 2, child: staffing),
                          const SizedBox(width: 14),
                          Expanded(flex: 3, child: highlights),
                        ],
                      ),
                    ),
                    const SizedBox(height: 14),
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Expanded(
                          flex: 2,
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [statuses, const SizedBox(height: 14), modes],
                          ),
                        ),
                        const SizedBox(width: 14),
                        Expanded(flex: 3, child: upcoming),
                      ],
                    ),
                  ] else ...[
                    staffing,
                    const SizedBox(height: 10),
                    highlights,
                    const SizedBox(height: 10),
                    statuses,
                    const SizedBox(height: 10),
                    upcoming,
                    const SizedBox(height: 10),
                    modes,
                  ],
                ],
              ),
            );
          },
        );
      },
    );
  }
}

const _subtle = Color(0xff506575);
const _mintInk = Color(0xff087366);
const _amberInk = Color(0xff935008);
const _panel = BoxDecoration(
  color: GpmColors.surface,
  borderRadius: BorderRadius.all(Radius.circular(16)),
  border: Border.fromBorderSide(BorderSide(color: GpmColors.softLine)),
);

class _Staffing extends StatelessWidget {
  const _Staffing(this.data);
  final _AnalyticsData data;

  @override
  Widget build(BuildContext context) {
    final (:count, :needed, :assigned) = data.openRecruitment;
    if (count == 0) {
      return const DecoratedBox(
        decoration: _panel,
        child: Padding(
          padding: EdgeInsets.all(18),
          child: Row(
            children: [
              GpmLineIcon(GpmGlyph.team, size: 22, color: _mintInk),
              SizedBox(width: 10),
              Expanded(child: Text('Нет заявок на подбор')),
            ],
          ),
        ),
      );
    }
    final remaining = needed - assigned;
    final fraction = assigned / needed;
    // Rounding must not show a full team while a position is still open.
    final percent = (fraction * 100).round().clamp(0, 99);
    final label = '$percent%';
    final noun = pluralRu(count, 'заявка', 'заявки', 'заявок');
    return DecoratedBox(
      decoration: const BoxDecoration(
        borderRadius: BorderRadius.all(Radius.circular(18)),
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [Color(0xff0a514f), Color(0xff08756a)],
        ),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 15),
        child: Row(
          children: [
            Expanded(
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Tooltip(
                    message: 'Сколько мест занято в заявках с открытым набором',
                    child: Text(
                      'Идет набор · $count $noun',
                      style: const TextStyle(color: Color(0xffd0f7ec), fontWeight: FontWeight.w600),
                    ),
                  ),
                  const SizedBox(height: 3),
                  Text.rich(
                    TextSpan(
                      text: '$assigned',
                      style: const TextStyle(
                        color: Colors.white,
                        fontSize: 30,
                        fontWeight: FontWeight.w800,
                        height: 1.15,
                      ),
                      children: [
                        TextSpan(
                          text: ' из $needed',
                          style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w600),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 10),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
                    decoration: BoxDecoration(
                      color: GpmColors.yellowSoft,
                      borderRadius: BorderRadius.circular(9),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const GpmLineIcon(
                          GpmGlyph.team,
                          size: 16,
                          color: GpmColors.yellowInk,
                        ),
                        const SizedBox(width: 6),
                        Flexible(
                          child: Text(
                            'Не хватает $remaining',
                            style: const TextStyle(
                              color: GpmColors.yellowInk,
                              fontSize: 12,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(width: 10),
            Semantics(
              label: 'Укомплектованность',
              value: label,
              excludeSemantics: true,
              child: SizedBox.square(
                dimension: 92,
                child: Stack(
                  alignment: Alignment.center,
                  children: [
                    Positioned.fill(
                      child: CircularProgressIndicator(
                        value: fraction,
                        color: const Color(0xff87f1cc),
                        backgroundColor: const Color(0x33ffffff),
                        strokeWidth: 8,
                        strokeCap: StrokeCap.round,
                        strokeAlign: -1,
                      ),
                    ),
                    SizedBox(
                      width: 65,
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Text(
                          label,
                          style: const TextStyle(
                            fontSize: 21,
                            fontWeight: FontWeight.w800,
                            color: Colors.white,
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _Highlights extends StatelessWidget {
  const _Highlights(this.data, {required this.compact});
  final _AnalyticsData data;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    Widget item(Widget icon, String label, String value, Color tint) {
      final badge = Container(
        width: 34,
        height: 34,
        alignment: Alignment.center,
        decoration: BoxDecoration(color: tint, borderRadius: BorderRadius.circular(11)),
        child: icon,
      );
      final name = Text(
        label,
        style: const TextStyle(color: _subtle, fontSize: 12, fontWeight: FontWeight.w500),
      );
      final number = Text(
        value,
        style: const TextStyle(
          fontSize: 19,
          height: 1.24,
          fontWeight: FontWeight.w800,
          color: GpmColors.graphite,
        ),
      );
      return Expanded(
        child: Container(
          decoration: _panel,
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 11),
          alignment: Alignment.centerLeft,
          child: compact
              ? Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Row(children: [badge, const SizedBox(width: 7), Expanded(child: number)]),
                    const SizedBox(height: 6),
                    name,
                  ],
                )
              : Row(
                  children: [
                    badge,
                    const SizedBox(width: 9),
                    Expanded(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [number, const SizedBox(height: 2), name],
                      ),
                    ),
                  ],
                ),
        ),
      );
    }

    final rate = data.averageRate;
    final waiting = data.pendingApplications > 0;
    return Column(
      mainAxisSize: MainAxisSize.min,
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        IntrinsicHeight(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              item(
                const GpmLineIcon(GpmGlyph.orders, color: Color(0xff3168a6), size: 20),
                'Всего заказов', '${data.totalOrders}', const Color(0xffe6f1ff),
              ),
              const SizedBox(width: 10),
              item(
                const Tooltip(
                  message: 'Среднее по всем указанным ставкам за час и за смену',
                  child: Icon(Icons.currency_ruble_rounded, size: 19, color: _mintInk),
                ),
                'Средняя ставка', rate == 0 ? '—' : '$rate ₽', GpmColors.mint,
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),
        IntrinsicHeight(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              item(
                const GpmLineIcon(GpmGlyph.messages, size: 20, color: Color(0xff6653aa)),
                'Отклики', '${data.totalApplications}', const Color(0xffefebff),
              ),
              const SizedBox(width: 10),
              item(
                Icon(Icons.schedule_rounded, size: 20, color: waiting ? _amberInk : _subtle),
                'Ждут решения', '${data.pendingApplications}',
                waiting ? const Color(0xffffefcf) : GpmColors.page,
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class _Section extends StatelessWidget {
  const _Section(this.title, this.child);
  final String title;
  final Widget child;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(15),
    decoration: _panel,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(title, style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 12),
        child,
      ],
    ),
  );
}

class _Statuses extends StatelessWidget {
  const _Statuses(this.data);
  final _AnalyticsData data;

  @override
  Widget build(BuildContext context) {
    final counts = data.statusCounts.entries.toList()
      ..sort((a, b) => b.value.compareTo(a.value));
    return _Section('Статусы заказов', _Breakdown([
      for (final entry in counts)
        (orderStatusText(entry.key), entry.value, orderStatusColor(entry.key)),
    ]));
  }
}

class _WorkModes extends StatelessWidget {
  const _WorkModes(this.data);
  final _AnalyticsData data;

  @override
  Widget build(BuildContext context) {
    final hourly = data.rateOrders;
    final shifts = data.shiftOrders;
    final other = data.totalOrders - hourly - shifts;
    return _Section('Формат работ', _Breakdown([
      if (hourly > 0) ('Почасовая ставка', hourly, _mintInk),
      if (shifts > 0) ('За смену', shifts, const Color(0xff8671cd)),
      if (other > 0) ('Не указан', other, GpmColors.muted),
    ]));
  }
}

class _Breakdown extends StatelessWidget {
  const _Breakdown(this.items);
  final List<(String, int, Color)> items;

  @override
  Widget build(BuildContext context) {
    final total = items.fold<int>(0, (sum, item) => sum + item.$2);
    if (total == 0) return const Text('Заказов пока нет');
    return Column(
      children: [
        ClipRRect(
          borderRadius: BorderRadius.circular(6),
          child: Row(
            children: [
              for (final (_, count, color) in items)
                Expanded(flex: count, child: Container(height: 9, color: color)),
            ],
          ),
        ),
        for (final (label, count, color) in items)
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: MergeSemantics(
              child: Row(
                children: [
                  Container(
                    width: 9,
                    height: 9,
                    decoration: BoxDecoration(color: color, shape: BoxShape.circle),
                  ),
                  const SizedBox(width: 8),
                  Expanded(child: Text(label, style: const TextStyle(fontSize: 13))),
                  const SizedBox(width: 6),
                  Text('$count', style: const TextStyle(fontWeight: FontWeight.w700)),
                  Container(
                    width: MediaQuery.textScalerOf(context).scale(52),
                    alignment: Alignment.centerRight,
                    child: Text(
                      '${(100 * count / total).round()}%',
                      style: const TextStyle(fontSize: 12, color: _subtle),
                    ),
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

class _UpcomingOrders extends StatelessWidget {
  const _UpcomingOrders(this.data);
  final _AnalyticsData data;

  @override
  Widget build(BuildContext context) {
    final orders = data.upcomingOrders.take(5);
    return _Section(
      'Ближайшие заявки',
      orders.isEmpty
          ? const Text('Ближайших заявок нет')
          : Column(
              children: [
                for (final (index, order) in orders.indexed) ...[
                  if (index > 0) const Divider(height: 22, color: GpmColors.softLine),
                  _UpcomingItem(order),
                ],
              ],
            ),
    );
  }
}

class _UpcomingItem extends StatelessWidget {
  const _UpcomingItem(this.order);
  final Map<String, dynamic> order;

  @override
  Widget build(BuildContext context) {
    final status = order['status'];
    final details = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          order['title']?.toString() ?? 'Заказ',
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 3),
        Text(
          formatOrderSchedule(order['scheduled_at']),
          style: const TextStyle(color: _subtle, fontSize: 12),
        ),
      ],
    );
    final badge = Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(10),
        color: orderStatusColor(status).withValues(alpha: 0.12),
      ),
      child: Text(
        orderStatusText(status),
        style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
      ),
    );
    return LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth < MediaQuery.textScalerOf(context).scale(282)) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              details,
              const SizedBox(height: 6),
              Align(alignment: Alignment.centerLeft, child: badge),
            ],
          );
        }
        return Row(
          children: [
            if (constraints.maxWidth >= 500) ...[
              const Icon(Icons.calendar_today_outlined, size: 19, color: _mintInk),
              const SizedBox(width: 12),
            ],
            Expanded(child: details),
            const SizedBox(width: 8),
            badge,
          ],
        );
      },
    );
  }
}

class _AnalyticsData {
  final List<Map<String, dynamic>> orders;
  final int totalApplications;
  final int pendingApplications;

  const _AnalyticsData({
    required this.orders,
    required this.totalApplications,
    required this.pendingApplications,
  });

  int get totalOrders => orders.length;

  int get rateOrders =>
      orders.where((order) => order['work_mode'] == 'rate').length;

  int get shiftOrders =>
      orders.where((order) => order['work_mode'] == 'shift').length;

  // Count places per order. A full team cannot offset vacancies elsewhere.
  ({int count, int needed, int assigned}) get openRecruitment {
    var count = 0;
    var needed = 0;
    var assigned = 0;
    final now = DateTime.now();
    for (final order in orders) {
      if (order['status'] != 'PROCESSED' ||
          order['moderation_parent_id'] != null ||
          order['recruitment_closed_at'] != null) {
        continue;
      }
      final places = _readInt(order['workers_count']);
      if (places <= 0) continue;
      final start = DateTime.tryParse(order['scheduled_at']?.toString() ?? '');
      final hours = _readInt(order['hours']);
      if (start != null &&
          hours > 0 &&
          !start.add(Duration(hours: hours)).isAfter(now)) {
        continue;
      }
      final ids = order['assigned_worker_ids'];
      final taken = ids is List
          ? ids.nonNulls
                .map((id) => id.toString().trim())
                .where((id) => id.isNotEmpty)
                .toSet()
                .length
          : _readInt(order['assigned_count']);
      if (taken < 0 || taken >= places) continue;
      count++;
      needed += places;
      assigned += taken;
    }
    return (count: count, needed: needed, assigned: assigned);
  }

  int get averageRate {
    final rates = orders
        .map((order) => _readInt(order['price_per_hour']))
        .where((value) => value > 0)
        .toList();
    if (rates.isEmpty) return 0;
    return (rates.reduce((a, b) => a + b) / rates.length).round();
  }

  Map<String, int> get statusCounts {
    final result = <String, int>{};
    for (final order in orders) {
      final status = order['status']?.toString() ?? 'UNKNOWN';
      result[status] = (result[status] ?? 0) + 1;
    }
    return result;
  }

  List<Map<String, dynamic>> get upcomingOrders {
    final now = DateTime.now();
    final list = orders.where((order) {
      final status = order['status']?.toString();
      if (status == 'CONVERTED' || status == 'JUNK') return false;
      final scheduledAt = DateTime.tryParse(
        order['scheduled_at']?.toString() ?? '',
      )?.toLocal();
      return scheduledAt != null && scheduledAt.isAfter(now);
    }).toList();
    list.sort(
      (a, b) => (a['scheduled_at'] ?? '').toString().compareTo(
        (b['scheduled_at'] ?? '').toString(),
      ),
    );
    return list;
  }
}

int _readInt(dynamic value) {
  if (value is int) return value;
  if (value is num) return value.round();
  return int.tryParse(value?.toString() ?? '') ?? 0;
}
