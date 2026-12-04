import 'dart:convert';

import 'package:ai_trader_app/main.dart';
import 'package:ai_trader_app/models/models.dart';
import 'package:ai_trader_app/services/api_client.dart';
import 'package:ai_trader_app/services/secure_storage.dart';
import 'package:ai_trader_app/state/trader_controller.dart';
// ignore: deprecated_member_use
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  group('MarketType, BrokerMode & Frozen JSON Contract (Wave 7)', () {
    test('MarketType supports crypto, b3_stock and us_stock', () {
      expect(MarketType.values.length, 3);
      expect(MarketType.fromApi('crypto'), MarketType.crypto);
      expect(MarketType.fromApi('b3_stock'), MarketType.b3Stock);
      expect(MarketType.b3Stock.labelPt, 'B3 (Brasil)');
      expect(MarketType.fromApi('us_stock'), MarketType.usStock);
    });

    test('BrokerMode supports all 14 frozen modes and 8 live modes', () {
      const expected = <String, bool>{
        'paper': false,
        'toro_demo': false,
        'toro_live': true,
        'b3_mt5_demo': false,
        'b3_mt5_live': true,
        'mercadobitcoin_live': true,
        'foxbit_live': true,
        'binance_testnet': false,
        'binance_live': true,
        'okx_demo': false,
        'okx_live': true,
        'bybit_testnet': false,
        'bybit_live': true,
        'kraken_live': true,
      };

      expect(BrokerMode.values.length, 14);
      var liveCount = 0;
      for (final entry in expected.entries) {
        final mode = BrokerMode.fromApi(entry.key);
        expect(mode.apiValue, entry.key);
        expect(mode.isLive, entry.value);
        if (mode.isLive) liveCount++;
        expect(mode.labelPt, isNotEmpty);
        expect(mode.shortBadge, isNotEmpty);
      }
      expect(liveCount, 8);
      expect(BrokerMode.fromApi('unknown_mode'), BrokerMode.paper);
    });

    test('BrokerInfo, BrokerCredentialsInput, BrokerTestResponse match JSON contract', () {
      final info = BrokerInfo.fromJson({
        'provider': 'toro',
        'display_name': 'Toro',
        'modes': ['toro_demo', 'toro_live'],
        'supported_markets': ['b3_stock'],
        'configured_testnet': true,
        'configured_live': false,
        'masked_api_key_testnet': 'toro****8899',
        'masked_api_key_live': null,
        'base_url_testnet': 'https://mt5.example.com',
        'base_url_live': null,
        'requires_passphrase': false,
        'notes': 'Toro Investimentos MT5 Bridge',
      });

      expect(info.provider, 'toro');
      expect(info.displayName, 'Toro');
      expect(info.modes, [BrokerMode.toroDemo, BrokerMode.toroLive]);
      expect(info.supportedMarkets, [MarketType.b3Stock]);
      expect(info.configuredTestnet, isTrue);
      expect(info.configuredLive, isFalse);
      expect(info.maskedApiKeyTestnet, 'toro****8899');
      expect(info.requiresPassphrase, isFalse);

      const input = BrokerCredentialsInput(
        apiKey: 'mb-login-1234',
        apiSecret: 'mb-password-5678',
        isTestnet: false,
      );
      expect(input.toJson(), {
        'api_key': 'mb-login-1234',
        'api_secret': 'mb-password-5678',
        'is_testnet': false,
      });

      final testRes = BrokerTestResponse.fromJson({
        'provider': 'foxbit',
        'mode': 'foxbit_live',
        'reachable': true,
        'authenticated': true,
        'latency_ms': 64.2,
        'balance_summary': {'BRL': 12500.0, 'BTC': 0.05},
        'geo_restricted': false,
        'message': 'Foxbit conectada',
      });
      expect(testRes.provider, 'foxbit');
      expect(testRes.mode, BrokerMode.foxbitLive);
      expect(testRes.reachable, isTrue);
      expect(testRes.authenticated, isTrue);
      expect(testRes.latencyMs, 64.2);
      expect(testRes.balanceSummary['BRL'], 12500.0);
      expect(testRes.geoRestricted, isFalse);
    });

    test('ApiClient broker endpoints send expected requests for 8 Brazil-first providers', () async {
      final calls = <String>[];
      final mockHttp = MockClient((req) async {
        calls.add('${req.method} ${req.url.path}${req.url.hasQuery ? '?${req.url.query}' : ''}');
        if (req.method == 'GET' && req.url.path == '/api/brokers') {
          return http.Response(
            jsonEncode([
              {
                'provider': 'toro',
                'display_name': 'Toro',
                'modes': ['toro_demo', 'toro_live'],
                'supported_markets': ['b3_stock'],
                'configured_testnet': false,
                'configured_live': false,
                'requires_passphrase': false,
                'notes': 'Toro MT5',
              },
              {
                'provider': 'mercadobitcoin',
                'display_name': 'Mercado Bitcoin',
                'modes': ['mercadobitcoin_live'],
                'supported_markets': ['crypto'],
                'configured_testnet': false,
                'configured_live': false,
                'requires_passphrase': false,
                'notes': 'MB v4',
              },
            ]),
            200,
          );
        }
        if (req.method == 'PUT' && req.url.path == '/api/brokers/okx/credentials') {
          final body = jsonDecode(req.body) as Map<String, dynamic>;
          expect(body['api_key'], 'key_123456');
          expect(body['passphrase'], 'pass_okx');
          return http.Response(
            jsonEncode({
              'provider': 'okx',
              'display_name': 'OKX',
              'modes': ['okx_demo', 'okx_live'],
              'supported_markets': ['crypto'],
              'configured_testnet': true,
              'configured_live': false,
              'masked_api_key_testnet': 'key_****3456',
              'requires_passphrase': true,
              'notes': 'OKX',
            }),
            200,
          );
        }
        if (req.method == 'DELETE' &&
            req.url.path == '/api/brokers/okx/credentials') {
          expect(req.url.queryParameters['is_testnet'], 'true');
          return http.Response(
            jsonEncode({
              'provider': 'okx',
              'display_name': 'OKX',
              'modes': ['okx_demo', 'okx_live'],
              'supported_markets': ['crypto'],
              'configured_testnet': false,
              'configured_live': false,
              'requires_passphrase': true,
              'notes': 'OKX',
            }),
            200,
          );
        }
        if (req.method == 'POST' && req.url.path == '/api/brokers/toro/test') {
          final body = jsonDecode(req.body) as Map<String, dynamic>;
          expect(body['mode'], 'toro_demo');
          return http.Response(
            jsonEncode({
              'provider': 'toro',
              'mode': 'toro_demo',
              'reachable': true,
              'authenticated': true,
              'latency_ms': 48.0,
              'balance_summary': {'BRL': 50000.0},
              'geo_restricted': false,
              'message': 'Toro MT5 conectado',
            }),
            200,
          );
        }
        return http.Response('{"detail": "not found"}', 404);
      });

      final client = ApiClient(
        baseUrl: 'https://ai-trader.example.com',
        apiToken: 'test-token-48chars-123456789012345678901234567890',
        httpClient: mockHttp,
        enforceReleaseHttps: true,
      );
      addTearDown(client.dispose);

      final brokers = await client.getBrokers();
      expect(brokers.map((b) => b.provider).toList(), ['toro', 'mercadobitcoin']);

      final saved = await client.saveBrokerCredentials(
        'okx',
        const BrokerCredentialsInput(
          apiKey: 'key_123456',
          apiSecret: 'sec_abcdef',
          passphrase: 'pass_okx',
          isTestnet: true,
        ),
      );
      expect(saved.configuredTestnet, isTrue);

      final tested = await client.testBrokerConnection('toro', BrokerMode.toroDemo);
      expect(tested.authenticated, isTrue);
      expect(tested.balanceSummary['BRL'], 50000.0);

      final deleted = await client.deleteBrokerCredentials('okx', isTestnet: true);
      expect(deleted.configuredTestnet, isFalse);

      expect(calls, [
        'GET /api/brokers',
        'PUT /api/brokers/okx/credentials',
        'POST /api/brokers/toro/test',
        'DELETE /api/brokers/okx/credentials?is_testnet=true',
      ]);
    });
  });

  group('B3 Stocks & Brazilian Brokers UI (Wave 7)', () {
    testWidgets(
      'MarketTradeScreen filters B3 (Brasil) stocks PETR4, VALE3, ITUB4, BOVA11 without overflow',
      (WidgetTester tester) async {
        await tester.binding.setSurfaceSize(const Size(1280, 800));
        addTearDown(() => tester.binding.setSurfaceSize(null));

        final controller = TraderController(
          secureStore: InMemorySecureStore(),
          initialDemoMode: true,
          enablePersistence: false,
          enableTimers: false,
        );
        addTearDown(controller.dispose);
        await controller.refreshAll();

        await tester.pumpWidget(AiTraderApp(controller: controller));
        await tester.pumpAndSettle();

        await tester.tap(find.text('Mercado & Ordens'));
        await tester.pumpAndSettle();

        expect(find.text('B3 (Brasil)'), findsWidgets);
        await tester.tap(find.text('B3 (Brasil)').first);
        await tester.pumpAndSettle();

        expect(find.text('PETR4'), findsOneWidget);
        expect(find.text('VALE3'), findsOneWidget);
        expect(find.text('ITUB4'), findsOneWidget);
        expect(find.text('BOVA11'), findsOneWidget);
        expect(find.text('ETH/USDT'), findsNothing);

        await tester.tap(find.text('PETR4'));
        await tester.pumpAndSettle();
        expect(find.text('Boleta de Ordem Manual — PETR4'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'SettingsScreen renders 8 Brazil-first providers, adaptive labels (Toro/B3 MT5/Mercado Bitcoin/Foxbit/OKX), 14 broker modes & double confirmation on Tab S8+ landscape (1280x800)',
      (WidgetTester tester) async {
        await tester.binding.setSurfaceSize(const Size(1280, 800));
        addTearDown(() => tester.binding.setSurfaceSize(null));

        final controller = TraderController(
          secureStore: InMemorySecureStore(),
          initialDemoMode: true,
          enablePersistence: false,
          enableTimers: false,
        );
        addTearDown(controller.dispose);
        await controller.refreshAll();

        await tester.pumpWidget(AiTraderApp(controller: controller));
        await tester.pumpAndSettle();

        await tester.tap(find.text('Configurações'));
        await tester.pumpAndSettle();

        expect(
          find.text('Integração com Corretoras (Cofre AES-256)'),
          findsOneWidget,
        );
        for (final label in [
          'Toro',
          'Clear/Rico/XP (MT5)',
          'Mercado Bitcoin',
          'Foxbit',
          'Binance',
          'OKX',
          'Bybit',
          'Kraken',
        ]) {
          expect(find.text(label), findsWidgets);
        }

        // Toro selected initially -> adaptive MT5 Bridge labels
        expect(find.text('Bridge Token'), findsOneWidget);
        expect(find.text('Bridge Secret'), findsOneWidget);
        expect(find.text('URL do Bridge MT5'), findsOneWidget);
        expect(find.byKey(const Key('broker_passphrase_field')), findsNothing);

        // Switch to Mercado Bitcoin -> Login API v4 / Password API v4 labels
        await tester.ensureVisible(find.text('Mercado Bitcoin'));
        await tester.tap(find.text('Mercado Bitcoin'));
        await tester.pumpAndSettle();
        expect(find.text('Login API v4'), findsOneWidget);
        expect(find.text('Password API v4'), findsOneWidget);
        expect(find.byKey(const Key('broker_passphrase_field')), findsNothing);

        // Switch to Foxbit -> API Key / API Secret
        await tester.ensureVisible(find.text('Foxbit'));
        await tester.tap(find.text('Foxbit'));
        await tester.pumpAndSettle();
        expect(find.text('API Key'), findsOneWidget);
        expect(find.text('API Secret'), findsOneWidget);

        // Switch to OKX -> Passphrase field becomes visible
        await tester.ensureVisible(find.text('OKX'));
        await tester.tap(find.text('OKX'));
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('broker_passphrase_field')), findsOneWidget);

        // Enter OKX credentials and save
        await tester.enterText(
          find.byKey(const Key('broker_api_key_field')),
          'okx_key_99887766',
        );
        await tester.enterText(
          find.byKey(const Key('broker_api_secret_field')),
          'okx_sec_11223344',
        );
        await tester.enterText(
          find.byKey(const Key('broker_passphrase_field')),
          'okx_pass_123',
        );

        await tester.ensureVisible(find.text('Salvar Chaves'));
        await tester.tap(find.text('Salvar Chaves'));
        await tester.pumpAndSettle();

        expect(find.textContaining('okx_****7766'), findsOneWidget);

        // Test OKX connection and verify latency, auth status & balances appear
        await tester.ensureVisible(find.text('Testar Corretora'));
        await tester.tap(find.text('Testar Corretora'));
        await tester.pumpAndSettle();

        expect(find.text('Alcançável'), findsOneWidget);
        expect(find.text('Autenticado'), findsOneWidget);
        expect(find.textContaining('ms'), findsWidgets);
        expect(find.textContaining('USDT:'), findsOneWidget);

        // Open broker mode dropdown and verify all 14 modes exist
        final dropdown = find.byKey(const Key('broker_mode_dropdown'));
        await tester.ensureVisible(dropdown);
        await tester.tap(dropdown);
        await tester.pumpAndSettle();

        for (final label in [
          'Paper',
          'Toro Demo (MT5)',
          'Toro Live (MT5)',
          'Clear/Rico/XP Demo (MT5)',
          'Clear/Rico/XP Live (MT5)',
          'Mercado Bitcoin Live',
          'Foxbit Live',
          'Binance Testnet',
          'Binance Live',
          'OKX Demo',
          'OKX Live',
          'Bybit Testnet',
          'Bybit Live',
          'Kraken Live',
        ]) {
          expect(find.text(label), findsWidgets);
        }

        // Select a *_live mode -> triggers first confirmation dialog
        await tester.tap(find.text('Toro Live (MT5)').last);
        await tester.pumpAndSettle();
        expect(find.text('Selecionar Toro Live (MT5)?'), findsOneWidget);
        await tester.tap(find.text('Prosseguir para Modo LIVE'));
        await tester.pumpAndSettle();

        // Check live confirmation checkbox and tap Salvar Configurações -> triggers second confirmation dialog
        final checkbox = find.text('Confirmo operação em conta REAL (Live Trading)');
        await tester.ensureVisible(checkbox);
        await tester.tap(checkbox);
        await tester.pumpAndSettle();

        await tester.ensureVisible(find.text('Salvar Configurações'));
        await tester.tap(find.text('Salvar Configurações'));
        await tester.pumpAndSettle();

        expect(find.text('Confirmação Final — Modo LIVE'), findsOneWidget);
        await tester.tap(find.text('Cancelar'));
        await tester.pumpAndSettle();

        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'Displays geo-restriction alert banner and renders cleanly in portrait (800x1280)',
      (WidgetTester tester) async {
        await tester.binding.setSurfaceSize(const Size(800, 1280));
        addTearDown(() => tester.binding.setSurfaceSize(null));

        final mockHttp = MockClient((req) async {
          if (req.url.path == '/api/dashboard') {
            return http.Response(
              jsonEncode({
                'bot_running': false,
                'kill_switch_active': false,
                'broker': 'paper',
                'live_trading_enabled': false,
                'initial_capital': 100000.0,
                'cash_balance': 100000.0,
                'positions_value': 0.0,
                'total_equity': 100000.0,
                'realized_pnl': 0.0,
                'unrealized_pnl': 0.0,
                'total_pnl': 0.0,
                'total_pnl_pct': 0.0,
                'daily_pnl': 0.0,
                'daily_pnl_pct': 0.0,
                'max_drawdown_pct': 0.0,
                'win_rate': 0.0,
                'total_trades': 0,
                'open_positions_count': 0,
                'positions': [],
                'recent_signals': [],
                'recent_trades': [],
                'quotes': [],
                'updated_at': '2026-12-04T18:00:00Z',
              }),
              200,
            );
          }
          if (req.url.path == '/api/profit/history' ||
              req.url.path == '/api/trades') {
            return http.Response('[]', 200);
          }
          if (req.url.path == '/api/config') {
            return http.Response(
              jsonEncode({
                'broker': 'paper',
                'live_trading_enabled': false,
                'tick_interval_seconds': 60,
                'use_llm_agent': false,
                'paper_initial_capital': 100000.0,
                'watchlist': [],
                'risk': {},
              }),
              200,
            );
          }
          if (req.url.path == '/api/brokers') {
            return http.Response(
              jsonEncode([
                {
                  'provider': 'binance',
                  'display_name': 'Binance',
                  'modes': ['binance_testnet', 'binance_live'],
                  'supported_markets': ['crypto'],
                  'configured_testnet': true,
                  'configured_live': false,
                  'masked_api_key_testnet': 'bin1****9988',
                  'requires_passphrase': false,
                  'notes': 'Binance Spot',
                }
              ]),
              200,
            );
          }
          if (req.url.path == '/api/brokers/binance/test') {
            return http.Response(
              jsonEncode({
                'provider': 'binance',
                'mode': 'binance_testnet',
                'reachable': false,
                'authenticated': false,
                'latency_ms': 112.0,
                'balance_summary': {},
                'geo_restricted': true,
                'message': 'HTTP 451: bloqueio regional nos EUA.',
              }),
              200,
            );
          }
          return http.Response('{}', 200);
        });

        final apiClient = ApiClient(
          baseUrl: 'https://ai-trader.example.com',
          apiToken: 'token-12345678901234567890123456789012345678901234',
          httpClient: mockHttp,
          enforceReleaseHttps: true,
        );
        final controller = TraderController(
          apiClient: apiClient,
          secureStore: InMemorySecureStore(),
          initialDemoMode: false,
          enablePersistence: false,
          enableTimers: false,
        );
        addTearDown(controller.dispose);
        await controller.refreshAll();

        await tester.pumpWidget(AiTraderApp(controller: controller));
        await tester.pumpAndSettle();

        await tester.tap(find.text('Configurações'));
        await tester.pumpAndSettle();

        await tester.ensureVisible(find.text('Testar Corretora'));
        await tester.tap(find.text('Testar Corretora'));
        await tester.pumpAndSettle();

        expect(
          find.textContaining('Restrição Geográfica Detectada'),
          findsOneWidget,
        );
        expect(find.text('Inacessível'), findsOneWidget);
        expect(find.text('112 ms'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  });
}
