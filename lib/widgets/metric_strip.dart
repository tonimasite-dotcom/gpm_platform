import 'package:flutter/material.dart';

import '../theme/gpm_theme.dart';

/// Switch from columns to rows when the labels or values need more room.
class GpmMetricStrip extends StatelessWidget {
  const GpmMetricStrip({
    super.key,
    required this.stats,
    this.hasLongValue = false,
  });

  final List<GpmMetric> stats;
  final bool hasLongValue;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final scale = MediaQuery.textScalerOf(context).scale(12) / 12;
        final width = constraints.maxWidth / scale;
        // Keep large type and long amounts readable without clipping digits.
        final stacked = width < 280 || (width < 440 && hasLongValue);
        return DecoratedBox(
          decoration: BoxDecoration(
            color: GpmColors.surface,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: GpmColors.softLine),
          ),
          child: stacked
              ? Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 12),
                  child: Column(
                    children: [
                      for (final (index, stat) in stats.indexed) ...[
                        if (index > 0)
                          const Divider(height: 1, color: GpmColors.softLine),
                        stat._row(),
                      ],
                    ],
                  ),
                )
              : Padding(
                  padding: const EdgeInsets.symmetric(vertical: 12),
                  child: IntrinsicHeight(
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        for (final (index, stat) in stats.indexed) ...[
                          if (index > 0)
                            const VerticalDivider(
                              width: 1,
                              color: GpmColors.softLine,
                            ),
                          Expanded(
                            flex: stat.flex,
                            child: stat._column(),
                          ),
                        ],
                      ],
                    ),
                  ),
                ),
        );
      },
    );
  }
}

class GpmMetric {
  const GpmMetric({
    required this.icon,
    required this.accent,
    required this.label,
    required this.value,
    this.flex = 7,
  });

  final IconData icon;
  final Color accent;
  final String label;
  final String value;
  final int flex;

  Widget get _icon => Icon(icon, color: accent, size: 18);

  Widget get _number => Text(
    value,
    style: const TextStyle(
      color: GpmColors.black,
      fontSize: 18,
      fontWeight: FontWeight.w800,
      height: 1.2,
    ),
  );

  Widget get _caption => Text(
    label,
    textAlign: TextAlign.center,
    style: const TextStyle(
      color: GpmColors.graphite,
      fontSize: 12,
      letterSpacing: 0,
      fontWeight: FontWeight.w600,
      height: 1.25,
    ),
  );

  Widget _column() => MergeSemantics(
    child: Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4),
      child: Column(
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              _icon,
              const SizedBox(width: 5),
              Flexible(child: FittedBox(fit: BoxFit.scaleDown, child: _number)),
            ],
          ),
          const SizedBox(height: 4),
          _caption,
        ],
      ),
    ),
  );

  Widget _row() => MergeSemantics(
    child: Padding(
      padding: const EdgeInsets.symmetric(vertical: 10),
      child: Row(
        children: [
          _icon,
          const SizedBox(width: 8),
          Expanded(
            child: Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 8,
              runSpacing: 4,
              children: [_caption, _number],
            ),
          ),
        ],
      ),
    ),
  );
}
