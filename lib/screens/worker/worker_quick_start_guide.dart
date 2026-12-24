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
      title: 'Заполнить профиль',
      preview: 'ФИО, телефон, города',
      instruction:
          'Заполните основные данные, выберите города работы '
          'и нажмите «Сохранить профиль».',
    ),
    GuideAction(
      icon: Icons.assignment_outlined,
      title: 'Проверить документы',
      preview: 'Паспорт и ИНН',
      instruction:
          'Приложите фото основного разворота паспорта и отправьте '
          'его на проверку. Для проверки самозанятости (НПД) '
          'отправьте ИНН. Оба статуса появятся в профиле.',
    ),
    GuideAction(
      icon: Icons.work_outline,
      title: 'Найти заявку',
      preview: 'Работа и отклики',
      instruction:
          'В разделе «Заявки» откройте подходящую заявку и нажмите '
          '«Откликнуться на заказ». После назначения откройте '
          'чат заявки, чтобы связаться с ее участниками.',
    ),
    GuideAction(
      icon: Icons.schedule,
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
    final guide = WorkerOrderShortcut(
      title: 'Как начать работу',
      icon: Icons.map_outlined,
      onTap: () => _openGuide(context),
    );
    final promo = WorkerReferralPromoCard(
      onTap: () => showWorkerReferralPromo(context),
    );
    return LayoutBuilder(
      builder: (context, constraints) {
        final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
        if (constraints.maxWidth < 292 * scale) {
          return Column(children: [guide, const SizedBox(height: 6), promo]);
        }
        return Row(
          children: [
            Expanded(child: guide),
            const SizedBox(width: 8),
            Expanded(child: promo),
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
