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

  final role = Uri.base.queryParameters['guide'];
  gpmApi = mode == 'demo' &&
          apiUrl.isEmpty &&
          const ['worker', 'company', 'external'].contains(role)
      ? _ProfilePreview(role!)
      : GpmApiService();
  bitrix24 = gpmApi;
  supabase = SupabaseCompatibilityLayer(gpmApi);
  chatService = ChatService(api: gpmApi);

  runApp(const GpmApp());
}

/// Only for the isolated UI review with synthetic data.
class _ProfilePreview extends GpmApiService {
  _ProfilePreview(this.kind);
  final String kind;

  @override
  String get currentRole => kind == 'worker' ? 'worker' : 'logist';

  @override
  Future<bool> isCompanyLogist() async => kind == 'company';
}

bool get previewProfile =>
    Uri.base.queryParameters.containsKey('guide') && gpmApi is _ProfilePreview;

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
            menu: previewProfile
                ? const Text(
                    'Демо',
                    style: TextStyle(
                      color: GpmColors.business,
                      fontWeight: FontWeight.w700,
                    ),
                  )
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
            onSignOut: gpmApi.requiresAuth ? _signOut : null,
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
