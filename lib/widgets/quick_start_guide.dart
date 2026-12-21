import 'package:flutter/material.dart';

import '../theme/gpm_theme.dart';
import 'gpm_surface.dart';
import 'instruction_dialog.dart';

class GuideAction {
  const GuideAction({
    required this.icon,
    required this.title,
    required this.preview,
    required this.instruction,
  });

  final IconData icon;
  final String title;
  final String preview;
  final String instruction;
}

class QuickStartGuide extends StatefulWidget {
  const QuickStartGuide({
    super.key,
    required this.actions,
    this.initiallyExpanded = false,
  });

  final List<GuideAction> actions;
  final bool initiallyExpanded;

  @override
  State<QuickStartGuide> createState() => _QuickStartGuideState();
}

class _QuickStartGuideState extends State<QuickStartGuide> {
  late bool _expanded = widget.initiallyExpanded;

  @override
  Widget build(BuildContext context) {
    return GpmSurface(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Material(
            color: GpmColors.graphite,
            child: Semantics(
              button: true,
              expanded: _expanded,
              child: InkWell(
                onTap: () => setState(() => _expanded = !_expanded),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Row(
                    children: [
                      const CircleAvatar(
                        backgroundColor: GpmColors.yellow,
                        foregroundColor: GpmColors.black,
                        child: Icon(Icons.help_outline_rounded),
                      ),
                      const SizedBox(width: 12),
                      const Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              'Как начать работу',
                              style: TextStyle(
                                color: Colors.white,
                                fontSize: 17,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                            Text(
                              'Выберите нужное действие',
                              style: TextStyle(color: Colors.white70),
                            ),
                          ],
                        ),
                      ),
                      Icon(
                        _expanded ? Icons.expand_less : Icons.expand_more,
                        color: Colors.white,
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
          if (_expanded)
            Padding(
              padding: const EdgeInsets.all(12),
              child: LayoutBuilder(
                builder: (context, constraints) {
                  final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
                  final twoColumns = constraints.maxWidth >= 300 * scale;
                  final width = twoColumns
                      ? (constraints.maxWidth - 8) / 2
                      : constraints.maxWidth;
                  return Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      for (final action in widget.actions)
                        SizedBox(
                          width: width,
                          child: _GuideTile(action: action),
                        ),
                    ],
                  );
                },
              ),
            ),
        ],
      ),
    );
  }
}

class _GuideTile extends StatelessWidget {
  const _GuideTile({required this.action});

  final GuideAction action;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: GpmColors.surface,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: const BorderSide(color: GpmColors.line),
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => showDialog<void>(
          context: context,
          builder: (context) => InstructionDialog(
            title: action.title,
            preview: action.preview,
            paragraphs: [action.instruction],
          ),
        ),
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 116),
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Container(
                      padding: const EdgeInsets.all(8),
                      decoration: BoxDecoration(
                        color: GpmColors.yellowSoft,
                        borderRadius: BorderRadius.circular(10),
                      ),
                      child: Icon(action.icon, color: GpmColors.yellowInk),
                    ),
                    const Icon(
                      Icons.arrow_forward_rounded,
                      size: 18,
                      color: GpmColors.muted,
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Text(
                  action.title,
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: 4),
                Text(
                  action.preview,
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: GpmColors.graphite,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
