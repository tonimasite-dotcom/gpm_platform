import 'package:flutter/material.dart';

import '../theme/gpm_theme.dart';

/// Full-width mobile navigation and an inset, rounded desktop surface.
class GpmBottomNavigationBar extends StatelessWidget {
  const GpmBottomNavigationBar({
    super.key,
    required this.currentIndex,
    required this.onTap,
    required this.items,
    this.type = BottomNavigationBarType.fixed,
    this.selectedFontSize = 14,
    this.unselectedFontSize = 12,
  });

  final int currentIndex;
  final ValueChanged<int> onTap;
  final List<BottomNavigationBarItem> items;
  final BottomNavigationBarType type;
  final double selectedFontSize;
  final double unselectedFontSize;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        // Keep long menu labels on one line. Measure the actual typeface
        // once per layout, using the same size for every tab in a state.
        final cell = constraints.maxWidth / items.length;
        final base = Theme.of(context).textTheme.bodySmall!;
        final spacing = cell < 70 && items.any((i) => (i.label?.length ?? 0) > 10)
            ? -0.35 : 0.0;
        double fit(double size) {
          if (cell >= 130) return size;
          final style = base.copyWith(
            fontWeight: FontWeight.w600, fontSize: size, letterSpacing: spacing,
          );
          var longest = 0.0;
          for (final item in items) {
            final width = TextPainter.computeWidth(
              text: TextSpan(text: item.label, style: style),
              textDirection: Directionality.of(context),
            );
            if (width > longest) longest = width;
          }
          if (longest <= cell - 3) return size;
          return (size * (cell - 3) / longest).clamp(9.5, size).toDouble();
        }
        final selected = fit(selectedFontSize);
        final unselected = fit(unselectedFontSize);
        final navigation = BottomNavigationBar(
          currentIndex: currentIndex,
          onTap: onTap,
          items: items,
          type: type,
          selectedFontSize: selected,
          unselectedFontSize: unselected,
          selectedLabelStyle: TextStyle(
            fontSize: selected, letterSpacing: spacing, fontWeight: FontWeight.w600,
          ),
          unselectedLabelStyle: TextStyle(
            fontSize: unselected, letterSpacing: spacing, fontWeight: FontWeight.w500,
          ),
        );
        if (constraints.maxWidth < 720) return navigation;

        return Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
          child: Material(
            color: GpmColors.surface,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(20),
              side: const BorderSide(color: GpmColors.softLine),
            ),
            clipBehavior: Clip.antiAlias,
            child: navigation,
          ),
        );
      },
    );
  }
}
