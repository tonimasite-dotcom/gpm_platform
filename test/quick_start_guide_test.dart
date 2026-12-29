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
                GuideStep(
                  picture: GuidePicture.orders,
                  title: 'Найти заявку',
                  instruction: instruction,
                ),
                GuideStep(
                  picture: GuidePicture.clock,
                  title: 'Отметить смену',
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
    expect(second, findsNothing);
    expect(find.text(instruction), findsOneWidget);
    final header = find.text('Как начать работу');
    final back = find.byTooltip('Предыдущий шаг');
    expect(
      tester.widget<FilledButton>(find.descendant(
        of: back,
        matching: find.byType(FilledButton),
      )).onPressed,
      isNull,
    );
    Future<void> tap(Finder target) async {
      await tester.ensureVisible(target);
      await tester.pumpAndSettle();
      await tester.tap(target);
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    }

    await tap(find.text('Далее'));
    expect(first, findsNothing);
    expect(second, findsOneWidget);
    await tap(header);
    expect(second, findsNothing);
    await tap(header);
    expect(second, findsOneWidget);
    await tap(back);
    expect(first, findsOneWidget);
    await tap(find.text('Далее'));
    await tap(find.text('Готово'));
    expect(second, findsNothing);
    await tap(header);
    expect(first, findsOneWidget);
  });
}
