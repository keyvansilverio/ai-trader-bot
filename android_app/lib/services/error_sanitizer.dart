import 'dart:async';
import 'dart:io';

import 'package:http/http.dart' as http;

import 'api_client.dart';
import 'url_validator.dart';

final RegExp _bearerPattern = RegExp(
  r'Bearer\s+[A-Za-z0-9\-._~+/]+=*',
  caseSensitive: false,
);
final RegExp _headerSecretPattern = RegExp(
  r'(Authorization|X-API-Key|api[_-]?token)\s*[:=]\s*[^\s,;]+',
  caseSensitive: false,
);
final RegExp _queryTokenPattern = RegExp(
  r'([?&]token=)[^&\s]+',
  caseSensitive: false,
);
final RegExp _urlPattern = RegExp(
  r'(https?|wss?)://[^\s]+',
  caseSensitive: false,
);

/// Remove tokens Bearer, cabeçalhos Authorization, query tokens e URLs de textos arbitrários.
String redactSensitiveText(String input) {
  return input
      .replaceAll(_bearerPattern, 'Bearer [REDACTED]')
      .replaceAllMapped(
        _headerSecretPattern,
        (m) => '${m.group(1)}: [REDACTED]',
      )
      .replaceAllMapped(_queryTokenPattern, (m) => '${m.group(1)}[REDACTED]')
      .replaceAll(_urlPattern, '[URL_OCULTA]');
}

/// Converte exceções de rede, TLS, API e validação em mensagens limpas em PT-BR
/// sem vazar Bearer tokens, headers Authorization, stack traces ou URLs internas.
String formatSafeApiError(Object error) {
  if (error is UrlValidationException) {
    return error.message;
  }

  if (error is ApiException) {
    final status = error.statusCode;
    if (status == 401 || status == 403) {
      return 'Não autorizado. Verifique o API Token nas Configurações.';
    }
    if (status == 404) {
      return 'Recurso não encontrado no servidor.';
    }
    if (status == 422) {
      return 'Dados inválidos rejeitados pelo servidor.';
    }
    if (status == 429) {
      return 'Muitas requisições seguidas. Aguarde alguns instantes.';
    }
    if (status >= 500) {
      return 'Erro interno no servidor. Tente novamente em instantes.';
    }
    return 'Falha na comunicação com o servidor (HTTP $status).';
  }

  if (error is TimeoutException) {
    return 'Tempo de resposta esgotado. Verifique a conexão e tente novamente.';
  }

  if (error is HandshakeException || error is TlsException) {
    return 'Falha na verificação do certificado HTTPS/TLS do servidor.';
  }

  if (error is SocketException || error is http.ClientException) {
    return 'Não foi possível conectar ao servidor. Verifique a URL e a rede.';
  }

  if (error is FormatException) {
    return 'Resposta em formato inválido recebida do servidor.';
  }

  return 'Erro de comunicação com o servidor. Tente novamente.';
}
