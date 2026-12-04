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
  group('BrokerMode & Broker Frozen JSON Contract', () {
    test('BrokerMode supports all 10 frozen modes and live detection', () {
      const expected = <String, bool>{
        'paper': false,
        'binance_testnet': false,
        'binance_live': true,
        'bybit_testnet': false,
        'bybit_live': true,
        'okx_demo': false,
        'okx_live': true,
        'kraken_live': true,
        'alpaca_paper': false,
        'alpaca_live': true,
      };

      expect(BrokerMode.values.length, 10);
      for (final entry in expected.entries) {
        final mode = BrokerMode.fromApi(entry.key);
        expect(mode.apiValue, entry.key);
        expect(mode.isLive, entry.value);
        expect(mode.labelPt, isNotEmpty);
        expect(mode.shortBadge, isNotEmpty);
      }
      expect(BrokerMode.fromApi('unknown_mode'), BrokerMode.paper);
    });

    test('BrokerInfo, BrokerCredentialsInput, BrokerTestResponse match JSON contract', () {
      final info = BrokerInfo.fromJson({
        'provider': 'okx',
        'display_name': 'OKX',
        'modes': ['okx_demo', 'okx_live'],
        'supported_markets': ['crypto'],
        'configured_testnet': true,
        'configured_live': false,
        'masked_api_key_testnet': 'ab12****xy89',
        'masked_api_key_live': null,
        'base_url_testnet': 'https://www.okx.com',
        'base_url_live': 'https://www.okx.com',
        'requires_passphrase': true,
        'notes': 'OKX V5 Spot',
      });

      expect(info.provider, 'okx');
      expect(info.displayName, 'OKX');
      expect(info.modes, [BrokerMode.okxDemo, BrokerMode.okxLive]);
      expect(info.supportedMarkets, [MarketType.crypto]);
      expect(info.configuredTestnet, isTrue);
      expect(info.configuredLive, isFalse);
      expect(info.maskedApiKeyTestnet, 'ab12****xy89');
      expect(info.requiresPassphrase, isTrue);

      const input = BrokerCredentialsInput(
        apiKey: 'my-key-1234',
        apiSecret: 'my-secret-5678',
        passphrase: 'my-passphrase',
        isTestnet: true,
        baseUrl: 'https://www.okx.com',
      );
      expect(input.toJson(), {
        'api_key': 'my-key-1234',
        'api_secret': 'my-secret-5678',
        'passphrase': 'my-passphrase',
        'is_testnet': true,
        'base_url': 'https://www.okx.com',
      });

      final testRes = BrokerTestResponse.fromJson({
        'provider': 'binance',
        'mode': 'binance_testnet',
        'reachable': false,
        'authenticated': false,
        'latency_ms': 145.6,
        'balance_summary': {'USDT': 1250.5},
        'geo_restricted': true,
        'message': 'HTTP 451 geo-restricted',
      });
      expect(testRes.provider, 'binance');
      expect(testRes.mode, BrokerMode.binanceTestnet);
      expect(testRes.reachable, isFalse);
      expect(testRes.authenticated, isFalse);
      expect(testRes.latencyMs, 145.6);
      expect(testRes.balanceSummary['USDT'], 1250.5);
      expect(testRes.geoRestricted, isTrue);
    });

    test('ApiClient broker endpoints send expected requests and parse responses', () async {
      final calls = <String>[];
      final mockHttp = MockClient((req) async {
        calls.add('${req.method} ${req.url.path}${req.url.hasQuery ? '?${req.url.query}' : ''}');
        if (req.method == 'GET' && req.url.path == '/api/brokers') {
          return http.Response(
            jsonEncode([
              {
                'provider': 'binance',
                'display_name': 'Binance',
                'modes': ['binance_testnet', 'binance_live'],
                'supported_markets': ['crypto'],
                'configured_testnet': false,
                'configured_live': false,
                'requires_passphrase': false,
                'notes': 'Binance Spot',
              }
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
        if (req.method == 'POST' && req.url.path == '/api/brokers/okx/test') {
          final body = jsonDecode(req.body) as Map<String, dynamic>;
          expect(body['mode'], 'okx_demo');
          return http.Response(
            jsonEncode({
              'provider': 'okx',
              'mode': 'okx_demo',
              'reachable': true,
              'authenticated': true,
              'latency_ms': 87.2,
              'balance_summary': {'USDT': 5000.0},
              'geo_restricted': false,
              'message': 'OKX conectado',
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
      expect(brokers.single.provider, 'binance');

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

      final tested = await client.testBrokerConnection('okx', BrokerMode.okxDemo);
      expect(tested.authenticated, isTrue);
      expect(tested.balanceSummary['USDT'], 5000.0);

      final deleted = await client.deleteBrokerCredentials('okx', isTestnet: true);
      expect(deleted.configuredTestnet, isFalse);

      expect(calls, [
        'GET /api/brokers',
        'PUT /api/brokers/okx/credentials',
        'POST /api/brokers/okx/test',
        'DELETE /api/brokers/okx/credentials?is_testnet=true',
      ]);
    });
  });

  group('SettingsScreen Broker Vault & 10 Modes UI', () {
    testWidgets(
      'Renders all 10 broker modes, vault card, OKX passphrase toggle, and connection test on Tab S8+ landscape (1280x800)',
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
        expect(find.text('Binance'), findsWidgets);
        expect(find.text('Bybit'), findsOneWidget);
        expect(find.text('OKX'), findsOneWidget);
        expect(find.text('Kraken'), findsOneWidget);
        expect(find.text('Alpaca'), findsOneWidget);

        // Binance selected initially -> Passphrase field hidden, masked testnet key shown
        expect(find.byKey(const Key('broker_passphrase_field')), findsNothing);
        expect(find.textContaining('demo****8891'), findsOneWidget);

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

        // Open broker mode dropdown and verify all 10 modes exist
        final dropdown = find.byKey(const Key('broker_mode_dropdown'));
        await tester.ensureVisible(dropdown);
        await tester.tap(dropdown);
        await tester.pumpAndSettle();

        for (final label in [
          'Paper',
          'Binance Testnet',
          'Binance Live',
          'Bybit Testnet',
          'Bybit Live',
          'OKX Demo',
          'OKX Live',
          'Kraken Live',
          'Alpaca Paper',
          'Alpaca Live',
        ]) {
          expect(find.text(label), findsWidgets);
        }

        // Select a *_live mode -> triggers first confirmation dialog
        await tester.tap(find.text('Binance Live').last);
        await tester.pumpAndSettle();
        expect(find.text('Selecionar Binance Live?'), findsOneWidget);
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
