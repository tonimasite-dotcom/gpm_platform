import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_localizations/flutter_localizations.dart';

import 'help/display_preferences.dart';
import 'screens/auth/login_screen.dart';
import 'screens/client/client_home_screen.dart';
import 'screens/logist/logist_home_screen.dart';
import 'screens/worker/worker_home_screen.dart';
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

  gpmApi = GpmApiService();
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

  @override
  void initState() {
    super.initState();
    _role = DevRole.values.firstWhere(
      (role) => role.name == gpmApi.currentRole,
      orElse: () => DevRole.logist,
    );
  }

  @override
  Widget build(BuildContext context) {
    final child = switch (_role) {
      DevRole.client => const ClientHomeScreen(),
      DevRole.worker => const WorkerHomeScreen(),
      DevRole.logist => const LogistHomeScreen(),
    };

    return Scaffold(
      backgroundColor: GpmColors.page,
      body: Column(
        children: [
          _GpmHeader(
            role: _role,
            onRoleChanged: (role) => setState(() => _role = role),
            onSignedOut: widget.onSignedOut,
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

class _GpmHeader extends StatelessWidget {
  final DevRole role;
  final ValueChanged<DevRole> onRoleChanged;
  final VoidCallback onSignedOut;

  const _GpmHeader({
    required this.role,
    required this.onRoleChanged,
    required this.onSignedOut,
  });

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      bottom: false,
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.fromLTRB(16, 10, 16, 12),
        decoration: const BoxDecoration(
          color: GpmColors.surface,
          border: Border(bottom: BorderSide(color: GpmColors.line)),
        ),
        child: Row(
          children: [
            const _GpmLogo(),
            const SizedBox(width: 12),
            Expanded(
              child: gpmApi.requiresAuth
                  ? Align(
                      alignment: Alignment.centerLeft,
                      child: Chip(
                        avatar: Icon(role.icon, size: 18),
                        label: Text(role.label),
                      ),
                    )
                  : MediaQuery.sizeOf(context).width < 660
                  ? Align(
                      alignment: Alignment.centerRight,
                      child: PopupMenuButton<DevRole>(
                        tooltip: 'Сменить роль в демо',
                        initialValue: role,
                        onSelected: onRoleChanged,
                        itemBuilder: (context) => [
                          for (final item in DevRole.values)
                            PopupMenuItem(
                              value: item,
                              child: Text(item.label),
                            ),
                        ],
                        child: Container(
                          constraints: const BoxConstraints(minHeight: 48),
                          padding: const EdgeInsets.symmetric(horizontal: 8),
                          child: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Flexible(
                                child: Text(
                                  'Демо · ${role.label}',
                                  maxLines: 2,
                                  overflow: TextOverflow.ellipsis,
                                  style: Theme.of(context).textTheme.labelLarge,
                                ),
                              ),
                              const Icon(Icons.expand_more_rounded),
                            ],
                          ),
                        ),
                      ),
                    )
                  : SingleChildScrollView(
                      scrollDirection: Axis.horizontal,
                      child: Row(
                        children: [
                          const Text('Демо'),
                          const SizedBox(width: 12),
                          SegmentedButton<DevRole>(
                            segments: DevRole.values
                                .map(
                                  (item) => ButtonSegment<DevRole>(
                                    value: item,
                                    icon: Icon(item.icon),
                                    label: Text(item.label),
                                  ),
                                )
                                .toList(),
                            selected: {role},
                            onSelectionChanged: (selection) {
                              onRoleChanged(selection.first);
                            },
                          ),
                        ],
                      ),
                    ),
            ),
            if (gpmApi.requiresAuth) ...[
              const SizedBox(width: 8),
              IconButton(
                tooltip: 'Выйти',
                onPressed: () {
                  if (gpmApi.currentRole == 'client') {
                    unawaited(disableOrderPush().catchError((Object _) {}));
                  }
                  unawaited(gpmApi.logout());
                  chatService = ChatService(api: gpmApi);
                  onSignedOut();
                },
                icon: const Icon(Icons.logout),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _GpmLogo extends StatelessWidget {
  const _GpmLogo();

  @override
  Widget build(BuildContext context) {
    return const GpmLogoImage(width: 104);
  }
}
