// Standalone design board. Only this test branch renders the four proposals.
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/worker/worker_order_push_button.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';
import 'package:gpm_platform/widgets/gpm_logo.dart';

const _ink = Color(0xFF152036);
const _teal = Color(0xFF006455);
const _red = Color(0xFFC01722);
const _labels = ['Общая панель', 'Акцент на бонусе', 'Иллюстрации', 'Контраст'];

void registerShortcutStudy() {
  testWidgets('compare four shortcuts in the same 360px orders header', (tester) async {
    tester.view.physicalSize = const Size(792, 640);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final key = GlobalKey();
    await tester.pumpWidget(
      MaterialApp(
        debugShowCheckedModeBanner: false,
        theme: buildGpmTheme(),
        home: RepaintBoundary(
          key: key,
          child: const Material(
            color: Color(0xFFE9EDF3),
            child: Padding(
              padding: EdgeInsets.fromLTRB(24, 21, 24, 20),
              child: Wrap(
                spacing: 24,
                runSpacing: 22,
                children: [_Panel(0), _Panel(1), _Panel(2), _Panel(3)],
              ),
            ),
          ),
        ),
      ),
    );
    await tester.runAsync(() => precacheImage(
      const AssetImage('assets/images/gpm_logo.png'),
      tester.element(find.byType(GpmLogoImage).first),
    ));
    await tester.pumpAndSettle();
    await tester.runAsync(() async {
      final box = key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
      final image = await box.toImage(pixelRatio: 2);
      final data = await image.toByteData(format: ui.ImageByteFormat.png);
      final file = File('build/gold-design-shots/options.png');
      await file.parent.create(recursive: true);
      await file.writeAsBytes(data!.buffer.asUint8List());
      image.dispose();
    });
    expect(tester.takeException(), isNull);
  });
}

