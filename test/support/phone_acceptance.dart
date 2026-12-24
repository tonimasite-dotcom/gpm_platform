// Test-only entry. The build reuses service doubles from the widget tests.
import 'dart:async';
import 'dart:convert';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:gpm_platform/main.dart' as app;
import 'package:gpm_platform/screens/logist/logist_orders_screen.dart';
import 'package:gpm_platform/screens/client/client_orders_screen.dart';
import 'package:gpm_platform/screens/worker/worker_profile_screen.dart';
import 'package:gpm_platform/screens/worker/worker_dashboard_screen.dart';
import 'package:gpm_platform/screens/worker/worker_orders_screen.dart';
import 'package:gpm_platform/services/gpm_api_service.dart';
import 'package:gpm_platform/theme/gpm_theme.dart';
import 'package:gpm_platform/widgets/worker_rating.dart';
import 'package:http/http.dart' as http;

// The same synthetic services as the two rating widget suites.
class RatingUiApi extends GpmApiService {
  Map<String, dynamic>? review = {
    'result': 'fail',
    'rating_delta': -2,
    'revision': 1,
    'reason': 'Работы выполнены не полностью',
    'reviewed_at': '2026-11-19T12:00:00Z',
    'revisions': [
      {
        'result': 'fail',
        'rating_delta': -2,
        'revision': 1,
        'reason': 'Работы выполнены не полностью',
        'reviewed_at': '2026-11-19T12:00:00Z',
      },
    ],
    'appeals': <Map<String, dynamic>>[],
  };
  bool allowManage = true;
  bool failAppealOnce = false;
  bool failCorrectionAfterSaveOnce = false;
  bool conflict = false;
  bool paged = false;
  int appliedCorrections = 0;
  int statusCalls = 0;
  final appealRequests = <String>[];
  final correctionRequests = <String>[];
  final offsets = <int>[];

  Map<String, dynamic> snapshot() => review == null
      ? {}
      : Map<String, dynamic>.from(jsonDecode(jsonEncode(review)) as Map);

  @override
  Future<Map<String, dynamic>> getWorkerRatingHistory({
    String? workerId,
    String? orderId,
    int offset = 0,
    int limit = 20,
  }) async {
    offsets.add(offset);
    final record = snapshot();
    final positive = {'success', 'excellent'}.contains(record['result']);
    final voided = record['result'] == 'void';
    return {
      'summary': {
        'rating': record['rating_delta'] ?? 0,
        'review_count': review == null || voided ? 0 : 1,
        'positive_percent': positive ? 100 : 0,
        'concern_count': record['result'] == 'good' ? 1 : 0,
        'unsuccessful_count': record['result'] == 'fail' ? 1 : 0,
        'void_count': voided ? 1 : 0,
        'has_legacy_balance': false,
      },
      'history': [
        {
          'order_id': offset == 0 ? 'job-1' : 'job-2',
          'order_title': offset == 0 ? 'Синтетическая заявка' : 'Вторая заявка',
          'order_status': 'CONVERTED',
          'can_manage': workerId != null && allowManage,
          'can_review': workerId != null && allowManage && review == null,
          'review': review == null ? null : record,
          'date': '2026-11-19T12:00:00Z',
        },
      ],
      'has_more': paged && offset == 0,
      'next_offset': offset + 1,
      'scope': workerId == null ? 'self' : 'own_orders',
    };
  }

  @override
  Future<Map<String, dynamic>> appealWorkerRating({
    required String orderId,
    required String reason,
    required int expectedRevision,
    required String requestId,
  }) async {
    appealRequests.add(requestId);
    if (failAppealOnce) {
      failAppealOnce = false;
      throw Exception('Связь потеряна. Повторите запрос.');
    }
    final appeals = review!['appeals'] as List;
    appeals.add({
      'revision': expectedRevision,
      'reason': reason,
      'status': 'open',
      'created_at': '2026-11-19T12:10:00Z',
    });
    return {'success': true};
  }

