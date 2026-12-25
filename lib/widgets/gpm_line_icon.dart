import 'package:flutter/material.dart';

/// Shared outline pictograms for the navigation bar and chat controls.
/// Each path uses a 24 x 24 grid and inherits the active tab color.
enum GpmGlyph {
  orders, home, messages, wallet, profile, team, analytics, create,
  warehouse, truck, armchair, parcel, building, panels, pin, support, send,
}

class GpmLineIcon extends StatelessWidget {
  final GpmGlyph glyph;
  final double size;
  final Color? color;

  const GpmLineIcon(this.glyph, {super.key, this.size = 22, this.color});

  @override
  Widget build(BuildContext context) {
    final theme = IconTheme.of(context);
    final ink = color ?? theme.color ?? Theme.of(context).colorScheme.onSurface;
    return SizedBox.square(
      dimension: size,
      child: CustomPaint(
        painter: _GlyphPainter(glyph, ink.withValues(alpha: ink.a * (theme.opacity ?? 1))),
      ),
    );
  }
}

class _GlyphPainter extends CustomPainter {
  final GpmGlyph glyph;
  final Color color;
  const _GlyphPainter(this.glyph, this.color);

  static Path _outline(GpmGlyph glyph) {
    final path = Path();
    void box(double l, double t, double r, double b, [double radius = 2]) {
      path.addRRect(RRect.fromLTRBR(l, t, r, b, Radius.circular(radius)));
    }
    void circle(double x, double y, double radius) {
      path.addOval(Rect.fromCircle(center: Offset(x, y), radius: radius));
    }

    switch (glyph) {
      case GpmGlyph.orders:
        box(8, 2, 16, 6);
        path
          ..moveTo(8, 4)..lineTo(6, 4)..quadraticBezierTo(4, 4, 4, 6)
          ..lineTo(4, 20)..quadraticBezierTo(4, 22, 6, 22)
          ..lineTo(18, 22)..quadraticBezierTo(20, 22, 20, 20)
          ..lineTo(20, 6)..quadraticBezierTo(20, 4, 18, 4)..lineTo(16, 4)
          ..moveTo(8, 11)..lineTo(8.1, 11)..moveTo(12, 11)..lineTo(16, 11)
          ..moveTo(8, 16)..lineTo(8.1, 16)..moveTo(12, 16)..lineTo(16, 16);
      case GpmGlyph.home:
        path
          ..moveTo(3, 10)..lineTo(12, 2.5)..lineTo(21, 10)
          ..lineTo(21, 20)..quadraticBezierTo(21, 22, 19, 22)
          ..lineTo(15, 22)..lineTo(15, 14)..quadraticBezierTo(15, 13, 14, 13)
          ..lineTo(10, 13)..quadraticBezierTo(9, 13, 9, 14)
          ..lineTo(9, 22)..lineTo(5, 22)..quadraticBezierTo(3, 22, 3, 20)..close();
      case GpmGlyph.messages:
        path
          ..moveTo(2, 17)..lineTo(2, 4)..quadraticBezierTo(2, 2, 4, 2)
          ..lineTo(14, 2)..quadraticBezierTo(16, 2, 16, 4)
          ..lineTo(16, 11)..quadraticBezierTo(16, 13, 14, 13)
          ..lineTo(6, 13)..close()
          ..moveTo(8, 16.5)..quadraticBezierTo(8, 18, 10, 18)
          ..lineTo(18, 18)..lineTo(22, 22)..lineTo(22, 9)
          ..quadraticBezierTo(22, 7, 20, 7)..lineTo(19.5, 7);
      case GpmGlyph.wallet:
        path
          ..moveTo(20, 4)..lineTo(5, 4)..cubicTo(1.7, 4, 1.7, 9, 5, 9)
          ..lineTo(19, 9)..quadraticBezierTo(21, 9, 21, 11)..lineTo(21, 12)
          ..moveTo(2.5, 6.5)..lineTo(2.5, 18)..quadraticBezierTo(2.5, 21, 5, 21)
          ..lineTo(19, 21)..quadraticBezierTo(21, 21, 21, 19)..lineTo(21, 17);
        box(15, 12, 22, 17, 1.5);
      case GpmGlyph.profile:
        circle(12, 7, 4.7);
        path..moveTo(3.5, 21.5)..cubicTo(4, 11, 20, 11, 20.5, 21.5);
      case GpmGlyph.team:
        circle(9, 7.5, 4.2);
        path
          ..moveTo(2, 20.5)..cubicTo(2.6, 11.6, 15.4, 11.6, 16, 20.5)
          ..moveTo(16, 3.8)..cubicTo(20, 5, 20, 10, 16, 11.3)
          ..moveTo(17.5, 14.5)..quadraticBezierTo(21.3, 15.5, 22, 20.5);
      case GpmGlyph.analytics:
        path
          ..moveTo(3, 3)..lineTo(3, 19)..quadraticBezierTo(3, 21, 5, 21)
          ..lineTo(22, 21)..moveTo(8, 16)..lineTo(8, 11)
          ..moveTo(13.5, 16)..lineTo(13.5, 5)..moveTo(19, 16)..lineTo(19, 8);
      case GpmGlyph.create:
        circle(12, 12, 9.5);
        path..moveTo(8, 12)..lineTo(16, 12)..moveTo(12, 8)..lineTo(12, 16);
      case GpmGlyph.warehouse:
        path
          ..moveTo(2, 21)..lineTo(2, 7)..lineTo(12, 2.8)..lineTo(22, 7)
          ..lineTo(22, 21)..close()..moveTo(6, 21)..lineTo(6, 10)
          ..lineTo(18, 10)..lineTo(18, 21)..moveTo(6, 14)..lineTo(18, 14)
          ..moveTo(6, 17.5)..lineTo(18, 17.5);
      case GpmGlyph.truck:
        path
          ..moveTo(4, 17)..lineTo(1.5, 17)..lineTo(1.5, 5)..lineTo(14.5, 5)
          ..lineTo(14.5, 17)..lineTo(8.5, 17)..moveTo(14.5, 9)..lineTo(19, 9)
          ..lineTo(22.5, 14)..lineTo(22.5, 17)..lineTo(20.3, 17)
          ..moveTo(14.5, 17)..lineTo(15.7, 17);
        circle(6.2, 17.8, 2.3);
        circle(18, 17.8, 2.3);
      case GpmGlyph.armchair:
        path
          ..moveTo(5, 9)..lineTo(5, 7)..quadraticBezierTo(5, 4, 8, 4)
          ..lineTo(16, 4)..quadraticBezierTo(19, 4, 19, 7)..lineTo(19, 9)
          ..moveTo(2, 12)..cubicTo(2, 8, 7, 8, 7, 12)..lineTo(7, 14)
          ..lineTo(17, 14)..lineTo(17, 12)..cubicTo(17, 8, 22, 8, 22, 12)
          ..lineTo(22, 16)..quadraticBezierTo(22, 19, 19, 19)
          ..lineTo(5, 19)..quadraticBezierTo(2, 19, 2, 16)..close()
          ..moveTo(5, 19)..lineTo(5, 21)..moveTo(19, 19)..lineTo(19, 21);
      case GpmGlyph.parcel:
        path
          ..moveTo(2.5, 7)..lineTo(12, 2)..lineTo(21.5, 7)..lineTo(21.5, 17)
          ..lineTo(12, 22)..lineTo(2.5, 17)..close()
          ..moveTo(2.5, 7)..lineTo(12, 12)..lineTo(21.5, 7)
          ..moveTo(12, 12)..lineTo(12, 22)..moveTo(7, 4.7)..lineTo(16.5, 9.7);
      case GpmGlyph.building:
        box(3, 3, 15, 21);
        path
          ..moveTo(15, 9)..lineTo(21, 9)..lineTo(21, 21)..lineTo(13, 21)
          ..moveTo(9, 21)..lineTo(9, 17);
        for (final y in [7.0, 10.5, 14.0]) {
          path..moveTo(7, y)..lineTo(7.2, y)..moveTo(11, y)..lineTo(11.2, y);
        }
      case GpmGlyph.panels:
        box(2, 4, 22, 20);
        path..moveTo(2, 9)..lineTo(22, 9)..moveTo(9, 9)..lineTo(9, 20);
      case GpmGlyph.pin:
        path
          ..moveTo(12, 22)..cubicTo(10, 19, 4, 15, 4, 10)
          ..cubicTo(4, -.4, 20, -.4, 20, 10)..cubicTo(20, 15, 14, 19, 12, 22);
        circle(12, 10, 2.6);
      case GpmGlyph.support:
        path
          ..moveTo(3, 13)..lineTo(3, 11)..cubicTo(3, -.5, 21, -.5, 21, 11)
          ..lineTo(21, 18)..quadraticBezierTo(21, 22, 17, 22)..lineTo(13, 22);
        box(3, 11, 8, 18);
        box(16, 11, 21, 18);
      case GpmGlyph.send:
        path
          ..moveTo(3, 3)..lineTo(22, 12)..lineTo(3, 21)..lineTo(6, 12)..close()
          ..moveTo(6, 12)..lineTo(21, 12);
    }
    return path;
  }

  static final _paths = {for (final glyph in GpmGlyph.values) glyph: _outline(glyph)};

  @override
  void paint(Canvas canvas, Size size) {
    canvas.scale(size.width / 24);
    canvas.drawPath(_paths[glyph]!, Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.9
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round);
  }

  @override
  bool shouldRepaint(_GlyphPainter old) => glyph != old.glyph || color != old.color;
}
