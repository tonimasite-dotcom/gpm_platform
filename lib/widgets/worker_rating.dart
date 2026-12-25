import 'package:flutter/material.dart';

import '../utils/order_reviews.dart';

export '../utils/order_reviews.dart' show workerResultLabels, workerResultDeltas;

String workerRatingSummary(Map<String, dynamic> worker) =>
    'Рейтинг: ${worker['rating'] ?? 0} · '
    'Успешно: ${worker['success_requests'] ?? 0} · '
    'Не справился: ${worker['fail_requests'] ?? 0}';

String workerResultEffect(String result) {
  final delta = workerResultDeltas[result]!;
  final points = '${delta > 0 ? '+' : ''}$delta';
  final counter = switch (result) {
    'success' || 'excellent' => 'Успешно: +1.',
    'fail' => 'Не справился: +1.',
    _ => 'Счетчики успешных заказов и срывов не меняются.',
  };
  return 'Рейтинг: $points. $counter';
}

class WorkerRatingRules extends StatelessWidget {
  const WorkerRatingRules({super.key});

  @override
  Widget build(BuildContext context) => const ExpansionTile(
    tilePadding: EdgeInsets.zero,
    dense: true,
    minTileHeight: 48,
    title: Text(
      'Как считается рейтинг',
      style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
    ),
    shape: Border(),
    collapsedShape: Border(),
    children: [
      Padding(
        padding: EdgeInsets.only(bottom: 12),
        child: Text(
          'Рейтинг начинается с 0 и складывается из оценок за заявки. '
          'Он может быть отрицательным.\n'
          'Справился хорошо: +2. Справился: +1. '
          'С нареканиями: −1. Не справился: −2.\n'
          'Положительная оценка добавляет один успешный заказ; '
          '«Не справился» учитывается отдельно и не означает автоматически неявку.\n'
          'Сначала логист выставляет оценки, затем работу можно принять. '
          'В своей заявке без логиста оценки выставляет клиент. '
          'Начисления становятся доступны после отдельной приемки. '
          'Отмена, опоздание и неявка не списывают баллы автоматически.\n'
          'Отрицательная оценка требует причины. Исправление и аннулирование '
          'сохраняют предыдущие записи. Рабочий может направить обращение.\n'
          'Общий рейтинг доступен клиенту. История обращений доступна '
          'исполнителю и ответственному логисту.',
        ),
      ),
    ],
  );
}

String workerRatingResultLabel(Object? result) => result == 'void'
    ? 'Оценка аннулирована'
    : workerResultLabels[result] ?? 'Оценка сохранена';

class WorkerVerificationBadges extends StatelessWidget {
  const WorkerVerificationBadges({super.key, required this.worker});

  final Map<String, dynamic> worker;

  @override
  Widget build(BuildContext context) {
    final passport = worker['passport_verified'] == true;
    final selfEmployed = worker['self_employed_verified'] == true;
    if (!passport && !selfEmployed) return const SizedBox.shrink();

    return Wrap(
      spacing: 6,
      runSpacing: 4,
      children: [
        if (passport)
          const Chip(
            visualDensity: VisualDensity.compact,
            label: Text('Паспорт подтвержден'),
          ),
        if (selfEmployed)
          const Chip(
            visualDensity: VisualDensity.compact,
            label: Text('Самозанятый'),
          ),
      ],
    );
  }
}

class WorkerPublicRating extends StatelessWidget {
  const WorkerPublicRating({super.key, required this.worker});
  final Map<String, dynamic> worker;

  @override
  Widget build(BuildContext context) {
    final summary = worker['rating_summary'] is Map
        ? Map<String, dynamic>.from(worker['rating_summary'] as Map)
        : <String, dynamic>{};
    if (!worker.containsKey('rating') && !summary.containsKey('rating')) {
      return const Text('Рейтинг пока недоступен');
    }
    final score = summary['rating'] ?? worker['rating'] ?? 0;
    final known = summary.containsKey('review_count');
    final count = summary['review_count'] ?? 0;
    return Text(
      'Рейтинг: $score'
      '${known ? ' · Оценок: $count' : ''}'
      '${summary['positive_percent'] != null ? ' · Положительных: ${summary['positive_percent']}%' : ''}'
      '${summary['has_legacy_balance'] == true ? ' · Есть более ранний баланс; статистика по сохраненным оценкам' : (known && count == 0 ? ' · Оценок пока нет' : '')}',
    );
  }
}
