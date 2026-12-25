import 'package:flutter/material.dart';

import '../../theme/gpm_theme.dart';

/// The guide and offer share the same tap target style at every text scale.
class WorkerOrderShortcut extends StatelessWidget {
  const WorkerOrderShortcut({
    super.key,
    required this.title,
    required this.icon,
    required this.onTap,
    this.reward,
    this.tapKey,
  });

  final String title;
  final IconData icon;
  final VoidCallback onTap;
  final Widget? reward;
  final Key? tapKey;

  @override
  Widget build(BuildContext context) {
    final bonus = reward != null;
    return LayoutBuilder(
      builder: (context, constraints) {
        final em = MediaQuery.textScalerOf(context).scale(14);
        final compact = constraints.maxWidth < 18 * em;
        final tight = constraints.maxWidth < 14 * em;
        final accent = bonus ? GpmColors.redInk : GpmColors.business;
        final shape = RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
          side: BorderSide(
            color: bonus ? GpmColors.honeyLine : GpmColors.softLine,
          ),
        );
        return Material(
          color: bonus ? GpmColors.honey : GpmColors.surface,
          shape: shape,
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            key: tapKey,
            onTap: onTap,
            customBorder: shape,
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 52),
              child: Padding(
                padding: EdgeInsets.symmetric(
                  horizontal: tight ? 7 : 14,
                  vertical: 8,
                ),
                child: Row(
                  children: [
                    DecoratedBox(
                      decoration: BoxDecoration(
                        color: bonus ? GpmColors.gift : GpmColors.mint,
                        borderRadius: BorderRadius.circular(10),
                      ),
                      child: Padding(
                        padding: EdgeInsets.all(tight ? 5 : 7),
                        child: Icon(icon, size: tight ? 18 : 20, color: accent),
                      ),
                    ),
                    SizedBox(width: tight ? 6 : 10),
                    Expanded(
                      child: Wrap(
                        spacing: 10,
                        runSpacing: 1,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Text(
                            title,
                            style: TextStyle(
                              color: GpmColors.graphite,
                              fontSize: tight ? 13 : 15,
                              fontWeight: FontWeight.w700,
                              height: 1.25,
                            ),
                          ),
                          if (reward != null) reward!,
                        ],
                      ),
                    ),
                    if (!compact)
                      Icon(Icons.chevron_right_rounded, color: accent, size: 20),
                  ],
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}
