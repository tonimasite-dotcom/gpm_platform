import 'package:flutter/material.dart';

import '../../widgets/quick_start_guide.dart';
import 'worker_order_shortcut.dart';
import 'worker_referral_promo.dart';

class WorkerQuickStartGuide extends StatelessWidget {
  const WorkerQuickStartGuide({super.key, this.initiallyExpanded = false});

  final bool initiallyExpanded;

  static const actions = [
    GuideAction(
      icon: Icons.person_outline,
      picture: GuidePicture.profile,
      summary:
          'Проверьте ФИО, дату рождения и телефон. Укажите города работы через запятую. '
          'В «Оснащении» отметьте ремни и инструменты. Нажмите «Сохранить профиль».',
      title: 'Заполнить профиль',
      preview: 'ФИО, телефон, города',
      instruction:
          'Проверьте ФИО, дату рождения и рабочий телефон. '
          'Перечислите города работы через запятую. В «Оснащении» '
          'отметьте ремни и инструменты. Нажмите «Сохранить профиль». '
          'Паспорт и ИНН отправляются отдельно в блоке «Проверки».',
    ),
    GuideAction(
      icon: Icons.assignment_outlined,
      picture: GuidePicture.documents,
      summary:
          'В разделе «Проверки» отправьте фото основного разворота паспорта. '
          'Для проверки самозанятости (НПД) отдельно отправьте ИНН. '
          'Оба статуса появятся в профиле.',
      title: 'Проверить документы',
      preview: 'Паспорт и ИНН',
      instruction:
          'Приложите фото основного разворота паспорта и отправьте '
          'его на проверку. Для проверки самозанятости (НПД) '
          'отправьте ИНН. Оба статуса появятся в профиле.',
    ),
    GuideAction(
      icon: Icons.work_outline,
      picture: GuidePicture.orders,
      summary:
          'В «Доступных» проверьте условия и нажмите «Откликнуться на заказ». '
          'Статус «Отклик на рассмотрении» появится в «Моих». '
          'После назначения подтвердите выход и откройте чат заявки.',
      title: 'Найти заявку',
      preview: 'Работа и отклики',
      instruction:
          'В «Доступных» проверьте время, адрес и условия. Если список '
          'пуст, выберите «Все». Нажмите «Откликнуться на заказ».\n\n'
          'Во вкладке «Мои» статус «Отклик на рассмотрении» сменится '
          'на «Вы назначены», если отклик одобрят. Подтвердите выход '
          'и откройте чат заявки. Завершенные заявки хранятся в «Истории».',
    ),
    GuideAction(
      icon: Icons.schedule,
      picture: GuidePicture.clock,
      summary:
          'Откройте «Учет рабочего времени» в своей заявке. Отметьте приход и уход '
          'по инструкции. После приемки проверьте начисление в «Финансах».',
      title: 'Отметить смену',
      preview: 'Приход, уход, оплата',
      instruction:
          'В назначенной заявке откройте «Учет рабочего времени». '
          'Отметьте приход и уход способом, который показан у заявки. '
          'После приемки проверьте начисление в «Финансах».',
    ),
  ];

  @override
  Widget build(BuildContext context) => QuickStartGuide(
    initiallyExpanded: initiallyExpanded,
    actions: actions,
  );
}

class WorkerOrderShortcuts extends StatelessWidget {
  const WorkerOrderShortcuts({super.key});

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final scale = MediaQuery.textScalerOf(context).scale(13) / 13;
        final width = constraints.maxWidth / scale;
        final stacked = width < 296;
        // Reserve the same artwork size for both cards, even when stacked.
        final compactArt = !stacked && width < 330;
        final guide = WorkerOrderShortcut(
          title: 'Как начать работу',
          compactArt: compactArt,
          onTap: () => _openGuide(context),
        );
        final promo = WorkerReferralPromoCard(
          compactArt: compactArt,
          onTap: () => showWorkerReferralPromo(context),
        );
        if (stacked) {
          return Column(children: [guide, const SizedBox(height: 6), promo]);
        }
        // Give the two-line offer a little more room on narrow phones.
        final narrow = width < 420;
        return Row(
          children: [
            Expanded(flex: narrow ? 44 : 1, child: guide),
            const SizedBox(width: 8),
            Expanded(flex: narrow ? 56 : 1, child: promo),
          ],
        );
      },
    );
  }

  Future<void> _openGuide(BuildContext context) async {
    if (MediaQuery.sizeOf(context).width < 640) {
      await showModalBottomSheet<void>(
        context: context,
        useSafeArea: true,
        isScrollControlled: true,
        showDragHandle: true,
        builder: (_) => const SafeArea(top: false, child: _GuidePanel()),
      );
    } else {
      await showDialog<void>(
        context: context,
        builder: (_) => const Dialog(
          child: SizedBox(width: 720, child: _GuidePanel()),
        ),
      );
    }
  }
}

class _GuidePanel extends StatelessWidget {
  const _GuidePanel();

  @override
  Widget build(BuildContext context) {
    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 20),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  'Как начать работу',
                  style: Theme.of(context).textTheme.titleLarge,
                ),
              ),
              IconButton(
                tooltip: 'Закрыть',
                onPressed: () => Navigator.pop(context),
                icon: const Icon(Icons.close_rounded, size: 20),
              ),
            ],
          ),
          const SizedBox(height: 8),
          const GuideActions(actions: WorkerQuickStartGuide.actions),
        ],
      ),
    );
  }
}