  @override
  Future<Map<String, dynamic>> correctWorkerRating({
    required String orderId,
    required String workerId,
    required String result,
    required String reason,
    required int expectedRevision,
    required String requestId,
  }) async {
    correctionRequests.add(requestId);
    if (review!['request_id'] == requestId) {
      return {'success': true, 'already_recorded': true};
    }
    if (conflict) {
      throw Exception('Оценка уже изменилась. Обновите историю');
    }
    appliedCorrections++;
    final newRecord = <String, dynamic>{
      'result': result,
      'rating_delta': workerResultDeltas[result] ?? 0,
      'revision': expectedRevision + 1,
      'reason': reason,
      'reviewed_at': '2026-11-19T12:15:00Z',
      'request_id': requestId,
    };
    review!.addAll(newRecord);
    final versions = List<dynamic>.from(review!['revisions'] as List)
      ..add(newRecord);
    review!['revisions'] = versions;
    if (failCorrectionAfterSaveOnce) {
      failCorrectionAfterSaveOnce = false;
      throw Exception('Ответ сервера потерян. Повторите запрос.');
    }
    return {'success': true};
  }

  @override
  Future<bool> updateOrderStatus(String leadId, String newStatus) async {
    statusCalls++;
    return true;
  }
}
class RatingOrderUiApi extends RatingUiApi {
  bool companyLogist = false;

  @override
  Future<bool> isCompanyLogist() async => companyLogist;

  final order = <String, dynamic>{
    'id': 'job-1',
    'external_order_id': 'job-1',
    'title': 'Неоцененная заявка',
    'status': 'DONE_PENDING',
    'address': 'Тестовый адрес',
    'city': 'Москва',
    'scheduled_at': '2026-11-20T12:00:00Z',
    'created_at': '2026-11-19T12:00:00Z',
    'workers_count': 1,
    'hours': 4,
    'price_per_hour': 450,
    'assigned_worker_ids': ['worker-1'],
    'worker_reviews': <String, dynamic>{},
    'applications': [
      {
        'id': 'application-1',
        'worker_id': 'worker-1',
        'worker_name': 'Тестовый рабочий',
        'status': 'APPROVED',
        'worker': {
          'display_name': 'Тестовый рабочий',
          'rating': 2,
          'rating_summary': {
            'rating': 2,
            'review_count': 1,
            'positive_percent': 100,
          },
        },
      },
    ],
  };
  final disputedOrder = <String, dynamic>{
    'id': 'job-2',
    'title': 'Оспоренная заявка',
    'status': 'CONVERTED',
    'address': 'Тестовый адрес',
    'workers_count': 1,
    'hours': 4,
    'assigned_worker_ids': ['worker-2'],
    'worker_reviews': {
      'worker-2': {
        'result': 'fail',
        'rating_delta': -2,
        'appeals': [
          {'status': 'open', 'reason': 'Прошу проверить факты'},
        ],
      },
    },
  };

  @override
  Future<List<Map<String, dynamic>>> getOrders() async => [
    Map<String, dynamic>.from(order),
    Map<String, dynamic>.from(disputedOrder),
  ];

  @override
  Future<Map<String, dynamic>?> getOrderById(String orderId) async =>
      Map<String, dynamic>.from(orderId == 'job-1' ? order : disputedOrder);

  @override
  Future<List<Map<String, dynamic>>> getApplicationsForOrder(
    String orderId,
  ) async => (order['applications'] as List)
      .map((item) => Map<String, dynamic>.from(item as Map))
      .toList();

  @override
  Future<Map<String, dynamic>> getOrderAttendance(String orderId) async => {
    'order_id': orderId,
    'verifier_mode': 'authenticated_client',
    'attendance': [],
  };

  @override
  Future<Map<String, dynamic>> completeOrderWithResult({
    required String orderId,
    required String workerId,
    required String result,
    String reason = '',
  }) async {
    (order['worker_reviews'] as Map)[workerId] = {
      'result': result,
      'rating_delta': workerResultDeltas[result],
      'reason': reason,
      'revision': 1,
      'appeals': [],
    };
    return {'success': true, 'order': Map<String, dynamic>.from(order)};
  }

  @override
  Future<bool> updateOrderStatus(String leadId, String newStatus) async {
    statusCalls++;
    order['status'] = newStatus;
    return true;
  }
}


