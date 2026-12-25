import 'package:flutter/material.dart';

import '../../widgets/gpm_line_icon.dart';

abstract final class ChatColors {
  static const ink = Color(0xff122433);
  static const muted = Color(0xff536c78);
  static const line = Color(0xffe1ebeb);
  static const inbox = Color(0xfff0f6f5);
  static const room = Color(0xffe6f4f1);
  static const teal = Color(0xff00766a);
  static const selected = Color(0xffdef5ee);
  static const outgoing = Color(0xffb5eddb);
  static const colleague = Color(0xff6551b3);
  static const shadow = BoxShadow(
    color: Color(0x10223a43), offset: Offset(0, 1), blurRadius: 3,
  );

  static const border = OutlineInputBorder(
    borderRadius: BorderRadius.all(Radius.circular(13)),
    borderSide: BorderSide(color: line),
  );
  static const focusBorder = OutlineInputBorder(
    borderRadius: BorderRadius.all(Radius.circular(13)),
    borderSide: BorderSide(color: teal, width: 1.5),
  );
}

/// Stable visual bookmarks. The server supplies no category or photo.
class ThreadAvatar extends StatelessWidget {
  final String orderId;
  const ThreadAvatar(this.orderId, {super.key});

  static const _styles = [
    (GpmGlyph.warehouse, Color(0xffd7f0eb), Color(0xff08766c)),
    (GpmGlyph.truck, Color(0xffffe9cc), Color(0xffa04e09)),
    (GpmGlyph.armchair, Color(0xffe7e4ff), Color(0xff6249a5)),
    (GpmGlyph.parcel, Color(0xffd9edff), Color(0xff2e6597)),
    (GpmGlyph.building, Color(0xffffe2e0), Color(0xffb8404a)),
    (GpmGlyph.panels, Color(0xffeae6e1), Color(0xff705f54)),
  ];

  @override
  Widget build(BuildContext context) {
    final index = orderId.codeUnits.fold<int>(4, (v, c) => (31 * v - c) % _styles.length);
    final (glyph, tint, ink) = _styles[index];
    return CircleAvatar(
      radius: 22,
      backgroundColor: tint,
      child: GpmLineIcon(glyph, color: ink, size: 23),
    );
  }
}

class ChatBackdrop extends StatelessWidget {
  final Widget child;
  final bool inbox;
  const ChatBackdrop({super.key, required this.child, this.inbox = false});

  @override
  Widget build(BuildContext context) {
    return Stack(
      fit: StackFit.expand,
      children: [
        Positioned.fill(
          child: RepaintBoundary(
            child: CustomPaint(painter: _Pattern(inbox: inbox)),
          ),
        ),
        child,
      ],
    );
  }
}

/// One tiled, static drawing behind the scrollable content.
class _Pattern extends CustomPainter {
  final bool inbox;
  const _Pattern({required this.inbox});

  static final _tile = _drawTile();

  static Path _drawTile() {
    final tile = Path()
      // Parcel and packing tape.
      ..moveTo(16, 19)..lineTo(27, 13)..lineTo(39, 19)..lineTo(39, 33)
      ..lineTo(27, 40)..lineTo(16, 33)..close()
      ..moveTo(16, 19)..lineTo(27, 25)..lineTo(39, 19)
      ..moveTo(27, 25)..lineTo(27, 40)
      ..moveTo(21, 16)..lineTo(33, 22)..lineTo(33, 28)
      // Truck.
      ..addRect(const Rect.fromLTWH(88, 59, 23, 16))
      ..moveTo(111, 64)..lineTo(118, 64)..lineTo(123, 72)
      ..lineTo(123, 75)..lineTo(111, 75)
      ..moveTo(87, 64)..lineTo(81, 64)..moveTo(87, 69)..lineTo(77, 69)
      // Pin.
      ..moveTo(114, 16)..cubicTo(114, 5, 130, 5, 130, 16)
      ..quadraticBezierTo(130, 22, 122, 30)..quadraticBezierTo(114, 22, 114, 16)
      // Message and check marks.
      ..moveTo(42, 111)..lineTo(61, 111)..cubicTo(73, 111, 73, 93, 61, 93)
      ..lineTo(42, 93)..quadraticBezierTo(33, 93, 33, 102)..lineTo(33, 116)..close()
      ..moveTo(44, 102)..lineTo(47, 105)..lineTo(54, 98)
      ..moveTo(55, 104)..lineTo(61, 98)
      ..moveTo(77, 18)..lineTo(77, 28)..moveTo(72, 23)..lineTo(82, 23)
      ..moveTo(17, 68)..lineTo(19, 73)..lineTo(24, 75)..lineTo(19, 77)
      ..lineTo(17, 82)..lineTo(15, 77)..lineTo(10, 75)..lineTo(15, 73)..close()
      ..moveTo(149, 88)..lineTo(149, 95)..moveTo(145, 92)..lineTo(153, 92)
      ..moveTo(96, 121)..lineTo(104, 116)..lineTo(106, 122)..lineTo(118, 106);
    for (final (x, y, r) in [(95, 77, 3), (116, 77, 3), (122, 16, 3),
        (53, 51, 2), (13, 126, 2), (146, 38, 2)]) {
      tile.addOval(Rect.fromCircle(center: Offset(x.toDouble(), y.toDouble()), radius: r.toDouble()));
    }
    final routes = Path()
      ..moveTo(121, 35)..quadraticBezierTo(109, 46, 94, 39)..quadraticBezierTo(79, 32, 70, 47)
      ..moveTo(140, 107)..quadraticBezierTo(136, 125, 151, 129)
      ..moveTo(26, 50)..quadraticBezierTo(34, 70, 56, 68);
    for (final line in routes.computeMetrics()) {
      for (double i = 0; i < line.length; i += 8) {
        tile.addPath(line.extractPath(i, i + 3), Offset.zero);
      }
    }
    return tile;
  }

  @override
  void paint(Canvas canvas, Size size) {
    canvas.save();
    canvas.clipRect(Offset.zero & size);
    canvas.drawColor(inbox ? ChatColors.inbox : ChatColors.room, BlendMode.src);
    final pen = Paint()
      ..color = Color(inbox ? 0x11196961 : 0x19196961)
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round
      ..strokeWidth = 1.45;
    canvas.rotate(-0.20944);
    final bounds = canvas.getLocalClipBounds();
    for (double y = (bounds.top / 142).floor() * 142.0; y < bounds.bottom; y += 142) {
      for (double x = (bounds.left / 166).floor() * 166.0; x < bounds.right; x += 166) {
        canvas.save();
        canvas.translate(x, y);
        canvas.drawPath(_tile, pen);
        canvas.restore();
      }
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(_Pattern old) => inbox != old.inbox;
}
