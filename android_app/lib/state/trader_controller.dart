import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../models/models.dart';
import '../services/api_client.dart';
import '../services/demo_simulator.dart';
import '../services/error_sanitizer.dart';
import '../services/secure_storage.dart';
import '../services/url_validator.dart';
import '../services/ws_service.dart';

enum ConnectionStatus {
  live('Live'),
  offline('Offline'),
  demo('Demo');

  const ConnectionStatus(this.label);
  final String label;
}

class TraderController extends ChangeNotifier {
  TraderController({
    ApiClient? apiClient,
    WsService? wsService,
    DemoSimulator? demoSimulator,
    SecureStore? secureStore,
    bool initialDemoMode = false,
    this._enablePersistence = true,
    this._enableTimers = true,
    bool? enforceReleaseHttps,
  })  : _enforceReleaseHttps = enforceReleaseHttps ?? kReleaseMode,
        _secureStore = secureStore ??
            (_enablePersistence ? FlutterSecureStore() : InMemorySecureStore()),
        _apiClient = apiClient ??
            ApiClient(
              baseUrl: defaultServerUrl,
              enforceReleaseHttps: enforceReleaseHttps ?? kReleaseMode,
            ),
        _wsService = wsService ??
            WsService(
              enforceReleaseHttps: enforceReleaseHttps ?? kReleaseMode,
            ),
        _demo = demoSimulator ?? DemoSimulator(),
        _demoMode = initialDemoMode {
    _wsSub = _wsService.events.listen(_onWsEvent);
    _wsConnSub = _wsService.connectionChanges.listen((connected) {
      if (!_demoMode) {
        _wsConnected = connected;
        if (connected) {
          _connectionStatus = ConnectionStatus.live;
        }
        notifyListeners();
      }
    });
  }

  static const String defaultServerUrl = defaultApiBaseUrl;
  static const String _prefServerUrl = 'server_url';
  static const String _prefApiToken = 'api_token';
  static const String _prefDemoMode = 'demo_mode';

  final bool _enforceReleaseHttps;
  final ApiClient _apiClient;
  final WsService _wsService;
  final DemoSimulator _demo;
  final SecureStore _secureStore;
  final bool _enablePersistence;
  final bool _enableTimers;

  StreamSubscription<BotEvent>? _wsSub;
  StreamSubscription<bool>? _wsConnSub;
  Timer? _pollTimer;

  String _serverUrl = defaultServerUrl;
  String _apiToken = '';
  bool _demoMode = false;
  bool _wsConnected = false;
  ConnectionStatus _connectionStatus = ConnectionStatus.offline;

  bool _isLoading = false;
  bool _isBusyAction = false;
  String? _lastError;
  String? _lastNotice;

  DashboardSummary? _dashboard;
  List<ProfitPoint> _profitHistory = const [];
  List<TradeRecord> _trades = const [];
  List<Quote> _quotes = const [];
  BotConfig _config = const BotConfig();
  BacktestResult? _lastBacktest;
  final List<BotEvent> _eventLog = [];
  List<BrokerInfo> _brokers = const [];
  bool _testingBroker = false;
  BrokerTestResponse? _lastBrokerTestResult;

  // Getters
  String get serverUrl => _serverUrl;
  String get apiToken => _apiToken;
  bool get demoMode => _demoMode;
  bool get wsConnected => _wsConnected;
  ConnectionStatus get connectionStatus =>
      _demoMode ? ConnectionStatus.demo : _connectionStatus;
  bool get isLoading => _isLoading;
  bool get isBusyAction => _isBusyAction;
  String? get lastError => _lastError;
  String? get lastNotice => _lastNotice;

  DashboardSummary? get dashboard => _dashboard;
  List<ProfitPoint> get profitHistory => _profitHistory;
  List<TradeRecord> get trades => _trades;
  List<Quote> get quotes => _quotes;
  BotConfig get config => _config;
  BacktestResult? get lastBacktest => _lastBacktest;
  List<BotEvent> get eventLog => List.unmodifiable(_eventLog);
  List<BrokerInfo> get brokers => _brokers;
  bool get testingBroker => _testingBroker;
  BrokerTestResponse? get lastBrokerTestResult => _lastBrokerTestResult;

