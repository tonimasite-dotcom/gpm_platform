import 'package:flutter/material.dart';

import '../theme/gpm_theme.dart';

/// Shared presentation for the guide tiles and contextual question-mark help.
class InstructionDialog extends StatelessWidget {
  const InstructionDialog({
    super.key,
    required this.title,
    required this.preview,
    required this.paragraphs,
    this.illustration,
  });

  final String title;
  final String preview;
  final List<String> paragraphs;
  final Widget? illustration;

  @override
  Widget build(BuildContext context) {
    final paragraphStyle = Theme.of(context).textTheme.bodyMedium?.copyWith(
      height: 1.45,
    );
    return AlertDialog(
      title: Text(title),
      scrollable: true,
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: GpmColors.businessSoft,
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: GpmColors.mint),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Главное',
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    color: GpmColors.business,
                  ),
                ),
                const SizedBox(height: 6),
                Text(preview, style: paragraphStyle),
              ],
            ),
          ),
          const SizedBox(height: 16),
          if (illustration != null) ...[
            illustration!,
            const SizedBox(height: 16),
          ],
          for (final (index, paragraph) in paragraphs.indexed)
            Padding(
              padding: EdgeInsets.only(top: index == 0 ? 0 : 12),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const ExcludeSemantics(
                    child: Icon(
                      Icons.check_circle_outline,
                      color: GpmColors.business,
                      size: 20,
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(child: Text(paragraph, style: paragraphStyle)),
                ],
              ),
            ),
        ],
      ),
      actions: [
        FilledButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Понятно'),
        ),
      ],
    );
  }
}
