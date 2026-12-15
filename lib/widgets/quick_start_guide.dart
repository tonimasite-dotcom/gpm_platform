import 'package:flutter/material.dart';

import 'gpm_surface.dart';

class QuickStartGuide extends StatelessWidget {
  const QuickStartGuide({super.key, required this.steps});

  final List<String> steps;

  @override
  Widget build(BuildContext context) {
    return GpmSurface(
      child: ExpansionTile(
        leading: const Icon(Icons.help_outline),
        title: const Text('Как начать работу'),
        shape: const Border(),
        collapsedShape: const Border(),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 4),
        children: [
          for (final (index, step) in steps.indexed)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('${index + 1}.'),
                  const SizedBox(width: 8),
                  Expanded(child: Text(step)),
                ],
              ),
            ),
        ],
      ),
    );
  }
}
