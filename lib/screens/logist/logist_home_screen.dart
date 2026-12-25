import 'package:flutter/material.dart';

import '../../main.dart' show gpmApi, previewProfile;
import '../../widgets/gpm_bottom_navigation_bar.dart';
import '../../widgets/gpm_line_icon.dart';
import '../../models/chat_models.dart';
import '../chats/chat_threads_screen.dart';
import 'logist_orders_screen.dart';
import 'logist_analytics_screen.dart';
import 'logist_profile_screen.dart';
import 'logist_workers_screen.dart';
import 'worker_verification_screen.dart';
import '../../services/order_push_platform.dart';

class LogistHomeScreen extends StatefulWidget {
  const LogistHomeScreen({super.key, this.companyAccess});

  final Future<bool>? companyAccess;

  @override
  State<LogistHomeScreen> createState() => _LogistHomeScreenState();
}

class _LogistHomeScreenState extends State<LogistHomeScreen> {
  late int _currentIndex = previewProfile ? 4 : 0;
  final Set<int> _visited = {0};
  late final Future<bool> _companyAccess =
      widget.companyAccess ?? gpmApi.isCompanyLogist();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _openLinkedQueue());
  }

  Future<void> _openLinkedQueue() async {
    final session = gpmApi.sessionRevision;
    try {
      if (!await _companyAccess || !mounted || session != gpmApi.sessionRevision) return;
      if (!takeVerificationQueueLink()) return;
      setState(() {
        _currentIndex = 1;
        _visited.add(1);
      });
      await Navigator.of(context).push<void>(
        MaterialPageRoute(builder: (_) => const WorkerVerificationScreen()),
      );
    } catch (_) {
      // A stale link must never reveal documents or prevent access to the app.
    }
  }

  @override
  Widget build(BuildContext context) {
    final screens = const [
      LogistOrdersScreen(),
      LogistWorkersScreen(),
      ChatThreadsScreen(role: ChatRole.logist),
      LogistAnalyticsScreen(),
      LogistProfileScreen(),
    ];

    return Scaffold(
      body: IndexedStack(
        index: _currentIndex,
        children: List.generate(
          screens.length,
          (index) => TickerMode(
            enabled: index == _currentIndex,
            child:
                (index == _currentIndex ||
                    (index == 2 && _visited.contains(index)))
                ? screens[index]
                : const SizedBox.shrink(),
          ),
        ),
      ),
      bottomNavigationBar: FutureBuilder<bool>(
        future: _companyAccess,
        builder: (context, snapshot) {
          final visibleTabs = [0, if (snapshot.data == true) 1, 2, 3, 4];
          const items = [
            BottomNavigationBarItem(
              icon: GpmLineIcon(GpmGlyph.orders),
              label: 'Заказы',
            ),
            BottomNavigationBarItem(
              icon: GpmLineIcon(GpmGlyph.team),
              label: 'Исполнители',
            ),
            BottomNavigationBarItem(
              icon: GpmLineIcon(GpmGlyph.messages),
              label: 'Чаты',
            ),
            BottomNavigationBarItem(
              icon: GpmLineIcon(GpmGlyph.analytics),
              label: 'Аналитика',
            ),
            BottomNavigationBarItem(icon: GpmLineIcon(GpmGlyph.profile), label: 'Профиль'),
          ];
          return GpmBottomNavigationBar(
            type: BottomNavigationBarType.fixed,
            selectedFontSize: 11,
            unselectedFontSize: 11,
            currentIndex: visibleTabs.indexOf(_currentIndex),
            onTap: (index) {
              setState(() {
                _currentIndex = visibleTabs[index];
                _visited.add(_currentIndex);
              });
            },
            items: [for (final index in visibleTabs) items[index]],
          );
        },
      ),
    );
  }
}
