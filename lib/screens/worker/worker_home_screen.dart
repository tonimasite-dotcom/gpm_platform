import 'package:flutter/material.dart';
import '../../main.dart' show previewProfile;
import '../../widgets/gpm_bottom_navigation_bar.dart';
import '../../widgets/gpm_line_icon.dart';
import '../../models/chat_models.dart';
import '../chats/chat_threads_screen.dart';
import 'worker_dashboard_screen.dart';
import 'worker_orders_screen.dart';
import 'worker_finance_screen.dart';
import 'worker_profile_screen.dart';

class WorkerHomeScreen extends StatefulWidget {
  const WorkerHomeScreen({super.key});

  @override
  State<WorkerHomeScreen> createState() => _WorkerHomeScreenState();
}

class _WorkerHomeScreenState extends State<WorkerHomeScreen> {
  late int _currentIndex = previewProfile ? 4 : 0;
  int _pendingChanges = 0;
  final Set<int> _visited = {0};

  void _openSection(int index) {
    setState(() {
      _currentIndex = index;
      _visited.add(index);
    });
  }

  @override
  Widget build(BuildContext context) {
    final screens = [
      WorkerOrdersScreen(
        onPendingChangesCount: (count) => setState(() => _pendingChanges = count),
      ),
      WorkerDashboardScreen(onOpenOrders: () => _openSection(0)),
      const ChatThreadsScreen(role: ChatRole.worker),
      const WorkerFinanceScreen(),
      const WorkerProfileScreen(),
    ];

    return Scaffold(
      body: IndexedStack(
        index: _currentIndex,
        children: List.generate(
          screens.length,
          (index) => TickerMode(
            enabled: index == _currentIndex,
            child:
                (index == _currentIndex || index == 0 ||
                    (index == 2 && _visited.contains(index)))
                ? screens[index]
                : const SizedBox.shrink(),
          ),
        ),
      ),
      bottomNavigationBar: GpmBottomNavigationBar(
        currentIndex: _currentIndex,
        type: BottomNavigationBarType.fixed,
        onTap: _openSection,
        items: [
          BottomNavigationBarItem(
            icon: Badge.count(
              count: _pendingChanges,
              isLabelVisible: _pendingChanges > 0,
              child: const GpmLineIcon(GpmGlyph.orders),
            ),
            label: 'Заявки',
          ),
          const BottomNavigationBarItem(icon: GpmLineIcon(GpmGlyph.home), label: 'Главная'),
          const BottomNavigationBarItem(
            icon: GpmLineIcon(GpmGlyph.messages),
            label: 'Чаты',
          ),
          const BottomNavigationBarItem(
            icon: GpmLineIcon(GpmGlyph.wallet),
            label: 'Финансы',
          ),
          const BottomNavigationBarItem(icon: GpmLineIcon(GpmGlyph.profile), label: 'Профиль'),
        ],
      ),
    );
  }
}
