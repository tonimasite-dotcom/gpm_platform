import 'package:flutter/material.dart';

import 'worker_shortcut_art.dart';

/// Both actions stay tappable across the entire illustrated surface.
class WorkerOrderShortcut extends StatelessWidget {
  const WorkerOrderShortcut({
    super.key,
    required this.title,
    required this.onTap,
    this.reward,
    this.tapKey,
  });

  final String title;
  final VoidCallback onTap;
  final Widget? reward;
  final Key? tapKey;

  @override
  Widget build(BuildContext context) {
    final bonus = reward != null;
    final radius = BorderRadius.circular(14);
    return LayoutBuilder(
      builder: (context, constraints) {
        final scale = MediaQuery.textScalerOf(context).scale(13) / 13;
        final width = constraints.maxWidth / scale;
        final tight = width < (bonus ? 178 : 140);
        final wide = width >= 320;
        final artWidth = tight ? 40.0 : WorkerShortcutPainter.viewBox.width;
        final type = TextStyle(
          fontFamily: 'Manrope',
          color: bonus ? const Color(0xFF152036) : const Color(0xFF006455),
          fontSize: wide ? 15 : 13,
          fontWeight: FontWeight.w700,
          height: 1.28,
          letterSpacing: -0.12,
        );
        return Semantics(
          button: true,
          child: DecoratedBox(
            decoration: BoxDecoration(
              borderRadius: radius,
              gradient: LinearGradient(
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
                colors: bonus
                    ? const [Color(0xFFFFF1D9), Color(0xFFFFDEAA)]
                    : const [Color(0xFFE1FAF1), Color(0xFFB8F0E0)],
              ),
              boxShadow: const [
                BoxShadow(
                  color: Color(0x0F273145),
                  offset: Offset(0, 2),
                  blurRadius: 4,
                ),
              ],
            ),
            child: Material(
              color: Colors.transparent,
              borderRadius: radius,
              clipBehavior: Clip.antiAlias,
              child: InkWell(
                key: tapKey,
                onTap: onTap,
                child: ConstrainedBox(
                  constraints: const BoxConstraints(minHeight: 56),
                  child: Padding(
                    padding: EdgeInsets.only(
                      left: tight ? 9 : (wide ? 18 : 13),
                      right: wide ? 10 : 0,
                    ),
                    child: Row(
                      children: [
                        Expanded(
                          child: Padding(
                            padding: const EdgeInsets.symmetric(vertical: 6),
                            child: DefaultTextStyle(
                              style: type,
                              child: Wrap(
                                spacing: 6,
                                crossAxisAlignment: WrapCrossAlignment.center,
                                children: [
                                  Text(title),
                                  if (reward != null) reward!,
                                ],
                              ),
                            ),
                          ),
                        ),
                        CustomPaint(
                          size: Size(
                            artWidth,
                            artWidth / WorkerShortcutPainter.viewBox.aspectRatio,
                          ),
                          painter: WorkerShortcutPainter(gift: bonus),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}
