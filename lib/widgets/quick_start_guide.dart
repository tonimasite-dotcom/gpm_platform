import 'package:flutter/material.dart';

import '../theme/gpm_theme.dart';
import 'guide_art.dart';
import 'instruction_dialog.dart';

export 'guide_art.dart' show GuidePicture;

class GuideStep {
  const GuideStep({
    required this.picture,
    required this.title,
    required this.instruction,
  });

  final GuidePicture picture;
  final String title;
  final String instruction;

  String get profileText => instruction;
}

/// The orders shortcut has a topic icon, a preview and a longer explanation.
class GuideAction extends GuideStep {
  const GuideAction({
    required super.picture,
    required super.title,
    required super.instruction,
    required this.icon,
    required this.preview,
    this.summary,
  });

  final IconData icon;
  final String preview;
  final String? summary;

  @override
  String get profileText => summary ?? instruction;
}

/// In-profile tutorial. Reading a step does not modify any profile data.
class QuickStartGuide extends StatefulWidget {
  const QuickStartGuide({
    super.key,
    required this.actions,
    this.initiallyExpanded = false,
  });

  final List<GuideStep> actions;
  final bool initiallyExpanded;

  @override
  State<QuickStartGuide> createState() => _QuickStartGuideState();
}

class _QuickStartGuideState extends State<QuickStartGuide> {
  late bool _expanded = widget.initiallyExpanded;
  int _index = 0;

  @override
  void didUpdateWidget(QuickStartGuide oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_index >= widget.actions.length ||
        oldWidget.actions.firstOrNull?.title !=
            widget.actions.firstOrNull?.title) {
      _index = 0;
    }
  }

  void _goTo(int step) {
    // When a long step required scrolling, bring the next title back into
    // view. Leave the profile in place if its guide is already visible.
    Scrollable.ensureVisible(
      context,
      alignmentPolicy: ScrollPositionAlignmentPolicy.keepVisibleAtStart,
    );
    setState(() {
      _expanded = step < widget.actions.length;
      _index = _expanded ? step : 0;
    });
  }

  @override
  Widget build(BuildContext context) {
    if (widget.actions.isEmpty) return const SizedBox.shrink();
    final action = widget.actions[_index];
    final total = widget.actions.length;
    return Material(
      borderRadius: BorderRadius.circular(19),
      clipBehavior: Clip.antiAlias,
      color: const Color(0xFF064942),
      child: Ink(
        decoration: const BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topRight,
            end: Alignment.bottomLeft,
            colors: [Color(0xFF08736B), Color(0xFF064942)],
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Semantics(
              button: true,
              expanded: _expanded,
              child: InkWell(
                onTap: () => setState(() => _expanded = !_expanded),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 16),
                  child: _GuideHeader(expanded: _expanded),
                ),
              ),
            ),
            if (_expanded)
              LayoutBuilder(
                builder: (context, constraints) {
                  final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
                  final width = constraints.maxWidth / scale;
                  final title = _StepTitle(action, compact: width < 310);
                  final body = _Instruction(
                    text: action.profileText,
                    index: _index,
                    total: total,
                    onBack: _index == 0 ? null : () => _goTo(_index - 1),
                    onNext: () => _goTo(_index + 1),
                  );
                  return Padding(
                    padding: const EdgeInsets.fromLTRB(3, 0, 3, 3),
                    child: width >= 650
                        ? Row(
                            children: [
                              Expanded(flex: 4, child: title),
                              Expanded(flex: 6, child: body),
                            ],
                          )
                        : Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [title, body],
                          ),
                  );
                },
              ),
          ],
        ),
      ),
    );
  }
}

class _GuideHeader extends StatelessWidget {
  const _GuideHeader({required this.expanded});

  final bool expanded;

