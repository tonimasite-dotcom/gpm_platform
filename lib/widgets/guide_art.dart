import 'package:flutter/material.dart';

enum GuidePicture { profile, documents, orders, clock, team, completion }

/// One scalable, decorative illustration per topic, independent of the UI font.
class GuideArt extends CustomPainter {
  const GuideArt(this.picture);

  final GuidePicture picture;

  static const _white = Color(0xFFFFFFFF);
  static const _teal = Color(0xFF00A88D);
  static const _red = Color(0xFFE52B3E);
  static const _yellow = Color(0xFFFFCC29);
  static const _paper = Color(0xFFECF5FF);

  @override
  void paint(Canvas canvas, Size size) {
    canvas.save();
    canvas.scale(size.width / 102, size.height / 90);
    final rings = Paint()
      ..color = const Color(0x144EE4C8)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1;
    for (double r = 28; r <= 74; r += 11) {
      canvas.drawCircle(const Offset(85, 63), r, rings);
    }
    canvas.drawOval(
      const Rect.fromLTWH(14, 75, 74, 9),
      Paint()..color = const Color(0x33002329),
    );
    switch (picture) {
      case GuidePicture.profile:
        _badge(canvas);
      case GuidePicture.documents:
        _passport(canvas);
      case GuidePicture.orders:
        _map(canvas);
      case GuidePicture.clock:
        _calendar(canvas);
      case GuidePicture.team:
        _team(canvas);
      case GuidePicture.completion:
        _star(canvas);
    }
    _sparkle(canvas, 7, 24, 5, _white);
    _sparkle(canvas, 87, 11, 6, _yellow);
    canvas.restore();
  }

  static void _sparkle(Canvas c, double x, double y, double r, Color color) {
    final path = Path()
      ..moveTo(x, y - r)
      ..quadraticBezierTo(x, y, x + r, y)
      ..quadraticBezierTo(x, y, x, y + r)
      ..quadraticBezierTo(x, y, x - r, y)
      ..quadraticBezierTo(x, y, x, y - r);
    c.drawPath(path, Paint()..color = color);
  }

  static void _box(Canvas c, Rect rect, double r, Color color) {
    c.drawRRect(
      RRect.fromRectAndRadius(rect, Radius.circular(r)),
      Paint()..color = color,
    );
  }

  static void _line(Canvas c, Offset a, Offset b, Color color, double width) {
    c.drawLine(
      a,
      b,
      Paint()
        ..color = color
        ..strokeCap = StrokeCap.round
        ..strokeWidth = width,
    );
  }

  static void _check(Canvas c, double x, double y, double r) {
    _line(c, Offset(x - r, y), Offset(x - .3 * r, y + .6 * r), _white, 4);
    _line(c, Offset(x - .3 * r, y + .6 * r), Offset(x + r, y - .7 * r), _white, 4);
  }

  static void _seal(Canvas c, Offset center) {
    c.drawCircle(center, 16, Paint()..color = _white);
    c.drawCircle(center, 14.5, Paint()..color = _teal);
    _check(c, center.dx, center.dy, 7);
  }

  static void _tilt(Canvas c) {
    c.save();
    c.translate(46, 44);
    c.rotate(-.19);
    c.translate(-46, -44);
  }

  static void _badge(Canvas c) {
    _tilt(c);
    _box(c, const Rect.fromLTWH(11, 20, 76, 53), 9, const Color(0xFF00786C));
    _box(c, const Rect.fromLTWH(10, 17, 76, 53), 9, _paper);
    c.drawRRect(
      RRect.fromRectAndCorners(
        const Rect.fromLTWH(10, 17, 76, 14),
        topLeft: const Radius.circular(9),
        topRight: const Radius.circular(9),
      ),
      Paint()..color = const Color(0xFF1AD3AC),
    );
    _box(c, const Rect.fromLTWH(38, 22, 20, 4), 2, const Color(0xFF057068));
    _box(c, const Rect.fromLTWH(43, 4, 10, 20), 4, _yellow);
    c.drawCircle(const Offset(48, 10), 2, Paint()..color = _white);
    _box(c, const Rect.fromLTWH(17, 36, 25, 26), 6, const Color(0xFFACF2E0));
    c.drawCircle(const Offset(29.5, 44.7), 5.3, Paint()..color = _teal);
    _box(c, const Rect.fromLTWH(20, 52, 19, 8), 4, _teal);
    _box(c, const Rect.fromLTWH(48, 38, 29, 4), 2, const Color(0xFF47728C));
    _box(c, const Rect.fromLTWH(48, 47, 22, 4), 2, const Color(0xFF98B9CE));
    _box(c, const Rect.fromLTWH(48, 55, 16, 4), 2, const Color(0xFF98B9CE));
    c.restore();
    _seal(c, const Offset(76, 62));
  }

