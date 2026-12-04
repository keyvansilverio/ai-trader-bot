import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/foundation.dart' show kReleaseMode;
import 'package:http/http.dart' as http;

import '../models/models.dart';
import 'url_validator.dart';

class ApiException implements Exception {
  ApiException(this.statusCode, this.message);

  final int statusCode;
  final String message;

  @override
  String toString() => 'ApiException($statusCode): $message';
}

class ApiClient {
  ApiClient({
    required String baseUrl,
    String apiToken = '',
    http.Client? httpClient,
    this._timeout = const Duration(seconds: 12),
    bool? enforceReleaseHttps,
  })  : _enforceReleaseHttps = enforceReleaseHttps ?? kReleaseMode,
        _baseUrl = validateServerBaseUrl(
          baseUrl,
          isReleaseMode: enforceReleaseHttps ?? kReleaseMode,
        ),
        _apiToken = apiToken.trim(),
        _client = httpClient ?? http.Client();

  static final Random _rng = Random.secure();

  final bool _enforceReleaseHttps;
  String _baseUrl;
  String _apiToken;
  final http.Client _client;
  final Duration _timeout;

  String get baseUrl => _baseUrl;
  String get apiToken => _apiToken;

  void updateConnection({required String baseUrl, required String apiToken}) {
    _baseUrl = validateServerBaseUrl(
      baseUrl,
      isReleaseMode: _enforceReleaseHttps,
    );
    _apiToken = apiToken.trim();
  }

  String _generateRequestId() {
    final ts = DateTime.now().microsecondsSinceEpoch.toRadixString(36);
    final rand = _rng.nextInt(0x7fffffff).toRadixString(36);
    return 'tab-$ts-$rand';
  }

  Map<String, String> _headers({bool authenticated = true}) {
    final headers = <String, String>{
      'Content-Type': 'application/json; charset=utf-8',
      'Accept': 'application/json',
      'X-Request-ID': _generateRequestId(),
    };
    if (authenticated && _apiToken.isNotEmpty) {
      headers['Authorization'] = 'Bearer $_apiToken';
    }
    return headers;
  }

  Uri _uri(String path, [Map<String, String>? query]) {
    final parsed = Uri.parse('$_baseUrl$path');
    if (query == null || query.isEmpty) return parsed;
    return parsed.replace(queryParameters: query);
  }

  Future<dynamic> _get(
    String path, {
    Map<String, String>? query,
    bool authenticated = true,
  }) async {
    final response = await _client
        .get(_uri(path, query), headers: _headers(authenticated: authenticated))
        .timeout(_timeout);
    return _decodeResponse(response);
  }

  Future<dynamic> _post(
    String path, {
    Object? body,
    bool authenticated = true,
  }) async {
    final response = await _client
        .post(
          _uri(path),
          headers: _headers(authenticated: authenticated),
          body: body == null ? null : jsonEncode(body),
        )
        .timeout(_timeout);
    return _decodeResponse(response);
  }

  Future<dynamic> _put(
    String path, {
    Object? body,
    bool authenticated = true,
  }) async {
    final response = await _client
        .put(
          _uri(path),
          headers: _headers(authenticated: authenticated),
          body: body == null ? null : jsonEncode(body),
        )
        .timeout(_timeout);
    return _decodeResponse(response);
  }

  Future<dynamic> _delete(
    String path, {
    Map<String, String>? query,
    bool authenticated = true,
  }) async {
    final response = await _client
        .delete(
          _uri(path, query),
          headers: _headers(authenticated: authenticated),
        )
        .timeout(_timeout);
    return _decodeResponse(response);
  }

  dynamic _decodeResponse(http.Response response) {
    final rawBody = utf8.decode(response.bodyBytes);
    dynamic parsed;
    if (rawBody.isNotEmpty) {
      try {
        parsed = jsonDecode(rawBody);
      } catch (_) {
        parsed = rawBody;
      }
    }

    if (response.statusCode >= 200 && response.statusCode < 300) {
      return parsed;
    }

    String detail = 'Erro HTTP ${response.statusCode}';
    if (parsed is Map<String, dynamic> && parsed['detail'] != null) {
      detail = parsed['detail'].toString();
    } else if (parsed is String && parsed.isNotEmpty) {
      detail = parsed;
    }
    throw ApiException(response.statusCode, detail);
  }

  Future<HealthResponse> getHealth() async {
    final data = await _get('/api/health', authenticated: false);
    return HealthResponse.fromJson(data as Map<String, dynamic>);
  }

  Future<DashboardSummary> getDashboard({
    int signalsLimit = 15,
    int tradesLimit = 15,
  }) async {
    final data = await _get('/api/dashboard', query: {
      'signals_limit': '$signalsLimit',
      'trades_limit': '$tradesLimit',
    });
    return DashboardSummary.fromJson(data as Map<String, dynamic>);
  }

  Future<List<Position>> getPositions({MarketType? market}) async {
    final data = await _get(
      '/api/positions',
      query: market == null ? null : {'market': market.apiValue},
    );
    return (data as List)
        .whereType<Map<String, dynamic>>()
        .map(Position.fromJson)
        .toList();
  }

  Future<ClosePositionResponse> closePosition(
    String symbol, {
    MarketType? market,
    String reason = 'Fechamento manual via Tab S8+',
  }) async {
    final encoded = Uri.encodeComponent(symbol);
    final data = await _post('/api/positions/$encoded/close', body: {
      if (market != null) 'market': market.apiValue,
      'reason': reason,
    });
    return ClosePositionResponse.fromJson(data as Map<String, dynamic>);
  }

