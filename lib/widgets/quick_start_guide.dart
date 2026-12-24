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
          Semantics(
            button: true,
            expanded: _expanded,
            child: InkWell(
              onTap: () => setState(() => _expanded = !_expanded),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                child: Row(
                  children: [
                    const _GuideIcon(Icons.map_outlined),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        'Как начать работу',
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                    ),
                    Icon(
                      _expanded ? Icons.expand_less : Icons.expand_more,
                      color: GpmColors.muted,
                    ),
                  ],
                ),
              ),
            ),
          ),
          if (_expanded)
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
              child: GuideActions(actions: widget.actions),
            ),
        ],
      ),
    );
  }
}

class _GuideIcon extends StatelessWidget {
  const _GuideIcon(this.icon);

  final IconData icon;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: GpmColors.mint,
        borderRadius: BorderRadius.circular(10),
      ),
      child: Padding(
        padding: const EdgeInsets.all(7),
        child: Icon(icon, size: 20, color: GpmColors.business),
      ),
    );
  }
}

/// Shared by the profile and the guide opened from the orders list.
class GuideActions extends StatelessWidget {
  const GuideActions({super.key, required this.actions});

  final List<GuideAction> actions;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
        final width = constraints.maxWidth >= 580 * scale
            ? (constraints.maxWidth - 8) / 2
            : constraints.maxWidth;
        return Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final action in actions)
              SizedBox(width: width, child: _GuideTile(action: action)),
          ],
        );
      },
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
        side: const BorderSide(color: GpmColors.softLine),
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
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 14),
          child: Row(
            children: [
              _GuideIcon(action.icon),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      action.title,
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: 3),
                    Text(
                      action.preview,
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: GpmColors.muted,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 4),
              const Icon(
                Icons.chevron_right_rounded,
                size: 18,
                color: GpmColors.muted,
              ),
            ],
          ),
        ),
      ),
    );
  }
}
