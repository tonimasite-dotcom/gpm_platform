import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/help/display_preferences.dart';
import 'package:gpm_platform/widgets/display_settings.dart';

void main() {
  testWidgets('text scale applies without losing system accessibility scale', (
    tester,
  ) async {
    final preferences = DisplayPreferences(
      initialScale: 100,
      persist: false,
    );
    addTearDown(preferences.dispose);
    final textKey = GlobalKey();
    await tester.pumpWidget(
      MaterialApp(
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(1.5)),
          child: DisplayTextScale(preferences: preferences, child: child!),
        ),
        home: Scaffold(
          body: ListView(
            children: [
              DisplaySettings(preferences: preferences),
              Text('Пример', key: textKey),
            ],
          ),
        ),
      ),
    );
    double scale() => MediaQuery.textScalerOf(textKey.currentContext!).scale(20);
    expect(scale(), 30);
    expect(find.text('Масштаб'), findsOneWidget);
    expect(find.text('100%'), findsOneWidget);
    expect(find.byType(ExpansionTile), findsNothing);
    final minus = find.byTooltip('Уменьшить текст');
    final plus = find.byTooltip('Увеличить текст');
    expect(tester.getCenter(minus).dx, lessThan(tester.getCenter(find.text('100%')).dx));
    expect(tester.getCenter(plus).dx, greaterThan(tester.getCenter(find.text('100%')).dx));
    for (final step in [110, 120, 120, 110, 100, 90, 80, 80, 90, 100]) {
      final goUp = step > preferences.scale || step == 120;
      await tester.tap(goUp ? plus : minus);
      await tester.pumpAndSettle();
      expect(find.text('$step%'), findsOneWidget);
      expect(scale(), closeTo(30 * step / 100, 0.001));
    }
    final restored = DisplayPreferences(initialScale: 80, persist: false);
    addTearDown(restored.dispose);
    expect(restored.scale, 80);
    restored.setScale(70);
    expect(restored.scale, 80);
    preferences.setScale(500);
    expect(preferences.scale, 100);
    expect(tester.takeException(), isNull);
  });
}
