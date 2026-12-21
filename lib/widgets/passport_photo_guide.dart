import 'package:flutter/material.dart';

/// A synthetic example of framing the open passport, not a document image.
class PassportPhotoGuide extends StatelessWidget {
  const PassportPhotoGuide({super.key});

  @override
  Widget build(BuildContext context) {
    return Semantics(
      image: true,
      label: 'Схема: основной разворот целиком, все края видны.',
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 260),
            child: AspectRatio(
              aspectRatio: 260 / 116,
              child: CustomPaint(painter: _PassportFramePainter()),
            ),
          ),
          const SizedBox(height: 8),
          Text(
            'Основной разворот целиком. Все края в кадре.',
            textAlign: TextAlign.center,
            style: Theme.of(context).textTheme.bodySmall,
          ),
        ],
      ),
    );
  }
}

class _PassportFramePainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    canvas.save();
    canvas.scale(size.width / 260, size.height / 116);
    final paint = Paint()..isAntiAlias = true;
    void box(Rect rect, Color color, [double radius = 4]) {
      paint.color = color;
      canvas.drawRRect(
        RRect.fromRectAndRadius(rect, Radius.circular(radius)),
        paint,
      );
    }

    box(const Rect.fromLTWH(0, 0, 260, 116), const Color(0xffe6f4ec), 10);
    box(const Rect.fromLTWH(42, 17, 176, 82), const Color(0xff824e50));
    box(const Rect.fromLTWH(46, 21, 83, 74), const Color(0xfffaf4e9));
    box(const Rect.fromLTWH(131, 21, 83, 74), const Color(0xfffaf4e9));
    box(const Rect.fromLTWH(53, 28, 69, 5), const Color(0xffa99491), 2);
    for (var i = 0; i < 6; i++) {
      box(
        Rect.fromLTWH(53, 40 + i * 7.0, i == 5 ? 43 : 67, 3),
        const Color(0xffccc1b9),
        1,
      );
    }
    box(const Rect.fromLTWH(139, 29, 28, 39), const Color(0xffded8cb));
    paint.color = const Color(0xff929b99);
    canvas.drawCircle(const Offset(153, 40), 6, paint);
    canvas.drawOval(const Rect.fromLTWH(143, 49, 20, 15), paint);
    for (var i = 0; i < 5; i++) {
      box(
        Rect.fromLTWH(173, 31 + i * 7.0, i == 4 ? 25 : 34, 3),
        const Color(0xffb5ada4),
        1,
      );
    }
    for (var i = 0; i < 2; i++) {
      box(
        Rect.fromLTWH(139, 78 + i * 7.0, 68, 3),
        const Color(0xffccc1b9),
        1,
      );
    }
    paint
      ..color = const Color(0xff268755)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.5
      ..strokeCap = StrokeCap.round;
    final corners = <Path>[
      Path()..moveTo(30, 30)..lineTo(30, 10)..lineTo(50, 10),
      Path()..moveTo(210, 10)..lineTo(230, 10)..lineTo(230, 30),
      Path()..moveTo(30, 86)..lineTo(30, 106)..lineTo(50, 106),
      Path()..moveTo(210, 106)..lineTo(230, 106)..lineTo(230, 86),
    ];
    for (final corner in corners) {
      canvas.drawPath(corner, paint);
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _PassportFramePainter oldDelegate) => false;
}
