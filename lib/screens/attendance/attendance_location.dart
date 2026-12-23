import 'dart:async';

import 'package:flutter/widgets.dart' show AppLifecycleState, WidgetsBinding;
import 'package:geolocator/geolocator.dart';

/// Retry only stale readings during this QR action. No background tracking.
Future<Map<String, dynamic>> readAttendanceLocation() async {
  try {
    if (!await Geolocator.isLocationServiceEnabled()) {
      return {'error': 'disabled'};
    }
    var permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied) {
      permission = await Geolocator.requestPermission();
    }
    if (permission == LocationPermission.denied ||
        permission == LocationPermission.deniedForever) {
      return {'error': 'denied'};
    }
    return await captureAttendanceLocation(
      (remaining) => Geolocator.getCurrentPosition(
        locationSettings: LocationSettings(
          accuracy: LocationAccuracy.high,
          timeLimit: remaining,
        ),
      ),
    );
  } catch (_) {
    return {'error': 'unavailable'};
  }
}

/// Reserve ten seconds of the server's 30-second window for transmission.
/// Never change the device timestamp or send coordinates from a stale fix.
Future<Map<String, dynamic>> captureAttendanceLocation(
  Future<Position> Function(Duration) read, {
  DateTime Function() now = DateTime.now,
}) async {
  const budget = Duration(seconds: 12);
  const maxAge = Duration(seconds: 20);
  final elapsed = Stopwatch()..start();
  final deadline = now().add(budget);
  Duration remaining() {
    final wall = deadline.difference(now());
    final monotonic = budget - elapsed.elapsed;
    return wall < monotonic ? wall : monotonic;
  }

  for (final pause in const [0, 1, 2, 4]) {
    final delay = Duration(seconds: pause);
    if (remaining() <= delay) break;
    if (pause > 0) await Future<void>.delayed(delay);
    final limit = remaining();
    if (limit <= Duration.zero) break;
    final state = WidgetsBinding.instance.lifecycleState;
    if (state != null && state != AppLifecycleState.resumed) {
      break;
    }
    final Position position;
    try {
      position = await read(limit).timeout(limit);
    } on TimeoutException {
      return {'error': 'unavailable'};
    }
    if (remaining() <= Duration.zero) break;
    final measured = position.timestamp.toUtc();
    if (now().difference(measured).abs() > maxAge) continue;
    return {
      'lat': position.latitude,
      'lon': position.longitude,
      'accuracy': position.accuracy,
      'measured_at': measured.toIso8601String(),
    };
  }
  return {'error': 'stale'};
}