  Future<List<TradeRecord>> getTrades({
    String? symbol,
    MarketType? market,
    int limit = 100,
    int offset = 0,
  }) async {
    final data = await _get('/api/trades', query: {
      if (symbol != null && symbol.isNotEmpty) 'symbol': symbol,
      if (market != null) 'market': market.apiValue,
      'limit': '$limit',
      'offset': '$offset',
    });
    return (data as List)
        .whereType<Map<String, dynamic>>()
        .map(TradeRecord.fromJson)
        .toList();
  }

  Future<List<ProfitPoint>> getProfitHistory({int limit = 300}) async {
    final data = await _get('/api/profit/history', query: {'limit': '$limit'});
    return (data as List)
        .whereType<Map<String, dynamic>>()
        .map(ProfitPoint.fromJson)
        .toList();
  }

  Future<List<ConsensusSignal>> getSignals({
    String? symbol,
    MarketType? market,
    SignalAction? action,
    int limit = 50,
  }) async {
    final data = await _get('/api/signals', query: {
      if (symbol != null && symbol.isNotEmpty) 'symbol': symbol,
      if (market != null) 'market': market.apiValue,
      if (action != null) 'action': action.apiValue,
      'limit': '$limit',
    });
    return (data as List)
        .whereType<Map<String, dynamic>>()
        .map(ConsensusSignal.fromJson)
        .toList();
  }

  Future<List<Quote>> getQuotes({
    List<String>? symbols,
    MarketType? market,
  }) async {
    final data = await _get('/api/market/quotes', query: {
      if (symbols != null && symbols.isNotEmpty) 'symbols': symbols.join(','),
      if (market != null) 'market': market.apiValue,
    });
    return (data as List)
        .whereType<Map<String, dynamic>>()
        .map(Quote.fromJson)
        .toList();
  }

  Future<List<Candle>> getCandles({
    required String symbol,
    required MarketType market,
    String timeframe = '15m',
    int limit = 100,
  }) async {
    final data = await _get('/api/market/candles', query: {
      'symbol': symbol,
      'market': market.apiValue,
      'timeframe': timeframe,
      'limit': '$limit',
    });
    return (data as List)
        .whereType<Map<String, dynamic>>()
        .map(Candle.fromJson)
        .toList();
  }

  Future<ManualOrderResponse> placeManualOrder(ManualOrderRequest req) async {
    final data = await _post('/api/orders/manual', body: req.toJson());
    return ManualOrderResponse.fromJson(data as Map<String, dynamic>);
  }

  Future<BotStatusResponse> startBot() async {
    final data = await _post('/api/bot/start');
    return BotStatusResponse.fromJson(data as Map<String, dynamic>);
  }

  Future<BotStatusResponse> stopBot() async {
    final data = await _post('/api/bot/stop');
    return BotStatusResponse.fromJson(data as Map<String, dynamic>);
  }

  Future<TickResponse> runTick() async {
    final data = await _post('/api/bot/tick');
    return TickResponse.fromJson(data as Map<String, dynamic>);
  }

  Future<KillSwitchResponse> triggerKillSwitch({
    bool activate = true,
    bool closeAllPositions = true,
    String reason = 'Kill Switch acionado no Tab S8+',
  }) async {
    final data = await _post('/api/bot/kill-switch', body: {
      'activate': activate,
      'close_all_positions': closeAllPositions,
      'reason': reason,
    });
    return KillSwitchResponse.fromJson(data as Map<String, dynamic>);
  }

  Future<ResetPaperResponse> resetPaper({double? initialCapital}) async {
    final data = await _post('/api/bot/reset-paper', body: {
      'initial_capital': ?initialCapital,
    });
    return ResetPaperResponse.fromJson(data as Map<String, dynamic>);
  }

  Future<BotConfig> getConfig() async {
    final data = await _get('/api/config');
    return BotConfig.fromJson(data as Map<String, dynamic>);
  }

  Future<BotConfig> updateConfig(BotConfig config) async {
    final data = await _put('/api/config', body: config.toJson());
    return BotConfig.fromJson(data as Map<String, dynamic>);
  }

  Future<BacktestResult> runBacktest(BacktestRequest req) async {
    final data = await _post('/api/backtest', body: req.toJson());
    return BacktestResult.fromJson(data as Map<String, dynamic>);
  }

  Future<List<BrokerInfo>> getBrokers() async {
    final data = await _get('/api/brokers');
    return (data as List)
        .whereType<Map<String, dynamic>>()
        .map(BrokerInfo.fromJson)
        .toList();
  }

  Future<BrokerInfo> saveBrokerCredentials(
    String provider,
    BrokerCredentialsInput input,
  ) async {
    final encoded = Uri.encodeComponent(provider);
    final data = await _put(
      '/api/brokers/$encoded/credentials',
      body: input.toJson(),
    );
    return BrokerInfo.fromJson(data as Map<String, dynamic>);
  }

  Future<BrokerInfo> deleteBrokerCredentials(
    String provider, {
    bool isTestnet = true,
  }) async {
    final encoded = Uri.encodeComponent(provider);
    final data = await _delete(
      '/api/brokers/$encoded/credentials',
      query: {'is_testnet': isTestnet ? 'true' : 'false'},
    );
    return BrokerInfo.fromJson(data as Map<String, dynamic>);
  }

  Future<BrokerTestResponse> testBrokerConnection(
    String provider,
    BrokerMode mode,
  ) async {
    final encoded = Uri.encodeComponent(provider);
    final data = await _post(
      '/api/brokers/$encoded/test',
      body: {'mode': mode.apiValue},
    );
    return BrokerTestResponse.fromJson(data as Map<String, dynamic>);
  }

  void dispose() {
    _client.close();
  }
}
