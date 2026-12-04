import 'dart:io' show InternetAddress;

import 'package:flutter/foundation.dart' show kReleaseMode;

/// URL padrão configurável em tempo de build via `--dart-define=API_BASE_URL=...`.
const String defaultApiBaseUrl = String.fromEnvironment(
  'API_BASE_URL',
  defaultValue: 'http://127.0.0.1:8000',
);

/// Exceção segura (sem expor tokens/credenciais) para URLs inválidas ou inseguras.
class UrlValidationException implements Exception {
  const UrlValidationException(this.message);

  final String message;

  @override
  String toString() => message;
}

const List<String> _blockedPrefixes = [
  'javascript:',
  'file:',
  'data:',
  'intent:',
  'vbscript:',
  'about:',
  'blob:',
];

final RegExp _hostnamePattern = RegExp(
  r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$',
);

/// Retorna `true` apenas para loopback local (`127.0.0.1` ou `localhost`),
/// permitido em HTTP para depuração USB via `adb reverse`.
bool isLoopbackHost(String host) {
  final normalized = host.trim().toLowerCase();
  return normalized == '127.0.0.1' || normalized == 'localhost';
}

/// Verifica se a URL fornecida aponta para o loopback local.
bool isLoopbackBaseUrl(String raw) {
  final parsed = Uri.tryParse(raw.trim());
  if (parsed == null || parsed.host.isEmpty) return false;
  return isLoopbackHost(parsed.host);
}

bool _isValidHost(String host) {
  if (host.isEmpty || host.length > 253) return false;
  if (InternetAddress.tryParse(host) != null) return true;
  return _hostnamePattern.hasMatch(host.toLowerCase());
}

/// Valida e normaliza a URL base da API conforme OWASP MASVS:
/// - Rejeita URL vazia, esquemas perigosos (`javascript:`, `file:`, `data:`, `intent:`),
///   `userInfo` embutido (`user:pass@`), hosts inválidos, query e fragment.
/// - Em `isReleaseMode == true`, exige `https://` para qualquer host remoto,
///   permitindo `http://127.0.0.1` e `http://localhost` apenas para `adb reverse`.
String validateServerBaseUrl(String raw, {required bool isReleaseMode}) {
  final trimmed = raw.trim();
  if (trimmed.isEmpty) {
    throw const UrlValidationException('Informe a URL do servidor.');
  }

  if (RegExp(r'[\s\x00-\x1F\x7F]').hasMatch(trimmed)) {
    throw const UrlValidationException(
      'URL do servidor contém espaços ou caracteres inválidos.',
    );
  }

  final lower = trimmed.toLowerCase();
  for (final prefix in _blockedPrefixes) {
    if (lower.startsWith(prefix)) {
      throw const UrlValidationException('Esquema de URL não permitido.');
    }
  }

  final uri = Uri.tryParse(trimmed);
  if (uri == null ||
      !uri.hasScheme ||
      !uri.hasAuthority ||
      uri.host.trim().isEmpty) {
    throw const UrlValidationException(
      'URL inválida. Use o formato https://seu-dominio.com ou http://127.0.0.1:8000.',
    );
  }

  final scheme = uri.scheme.toLowerCase();
  if (scheme != 'https' && scheme != 'http') {
    throw const UrlValidationException(
      'Esquema inválido. Use apenas HTTPS ou HTTP.',
    );
  }

  if (uri.userInfo.isNotEmpty) {
    throw const UrlValidationException(
      'URL não pode conter usuário ou senha embutidos.',
    );
  }

  final host = uri.host.toLowerCase();
  if (!_isValidHost(host)) {
    throw const UrlValidationException('Host da URL inválido.');
  }

  if (uri.hasPort && (uri.port <= 0 || uri.port > 65535)) {
    throw const UrlValidationException('Porta da URL inválida.');
  }

  if (uri.hasQuery || uri.hasFragment) {
    throw const UrlValidationException(
      'A URL base não deve conter parâmetros ou fragmentos.',
    );
  }

  if (isReleaseMode && scheme != 'https' && !isLoopbackHost(host)) {
    throw const UrlValidationException(
      'Builds Release exigem HTTPS para servidores remotos (ex: https://seu-dominio.nip.io). HTTP só é permitido em 127.0.0.1 ou localhost.',
    );
  }

  var cleanPath = uri.path;
  while (cleanPath.endsWith('/')) {
    cleanPath = cleanPath.substring(0, cleanPath.length - 1);
  }

  return uri
      .replace(
        scheme: scheme,
        host: host,
        path: cleanPath,
      )
      .toString();
}

/// Constrói a URI WebSocket (`/ws/live`) convertendo `https://` -> `wss://` e
/// `http://` -> `ws://`, anexando `?token=...` quando o token não estiver vazio.
Uri buildWebSocketUri(
  String baseUrl,
  String token, {
  bool isReleaseMode = kReleaseMode,
}) {
  final validated = validateServerBaseUrl(
    baseUrl,
    isReleaseMode: isReleaseMode,
  );
  final httpUri = Uri.parse(validated);
  final wsScheme = httpUri.scheme.toLowerCase() == 'https' ? 'wss' : 'ws';
  final cleanPath = httpUri.path.endsWith('/')
      ? httpUri.path.substring(0, httpUri.path.length - 1)
      : httpUri.path;
  final trimmedToken = token.trim();

  return httpUri.replace(
    scheme: wsScheme,
    path: '$cleanPath/ws/live',
    queryParameters: trimmedToken.isEmpty ? null : {'token': trimmedToken},
  );
}