  Future<void> initialize() async {
    bool? explicitDemoPref;
    if (_enablePersistence) {
      try {
        final prefs = await SharedPreferences.getInstance();
        final storedUrl = prefs.getString(_prefServerUrl);
        if (storedUrl != null && storedUrl.trim().isNotEmpty) {
          try {
            _serverUrl = validateServerBaseUrl(
              storedUrl,
              isReleaseMode: _enforceReleaseHttps,
            );
          } catch (e) {
            _serverUrl = defaultServerUrl;
            _lastError = formatSafeApiError(e);
          }
        }
        explicitDemoPref = prefs.getBool(_prefDemoMode);
        if (explicitDemoPref != null) {
          _demoMode = explicitDemoPref;
        }
        _apiToken = (await _secureStore.migrateLegacyToken(
              prefs: prefs,
              legacyKey: _prefApiToken,
            )) ??
            '';
      } catch (_) {
        // Fallback cleanly if SharedPreferences/SecureStore is unavailable.
      }
    } else {
      _apiToken = (await _secureStore.readToken()) ?? '';
    }

    _apiClient.updateConnection(baseUrl: _serverUrl, apiToken: _apiToken);

    if (_demoMode) {
      _connectionStatus = ConnectionStatus.demo;
      await refreshAll();
    } else {
      _wsService.connect(baseUrl: _serverUrl, apiToken: _apiToken);
      await refreshAll();
      if (_enforceReleaseHttps &&
          explicitDemoPref == null &&
          isLoopbackBaseUrl(_serverUrl) &&
          _connectionStatus == ConnectionStatus.offline) {
        _wsService.disconnect();
        _demoMode = true;
        _connectionStatus = ConnectionStatus.demo;
        _lastError = null;
        _lastNotice =
            'Modo Demo Offline ativado (nenhum servidor local detectado).';
        await refreshAll();
      }
    }

    _startPolling();
  }

  void _startPolling() {
    _pollTimer?.cancel();
    if (!_enableTimers) return;
    _pollTimer = Timer.periodic(const Duration(seconds: 8), (_) {
      refreshAll(silent: true);
    });
  }

  Future<void> setDemoMode(bool enabled) async {
    _demoMode = enabled;
    _lastError = null;
    if (_enablePersistence) {
      try {
        final prefs = await SharedPreferences.getInstance();
        await prefs.setBool(_prefDemoMode, enabled);
      } catch (_) {}
    }

    if (enabled) {
      _wsService.disconnect();
      _wsConnected = false;
      _connectionStatus = ConnectionStatus.demo;
      _lastNotice = 'Modo Demo Offline ativado';
    } else {
      _connectionStatus = ConnectionStatus.offline;
      _wsService.connect(baseUrl: _serverUrl, apiToken: _apiToken);
      _lastNotice = 'Conectando ao servidor configurado...';
    }
    notifyListeners();
    await refreshAll();
  }

  Future<bool> saveConnection({
    required String serverUrl,
    required String apiToken,
  }) async {
    final rawUrl =
        serverUrl.trim().isEmpty ? defaultServerUrl : serverUrl.trim();
    late final String validatedUrl;
    try {
      validatedUrl = validateServerBaseUrl(
        rawUrl,
        isReleaseMode: _enforceReleaseHttps,
      );
    } catch (e) {
      _lastError = formatSafeApiError(e);
      notifyListeners();
      return false;
    }

    _serverUrl = validatedUrl;
    _apiToken = apiToken.trim();
    _lastError = null;
    _apiClient.updateConnection(baseUrl: _serverUrl, apiToken: _apiToken);

    if (_enablePersistence) {
      try {
        final prefs = await SharedPreferences.getInstance();
        await prefs.setString(_prefServerUrl, _serverUrl);
        if (prefs.containsKey(_prefApiToken)) {
          await prefs.remove(_prefApiToken);
        }
      } catch (_) {}
    }

    if (_apiToken.isEmpty) {
      await _secureStore.deleteToken();
    } else {
      await _secureStore.writeToken(_apiToken);
    }

    if (!_demoMode) {
      _wsService.connect(baseUrl: _serverUrl, apiToken: _apiToken);
      await refreshAll();
    } else {
      notifyListeners();
    }
    return true;
  }

  Future<HealthResponse?> testConnection() async {
    _lastError = null;
    try {
      final health = await _apiClient.getHealth();
      if (!_demoMode) {
        _connectionStatus = ConnectionStatus.live;
      }
      _lastNotice =
          'Conexão OK (${health.status.toUpperCase()} v${health.version} • ${health.broker.shortBadge})';
      notifyListeners();
      return health;
    } catch (e) {
      if (!_demoMode) {
        _connectionStatus = ConnectionStatus.offline;
      }
      _lastError = formatSafeApiError(e);
      notifyListeners();
      return null;
    }
  }

