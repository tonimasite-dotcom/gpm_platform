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
    await tester.tap(find.text('Настройки отображения'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ChoiceChip, '120%'));
    await tester.pumpAndSettle();
    expect(scale(), closeTo(36, 0.001));
    await tester.tap(find.widgetWithText(ChoiceChip, '100%'));
    await tester.pumpAndSettle();
    expect(scale(), 30);
    preferences.setScale(500);
    expect(preferences.scale, 100);
    expect(tester.takeException(), isNull);
  });
}
