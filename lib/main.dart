import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_localizations/flutter_localizations.dart';

import 'help/display_preferences.dart';
import 'screens/auth/login_screen.dart';
import 'screens/client/client_home_screen.dart';
import 'screens/logist/logist_home_screen.dart';
import 'screens/worker/worker_home_screen.dart';
import 'screens/worker/worker_order_push_button.dart';
import 'services/gpm_api_service.dart';
import 'services/order_push_platform.dart';
import 'services/chat_service.dart';
import 'services/supabase_compat.dart';
import 'theme/gpm_theme.dart';
import 'widgets/gpm_logo.dart';

late GpmApiService gpmApi;
// Backward compatibility for older screens and examples.
late GpmApiService bitrix24;
late SupabaseCompatibilityLayer supabase;
late ChatService chatService;

void main() async {
  WidgetsFlutterBinding.ensureInitialized();
  try {
    await dotenv.load(fileName: '.env');
  } catch (_) {
    runApp(const _ConfigurationErrorApp());
    return;
  }

  final mode = (dotenv.env['GPM_APP_MODE'] ?? '').trim().toLowerCase();
  final apiUrl = (dotenv.env['GPM_APP_API_URL'] ?? '').trim();
  final validMode = mode == 'demo' || mode == 'api' || mode == 'production';
  final parsedApiUrl = Uri.tryParse(apiUrl);
  final validApiConfiguration =
      mode == 'demo' ||
      (parsedApiUrl != null &&
          parsedApiUrl.hasScheme &&
          parsedApiUrl.host.isNotEmpty &&
          (parsedApiUrl.scheme == 'https' ||
              parsedApiUrl.host == 'localhost' ||
              parsedApiUrl.host == '127.0.0.1'));
  if (!validMode || !validApiConfiguration) {
    runApp(const _ConfigurationErrorApp());
    return;
  }

  // Isolated UI review only. Never accept a configured backend in this build.
  if (mode != 'demo' || apiUrl.isNotEmpty) {
    runApp(const _ConfigurationErrorApp());
    return;
  }
  final role = DevRole.values.firstWhere(
    (r) => r.name == Uri.base.queryParameters['role'],
    orElse: () => DevRole.logist,
  );
  gpmApi = _ProfileApi(role);
  bitrix24 = gpmApi;
  supabase = SupabaseCompatibilityLayer(gpmApi);
  chatService = ChatService(api: gpmApi);

  runApp(const GpmApp());
}

class GpmApp extends StatefulWidget {
  const GpmApp({super.key});

  @override
  State<GpmApp> createState() => _GpmAppState();
}

class _GpmAppState extends State<GpmApp> {
  @override
  void initState() {
    super.initState();
    gpmApi.onSessionExpired = _refreshSession;
  }

  @override
  void dispose() {
    if (gpmApi.onSessionExpired == _refreshSession) {
      gpmApi.onSessionExpired = null;
    }
    super.dispose();
  }

  void _refreshSession() {
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'GPM Платформа',
      debugShowCheckedModeBanner: false,
      theme: buildGpmTheme(),
      locale: const Locale('ru', 'RU'),
      supportedLocales: const [Locale('ru', 'RU')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      builder: (context, child) => DisplayTextScale(child: child!),
      home: gpmApi.requiresAuth && !gpmApi.hasAuthSession
          ? GpmLoginScreen(onSignedIn: _refreshSession)
          : DevRoleSwitcher(onSignedOut: _refreshSession),
    );
  }
}

class _ConfigurationErrorApp extends StatelessWidget {
  const _ConfigurationErrorApp();

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      locale: const Locale('ru', 'RU'),
      supportedLocales: const [Locale('ru', 'RU')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: const Scaffold(
        body: Center(
          child: Padding(
            padding: EdgeInsets.all(24),
            child: Text(
              'Приложение не настроено. Обратитесь к администратору GPM.',
              textAlign: TextAlign.center,
            ),
          ),
        ),
      ),
    );
  }
}

enum DevRole {
  client('Клиент', Icons.business_center_outlined),
  worker('Исполнитель', Icons.engineering_outlined),
  logist('Логист', Icons.assignment_ind_outlined);

  const DevRole(this.label, this.icon);

  final String label;
  final IconData icon;
}

class DevRoleSwitcher extends StatefulWidget {
  final VoidCallback onSignedOut;

  const DevRoleSwitcher({super.key, required this.onSignedOut});

  @override
  State<DevRoleSwitcher> createState() => _DevRoleSwitcherState();
}

class _DevRoleSwitcherState extends State<DevRoleSwitcher> {
  late DevRole _role;
  // The menu and the directory must use the same permission for this session.
  late final Future<bool>? _companyAccess = gpmApi.requiresAuth &&
          _role == DevRole.logist
      ? gpmApi.isCompanyLogist().catchError((Object _) => false)
      : null;

  @override
  void initState() {
    super.initState();
    _role = DevRole.values.firstWhere(
      (role) => role.name == gpmApi.currentRole,
      orElse: () => DevRole.logist,
    );
  }

