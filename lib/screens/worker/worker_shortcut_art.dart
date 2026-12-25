import 'package:flutter/material.dart';

/// Vector artwork for the two order shortcuts, in a 52 by 56 view box.
class WorkerShortcutPainter extends CustomPainter {
  const WorkerShortcutPainter({required this.gift});

  final bool gift;
  static const viewBox = Size(52, 56);

  @override
  void paint(Canvas canvas, Size size) {
    canvas.save();
    canvas.scale(size.width / viewBox.width, size.height / viewBox.height);
    canvas.drawOval(
      const Rect.fromLTWH(7, 44, 41, 7),
      Paint()
        ..color = gift ? const Color(0x33A94D0D) : const Color(0x33178064)
        ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 3),
    );
    canvas.save();
    canvas.translate(27, 30);
    canvas.rotate(gift ? -0.19 : 0.14);
    canvas.translate(-27, -30);
    if (gift) {
      _parcel(canvas);
    } else {
      _map(canvas);
    }
    canvas.restore();
    _sparkle(canvas, 6, 15, 5, gift ? 0xFFF79305 : 0xFFFFFFFF);
    _sparkle(canvas, 43, 8, 3, gift ? 0xFFFFFEF7 : 0xFF018371);
    _sparkle(canvas, 46, 40, 4, 0xFFFFFFFF);
    canvas.restore();
  }

  static void _face(Canvas canvas, int color, List<double> points) {
    final path = Path()..moveTo(points[0], points[1]);
    for (var i = 2; i < points.length; i += 2) {
      path.lineTo(points[i], points[i + 1]);
    }
    canvas.drawPath(path..close(), Paint()..color = Color(color));
  }

  static void _sparkle(Canvas canvas, double x, double y, double r, int color) {
    final path = Path()
      ..moveTo(x, y - r)
      ..quadraticBezierTo(x, y, x + r, y)
      ..quadraticBezierTo(x, y, x, y + r)
      ..quadraticBezierTo(x, y, x - r, y)
      ..quadraticBezierTo(x, y, x, y - r)
      ..close();
    canvas.drawPath(path, Paint()..color = Color(color));
  }

  static void _parcel(Canvas canvas) {
    const berry = 0xFFBB1026;
    const scarlet = 0xFFFF4142;
    const sun = 0xFFFFC400;
    final loops = Path()
      ..moveTo(27, 20)
      ..cubicTo(5, 20, 20, -2, 27, 20)
      ..moveTo(27, 20)
      ..cubicTo(32, -2, 49, 20, 27, 20);
    final ribbon = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 4.2
      ..color = const Color(0xFFFF9C06);
    canvas.drawPath(loops, ribbon);
    canvas.drawPath(
      loops.shift(const Offset(0, -1)),
      ribbon
        ..strokeWidth = 2.1
        ..color = const Color(0xFFFFDF5C),
    );

    // Box, wrap and shadow below the lid.
    _face(canvas, scarlet, const [11, 24, 34, 26, 34, 48, 11, 44]);
    _face(canvas, berry, const [34, 26, 44, 23, 44, 43, 34, 48]);
    _face(canvas, sun, const [20, 25, 26, 26, 26, 46.6, 20, 45.55]);
    _face(canvas, 0xFFFF8E03, const [38, 25, 41, 24, 41, 44.5, 38, 46]);
    _face(canvas, 0x27B80A15, const [11, 29, 34, 32, 44, 28, 44, 31, 34, 35, 11, 32]);

    // Lid and crossing ribbons.
    _face(canvas, 0xFFEE1933, const [9, 20, 35, 23, 35, 32, 9, 28]);
    _face(canvas, 0xFF9D0C27, const [35, 23, 46, 19, 46, 27, 35, 32]);
    _face(canvas, 0xFFFF7474, const [9, 20, 21, 16, 46, 19, 35, 23]);
    _face(canvas, 0xFFFFDD42, const [19, 21, 25, 21.8, 25, 30.5, 19, 29.5]);
    _face(canvas, sun, const [39, 21.5, 42.5, 20, 42.5, 28.5, 39, 30]);
    _face(canvas, 0xFFFFEB89, const [19, 21.2, 31, 17, 37, 18, 25, 22]);
    _face(canvas, sun, const [39, 21.5, 42.5, 20, 18, 17, 14, 18.3]);
  }

  static void _map(Canvas canvas) {
    _face(canvas, 0xFF00A486, const [6, 23, 20, 17, 20, 42, 5, 48]);
    _face(canvas, 0xFF00786D, const [20, 17, 32, 23, 33, 48, 20, 42]);
    _face(canvas, 0xFF22C8A4, const [32, 23, 45, 17, 47, 42, 33, 48]);
    final trail = Path()
      ..moveTo(6, 35)
      ..lineTo(20, 27)
      ..lineTo(32, 33)
      ..lineTo(46, 26)
      ..moveTo(14, 44)
      ..lineTo(14, 31)
      ..moveTo(24, 44)
      ..lineTo(32, 38)
      ..lineTo(42, 44);
    canvas.drawPath(
      trail,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2.3
        ..color = const Color(0xAAE2FFE7),
    );
    canvas.drawOval(
      const Rect.fromLTWH(19, 30, 14, 4),
      Paint()..color = const Color(0x5007413F),
    );
    final pin = Path()
      ..moveTo(26, 32)
      ..cubicTo(24, 30, 15, 22, 15, 16)
      ..cubicTo(15, 1, 37, 1, 37, 16)
      ..cubicTo(37, 22, 28, 30, 26, 32)
      ..close();
    const shading = LinearGradient(
      begin: Alignment.topLeft,
      end: Alignment.bottomRight,
      colors: [Color(0xFFFF6D54), Color(0xFFD80027)],
    );
    canvas.drawPath(
      pin,
      Paint()..shader = shading.createShader(pin.getBounds()),
    );
    canvas.drawCircle(const Offset(26, 16), 4.4, Paint()..color = Colors.white);
  }

  @override
  bool shouldRepaint(WorkerShortcutPainter oldDelegate) => oldDelegate.gift != gift;
}
