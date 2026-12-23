import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/logist/logist_profile_screen.dart';
import 'package:gpm_platform/screens/logist/logist_orders_screen.dart';
import 'package:gpm_platform/screens/client/client_orders_screen.dart';
import 'package:gpm_platform/screens/worker/worker_orders_screen.dart';
import 'package:gpm_platform/screens/worker/worker_profile_screen.dart';
import 'package:gpm_platform/screens/auth/login_screen.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'logist_admin_screen_test.dart' show AdminTestApi;
import 'worker_rating_order_ui_test.dart' show RatingOrderUiApi;
import 'crew_attendance_test.dart' show CrewFakeApi, fixture;

import 'support/load_test_fonts.dart';

void main() {
  setUpAll(loadMobileTestFonts);
  setUp(()=>dotenv.loadFromString(envString:'GPM_APP_MODE=demo\n'));
  for(final size in [const Size(320,640),const Size(360,740),const Size(411,810)]) {
    for(final page in ['logist','client','invite','profile','admin','future-order']) {
      testWidgets('phone $size $page at 120 percent', (tester) async {
        tester.view.physicalSize=size;
        tester.view.devicePixelRatio=1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final data=RatingOrderUiApi();
        app.gpmApi=data;
        late Widget subject;
        switch(page) {
          case 'logist':
            subject=LogistOrderDetailsScreen(order:data.order,onUpdate:(){});
          case 'client':
            data.order['created_by_role']='client';
            data.order['can_rate_workers']=true;
            subject=const ClientOrderDetailsScreen(orderId:'job-1');
          case 'admin':
            app.gpmApi=AdminTestApi(admin:true);
            subject=const Scaffold(body:LogistProfileScreen());
          case 'invite':
            subject=GpmLoginScreen(onSignedIn:(){});
          case 'profile':
            app.gpmApi=GpmApiService();
            subject=const Scaffold(body:WorkerProfileScreen());
          case 'future-order':
            app.gpmApi=CrewFakeApi({...fixture(), 'mode':'solo', 'session':null});
            subject=WorkerOrderDetailsScreen(order:{
              'id':'FUTURE','title':'Тест даты','status':'PROCESSED','is_assigned_to_worker':true,
              'scheduled_at':DateTime.now().toUtc().add(const Duration(days:1)).toIso8601String(),
            });
        }
        await tester.pumpWidget(MaterialApp(
          theme:buildGpmTheme(),home:subject,
          builder:(context,child)=>MediaQuery(data:MediaQuery.of(context).copyWith(textScaler:TextScaler.linear(1.2)),child:child!),
        ));
        await tester.pumpAndSettle();
        if(page=='future-order'){
          final qr=find.byKey(const Key('crew_presence'));
          final enabled=qr.evaluate().isNotEmpty && tester.widget<FilledButton>(qr).onPressed!=null;
          debugPrint('QA_FUTURE_UI size=$size present=${qr.evaluate().length} enabled=$enabled');
        }
        final taps=switch(page) {
          'admin'=>['Управление логистами','Настроить'],
          'invite'=>['Исполнитель','Регистрация'],
          'profile'=>['Проверить документы'],
          'logist'=>['Справился хорошо','Сохранить оценку','Принять выполненную работу','Принять работу'],
          'client'=>['Оценить'],
          _=><String>[],
        };
        for(final name in taps) {
          final button=find.text(name);
          await tester.ensureVisible(button);
          await tester.pumpAndSettle();
          await tester.tap(button);
          await tester.pumpAndSettle();
        }
        if(page=='logist')expect(data.statusCalls,1);
        if(page=='client')expect(find.text('Сохранить оценку'),findsOneWidget);
        expect(tester.takeException(),isNull);
        await tester.pumpWidget(const SizedBox.shrink());
      });
    }
  }
}
