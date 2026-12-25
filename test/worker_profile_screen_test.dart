import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/help/help_topics.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/worker/worker_profile_screen.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';
import 'package:gpm_platform/widgets/context_help.dart';
import 'package:gpm_platform/widgets/passport_photo_guide.dart';

void main() {
  testWidgets('worker profile exposes editable data and moderation actions', (
    tester,
  ) async {
    dotenv.loadFromString(envString: 'GPM_APP_MODE=demo\n');
    app.gpmApi = GpmApiService();

    await tester.pumpWidget(
      MaterialApp(
        theme: buildGpmTheme(),
        home: const Scaffold(body: WorkerProfileScreen()),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Кабинет исполнителя'), findsNothing);
    expect(find.widgetWithText(TextFormField, 'ФИО'), findsOneWidget);
    expect(find.text('Email'), findsNothing);
    expect(find.text('Тип занятости'), findsNothing);
    expect(find.text('Подрядчик'), findsNothing);
    expect(find.text('Штатный исполнитель'), findsNothing);
    expect(find.widgetWithText(TextFormField, 'Квартира'), findsOneWidget);
    expect(find.text('Кв./офис'), findsNothing);
    expect(find.text('Такелажные ремни'), findsOneWidget);
    expect(find.text('Свои инструменты'), findsOneWidget);
    expect(find.text('Отправить паспорт на проверку'), findsOneWidget);
    expect(find.text('Отправить заявку на подтверждение'), findsOneWidget);
    expect(find.text('Dev действия'), findsNothing);

    expect(find.text('Как начать работу'), findsOneWidget);
    expect(find.text('Заполнить профиль'), findsOneWidget);
    expect(find.byType(ContextHelpButton), findsNWidgets(2));
    Future<void> readNext() async {
      final next = find.text('Далее');
      await tester.ensureVisible(next);
      await tester.tap(next);
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.byType(AlertDialog), findsNothing);
    }

    expect(find.textContaining('города работы через запятую'), findsOneWidget);
    await readNext();
    expect(find.text('Проверить документы'), findsOneWidget);
    expect(find.textContaining('основного разворота паспорта'), findsOneWidget);
    expect(find.textContaining('самозанятости (НПД)'), findsOneWidget);
    await readNext();
    expect(find.text('Найти заявку'), findsOneWidget);
    expect(find.textContaining('чат заявки'), findsOneWidget);
    expect(find.textContaining('Отклик на рассмотрении'), findsOneWidget);
    await readNext();
    expect(find.text('Отметить смену'), findsOneWidget);
    expect(find.textContaining('Финансах'), findsOneWidget);
    expect(find.text('Готово').hitTestable(), findsOneWidget);
    await tester.tap(find.text('Готово'));
    await tester.pumpAndSettle();
    expect(find.text('Отметить смену'), findsNothing);
    expect(find.text('Как начать работу'), findsOneWidget);

    final passportHelp = find.byWidgetPredicate(
      (widget) =>
          widget is ContextHelpButton && widget.topic == HelpTopics.passport,
    );
    await tester.ensureVisible(passportHelp);
    await tester.pumpAndSettle();
    await tester.tap(passportHelp);
    await tester.pumpAndSettle();
    expect(find.textContaining('основного разворота целиком'), findsOneWidget);
    expect(find.byType(PassportPhotoGuide), findsOneWidget);
  });
}
