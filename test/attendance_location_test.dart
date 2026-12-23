import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:geolocator/geolocator.dart';
import 'package:gpm_platform/screens/attendance/attendance_location.dart';

Position sample(DateTime time, {double latitude = 5, double accuracy = 8}) =>
    Position(
      latitude: latitude,
      longitude: 6,
      timestamp: time,
      accuracy: accuracy,
      altitude: 0,
      altitudeAccuracy: 0,
      heading: 0,
      headingAccuracy: 0,
      speed: 0,
      speedAccuracy: 0,
    );

void main() {
  testWidgets('a recent fix keeps the device time and real accuracy', (
    tester,
  ) async {
    final now = tester.binding.clock.now;
    final measured = now().subtract(const Duration(seconds: 20));
    var calls = 0;
    final result = await captureAttendanceLocation((_) async {
      calls++;
      return sample(measured, accuracy: 140);
    }, now: now);
    expect(calls, 1);
    expect(result, {
      'lat': 5.0,
      'lon': 6.0,
      'accuracy': 140.0,
      'measured_at': measured.toUtc().toIso8601String(),
    });
  });

  testWidgets('stale and future fixes are replaced before sending', (
    tester,
  ) async {
    final now = tester.binding.clock.now;
    final limits = <Duration>[];
    final start = now();
    final pending = captureAttendanceLocation((limit) async {
      limits.add(limit);
      if (limits.length == 1) {
        return sample(start.subtract(const Duration(minutes: 2)), latitude: 1);
      }
      if (limits.length == 2) {
        return sample(start.add(const Duration(minutes: 2)), latitude: 2);
      }
      return sample(start.add(const Duration(seconds: 2)), latitude: 3);
    }, now: now);
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    await tester.pump(const Duration(seconds: 2));
    final result = await pending;
    expect(limits, hasLength(3));
    expect(limits.last, lessThanOrEqualTo(const Duration(seconds: 9)));
    expect(result['lat'], 3);
    expect(
      result['measured_at'],
      start.add(const Duration(seconds: 2)).toUtc().toIso8601String(),
    );
  });

  testWidgets('repeated cached readings never receive a new timestamp', (
    tester,
  ) async {
    final now = tester.binding.clock.now;
    final old = sample(now().subtract(const Duration(seconds: 45)));
    var calls = 0;
    final pending = captureAttendanceLocation((_) async {
      calls++;
      return old;
    }, now: now);
    await tester.pump();
    for (final seconds in [1, 2, 4]) {
      await tester.pump(Duration(seconds: seconds));
    }
    expect(await pending, {'error': 'stale'});
    expect(calls, 4);
  });

  testWidgets('slow retry shares the original deadline and stops', (
    tester,
  ) async {
    final now = tester.binding.clock.now;
    final delayed = Completer<Position>();
    late Duration retryBudget;
    var calls = 0;
    final pending = captureAttendanceLocation((limit) async {
      calls++;
      if (calls == 1) {
        return sample(now().subtract(const Duration(minutes: 1)));
      }
      retryBudget = limit;
      return delayed.future;
    }, now: now);
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    await tester.pump(const Duration(seconds: 11));
    expect(await pending, {'error': 'unavailable'});
    expect(retryBudget, lessThanOrEqualTo(const Duration(seconds: 11)));
    delayed.complete(sample(now()));
    await tester.pump();
    expect(calls, 2);
  });
}
