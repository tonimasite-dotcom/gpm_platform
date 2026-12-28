import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/utils/order_display.dart';

void main() {
  test('rate uses only stored rates and never derives them from budgets', () {
    expect(
      workerRateText({
        'individual_price': 4400,
        'workers_count': 2,
        'hours': 1,
        'min_time': 4,
      }),
      'Ставка не указана',
    );
    expect(
      workerRateText({
        'legal_price': 10000,
        'workers_count': 2,
        'hours': 8,
        'work_mode': 'shift',
      }),
      'Ставка не указана',
    );
    expect(
      workerRateText({'legal_price': 1000, 'workers_count': 1, 'hours': 3}),
      'Ставка не указана',
    );
    expect(workerRateText({'individual_price': 4400}), 'Ставка не указана');
    expect(workerRateText({}), 'Ставка не указана');
    expect(
      workerRateText({
        'price_per_hour': 700,
        'individual_price': 4400,
        'hours': 4,
      }),
      'Ставка: 700 ₽/ч',
    );
  });

  test(
    'shift payment is shown once per performer without multiplying hours',
    () {
      expect(
        workerPaymentLines({
          'work_mode': 'shift',
          'price_per_hour': 5000,
          'hours': 8,
          'min_time': 4,
          'workers_count': 2,
        }),
        ['Ставка: 5000 ₽/смена', 'Предполагаемый заработок: 5000 ₽'],
      );
      expect(
        workerPaymentLines({
          'work_mode': 'rate',
          'price_per_hour': 700,
          'hours': 8,
          'min_time': 4,
        }),
        contains('Предполагаемый заработок: 5600 ₽'),
      );
    },
  );

  test('completed orders never show the planned amount as an accrual', () {
    final order = {'status': 'CONVERTED', 'price_per_hour': 650, 'hours': 4};
    expect(workerPaymentLines(order), contains('Начисление уточняется'));
    expect(workerPaymentLines({...order, 'worker_accrual': 0}), contains('Начислено: 0 ₽'));
    expect(
      workerPaymentLines({...order, 'worker_accrual': 2600}),
      contains('Начислено: 2 600 ₽'),
    );
  });

  group('orderStatusText', () {
    test('maps every backend status code to a Russian label', () {
      expect(orderStatusText('NEW'), 'На модерации');
      expect(orderStatusText('PROCESSED'), 'Одобрен');
      expect(orderStatusText('IN_PROCESS'), 'В работе');
      expect(orderStatusText('DONE_PENDING'), 'На подтверждении');
      expect(orderStatusText('CONVERTED'), 'Завершен');
      expect(orderStatusText('JUNK'), 'Отклонен');
    });

    test('never leaks a raw code for unknown or null input', () {
      expect(orderStatusText(null), 'Неизвестно');
      expect(orderStatusText('SOMETHING_ELSE'), 'Неизвестно');
    });
  });

  test('orderStatusColor returns a stable colour per status', () {
    expect(orderStatusColor('IN_PROCESS'), Colors.green);
    expect(orderStatusColor('JUNK'), Colors.red);
    expect(orderStatusColor(null), Colors.grey);
  });

  group('formatOrderSchedule', () {
    test('renders local date and time with the year', () {
      final iso = DateTime(2026, 9, 8, 14, 30).toIso8601String();
      expect(formatOrderSchedule(iso), '08.09.2026 14:30');
    });

    test('handles missing and unparseable values', () {
      expect(formatOrderSchedule(null), 'Дата не указана');
      expect(formatOrderSchedule(''), 'Дата не указана');
      expect(formatOrderSchedule('not-a-date'), 'not-a-date');
    });
  });

  group('formatOrderPublishedAt', () {
    test('renders the server publication timestamp in local time', () {
      final iso = DateTime(2026, 10, 1, 17, 5).toIso8601String();
      expect(formatOrderPublishedAt(iso), '01.10.2026 17:05');
    });

    test('hides missing or invalid publication timestamps', () {
      expect(formatOrderPublishedAt(null), isNull);
      expect(formatOrderPublishedAt(''), isNull);
      expect(formatOrderPublishedAt('not-a-date'), isNull);
    });
  });

  testWidgets('publication marker shows the formatted timestamp', (
    tester,
  ) async {
    final iso = DateTime(2026, 10, 1, 17, 5).toIso8601String();

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: OrderPublishedAtMarker(createdAt: iso)),
      ),
    );

    expect(find.text('Опубликовано 01.10.2026 17:05'), findsOneWidget);
    expect(find.byIcon(Icons.schedule_rounded), findsOneWidget);
  });

  testWidgets('last edit marker is separate, wraps, and hides missing dates', (
    tester,
  ) async {
    final publication = DateTime(2026, 12, 17, 10, 0).toIso8601String();
    final edit = DateTime(2026, 12, 21, 13, 30).toIso8601String();

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 180,
            child: OrderPublishedAtMarker(createdAt: publication, changedAt: edit),
          ),
        ),
      ),
    );
    expect(find.text('Опубликовано 17.12.2026 10:00'), findsOneWidget);
    expect(find.text('Изменена 21.12.2026 13:30'), findsOneWidget);
    expect(find.byIcon(Icons.edit_outlined), findsOneWidget);
    expect(tester.takeException(), isNull);

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: OrderPublishedAtMarker(createdAt: publication, changedAt: 'invalid'),
        ),
      ),
    );
    expect(find.text('Опубликовано 17.12.2026 10:00'), findsOneWidget);
    expect(find.textContaining('Изменена'), findsNothing);
    expect(find.byIcon(Icons.edit_outlined), findsNothing);
  });

  group('hoursText', () {
    test('picks the correct Russian plural form', () {
      expect(hoursText(1), '1 час');
      expect(hoursText(2), '2 часа');
      expect(hoursText(4), '4 часа');
      expect(hoursText(5), '5 часов');
      expect(hoursText(11), '11 часов');
      expect(hoursText(21), '21 час');
      expect(hoursText(0), '0 часов');
    });

    test('accepts string input and rejects non-numbers', () {
      expect(hoursText('3'), '3 часа');
      expect(hoursText(null), '');
      expect(hoursText('abc'), '');
    });
  });
}
