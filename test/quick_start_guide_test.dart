import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/widgets/quick_start_guide.dart';

void main() {
  testWidgets('guide is readable at 320 pixels with twice the text size', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 480);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    const instruction =
        'Откройте заявку и проверьте условия работы. Нажмите «Откликнуться».';
    await tester.pumpWidget(
      MaterialApp(
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(2)),
          child: child!,
        ),
        home: const Scaffold(
          body: SingleChildScrollView(
            padding: EdgeInsets.all(16),
            child: QuickStartGuide(
              initiallyExpanded: true,
              actions: [
                GuideAction(
                  icon: Icons.work_outline,
                  title: 'Найти заявку',
                  preview: 'Работа и отклики',
                  instruction: instruction,
                ),
                GuideAction(
                  icon: Icons.schedule,
                  title: 'Отметить смену',
                  preview: 'Приход, уход, оплата',
                  instruction: 'Проверьте время в табеле заявки.',
                ),
              ],
            ),
          ),
        ),
      ),
    );
    expect(tester.takeException(), isNull);
    final first = find.text('Найти заявку');
    final second = find.text('Отметить смену');
    expect(first, findsOneWidget);
    expect(second, findsOneWidget);
    expect(tester.getTopLeft(first).dx, tester.getTopLeft(second).dx);
    await tester.ensureVisible(first);
    await tester.tap(first);
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsOneWidget);
    expect(find.text(instruction), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.tap(find.text('Понятно'));
    await tester.pumpAndSettle();
    final header = find.text('Как начать работу');
    await tester.ensureVisible(header);
    await tester.tap(header);
    await tester.pumpAndSettle();
    expect(first, findsNothing);
    expect(tester.takeException(), isNull);
  });
}
