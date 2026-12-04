import 'package:ai_trader_app/main.dart';
import 'package:ai_trader_app/models/models.dart';
import 'package:ai_trader_app/state/trader_controller.dart';
// ignore: deprecated_member_use
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

TraderController _buildTestController({bool initialDemoMode = false}) {
  return TraderController(
    initialDemoMode: initialDemoMode,
    enablePersistence: false,
    enableTimers: false,
  );
}

void main() {
  testWidgets(
      'Renders cleanly on Galaxy Tab S8+ landscape (1280x800) without overflow',
      (WidgetTester tester) async {
    await tester.binding.setSurfaceSize(const Size(1280, 800));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final controller = _buildTestController(initialDemoMode: true);
    addTearDown(controller.dispose);
    await controller.refreshAll();

    await tester.pumpWidget(AiTraderApp(controller: controller));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.byType(NavigationRail), findsOneWidget);
    expect(find.byType(NavigationBar), findsNothing);
    expect(find.text('Visão Geral do Portfólio'), findsOneWidget);
    expect(find.text('Patrimônio Total'), findsOneWidget);
    expect(find.text('Feed Multi-Agente IA'), findsOneWidget);
    expect(find.text('BTC/USDT'), findsWidgets);
  });

  testWidgets('Renders cleanly on portrait (800x1280) with NavigationBar',
      (WidgetTester tester) async {
    await tester.binding.setSurfaceSize(const Size(800, 1280));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final controller = _buildTestController(initialDemoMode: true);
    addTearDown(controller.dispose);
    await controller.refreshAll();

    await tester.pumpWidget(AiTraderApp(controller: controller));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.byType(NavigationBar), findsOneWidget);
    expect(find.byType(NavigationRail), findsNothing);
    expect(find.text('Visão Geral do Portfólio'), findsOneWidget);
  });

  testWidgets('Navigates across all 4 tabs in landscape',
      (WidgetTester tester) async {
    await tester.binding.setSurfaceSize(const Size(1280, 800));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final controller = _buildTestController(initialDemoMode: true);
    addTearDown(controller.dispose);
    await controller.refreshAll();

    await tester.pumpWidget(AiTraderApp(controller: controller));
    await tester.pumpAndSettle();

    // Tab 1: Mercado & Ordens
    await tester.tap(find.text('Mercado & Ordens'));
    await tester.pumpAndSettle();
    expect(find.text('Watchlist Multi-Mercado'), findsOneWidget);
    expect(find.text('Boleta de Ordem Manual — BTC/USDT'), findsOneWidget);

    // Tab 2: Análises & Backtest
    await tester.tap(find.text('Análises & Backtest'));
    await tester.pumpAndSettle();
    expect(find.text('Laboratório de Backtest Multi-Agente'), findsOneWidget);
    expect(find.text('Executar Backtest'), findsOneWidget);

    // Run backtest in demo mode and verify metrics render
    await tester.tap(find.text('Executar Backtest'));
    await tester.pumpAndSettle();
    expect(find.text('Sharpe Ratio'), findsOneWidget);
    expect(find.text('Profit Factor'), findsOneWidget);

    // Tab 3: Configurações
    await tester.tap(find.text('Configurações'));
    await tester.pumpAndSettle();
    expect(find.text('Conexão com Servidor & Modo Demo'), findsOneWidget);
    expect(find.text('Gerenciamento de Risco (RiskGuardian)'), findsOneWidget);
    expect(find.text('Guia Rápido — Samsung Galaxy Tab S8+'), findsOneWidget);

    // Back to Tab 0: Dashboard
    await tester.tap(find.text('Dashboard'));
    await tester.pumpAndSettle();
    expect(find.text('Visão Geral do Portfólio'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Demo mode toggling populates live KPIs and consensus feed',
      (WidgetTester tester) async {
    await tester.binding.setSurfaceSize(const Size(1280, 800));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final controller = _buildTestController(initialDemoMode: false);
    addTearDown(controller.dispose);

    await tester.pumpWidget(AiTraderApp(controller: controller));
    await tester.pumpAndSettle();

    // Initially offline with empty positions
    expect(find.text('Offline'), findsOneWidget);
    expect(find.text('Ativar Modo Demo Offline'), findsOneWidget);

    // Toggle Demo mode on via Dashboard CTA
    await tester.tap(find.text('Ativar Modo Demo Offline'));
    await tester.pumpAndSettle();

    expect(controller.demoMode, isTrue);
    expect(find.text('Demo'), findsOneWidget);
    expect(find.text('Posições Abertas (2)'), findsOneWidget);
    expect(find.textContaining('NVDA'), findsWidgets);
    expect(find.textContaining('RiskGuardian:'), findsWidgets);

    // Toggle Demo mode off from Settings switch
    await tester.tap(find.text('Configurações'));
    await tester.pumpAndSettle();

    final demoSwitch = find.byType(Switch).first;
    await tester.tap(demoSwitch);
    await tester.pump();
    expect(controller.demoMode, isFalse);
  });

  testWidgets('Kill-switch button shows confirmation dialog and activates',
      (WidgetTester tester) async {
    await tester.binding.setSurfaceSize(const Size(1280, 800));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final controller = _buildTestController(initialDemoMode: true);
    addTearDown(controller.dispose);
    await controller.refreshAll();

    await tester.pumpWidget(AiTraderApp(controller: controller));
    await tester.pumpAndSettle();

    // Tap top bar KILL SWITCH button
    await tester.tap(find.text('KILL SWITCH'));
    await tester.pumpAndSettle();

    expect(
      find.text('Acionar KILL SWITCH de Emergência?'),
      findsOneWidget,
    );
    expect(find.text('CONFIRMAR KILL SWITCH'), findsOneWidget);

    // Cancel first
    await tester.tap(find.text('Cancelar'));
    await tester.pumpAndSettle();
    expect(controller.dashboard?.killSwitchActive, isFalse);

    // Open again and confirm
    await tester.tap(find.text('KILL SWITCH'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('CONFIRMAR KILL SWITCH'));
    await tester.pumpAndSettle();

    expect(controller.dashboard?.killSwitchActive, isTrue);
    expect(controller.dashboard?.botRunning, isFalse);
    expect(controller.dashboard?.positions, isEmpty);
    expect(find.text('KILL SWITCH ATIVO'), findsOneWidget);
  });

  test('API contract JSON models parse accurately', () {
    final summary = DashboardSummary.fromJson({
      'bot_running': true,
      'kill_switch_active': false,
      'broker': 'binance_testnet',
      'live_trading_enabled': false,
      'initial_capital': 100000.0,
      'cash_balance': 84250.5,
      'positions_value': 16120.0,
      'total_equity': 100370.5,
      'realized_pnl': 120.5,
      'unrealized_pnl': 250.0,
      'total_pnl': 370.5,
      'total_pnl_pct': 0.3705,
      'daily_pnl': 370.5,
      'daily_pnl_pct': 0.3705,
      'max_drawdown_pct': 0.42,
      'win_rate': 0.6667,
      'total_trades': 6,
      'open_positions_count': 1,
      'last_tick_at': '2026-12-04T18:00:00Z',
      'positions': [
        {
          'symbol': 'BTC/USDT',
          'market': 'crypto',
          'side': 'buy',
          'quantity': 0.1,
          'avg_entry_price': 95000.0,
          'current_price': 96500.0,
          'market_value': 9650.0,
          'cost_basis': 9500.0,
          'unrealized_pnl': 150.0,
          'unrealized_pnl_pct': 1.5789,
          'stop_loss': 92150.0,
          'take_profit': 100700.0,
          'broker': 'binance_testnet',
          'opened_at': '2026-12-04T17:00:00Z',
          'updated_at': '2026-12-04T18:00:00Z',
        }
      ],
      'recent_signals': [
        {
          'id': 'sig_1',
          'symbol': 'BTC/USDT',
          'market': 'crypto',
          'action': 'buy',
          'confidence': 0.76,
          'price_at_signal': 95000.0,
          'votes': [
            {
              'agent_name': 'momentum_agent',
              'action': 'buy',
              'confidence': 0.82,
              'weight': 1.0,
              'reasoning': 'Bullish EMA cross',
              'indicators': {'rsi': 58.4},
            }
          ],
          'risk_approved': true,
          'executed': true,
          'reasoning_summary': 'Consensus BUY',
          'created_at': '2026-12-04T17:00:00Z',
        }
      ],
      'recent_trades': [],
      'quotes': [],
      'updated_at': '2026-12-04T18:00:00Z',
    });

    expect(summary.broker, BrokerMode.binanceTestnet);
    expect(summary.positions.single.symbol, 'BTC/USDT');
    expect(summary.recentSignals.single.votes.single.indicators['rsi'], 58.4);
  });

  testWidgets('Navigates across all 4 tabs in portrait without overflow',
      (WidgetTester tester) async {
    await tester.binding.setSurfaceSize(const Size(600, 1000));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final controller = _buildTestController(initialDemoMode: true);
    addTearDown(controller.dispose);
    await controller.refreshAll();

    await tester.pumpWidget(AiTraderApp(controller: controller));
    await tester.pumpAndSettle();

    expect(find.byType(NavigationBar), findsOneWidget);

    for (final label in [
      'Mercado & Ordens',
      'Análises & Backtest',
      'Configurações',
      'Dashboard',
    ]) {
      await tester.tap(find.text(label));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets('Manual order and cycle execution work in Demo mode',
      (WidgetTester tester) async {
    await tester.binding.setSurfaceSize(const Size(1280, 800));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final controller = _buildTestController(initialDemoMode: true);
    addTearDown(controller.dispose);
    await controller.refreshAll();

    await tester.pumpWidget(AiTraderApp(controller: controller));
    await tester.pumpAndSettle();

    final beforeSignals = controller.dashboard!.recentSignals.length;
    await tester.tap(find.text('Executar Ciclo Agora'));
    await tester.pumpAndSettle();
    expect(controller.dashboard!.recentSignals.length, greaterThanOrEqualTo(beforeSignals));

    await tester.tap(find.text('Mercado & Ordens'));
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Enviar Ordem de COMPRA (BTC/USDT)'));
    await tester.tap(find.text('Enviar Ordem de COMPRA (BTC/USDT)'));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(controller.trades.first.symbol, 'BTC/USDT');
  });
}
