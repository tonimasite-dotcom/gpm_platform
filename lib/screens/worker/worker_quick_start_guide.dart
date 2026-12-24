import 'package:flutter/material.dart';

import '../../widgets/quick_start_guide.dart';

class WorkerQuickStartGuide extends StatelessWidget {
  const WorkerQuickStartGuide({super.key, this.initiallyExpanded = false});

  final bool initiallyExpanded;

  @override
  Widget build(BuildContext context) {
    return QuickStartGuide(
      initiallyExpanded: initiallyExpanded,
      actions: const [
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
      ],
    );
  }
}
