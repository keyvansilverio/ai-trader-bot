import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:ai_trader_app/main.dart';
import 'package:ai_trader_app/services/api_client.dart';
import 'package:ai_trader_app/services/error_sanitizer.dart';
import 'package:ai_trader_app/services/secure_storage.dart';
import 'package:ai_trader_app/services/url_validator.dart';
import 'package:ai_trader_app/services/ws_service.dart';
import 'package:ai_trader_app/state/trader_controller.dart';
// ignore: deprecated_member_use
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  group('URL Validator (OWASP MASVS + OCI HTTPS)', () {
    test('permite URLs HTTPS da OCI em release e normaliza barra final', () {
      expect(
        validateServerBaseUrl(
          'https://trader.domain.com/',
          isReleaseMode: true,
        ),
        'https://trader.domain.com',
      );
      expect(
        validateServerBaseUrl(
          'https://129.80.133.67.nip.io',
          isReleaseMode: true,
        ),
        'https://129.80.133.67.nip.io',
      );
    });

    test('bloqueia HTTP remoto em release e permite em debug', () {
      expect(
        () => validateServerBaseUrl(
          'http://129.80.133.67:8000',
          isReleaseMode: true,
        ),
        throwsA(isA<UrlValidationException>()),
      );
      expect(
        () => validateServerBaseUrl(
          'http://trader.domain.com',
          isReleaseMode: true,
        ),
        throwsA(isA<UrlValidationException>()),
      );
      expect(
        validateServerBaseUrl(
          'http://192.168.1.50:8000/',
          isReleaseMode: false,
        ),
        'http://192.168.1.50:8000',
      );
    });

    test('permite http://127.0.0.1 e http://localhost em release para adb reverse', () {
      expect(
        validateServerBaseUrl(
          'http://127.0.0.1:8000',
          isReleaseMode: true,
        ),
        'http://127.0.0.1:8000',
      );
      expect(
        validateServerBaseUrl(
          'http://localhost:8000/',
          isReleaseMode: true,
        ),
        'http://localhost:8000',
      );
      expect(defaultApiBaseUrl, 'http://127.0.0.1:8000');
    });

    test('rejeita vazia, esquemas perigosos, userInfo embutido e hosts inválidos', () {
      const dangerous = [
        '',
        '   ',
        'javascript:alert(1)',
        'file:///etc/passwd',
        'data:text/html,<script>alert(1)</script>',
        'intent://scan/#Intent;scheme=zxing;end',
        'ftp://trader.domain.com',
        'https://user:pass@trader.domain.com',
        'https://trusted.com@evil.com',
        'https://bad..host',
        'https://:8000',
        'https://trader.domain.com?token=secret',
        'https://trader.domain.com#frag',
        'https://trader domain.com',
      ];

      for (final raw in dangerous) {
        expect(
          () => validateServerBaseUrl(raw, isReleaseMode: false),
          throwsA(isA<UrlValidationException>()),
          reason: 'URL insegura deveria ser rejeitada: $raw',
        );
      }
    });

    test('buildWebSocketUri converte https->wss, http->ws e anexa /ws/live e token', () {
      final wssUri = buildWebSocketUri(
        'https://129.80.133.67.nip.io/',
        'tok-48-chars-super-secret-bearer-token-123456789012',
        isReleaseMode: true,
      );
      expect(
        wssUri.toString(),
        'wss://129.80.133.67.nip.io/ws/live?token=tok-48-chars-super-secret-bearer-token-123456789012',
      );

      final localWs = buildWebSocketUri(
        'http://127.0.0.1:8000',
        '',
        isReleaseMode: true,
      );
      expect(localWs.toString(), 'ws://127.0.0.1:8000/ws/live');

      final wsService = WsService(enforceReleaseHttps: true);
      expect(
        wsService
            .buildWsUri('https://trader.domain.com', 'abc-token')
            .toString(),
        'wss://trader.domain.com/ws/live?token=abc-token',
      );
      expect(
        () => wsService.buildWsUri('http://129.80.133.67:8000', 'abc'),
        throwsA(isA<UrlValidationException>()),
      );
    });
  });

  group('SecureStore & isolamento de token', () {
    test('InMemorySecureStore isola leitura, escrita e remoção de tokens/chaves', () async {
      final store = InMemorySecureStore();
      expect(await store.readToken(), isNull);

      await store.writeToken('  bearer-secret-48chars-token-abcdefghijklmnopqr  ');
      expect(
        await store.readToken(),
        'bearer-secret-48chars-token-abcdefghijklmnopqr',
      );

      await store.writeString('custom_key', 'custom_val');
      expect(await store.readString('custom_key'), 'custom_val');
      await store.delete('custom_key');
      expect(await store.readString('custom_key'), isNull);

      await store.writeToken('   ');
      expect(await store.readToken(), isNull);

      await store.writeToken('another-token');
      await store.deleteToken();
      expect(await store.readToken(), isNull);
    });

    test('TraderController migra token legado de SharedPreferences para SecureStore e remove plaintext', () async {
      SharedPreferences.setMockInitialValues({
        'server_url': 'https://trader.oci.example.com',
        'api_token': 'legacy-plaintext-token-0123456789abcdef0123456789',
        'demo_mode': true,
      });

      final secureStore = InMemorySecureStore();
      final controller = TraderController(
        secureStore: secureStore,
        enablePersistence: true,
        enableTimers: false,
        enforceReleaseHttps: true,
      );
      addTearDown(controller.dispose);

      await controller.initialize();

      expect(
        controller.apiToken,
        'legacy-plaintext-token-0123456789abcdef0123456789',
      );
      expect(
        await secureStore.readToken(),
        'legacy-plaintext-token-0123456789abcdef0123456789',
      );

      final prefs = await SharedPreferences.getInstance();
      expect(prefs.containsKey('api_token'), isFalse);

      // Salvar nova conexão armazena apenas no SecureStore e nunca no SharedPreferences.
      final ok = await controller.saveConnection(
        serverUrl: 'https://129.80.133.67.nip.io',
        apiToken: 'novo-token-seguro-48-caracteres-xyz-1234567890123456',
      );
      expect(ok, isTrue);
      expect(
        await secureStore.readToken(),
        'novo-token-seguro-48-caracteres-xyz-1234567890123456',
      );
      expect(prefs.containsKey('api_token'), isFalse);
      expect(prefs.getString('server_url'), 'https://129.80.133.67.nip.io');

      // Rejeita HTTP remoto em modo Release sem sobrescrever configuração válida.
      final rejected = await controller.saveConnection(
        serverUrl: 'http://129.80.133.67:8000',
        apiToken: 'should-not-save',
      );
      expect(rejected, isFalse);
      expect(controller.serverUrl, 'https://129.80.133.67.nip.io');
      expect(
        await secureStore.readToken(),
        'novo-token-seguro-48-caracteres-xyz-1234567890123456',
      );
      expect(controller.lastError, contains('HTTPS'));
    });

    test('ApiClient envia Authorization Bearer e X-Request-ID únicos', () async {
      final capturedHeaders = <Map<String, String>>[];
      final mockHttp = MockClient((request) async {
        capturedHeaders.add(Map<String, String>.from(request.headers));
        return http.Response(
          jsonEncode({
            'status': 'ok',
            'version': '1.0.0',
            'broker': 'paper',
            'bot_running': false,
            'kill_switch_active': false,
            'uptime_seconds': 12.0,
          }),
          200,
        );
      });

      final client = ApiClient(
        baseUrl: 'https://trader.domain.com',
        apiToken: 'super-secret-token-48chars-123456789012345678901234',
        httpClient: mockHttp,
        enforceReleaseHttps: true,
      );
      addTearDown(client.dispose);

      await client.getHealth();
      // /api/health não envia Bearer, mas sempre envia X-Request-ID.
      expect(capturedHeaders.last['X-Request-ID'], isNotEmpty);
      expect(capturedHeaders.last.containsKey('Authorization'), isFalse);

      // Chamada autenticada envia Bearer e novo X-Request-ID.
      try {
        await client.getConfig();
      } catch (_) {
        // payload é health, ignorar erro de parse; queremos inspecionar headers.
      }
      expect(
        capturedHeaders.last['Authorization'],
        'Bearer super-secret-token-48chars-123456789012345678901234',
      );
      expect(capturedHeaders.last['X-Request-ID'], isNotEmpty);
      expect(
        capturedHeaders[1]['X-Request-ID'],
        isNot(equals(capturedHeaders[0]['X-Request-ID'])),
      );
    });
  });

  group('Sanitização de erros (formatSafeApiError)', () {
    test('nunca vaza Bearer tokens, headers Authorization, stack traces ou URLs', () {
      const secretToken = 'tok-super-secret-48-chars-abcdef1234567890abcdef12';

      final api401 = ApiException(
        401,
        'Unauthorized with Authorization: Bearer $secretToken at https://10.0.0.5:8000/api/dashboard',
      );
      final msg401 = formatSafeApiError(api401);
      expect(msg401, isNot(contains(secretToken)));
      expect(msg401, isNot(contains('10.0.0.5')));
      expect(msg401, isNot(contains('Bearer')));
      expect(msg401, contains('Token'));

      final clientErr = http.ClientException(
        'SocketException: Connection refused Bearer $secretToken',
        Uri.parse('https://129.80.133.67.nip.io/api/dashboard?token=$secretToken'),
      );
      final msgClient = formatSafeApiError(clientErr);
      expect(msgClient, isNot(contains(secretToken)));
      expect(msgClient, isNot(contains('129.80.133.67')));
      expect(msgClient, isNot(contains('SocketException')));

      final tlsErr = const HandshakeException(
        'CERTIFICATE_VERIFY_FAILED at https://129.80.133.67.nip.io',
      );
      final msgTls = formatSafeApiError(tlsErr);
      expect(msgTls, isNot(contains('129.80.133.67')));
      expect(msgTls, contains('HTTPS/TLS'));

      final timeoutErr = TimeoutException('Timeout connecting to http://192.168.1.50:8000');
      final msgTimeout = formatSafeApiError(timeoutErr);
      expect(msgTimeout, isNot(contains('192.168.1.50')));

      final genericErr = Exception(
        'StackTrace #0 main.dart Authorization: Bearer $secretToken https://internal.local/secret',
      );
      final msgGeneric = formatSafeApiError(genericErr);
      expect(msgGeneric, isNot(contains(secretToken)));
      expect(msgGeneric, isNot(contains('internal.local')));
      expect(msgGeneric, isNot(contains('StackTrace')));

      final redacted = redactSensitiveText(
        'Authorization: Bearer $secretToken https://trader.domain.com/ws/live?token=$secretToken',
      );
      expect(redacted, isNot(contains(secretToken)));
      expect(redacted, isNot(contains('trader.domain.com')));
      expect(redacted, contains('[REDACTED]'));
    });

    testWidgets('SettingsScreen exibe guia OCI HTTPS e bloqueia URL HTTP remota em release',
        (WidgetTester tester) async {
      await tester.binding.setSurfaceSize(const Size(1280, 800));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final secureStore = InMemorySecureStore();
      final controller = TraderController(
        secureStore: secureStore,
        initialDemoMode: true,
        enablePersistence: false,
        enableTimers: false,
        enforceReleaseHttps: true,
      );
      addTearDown(controller.dispose);
      await controller.refreshAll();

      await tester.pumpWidget(AiTraderApp(controller: controller));
      await tester.pumpAndSettle();

      await tester.tap(find.text('Configurações'));
      await tester.pumpAndSettle();

      expect(find.text('Oracle Cloud (OCI HTTPS + Bearer Token)'), findsOneWidget);

      await tester.enterText(
        find.byType(TextField).first,
        'http://129.80.133.67:8000',
      );
      await tester.tap(find.text('Salvar Endereço'));
      await tester.pumpAndSettle();

      expect(find.textContaining('Builds Release exigem HTTPS'), findsOneWidget);
      expect(controller.serverUrl, TraderController.defaultServerUrl);
      expect(tester.takeException(), isNull);
    });
  });
}
