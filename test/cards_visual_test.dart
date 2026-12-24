import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/client/client_orders_screen.dart';
import 'package:gpm_platform/screens/logist/logist_orders_screen.dart';
import 'package:gpm_platform/screens/worker/worker_dashboard_screen.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';

import 'gpm_gold_design_test.dart' show captureGold;
import 'support/load_test_fonts.dart';

class _CardsApi extends GpmApiService {
  @override
  Future<List<Map<String,dynamic>>> getOrders() async => [
    for (final (i, status) in ['DONE_PENDING', 'NEW', 'IN_PROCESS'].indexed)
      {
        'id': 'demo-$i',
        'title': i == 0 ? 'Погрузка и разгрузка товаров на складе' : 'Переезд офиса',
        'status': status,
        'created_at': DateTime(2026,12,23,10,15).toIso8601String(),
        'scheduled_at': DateTime(2026,12,24,17,30).toIso8601String(),
        if(i==0) 'terms_changed_at': DateTime(2026,12,23,10,45).toIso8601String(),
        'city': 'Москва', 'address': 'Тестовый адрес, 1', 'workers_count': 3,
        'hours': 5, 'price_per_hour': 750,
      }
  ];
  @override
  Future<List<Map<String,dynamic>>> getApplicationsForOrder(String orderId) async => [];
}

void main(){
  setUpAll(loadMobileTestFonts);
  for(final config in [(320.0,640.0,1.2),(390.0,844.0,1.0),(1120.0,800.0,1.0)]) {
    for(final (role,screen) in <(String,Widget)>[
      ('logist',const LogistOrdersScreen()),
      ('client',const ClientOrdersScreen()),
      ('dashboard',const WorkerDashboardScreen()),
    ]){
      testWidgets('review $role $config',(tester)async{
        tester.view.physicalSize = Size(config.$1,config.$2);
        tester.view.devicePixelRatio = 1;
        tester.platformDispatcher.textScaleFactorTestValue = config.$3;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        dotenv.loadFromString(envString:'GPM_APP_MODE=demo\n');
        app.gpmApi=_CardsApi();
        final key=GlobalKey();
        await tester.pumpWidget(RepaintBoundary(
          key: key,
          child:MaterialApp(debugShowCheckedModeBanner:false,
          theme:buildGpmTheme(),home:Scaffold(body:screen)),
        ));
        await tester.pumpAndSettle();
        expect(tester.takeException(),isNull);
        if(role!='dashboard') {
          expect(find.text('Погрузка и разгрузка товаров на складе'), findsOneWidget);
        }
        await captureGold(tester,key,'${role}_${config.$1.toInt()}');
      });
    }
  }
}
