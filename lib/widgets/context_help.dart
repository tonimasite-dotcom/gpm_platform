import 'package:flutter/material.dart';

import '../help/help_topics.dart';
import '../theme/gpm_theme.dart';

class ContextHelpButton extends StatelessWidget {
  const ContextHelpButton({super.key, required this.topic});

  final HelpTopic topic;

  void _openHelp(BuildContext context) {
    Tooltip.dismissAllToolTips();
    showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(topic.title),
        scrollable: true,
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            for (final (index, paragraph) in topic.paragraphs.indexed)
              Padding(
                padding: EdgeInsets.only(top: index == 0 ? 0 : 12),
                child: Text(paragraph),
              ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: const Text('Понятно'),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Справка. ${topic.title}',
      child: Tooltip(
        message: topic.preview,
        triggerMode: TooltipTriggerMode.manual,
        excludeFromSemantics: true,
        waitDuration: const Duration(milliseconds: 350),
        constraints: const BoxConstraints(maxWidth: 300),
        margin: const EdgeInsets.symmetric(horizontal: 8),
        child: IconButton(
          onPressed: () => _openHelp(context),
          icon: const Icon(Icons.help_outline_rounded, size: 20),
          color: GpmColors.graphite,
        ),
      ),
    );
  }
}

class HelpLabel extends StatelessWidget {
  const HelpLabel({super.key, required this.label, required this.topic});

  final Widget label;
  final HelpTopic topic;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Flexible(child: label),
        const SizedBox(width: 4),
        ContextHelpButton(topic: topic),
      ],
    );
  }
}