class DashboardApi extends GpmApiService {
  @override
  bool get isApiMode => true;
  @override
  Future<Map<String, dynamic>> getMyDashboard() async => {
    'profile': {'rating': 4},
    'summary': {'active_orders': 1},
  };
}

final results = <String,String>{};
final errors = <String>[];
int pointer = 100;
String focus='';
int observation=0;
Future<void> trace(String detail)async {
  if(focus.startsWith('2.accept')){
    final api=app.gpmApi as RatingOrderUiApi;
    final reviews=(api.order['worker_reviews'] as Map).length;
    final d=all().where((e)=>e.widget is AlertDialog).length;
    final markers=matches('Принять выполненную работу');
    final button=markers.isEmpty ? null : markers.first.findAncestorWidgetOfExactType<FilledButton>();
    final state=button==null?'absent':button.onPressed==null?'disabled':'enabled';
    await report('trace.'+(observation++).toString(),focus+' '+detail+' count='+reviews.toString()+' dialogs='+d.toString()+' '+state+' status='+api.order['status']);
  }
}
Future<void> settle([int ms=420]) async {
  await Future.delayed(Duration(milliseconds:ms));
  await WidgetsBinding.instance.endOfFrame;
}
List<Element> all() {
  final tree = <Element>[];
  void visit(Element e) {
    if (e.widget is Offstage && (e.widget as Offstage).offstage) return;
    tree.add(e);
    e.visitChildElements(visit);
  }
  visit(WidgetsBinding.instance.rootElement!);
  return tree;
}
String title(Widget w) => w is Text ? w.data ?? w.textSpan?.toPlainText() ?? '' : '';
List<Element> matches(String label)=>all().where((e)=>title(e.widget)==label).toList();
void check(bool ok, String id) {
  if(!ok) throw StateError(id);
}
Future<void> requireText(String label, {bool part=false}) async {
  for(int n=0;n<16;n++){
    if(all().any((e)=>part?title(e.widget).contains(label):title(e.widget)==label)) return;
    await settle(100);
  }
  throw StateError('missing $label');
}
Future<void> tapElement(Element e) async {
  await Scrollable.ensureVisible(e,alignment:0.48);
  await settle(130);
  final box=e.findRenderObject()! as RenderBox;
  final point=box.localToGlobal(box.size.center(Offset.zero));
  if(focus.startsWith('2.accept')) await trace('tap '+point.dx.round().toString()+','+point.dy.round().toString());
  final id = pointer++;
  GestureBinding.instance.handlePointerEvent(PointerDownEvent(pointer:id,position:point));
  await Future<void>.delayed(const Duration(milliseconds:45));
  GestureBinding.instance.handlePointerEvent(PointerUpEvent(pointer:id,position:point));
  await settle();
}
Future<void> tap(String label) async {
  await requireText(label);
  if(focus.startsWith('2.accept')) await settle(640);
  await tapElement(matches(label).last);
  await trace(label);
}
Future<void> showScreen(Widget home) async {
  runApp(MaterialApp(key:UniqueKey(),theme:buildGpmTheme(),home:home));
  await settle(620);
}
Future<void> report(String name,String value) async {
  results[name]=value;
  await http.post(Uri.base.resolve('/qa-result'),headers:{'Content-Type':'application/json'},
    body:jsonEncode({'case':name,'result':value}));
}
Future<void> scenario(String name,Future<void> Function() task) async {
  errors.clear();
  focus=name;
  String outcome='PASS';
  try {
    await task();
    if(errors.isNotEmpty)outcome='UI '+errors.first;
  } catch(e) {
    outcome=e is StateError?'FAIL '+e.message:'HARNESS '+e.runtimeType.toString();
  }
  await trace('end');
  runApp(const SizedBox.shrink());
  await settle(100);
  await report(name,outcome);
}
void main() async {
  if(Uri.base.host!='127.0.0.1') throw StateError('Only loopback');
  WidgetsFlutterBinding.ensureInitialized();
  dotenv.loadFromString(envString:'GPM_APP_MODE=demo\n');
  FlutterError.onError=(d){errors.add(d.exception.runtimeType.toString());};
  final size=WidgetsBinding.instance.platformDispatcher.views.first;
  final logical=size.physicalSize/size.devicePixelRatio;
  await report('screen','size '+logical.width.round().toString()+'x'+logical.height.round().toString());
  await scenario('1.orders-guide',() async {
    app.gpmApi=DashboardApi();
    await showScreen(const Scaffold(body:WorkerDashboardScreen()));
    await requireText('Кабинет исполнителя');
    check(matches('Как начать работу').isEmpty,'duplicated on dashboard');
    app.gpmApi=GpmApiService();
    await showScreen(const Scaffold(body:WorkerOrdersScreen()));
    await requireText('Как начать работу');
    await requireText('до 5 000 ₽');
    await requireText('Сегодня');
    final header = matches('Как начать работу').first.findRenderObject() as RenderBox;
    final intro = matches('Сегодня').first.findRenderObject() as RenderBox;
    check(header.localToGlobal(Offset.zero).dy < intro.localToGlobal(Offset.zero).dy, 'guide below dates');
    await tap('Как начать работу');
    for (final label in ['Заполнить профиль','Проверить документы','Найти заявку','Отметить смену']) {
      await requireText(label);
    }
    await tap('Отметить смену');
    await requireText('Учет рабочего времени',part:true);
    await tap('Понятно');
  });
  await scenario('1.bonus',() async {
    app.gpmApi=GpmApiService();
    await showScreen(const Scaffold(body:WorkerOrdersScreen()));
    await tap('Приведи друга');
    await requireText('3 500 ₽');
    await requireText('5 000 ₽');
    await requireText('@GPMHRDaria');
    await requireText('@GpmHREkaterina');
  });
  await scenario('2.accept-logist',() async {
    final api=RatingOrderUiApi();
    app.gpmApi=api;
    await showScreen(LogistOrderDetailsScreen(order:api.order,onUpdate:(){}));
    await requireText('Принять выполненную работу');
    await tap('Принять выполненную работу');
    check(api.statusCalls==0&&matches('Принять работу').isEmpty,'early acceptance');
    await tap('Справился хорошо');
    await tap('Сохранить оценку');
    await settle(1050);
    check((api.order['worker_reviews'] as Map).isNotEmpty,'review did not reach service');
    await trace('after review');
    check(api.statusCalls==0&&api.order['status']=='DONE_PENDING','automatic acceptance');
    await tap('Принять выполненную работу');
    await tap('Принять работу');
    await settle(820);
    check(api.statusCalls==1&&api.order['status']=='CONVERTED','not accepted');
  });
  await scenario('2.accept-client',() async {
    final api=RatingOrderUiApi();
    api.order['created_by_role']='client';
    api.order['can_rate_workers']=true;
    app.gpmApi=api;
    await showScreen(const ClientOrderDetailsScreen(orderId:'job-1'));
    await tap('Оценить');
    await tapElement(all().where((e)=>e.widget is DropdownButtonFormField<String>).last);
    await tap('Справился хорошо');
    await tap('Сохранить оценку');
    await settle(1050);
    check((api.order['worker_reviews'] as Map).isNotEmpty,'review did not reach service');
    await trace('after review');
    check(api.statusCalls==0,'auto accepted');
    await tap('Принять выполненную работу');
    await settle(820);
    check(api.statusCalls==1&&api.order['status']=='CONVERTED','client acceptance');
  });
  await scenario('5.profile-help',() async {
    app.gpmApi=GpmApiService();
    await showScreen(const Scaffold(body:WorkerProfileScreen()));
    await requireText('Кабинет исполнителя');
    await requireText('Отправить паспорт на проверку');
    await tap('Проверить документы');
    await requireText('основного разворота паспорта',part:true);
    await requireText('самозанятости (НПД)',part:true);
    await tap('Понятно');
    await tap('Найти заявку');
    await requireText('чат заявки',part:true);
    await tap('Понятно');
    check(matches('Подрядчик').isEmpty&&matches('Штатный исполнитель').isEmpty,'retired caption');
  });
  await report('done',results.values.where((v)=>v=='PASS').length.toString());
  runApp(const MaterialApp(home:Scaffold(body:Center(child:Text('GPM QA')))));
}
