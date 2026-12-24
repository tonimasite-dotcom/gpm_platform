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
    this.selectedFontSize = 12,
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
        final selected = Theme.of(context).bottomNavigationBarTheme.selectedItemColor;
        Widget icon(Widget child, {bool active = false}) {
          return DecoratedBox(
            decoration: BoxDecoration(
              color: active ? selected?.withValues(alpha: 0.09) : null,
              borderRadius: BorderRadius.circular(16),
            ),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 2),
              child: child,
            ),
          );
        }

        final navigation = BottomNavigationBar(
          currentIndex: currentIndex,
          onTap: onTap,
          iconSize: 22,
          items: [
            for (final item in items)
              BottomNavigationBarItem(
                icon: icon(item.icon),
                activeIcon: icon(item.activeIcon, active: true),
                label: item.label,
                tooltip: item.tooltip,
                backgroundColor: item.backgroundColor,
              ),
          ],
          type: type,
          selectedFontSize: selectedFontSize,
          unselectedFontSize: unselectedFontSize,
        );
        if (constraints.maxWidth < 720) {
          return DecoratedBox(
            position: DecorationPosition.foreground,
            decoration: const BoxDecoration(
              border: Border(top: BorderSide(color: GpmColors.softLine)),
            ),
            child: navigation,
          );
        }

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