  @override
  Widget build(BuildContext context) {
    return ConstrainedBox(
      constraints: const BoxConstraints(minHeight: 52),
      child: Row(
        children: [
          const Icon(Icons.menu_book_rounded, color: Color(0xFFB1FAE8), size: 19),
          const SizedBox(width: 8),
          const Expanded(
            child: Text(
              'Как начать работу',
              style: TextStyle(
                color: Color(0xFFE3FCF6),
                fontSize: 14,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
          Icon(
            expanded ? Icons.expand_less : Icons.expand_more,
            color: Colors.white,
            size: 20,
          ),
        ],
      ),
    );
  }
}

class _StepTitle extends StatelessWidget {
  const _StepTitle(this.action, {required this.compact});

  final GuideStep action;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(14, 0, 12, 11),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final width = constraints.maxWidth;
          final scale = MediaQuery.textScalerOf(context).scale(20) / 20;
          final artWidth = (width * .34).clamp(0.0, 108.0);
          final title = Text(
            action.title,
            style: TextStyle(
              color: Colors.white,
              fontSize: compact ? 18 : 21,
              fontWeight: FontWeight.w800,
              height: 1.18,
              letterSpacing: -.45,
            ),
          );
          final image = CustomPaint(
            size: Size(artWidth, artWidth * 90 / 102),
            painter: GuideArt(action.picture),
          );
          return Semantics(
            liveRegion: true,
            header: true,
            child: width / scale < 198
                ? title
                : Row(
                    children: [
                      Expanded(child: title),
                      const SizedBox(width: 8),
                      image,
                    ],
                  ),
          );
        },
      ),
    );
  }
}

class _Instruction extends StatelessWidget {
  const _Instruction({
    required this.text,
    required this.index,
    required this.total,
    required this.onBack,
    required this.onNext,
  });

  final String text;
  final int index;
  final int total;
  final VoidCallback? onBack;
  final VoidCallback onNext;

  @override
  Widget build(BuildContext context) {
    final last = index == total - 1;
    final step = 'Шаг ${index + 1} из $total';
    return Material(
      color: GpmColors.surface,
      borderRadius: BorderRadius.circular(16),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 15, 14, 9),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: [
            Row(
              spacing: 5,
              children: [
                for (int i = 0; i < total; i++)
                  Expanded(
                    child: Container(
                      height: 4,
                      decoration: BoxDecoration(
                        color: i <= index
                            ? const Color(0xFF0C7D72)
                            : GpmColors.softLine,
                        borderRadius: BorderRadius.circular(3),
                      ),
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 12),
            Text(
              text,
              style: const TextStyle(
                color: GpmColors.graphite,
                fontSize: 14,
                height: 1.48,
                fontWeight: FontWeight.w500,
              ),
            ),
            const SizedBox(height: 10),
            LayoutBuilder(
              builder: (context, constraints) {
                final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
                final room = constraints.maxWidth / scale;
                final style = FilledButton.styleFrom(
                  minimumSize: const Size(40, 40),
                  visualDensity: VisualDensity.standard,
                  padding: const EdgeInsets.symmetric(horizontal: 14),
                  backgroundColor: const Color(0xFFFFDA50),
                  foregroundColor: const Color(0xFF322300),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(13),
                  ),
                  textStyle: const TextStyle(
                    fontFamily: 'Manrope',
                    fontSize: 14,
                    fontWeight: FontWeight.w800,
                  ),
                );
                final back = Tooltip(
                  message: 'Предыдущий шаг',
                  child: FilledButton(
                    onPressed: onBack,
                    style: style.copyWith(
                      padding: const WidgetStatePropertyAll(EdgeInsets.zero),
                      backgroundColor: WidgetStateProperty.resolveWith(
                        (states) => states.contains(WidgetState.disabled)
                            ? const Color(0xFFF0F8F6)
                            : GpmColors.mint,
                      ),
                      foregroundColor: WidgetStateProperty.resolveWith(
                        (states) => states.contains(WidgetState.disabled)
                            ? const Color(0xFF95B6AD)
                            : GpmColors.business,
                      ),
                    ),
                    child: const Icon(Icons.arrow_back_rounded, size: 19),
                  ),
                );
                final count = Text(
                  room < 245 ? '${index + 1} из $total' : step,
                  semanticsLabel: step,
                  style: const TextStyle(
                    fontSize: 13,
                    color: Color(0xFF52657D),
                    fontWeight: FontWeight.w600,
                  ),
                );
                final next = FilledButton(
                  style: style,
                  onPressed: onNext,
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Flexible(child: Text(last ? 'Готово' : 'Далее')),
                      const SizedBox(width: 7),
                      Icon(
                        last ? Icons.check_rounded : Icons.arrow_forward_rounded,
                        size: 18,
                      ),
                    ],
                  ),
                );
                if (room < 185) {
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Row(
                        children: [
                          back,
                          const SizedBox(width: 10),
                          Expanded(child: count),
                        ],
                      ),
                      const SizedBox(height: 6),
                      next,
                    ],
                  );
                }
                return Row(
                  children: [
                    back,
                    const SizedBox(width: 10),
                    Expanded(child: count),
                    next,
                  ],
                );
              },
            ),
          ],
        ),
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

/// The orders shortcut still opens the full list and detailed instructions.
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
