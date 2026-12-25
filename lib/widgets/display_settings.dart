import 'package:flutter/material.dart';

import '../help/display_preferences.dart';
import '../theme/gpm_theme.dart';
import 'gpm_surface.dart';

class DisplaySettings extends StatelessWidget {
  const DisplaySettings({super.key, this.preferences});

  final DisplayPreferences? preferences;

  @override
  Widget build(BuildContext context) {
    final settings = preferences ?? DisplayPreferences.instance;
    const steps = DisplayPreferences.scales;
    return GpmSurface(
      padding: const EdgeInsets.fromLTRB(16, 0, 6, 0),
      child: ListenableBuilder(
        listenable: settings,
        builder: (context, _) {
          final index = steps.indexOf(settings.scale);
          return Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 6,
            children: [
              const Text(
                'Масштаб',
                style: TextStyle(fontWeight: FontWeight.w600, fontSize: 15),
              ),
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  _StepButton(
                    tooltip: 'Уменьшить текст',
                    icon: Icons.remove_rounded,
                    onTap: index > 0
                        ? () => settings.setScale(steps[index - 1])
                        : null,
                  ),
                  Flexible(
                    child: Semantics(
                      liveRegion: true,
                      child: Container(
                        constraints: const BoxConstraints(minWidth: 56),
                        child: Text(
                          '${settings.scale}%',
                          textAlign: TextAlign.center,
                          style: const TextStyle(
                            color: GpmColors.business,
                            fontWeight: FontWeight.w800,
                            fontSize: 15,
                            fontFeatures: [FontFeature.tabularFigures()],
                          ),
                        ),
                      ),
                    ),
                  ),
                  _StepButton(
                    tooltip: 'Увеличить текст',
                    icon: Icons.add_rounded,
                    onTap: index < steps.length - 1
                        ? () => settings.setScale(steps[index + 1])
                        : null,
                  ),
                ],
              ),
            ],
          );
        },
      ),
    );
  }
}

class _StepButton extends StatelessWidget {
  const _StepButton({required this.tooltip, required this.icon, this.onTap});

  final String tooltip;
  final IconData icon;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    return SizedBox.square(
      dimension: 48,
      child: IconButton(
        tooltip: tooltip,
        onPressed: onTap,
        padding: EdgeInsets.zero,
        icon: Ink(
          width: 32,
          height: 32,
          decoration: BoxDecoration(
            color: onTap == null ? GpmColors.page : GpmColors.mint,
            borderRadius: BorderRadius.circular(11),
          ),
          child: Icon(
            icon,
            size: 20,
            color: onTap == null ? GpmColors.muted : GpmColors.business,
          ),
        ),
      ),
    );
  }
}