  Future<void> refreshAll({bool silent = false}) async {
    if (!silent) {
      _isLoading = true;
      _lastError = null;
      notifyListeners();
    }

    if (_demoMode) {
      _connectionStatus = ConnectionStatus.demo;
      _dashboard = _demo.getDashboard();
      _profitHistory = _demo.getProfitHistory();
      _trades = _demo.getTrades();
      _quotes = _dashboard?.quotes ?? _demo.getQuotes();
      _config = _demo.getConfig();
      _brokers = _demo.getBrokers();
      _isLoading = false;
      notifyListeners();
      return;
    }

    try {
      final results = await Future.wait([
        _apiClient.getDashboard(signalsLimit: 20, tradesLimit: 20),
        _apiClient.getProfitHistory(limit: 300),
        _apiClient.getTrades(limit: 100),
        _apiClient.getConfig(),
      ]);
      _dashboard = results[0] as DashboardSummary;
      _profitHistory = results[1] as List<ProfitPoint>;
      _trades = results[2] as List<TradeRecord>;
      _config = results[3] as BotConfig;
      _quotes = _dashboard!.quotes;
      try {
        _brokers = await _apiClient.getBrokers();
      } catch (_) {
        // Ignore if server does not expose /api/brokers yet.
      }
      _connectionStatus = ConnectionStatus.live;
      _lastError = null;
    } catch (e) {
      _connectionStatus = ConnectionStatus.offline;
      _lastError = formatSafeApiError(e);
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  Future<List<Candle>> fetchCandles({
    required String symbol,
    required MarketType market,
    String timeframe = '15m',
    int limit = 80,
  }) async {
    if (_demoMode) {
      return _demo.getCandles(
        symbol: symbol,
        market: market,
        timeframe: timeframe,
        limit: limit,
      );
    }
    return _apiClient.getCandles(
      symbol: symbol,
      market: market,
      timeframe: timeframe,
      limit: limit,
    );
  }

  Future<void> toggleBotRunning() async {
    final running = _dashboard?.botRunning ?? false;
    await _runAction(() async {
      if (_demoMode) {
        final res = running ? _demo.stopBot() : _demo.startBot();
        _lastNotice = res.message;
      } else {
        final res =
            running ? await _apiClient.stopBot() : await _apiClient.startBot();
        _lastNotice = res.message;
      }
      await refreshAll(silent: true);
    });
  }

  Future<void> executeTickNow() async {
    await _runAction(() async {
      if (_demoMode) {
        final res = _demo.runTick();
        _lastNotice = res.message;
      } else {
        final res = await _apiClient.runTick();
        _lastNotice = res.message;
      }
      await refreshAll(silent: true);
    });
  }

  Future<void> triggerKillSwitch({
    required bool activate,
    bool closeAllPositions = true,
  }) async {
    await _runAction(() async {
      if (_demoMode) {
        final res = _demo.triggerKillSwitch(
          activate: activate,
          closeAllPositions: closeAllPositions,
        );
        _lastNotice = res.message;
      } else {
        final res = await _apiClient.triggerKillSwitch(
          activate: activate,
          closeAllPositions: closeAllPositions,
        );
        _lastNotice = res.message;
      }
      await refreshAll(silent: true);
    });
  }

  Future<void> closePosition(String symbol, MarketType market) async {
    await _runAction(() async {
      if (_demoMode) {
        final res = _demo.closePosition(symbol);
        _lastNotice = res.message;
      } else {
        final res = await _apiClient.closePosition(symbol, market: market);
        _lastNotice = res.message;
      }
      await refreshAll(silent: true);
    });
  }

  Future<ManualOrderResponse?> placeManualOrder(ManualOrderRequest req) async {
    ManualOrderResponse? response;
    await _runAction(() async {
      if (_demoMode) {
        response = _demo.placeManualOrder(req);
      } else {
        response = await _apiClient.placeManualOrder(req);
      }
      _lastNotice = response?.message;
      await refreshAll(silent: true);
    });
    return response;
  }

  Future<void> saveConfig(BotConfig next) async {
    await _runAction(() async {
      if (_demoMode) {
        _config = _demo.updateConfig(next);
        _lastNotice = 'Configurações salvas (Demo Offline)';
      } else {
        _config = await _apiClient.updateConfig(next);
        _lastNotice = 'Configurações salvas no servidor';
      }
      await refreshAll(silent: true);
    });
  }

  Future<void> resetPaperPortfolio() async {
    await _runAction(() async {
      if (_demoMode) {
        final res = _demo.resetPaper();
        _lastNotice = res.message;
      } else {
        final res = await _apiClient.resetPaper();
        _lastNotice = res.message;
      }
      await refreshAll(silent: true);
    });
  }

  Future<BacktestResult?> runBacktest(BacktestRequest req) async {
    BacktestResult? result;
    await _runAction(() async {
      if (_demoMode) {
        result = _demo.runBacktest(req);
      } else {
        result = await _apiClient.runBacktest(req);
      }
      _lastBacktest = result;
      _lastNotice =
          'Backtest ${req.symbol} concluído: ${result!.totalReturnPct.toStringAsFixed(2)}%';
    });
    return result;
  }

  Future<void> loadBrokers({bool silent = false}) async {
    if (!silent) {
      _lastError = null;
      notifyListeners();
    }
    try {
      _brokers = _demoMode ? _demo.getBrokers() : await _apiClient.getBrokers();
    } catch (e) {
      if (!silent) {
        _lastError = formatSafeApiError(e);
      }
    } finally {
      notifyListeners();
    }
  }

  Future<BrokerInfo?> saveBrokerCredentials(
    String provider,
    BrokerCredentialsInput input,
  ) async {
    BrokerInfo? updated;
    await _runAction(() async {
      updated = _demoMode
          ? _demo.saveBrokerCredentials(provider, input)
          : await _apiClient.saveBrokerCredentials(provider, input);
      _upsertBrokerInfo(updated!);
      _lastNotice =
          'Credenciais de ${updated!.displayName} salvas no cofre AES-256.';
    });
    return updated;
  }

  Future<BrokerInfo?> deleteBrokerCredentials(
    String provider, {
    bool isTestnet = true,
  }) async {
    BrokerInfo? updated;
    await _runAction(() async {
      updated = _demoMode
          ? _demo.deleteBrokerCredentials(provider, isTestnet: isTestnet)
          : await _apiClient.deleteBrokerCredentials(
              provider,
              isTestnet: isTestnet,
            );
      _upsertBrokerInfo(updated!);
      _lastNotice =
          'Credenciais de ${updated!.displayName} removidas do cofre.';
    });
    return updated;
  }

  Future<BrokerTestResponse?> testBrokerConnection(
    String provider,
    BrokerMode mode,
  ) async {
    _testingBroker = true;
    _lastError = null;
    notifyListeners();
    try {
      final res = _demoMode
          ? _demo.testBrokerConnection(provider, mode)
          : await _apiClient.testBrokerConnection(provider, mode);
      _lastBrokerTestResult = res;
      if (!res.geoRestricted) {
        _lastNotice = res.message;
      }
      return res;
    } catch (e) {
      _lastError = formatSafeApiError(e);
      return null;
    } finally {
      _testingBroker = false;
      notifyListeners();
    }
  }

  void clearBrokerTestResult() {
    _lastBrokerTestResult = null;
    notifyListeners();
  }

  void _upsertBrokerInfo(BrokerInfo updated) {
    final next = List<BrokerInfo>.from(_brokers);
    final idx = next.indexWhere((b) => b.provider == updated.provider);
    if (idx >= 0) {
      next[idx] = updated;
    } else {
      next.add(updated);
    }
    _brokers = next;
  }

  Future<void> _runAction(Future<void> Function() action) async {
    _isBusyAction = true;
    _lastError = null;
    notifyListeners();
    try {
      await action();
    } catch (e) {
      _lastError = formatSafeApiError(e);
    } finally {
      _isBusyAction = false;
      notifyListeners();
    }
  }

  void clearMessages() {
    _lastError = null;
    _lastNotice = null;
    notifyListeners();
  }

  void _onWsEvent(BotEvent event) {
    _eventLog.insert(0, event);
    if (_eventLog.length > 50) {
      _eventLog.removeRange(50, _eventLog.length);
    }

    if (event.eventType == 'tick_completed' ||
        event.eventType == 'trade_executed' ||
        event.eventType == 'position_updated' ||
        event.eventType == 'bot_status' ||
        event.eventType == 'kill_switch') {
      refreshAll(silent: true);
    } else if (event.eventType == 'quote_update') {
      final rawQuotes = event.data['quotes'];
      if (rawQuotes is List) {
        _quotes = rawQuotes
            .whereType<Map<String, dynamic>>()
            .map(Quote.fromJson)
            .toList();
        notifyListeners();
      }
    } else {
      notifyListeners();
    }
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _wsSub?.cancel();
    _wsConnSub?.cancel();
    _wsService.dispose();
    _apiClient.dispose();
    super.dispose();
  }
}
