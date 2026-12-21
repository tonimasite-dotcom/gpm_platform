import 'dart:ui' show PointerDeviceKind;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/help/help_topics.dart';
import 'package:gpm_platform/widgets/context_help.dart';

Widget _host({double textScale = 1}) => MaterialApp(
  builder: (context, child) => MediaQuery(
    data: MediaQuery.of(context).copyWith(
      textScaler: TextScaler.linear(textScale),
    ),
    child: child!,
  ),
  home: const Scaffold(
    body: Center(child: ContextHelpButton(topic: HelpTopics.passport)),
  ),
);

void main() {
  testWidgets('mouse hover shows the contextual preview', (tester) async {
    await tester.pumpWidget(_host());

    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: Offset.zero);
    await mouse.moveTo(
      tester.getCenter(find.byType(ContextHelpButton)),
    );
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();

    expect(
      find.text(HelpTopics.passport.preview, findRichText: true),
      findsOneWidget,
    );
    expect(find.byType(AlertDialog), findsNothing);
    await mouse.removePointer();
    await tester.pumpAndSettle();
  });

  testWidgets('tap opens readable instructions at 320 px with large text', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 480);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(_host(textScale: 2));

    await tester.tap(find.byType(ContextHelpButton));
    await tester.pumpAndSettle();
    expect(find.text(HelpTopics.passport.title), findsOneWidget);
    expect(find.text('Главное'), findsOneWidget);
    expect(find.text(HelpTopics.passport.preview), findsOneWidget);
    expect(find.textContaining('основного разворота целиком'), findsOneWidget);
    expect(tester.takeException(), isNull);

    await tester.tap(find.text('Понятно'));
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
  });

  testWidgets('keyboard focus opens and dismisses the help', (tester) async {
    final semantics = tester.ensureSemantics();
    try {
      await tester.pumpWidget(_host());
      expect(
        find.bySemanticsLabel('Справка. Проверка паспорта'),
        findsOneWidget,
      );
    } finally {
      semantics.dispose();
    }

    await tester.sendKeyEvent(LogicalKeyboardKey.tab);
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsOneWidget);

    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
  });
}
