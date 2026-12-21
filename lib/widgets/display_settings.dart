import 'package:flutter/material.dart';

import '../help/display_preferences.dart';
import 'gpm_surface.dart';

class DisplaySettings extends StatelessWidget {
  const DisplaySettings({super.key, this.preferences});

  final DisplayPreferences? preferences;

  @override
  Widget build(BuildContext context) {
    final settings = preferences ?? DisplayPreferences.instance;
    return GpmSurface(
      child: ExpansionTile(
        leading: const Icon(Icons.settings_outlined),
        title: const Text('Настройки отображения'),
        shape: const Border(),
        collapsedShape: const Border(),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
        children: [
          ListenableBuilder(
            listenable: settings,
            builder: (context, _) => Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'Масштаб текста во всем приложении',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final scale in DisplayPreferences.scales)
                      ChoiceChip(
                        label: Text('$scale%'),
                        selected: settings.scale == scale,
                        onSelected: (selected) {
                          if (selected) settings.setScale(scale);
                        },
                      ),
                  ],
                ),
                const SizedBox(height: 8),
                const Text('Настройка сохраняется в этом браузере.'),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