  void _signOut() {
    if (gpmApi.currentRole == 'client') {
      unawaited(disableOrderPush().catchError((Object _) {}));
    }
    unawaited(gpmApi.logout());
    chatService = ChatService(api: gpmApi);
    widget.onSignedOut();
  }

  @override
  Widget build(BuildContext context) {
    final child = switch (_role) {
      DevRole.client => const ClientHomeScreen(),
      DevRole.worker => const WorkerHomeScreen(),
      DevRole.logist => LogistHomeScreen(companyAccess: _companyAccess),
    };

    return Scaffold(
      backgroundColor: GpmColors.page,
      body: Column(
        children: [
          GpmHeader(
            menu: gpmApi is _ProfileApi
                ? _PreviewBell(_role)
                : gpmApi.requiresAuth
                ? WorkerOrderPushButton(
                    key: ValueKey(_role),
                    assignmentOwner: _role != DevRole.worker,
                    companyAccess: _companyAccess,
                  )
                : SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: SegmentedButton<DevRole>(
                      segments: [
                        for (final role in DevRole.values)
                          ButtonSegment(
                            value: role,
                            icon: Icon(role.icon),
                            label: Text(role.label),
                          ),
                      ],
                      selected: {_role},
                      onSelectionChanged: (selection) =>
                          setState(() => _role = selection.first),
                    ),
                  ),
            onSignOut: gpmApi is _ProfileApi
                ? () => ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(content: Text('Это демо. Выберите роль над экраном приложения.')),
                  )
                : gpmApi.requiresAuth ? _signOut : null,
          ),
          Expanded(
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 1120),
                child: child,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class GpmHeader extends StatelessWidget {
  const GpmHeader({super.key, required this.menu, this.onSignOut});

  final Widget menu;
  final VoidCallback? onSignOut;

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      bottom: false,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
        decoration: const BoxDecoration(
          color: GpmColors.surface,
          border: Border(bottom: BorderSide(color: GpmColors.line)),
        ),
        child: Row(
          children: [
            const GpmLogoImage(width: 104),
            const SizedBox(width: 12),
            Expanded(
              child: Align(
                alignment: onSignOut == null
                    ? Alignment.centerLeft
                    : Alignment.centerRight,
                child: menu,
              ),
            ),
            if (onSignOut != null) ...[
              const SizedBox(width: 8),
              IconButton(
                tooltip: 'Выйти',
                onPressed: onSignOut,
                icon: const Icon(Icons.logout),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

// Synthetic data used only for the isolated interactive review.
const _longName = 'Александров-Воскресенский Константин Александрович';

class _ProfileApi extends GpmApiService {
  _ProfileApi(this.role);
  bool admin = Uri.base.queryParameters['profile'] == 'admin';
  final DevRole role;

  @override
  bool get isApiMode => true;

  @override
  String get currentRole => role.name;

  @override
  Future<Map<String, dynamic>> getMyProfile() async => {
    'display_name': switch (role) {
      DevRole.worker => 'Иванов Максим Игоревич',
      DevRole.logist => admin ? 'Демо Администратор' : 'Петрова Анна Сергеевна',
      DevRole.client => 'Соколов Павел Андреевич',
    },
    'phone': '+70000000001',
    'email': 'demo@example.com',
    'address': 'Москва, Тестовая улица, 12',
    'contact': 'Павел',
    'company': 'ООО «Демо»',
    'date_birth': '21.03.1998',
    'address_city': 'Москва',
    'address_street': 'Тестовая улица',
    'address_house': '12',
    'address_apartment': '32',
    'cities': ['Москва', 'Химки'],
    'payout_method': 'card',
    if (role == DevRole.logist) ...{
      'is_gpm_company_logist': true,
      'crm_logist_id': admin ? 1 : 42,
      'is_gpm_admin': admin,
    },
    ..._edits,
  };

  // Keep the worker's single offer independent of the staffing examples.
  static const _crews = [
    ('PROCESSED', 4, 3, 2), ('PROCESSED', 2, 2, 0), ('PROCESSED', 3, 2, 1),
    ('NEW', 2, 0, 0), ('PROCESSED', 2, 2, 0), ('IN_PROCESS', 3, 3, 0),
    ('IN_PROCESS', 2, 2, 0), ('DONE_PENDING', 2, 2, 0), ('IN_PROCESS', 3, 3, 0),
    ('PROCESSED', 2, 1, 0),
  ];

  final _today = DateTime.now();

  @override
  Future<List<Map<String, dynamic>>> getOrders() async => [
    if (role == DevRole.logist)
      for (final (i, crew) in _crews.indexed)
        {
          'id': 'demo-$i',
          'external_order_id': '10$i/26',
          'title': 'Заявка № 10$i/26',
          'source': 'external',
          'status': crew.$1,
          'city': 'Москва',
          'address': 'Тестовая улица, ${12 + i}',
          'workers_count': crew.$2,
          'assigned_worker_ids': [for (var j = 0; j < crew.$3; j++) 'demo-$j'],
          'work_mode': i == 2 || i == 7 ? 'shift' : 'rate',
          'price_per_hour': i == 2 || i == 7 ? 3400 : 650,
          'hours': 4,
          'created_at': _today.subtract(Duration(hours: i)).toIso8601String(),
          'scheduled_at': DateTime(
            _today.year, _today.month, _today.day + (i < 5 ? 1 + i ~/ 2 : i == 9 ? 4 : -1),
            9 + 3 * (i % 2),
          ).toIso8601String(),
        },
    if (role == DevRole.worker)
      {
        'id': 'demo-filter',
        'title': 'Разгрузка на складе',
        'status': 'PROCESSED',
        'city': 'Москва',
        'address': 'Тестовая улица, 12',
        'workers_count': 2,
        'price_per_hour': 650,
        'hours': 4,
        'created_at': DateTime.now().toIso8601String(),
        'scheduled_at': DateTime.now().toIso8601String(),
      },
  ];

  @override
  Future<List<Map<String, dynamic>>> getOrdersForWorker(String workerId) => getOrders();

  @override
  Future<List<Map<String, dynamic>>> getApplicationsForOrder(String orderId) async {
    if (role != DevRole.logist) return [];
    final crew = _crews[int.parse(orderId.split('-').last)];
    return [
      for (var j = 0; j < crew.$3 + crew.$4; j++)
        {
          'id': '$orderId-$j',
          'worker_id': 'demo-$j',
          'worker_name': 'Исполнитель ${j + 1}',
          'status': j < crew.$3 ? 'APPROVED' : 'PENDING',
        },
    ];
  }

  @override
  Future<Map<String, dynamic>> getOrderAttendance(String orderId) async => {
    'order_id': orderId,
    'attendance': [
      if (role == DevRole.logist)
        for (var j = 0; j < _crews[int.parse(orderId.split('-').last)].$3; j++)
          {
            'worker_account_id': 'demo-$j',
            'worker_name': 'Исполнитель ${j + 1}',
            'status': 'not_started',
          },
    ],
  };

  @override
  Future<Map<String, dynamic>> getWorkerDirectory({
    String query = '',
    int offset = 0,
    int limit = 20,
  }) async {
    const names = [
      'Иванов Максим Игоревич',
      _longName,
      'Карпова Анна Олеговна',
      'Смирнов Артем Павлович',
      'Лебедев Денис Романович',
    ];
    return {
      'workers': [
        for (final (i, name) in names.indexed)
          if (name.toLowerCase().contains(query.toLowerCase()) ||
              '+7 (000) 000-00-0$i'.contains(query) || 'demo-$i'.contains(query))
            {
              'id': 'demo-$i',
              'display_name': name,
              'phone_number': '+7 (000) 000-00-0$i',
              'employment_type': i.isEven ? 'state' : 'contract',
              'nationality': true,
              'rating': 9 - i,
              'success_requests': 10 - i,
              'fail_requests': i.isEven ? 0 : 1,
              'is_active': i != 4,
            },
      ],
      'has_more': false,
    };
  }

  final _edits = <String, dynamic>{};
  @override
  Future<Map<String, dynamic>> updateMyProfile(Map<String, dynamic> patch) {
    _edits.addAll(patch);
    return getMyProfile();
  }

  @override
  Future<List<Map<String, dynamic>>> getWorkerVerificationQueue() async => [];

  @override
  Future<List<Map<String, dynamic>>> getAdminLogists() async {
    if (role != DevRole.logist || !admin) throw StateError('Нет доступа');
    return [await getMyProfile()];
  }

  @override
  Future<Map<String, dynamic>?> getWorkerProfile(String workerId) async {
    final res = await getWorkerDirectory();
    for (final item in res['workers'] as List) {
      if (item['id'] == workerId) return Map<String, dynamic>.from(item);
    }
    return null;
  }

  @override
  Future<Map<String, dynamic>> getMyDashboard() async => {
    'profile': {'rating': 9},
    'summary': {'active_orders': 1, 'available_balance': 0},
  };

  @override
  Future<Map<String, dynamic>> getMyFinance() async => {'available': 0, 'transactions': []};
}

class _PreviewBell extends StatefulWidget {
  const _PreviewBell(this.role);
  final DevRole role;

  @override
  State<_PreviewBell> createState() => _PreviewBellState();
}

class _PreviewBellState extends State<_PreviewBell> {
  bool enabled = true;
  bool documents = false;

  @override
  Widget build(BuildContext context) => widget.role == DevRole.logist
      ? LogistPushMenu(
          assignments: enabled,
          documents: documents,
          onAssignments: () => setState(() => enabled = !enabled),
          onDocuments: () => setState(() => documents = !documents),
        )
      : OrderPushBell(
          subscribed: enabled,
          assignmentOwner: widget.role == DevRole.client,
          onPressed: () => setState(() => enabled = !enabled),
        );
}
