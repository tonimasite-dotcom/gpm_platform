import 'package:flutter/material.dart';

import '../services/demo_storage.dart';

/// Device/browser-local display setting; never updates a user or CRM profile.
class DisplayPreferences extends ChangeNotifier {
  DisplayPreferences({int? initialScale, this.persist = true})
    : _scale = _validScale(initialScale ?? _readScale());

  static final instance = DisplayPreferences();
  static const scales = [80, 90, 100, 110, 120];
  static const _scaleKey = 'gpm.display.text-scale.v1';

  final bool persist;
  int _scale;

  int get scale => _scale;

  static int _readScale() {
    try {
      return int.tryParse(readDemoValue(_scaleKey) ?? '') ?? 100;
    } catch (_) {
      return 100;
    }
  }

  static int _validScale(int scale) => scales.contains(scale) ? scale : 100;

  void setScale(int scale) {
    if (!scales.contains(scale) || _scale == scale) return;
    _scale = scale;
    if (persist) {
      try {
        writeDemoValue(_scaleKey, scale.toString());
      } catch (_) {
        // The setting still works for this session if storage is unavailable.
      }
    }
    notifyListeners();
  }
}

class DisplayTextScale extends StatelessWidget {
  const DisplayTextScale({super.key, required this.child, this.preferences});

  final Widget child;
  final DisplayPreferences? preferences;

  @override
  Widget build(BuildContext context) {
    final settings = preferences ?? DisplayPreferences.instance;
    final media = MediaQuery.of(context);
    return ListenableBuilder(
      listenable: settings,
      child: child,
      builder: (context, child) => MediaQuery(
        data: media.copyWith(
          textScaler: settings.scale == 100
              ? media.textScaler
              : _DisplayTextScaler(media.textScaler, settings.scale / 100),
        ),
        child: child!,
      ),
    );
  }
}

/// Preserve any existing platform accessibility scaling rather than replacing it.
class _DisplayTextScaler extends TextScaler {
  const _DisplayTextScaler(this.system, this.factor);
  final TextScaler system;
  final double factor;

  @override
  double scale(double fontSize) => system.scale(fontSize) * factor;

  @override
  double get textScaleFactor => scale(14) / 14;

  @override
  bool operator ==(Object other) =>
      other is _DisplayTextScaler &&
      other.system == system &&
      other.factor == factor;

  @override
  int get hashCode => Object.hash(system, factor);
}