class _Panel extends StatelessWidget {
  const _Panel(this.style);
  final int style;
  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: 360,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(children: [
            DecoratedBox(
              decoration: BoxDecoration(color: _ink, borderRadius: BorderRadius.circular(8)),
              child: SizedBox(width: 32, height: 25, child: Center(
                child: Text('0${style+1}', style: const TextStyle(
                  color: Colors.white, fontWeight: FontWeight.w800, fontSize: 13,
                )),
              )),
            ),
            const SizedBox(width: 10),
            Text(_labels[style], style: const TextStyle(
              fontSize: 17, fontWeight: FontWeight.w800, color: _ink,
            )),
          ]),
          const SizedBox(height: 11),
          Container(
            decoration: BoxDecoration(
              color: GpmColors.page,
              borderRadius: BorderRadius.circular(18),
              boxShadow: const [
                BoxShadow(color: Color(0x130C1C3F), blurRadius: 16, offset: Offset(0, 6)),
              ],
            ),
            clipBehavior: Clip.antiAlias,
            child: MediaQuery(
              data: MediaQuery.of(context).copyWith(size: const Size(360, 800)),
              child: DefaultTabController(
                length: 3,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    app.GpmHeader(
                      menu: OrderPushBell(
                        subscribed: false, assignmentOwner: false, onPressed: () {},
                      ),
                      onSignOut: () {},
                    ),
                    Padding(
                      padding: const EdgeInsets.fromLTRB(12, 10, 12, 2),
                      child: _Shortcuts(style),
                    ),
                    Padding(
                      padding: const EdgeInsets.fromLTRB(12, 8, 12, 4),
                      child: Wrap(spacing: 8, children: [
                        for (final day in ['Сегодня','Завтра','Все'])
                          ChoiceChip(label: Text(day), selected: day == 'Сегодня',
                            showCheckmark: false, onSelected: (_) {}),
                      ]),
                    ),
                    const TabBar(
                      labelPadding: EdgeInsets.symmetric(horizontal: 8),
                      tabs: [Tab(text: 'Доступные'), Tab(text: 'Мои'), Tab(text: 'История')],
                    ),
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _Shortcuts extends StatelessWidget {
  const _Shortcuts(this.style);
  final int style;

  Widget copy(bool bonus) {
    final color = style == 3 ? Colors.white : (style == 2 && !bonus) ? _teal : _ink;
    final amount = [ _red, const Color(0xFF802607), _red, const Color(0xFFFFE576) ][style];
    const type = TextStyle(fontSize: 13, height: 1.28, fontWeight: FontWeight.w700,
      letterSpacing: -0.12);
    return Text.rich(
      TextSpan(
        text: bonus ? 'Приведи друга\n' : 'Как начать\nработу',
        style: type.copyWith(color: color),
        children: bonus ? [
          const TextSpan(text: 'и получи '),
          TextSpan(text: '5 000 ₽', style: TextStyle(color: amount, fontWeight: FontWeight.w900)),
        ] : null,
      ),
      maxLines: 2,
    );
  }

  Widget card(bool bonus) {
    final icon = bonus ? Icons.card_giftcard_rounded : Icons.menu_book_rounded;
    final color = bonus ? _red : _teal;
    if (style == 0) {
      return Row(mainAxisAlignment: MainAxisAlignment.center,children: [
        Icon(icon, size: 23, color: color),
        const SizedBox(width: 10),
        copy(bonus),
      ]);
    }
    final background = [
      [Colors.white, Colors.white],
      bonus ? [const Color(0xFFFFED8C), const Color(0xFFFFCC0A)] : [Colors.white, Colors.white],
      bonus ? [const Color(0xFFFFF1D9), const Color(0xFFFFDEAA)] :
        [const Color(0xFFE1FAF1), const Color(0xFFB8F0E0)],
      bonus ? [const Color(0xFFD8182C),const Color(0xFFAF0C27)] :
        [const Color(0xFF273957),const Color(0xFF142038)],
    ][style];
    return Container(
      clipBehavior: Clip.antiAlias,
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(14),
        gradient: LinearGradient(colors: background, begin: Alignment.topLeft, end: Alignment.bottomRight),
        boxShadow: const [BoxShadow(color: Color(0x0F273145),offset: Offset(0,2),blurRadius: 4)],
      ),
      child: Stack(fit: StackFit.expand, children: [
        if (style == 1 && bonus) ...[
          for(final y in [-5.0,51.0])
            Positioned(left: 36, top: y, width: 10, height: 10,
              child: const DecoratedBox(decoration: BoxDecoration(color:GpmColors.page, shape:BoxShape.circle))),
          for (int n=0;n<7;n++)
            Positioned(left:40.5,top:8.5+n*6.0,width:1,height:3,
              child: const ColoredBox(color: Color(0x689D5F03))),
          const Positioned(left:9,top:16,child: Icon(Icons.redeem, size:24,color:Color(0xFF991824))),
        ],
        if(style == 1 && !bonus)
          const Positioned(left:10,top:12,width:32,height:32,child: DecoratedBox(
            decoration: BoxDecoration(color:Color(0xFFE1F6ED),shape:BoxShape.circle),
            child: Icon(Icons.play_arrow_rounded,color:_teal,size:24))),
        if(style == 2)
          Positioned(right: 0,bottom:0,width:52,height:56,child: CustomPaint(painter:_Art(bonus))),
        if(style == 3) ...[
          Positioned(right:-20,bottom:-20,child: Icon(icon,size:83, color:const Color(0x15FFFFFF))),
          const Positioned(right:9,top:9,child: Icon(Icons.arrow_outward_rounded, size:19, color:Colors.white)),
        ],
        Positioned(
          top:0,bottom:0,left: style==1 ? (bonus?50:49) : 13,
          child: Align(alignment: Alignment.centerLeft,child: copy(bonus)),
        ),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) => Container(
    height: 56,
    decoration: style==0 ? BoxDecoration(
      color:Colors.white, borderRadius:BorderRadius.circular(15),
      boxShadow: const [BoxShadow(color:Color(0x10233656),blurRadius:10,offset:Offset(0,3))],
    ) : null,
    child: Row(crossAxisAlignment:CrossAxisAlignment.stretch, children:[
      SizedBox(width:145,child:card(false)),
      if(style==0)
        const VerticalDivider(width:1,indent:12,endIndent:12,color:Color(0xFFDCE3ED))
      else
        const SizedBox(width:8),
      Expanded(child:card(true)),
    ]),
  );
}

class _Art extends CustomPainter {
  const _Art(this.bonus);
  final bool bonus;

  @override
  void paint(Canvas canvas, Size size) {
    final brush=Paint()..isAntiAlias=true;
    void poly(List<Offset> pts, int color) {
      final path=Path()..addPolygon(pts,true);
      canvas.drawPath(path,brush..color=Color(color));
    }
    void sparkle(double x,double y,double r, int color) {
      final path=Path()..moveTo(x,y-r)
        ..quadraticBezierTo(x,y,x+r,y)..quadraticBezierTo(x,y,x,y+r)
        ..quadraticBezierTo(x,y,x-r,y)..quadraticBezierTo(x,y,x,y-r)..close();
      canvas.drawPath(path,brush..color=Color(color));
    }
    canvas.drawOval(const Rect.fromLTWH(7,44,41,7),Paint()
      ..color=Color(bonus?0x33A94D0D:0x33178064)..maskFilter=const MaskFilter.blur(BlurStyle.normal,3));
    canvas.save();
    canvas.translate(27,30);
    canvas.rotate(bonus?-0.19:0.14);
    canvas.translate(-27,-30);
    if(bonus) {
      const berry=0xFFBB1026;
      const scarlet=0xFFFF4142;
      const sun=0xFFFFC400;
      final loops=Path()
        ..moveTo(27,20)..cubicTo(5,20,20,-2,27,20)
        ..moveTo(27,20)..cubicTo(32,-2,49,20,27,20);
      canvas.drawPath(loops,Paint()..style=PaintingStyle.stroke..strokeWidth=4.2..color=const Color(0xFFFF9C06));
      canvas.drawPath(loops.shift(const Offset(0,-1)),Paint()..style=PaintingStyle.stroke..strokeWidth=2.1..color=const Color(0xFFFFDF5C));
      poly(const [Offset(11,24),Offset(34,26),Offset(34,48),Offset(11,44)],scarlet);
      poly(const [Offset(34,26),Offset(44,23),Offset(44,43),Offset(34,48)],berry);
      poly(const [Offset(20,25),Offset(26,26),Offset(26,46.6),Offset(20,45.55)],sun);
      poly(const [Offset(38,25),Offset(41,24),Offset(41,44.5),Offset(38,46)],0xFFFF8E03);
      poly(const [Offset(11,29),Offset(34,32),Offset(44,28),Offset(44,31),Offset(34,35),Offset(11,32)],0x27B80A15);
      poly(const [Offset(9,20),Offset(35,23),Offset(35,32),Offset(9,28)],0xFFEE1933);
      poly(const [Offset(35,23),Offset(46,19),Offset(46,27),Offset(35,32)],0xFF9D0C27);
      poly(const [Offset(9,20),Offset(21,16),Offset(46,19),Offset(35,23)],0xFFFF7474);
      poly(const [Offset(19,21),Offset(25,21.8),Offset(25,30.5),Offset(19,29.5)],0xFFFFDD42);
      poly(const [Offset(39,21.5),Offset(42.5,20),Offset(42.5,28.5),Offset(39,30)],sun);
      poly(const [Offset(19,21.2),Offset(31,17),Offset(37,18),Offset(25,22)],0xFFFFEB89);
      poly(const [Offset(39,21.5),Offset(42.5,20),Offset(18,17),Offset(14,18.3)],sun);
    } else {
      poly(const [Offset(6,23),Offset(20,17),Offset(20,42),Offset(5,48)],0xFF00A486);
      poly(const [Offset(20,17),Offset(32,23),Offset(33,48),Offset(20,42)],0xFF00786D);
      poly(const [Offset(32,23),Offset(45,17),Offset(47,42),Offset(33,48)],0xFF22C8A4);
      final trail=Path()..moveTo(6,35)..lineTo(20,27)..lineTo(32,33)..lineTo(46,26)
        ..moveTo(14,44)..lineTo(14,31)..moveTo(24,44)..lineTo(32,38)..lineTo(42,44);
      canvas.drawPath(trail,Paint()..style=PaintingStyle.stroke..strokeWidth=2.3..color=const Color(0xAAE2FFE7));
      canvas.drawOval(const Rect.fromLTWH(19,30,14,4),brush..color=const Color(0x5007413F));
      final pin=Path()..moveTo(26,32)..cubicTo(24,30,15,22,15,16)
        ..cubicTo(15,1,37,1,37,16)..cubicTo(37,22,28,30,26,32)..close();
      canvas.drawPath(pin,Paint()..shader=const LinearGradient(
        begin:Alignment.topLeft,end:Alignment.bottomRight,
        colors:[Color(0xFFFF6D54),Color(0xFFD80027)]).createShader(pin.getBounds()));
      canvas.drawCircle(const Offset(26,16),4.4,brush..color=Colors.white);
    }
    canvas.restore();
    sparkle(6,15,5,bonus?0xFFF79305:0xFFFFFFFF);
    sparkle(43,8,3,bonus?0xFFFFFEF7:0xFF018371);
    sparkle(46,40,4,0xFFFFFFFF);
  }

  @override
  bool shouldRepaint(_Art oldDelegate)=>oldDelegate.bonus!=bonus;
}
