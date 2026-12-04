// ignore: deprecated_member_use
import 'package:flutter/material.dart';

import 'screens/analytics_screen.dart';
import 'screens/dashboard_screen.dart';
import 'screens/market_trade_screen.dart';
import 'screens/settings_screen.dart';
import 'services/secure_storage.dart';
import 'state/trader_controller.dart';
import 'theme/terminal_theme.dart';
import 'widgets/tablet_shell.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const AiTraderApp());
}

class AiTraderApp extends StatefulWidget {
  const AiTraderApp({
    super.key,
    this.controller,
    this.secureStore,
  });

  final TraderController? controller;
  final SecureStore? secureStore;

  @override
  State<AiTraderApp> createState() => _AiTraderAppState();
}

class _AiTraderAppState extends State<AiTraderApp> {
  late final TraderController _controller;
  late final bool _ownsController;
  int _selectedIndex = 0;

  @override
  void initState() {
    super.initState();
    _ownsController = widget.controller == null;
    _controller = widget.controller ??
        TraderController(secureStore: widget.secureStore);
    if (_ownsController) {
      _controller.initialize();
    }
  }

  @override
  void dispose() {
    if (_ownsController) {
      _controller.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'AI Trader Bot',
      debugShowCheckedModeBanner: false,
      theme: TerminalTheme.build(),
      home: AnimatedBuilder(
        animation: _controller,
        builder: (context, _) {
          final screens = [
            DashboardScreen(
              controller: _controller,
              onNavigateToSettings: () => setState(() => _selectedIndex = 3),
            ),
            MarketTradeScreen(controller: _controller),
            AnalyticsScreen(controller: _controller),
            SettingsScreen(controller: _controller),
          ];

          return TabletShell(
            controller: _controller,
            selectedIndex: _selectedIndex,
            onSelectIndex: (idx) => setState(() => _selectedIndex = idx),
            body: IndexedStack(
              index: _selectedIndex,
              children: screens,
            ),
          );
        },
      ),
    );
  }
}