  static void _passport(Canvas c) {
    _tilt(c);
    _box(c, const Rect.fromLTWH(20, 12, 51, 64), 6, const Color(0xFFAA1522));
    _box(c, const Rect.fromLTWH(23, 11, 46, 62), 5, _paper);
    const cover = Rect.fromLTWH(17, 8, 50, 64);
    c.drawRRect(
      RRect.fromRectAndRadius(cover, const Radius.circular(6)),
      Paint()..shader = const LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [Color(0xFFFF7466), _red],
      ).createShader(cover),
    );
    _line(c, const Offset(25, 10), const Offset(25, 70), const Color(0x50A10E27), 1.5);
    const foil = Color(0xFFFFE392);
    final ink = Paint()
      ..color = foil
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.7;
    c.drawCircle(const Offset(45, 35), 11, ink);
    c.drawOval(const Rect.fromLTWH(40, 24, 10, 22), ink);
    c.drawOval(const Rect.fromLTWH(34, 30, 22, 10), ink);
    _line(c, const Offset(34, 35), const Offset(56, 35), foil, 1.6);
    _line(c, const Offset(35, 54), const Offset(55, 54), foil, 3);
    c.restore();
    final shield = Path()
      ..moveTo(72, 37)
      ..quadraticBezierTo(80, 43, 91, 44)
      ..quadraticBezierTo(90, 69, 72, 77)
      ..quadraticBezierTo(54, 69, 53, 44)
      ..quadraticBezierTo(64, 43, 72, 37);
    c.drawPath(shield, Paint()..color = _teal);
    c.drawPath(
      shield,
      Paint()
        ..color = _white
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2,
    );
    _check(c, 72, 57, 8);
  }

  static void _map(Canvas c) {
    c.save();
    c.translate(-3, 0);
    final map = Path()
      ..moveTo(8, 72)..lineTo(36, 80)..lineTo(67, 70)..lineTo(100, 78)
      ..lineTo(92, 40)..lineTo(65, 33)..lineTo(38, 41)..lineTo(15, 35)
      ..close();
    c.drawPath(map, Paint()..color = const Color(0xFF65EAC9));
    c.drawPath(
      Path()..moveTo(36, 80)..lineTo(67, 70)..lineTo(65, 33)..lineTo(38, 41)..close(),
      Paint()..color = _teal,
    );
    final roads = Path()
      ..moveTo(11, 56)..lineTo(37, 62)..lineTo(66, 54)..lineTo(96, 62)
      ..moveTo(27, 38)..lineTo(23, 58)..moveTo(37, 62)..lineTo(59, 72)
      ..moveTo(78, 36)..lineTo(81, 57)..lineTo(94, 76);
    c.drawPath(roads, Paint()..color = _white..style = PaintingStyle.stroke..strokeWidth = 3);
    c.drawOval(const Rect.fromLTWH(43, 53, 28, 8), Paint()..color = const Color(0x55035248));
    final pin = Path()
      ..moveTo(56, 55)
      ..cubicTo(50, 47, 37, 36, 37, 24)
      ..cubicTo(37, -2, 76, -2, 76, 24)
      ..cubicTo(76, 36, 61, 48, 56, 55);
    c.drawPath(
      pin,
      Paint()..shader = const LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [Color(0xFFFF7569), Color(0xFFFE3841), Color(0xFFBE1727)],
      ).createShader(pin.getBounds()),
    );
    c.drawCircle(const Offset(56.5, 24), 8.5, Paint()..color = _white);
    c.restore();
  }

  static void _calendar(Canvas c) {
    _tilt(c);
    _box(c, const Rect.fromLTWH(11, 19, 63, 55), 8, const Color(0xFF5447AB));
    _box(c, const Rect.fromLTWH(10, 16, 63, 55), 8, _paper);
    _box(c, const Rect.fromLTWH(10, 16, 63, 17), 6, const Color(0xFF8872F7));
    for (final x in [25.0, 58.0]) {
      _line(c, Offset(x, 11), Offset(x, 23), const Color(0xFF5941AD), 6);
      _line(c, Offset(x, 10), Offset(x, 20), const Color(0xFFCAB6FF), 3.5);
    }
    for (final y in [43.0, 56.0]) {
      for (final x in [23.0, 35.0, 47.0, 59.0]) {
        c.drawCircle(Offset(x, y), 3, Paint()..color = const Color(0xFF96A9DC));
      }
    }
    _box(c, const Rect.fromLTWH(30, 50, 11, 11), 3, _red);
    c.restore();
    c.drawCircle(const Offset(72, 58), 22, Paint()..color = const Color(0xFFE68408));
    c.drawCircle(const Offset(70, 56), 22, Paint()..color = _yellow);
    c.drawCircle(const Offset(70, 56), 16.5, Paint()..color = _white);
    const ink = Color(0xFF473A86);
    _line(c, const Offset(70, 45), const Offset(70, 56), ink, 3.5);
    _line(c, const Offset(70, 56), const Offset(78, 61), ink, 3.5);
  }

  static void _team(Canvas c) {
    const blue = Color(0xFF62B6FF);
    c.drawCircle(const Offset(70, 32), 15, Paint()..color = _yellow);
    _box(c, const Rect.fromLTWH(48, 50, 44, 21), 10, _yellow);
    c.drawCircle(const Offset(38, 25), 18, Paint()..color = blue);
    _box(c, const Rect.fromLTWH(10, 47, 56, 28), 14, blue);
    _seal(c, const Offset(70, 63));
  }

  static void _star(Canvas c) {
    final path = Path()
      ..moveTo(46, 9)..quadraticBezierTo(51, 0, 56, 9)
      ..lineTo(64, 27)..lineTo(86, 30)..quadraticBezierTo(94, 31, 88, 38)
      ..lineTo(71, 54)..lineTo(76, 74)..quadraticBezierTo(77, 81, 70, 78)
      ..lineTo(51, 68)..lineTo(31, 78)..quadraticBezierTo(24, 81, 25, 74)
      ..lineTo(29, 53)..lineTo(13, 37)..quadraticBezierTo(7, 31, 15, 29)
      ..lineTo(38, 27)..close();
    c.drawPath(path.shift(const Offset(0, 4)), Paint()..color = const Color(0xFFDD7409));
    c.drawPath(path, Paint()..color = _yellow);
    _check(c, 51, 44, 13);
  }

  @override
  bool shouldRepaint(GuideArt oldDelegate) => oldDelegate.picture != picture;
}
