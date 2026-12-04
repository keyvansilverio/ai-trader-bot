import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../models/models.dart';
import '../services/api_client.dart';
import '../services/demo_simulator.dart';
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
    bool initialDemoMode = false,
    this._enablePersistence = true,
    this._enableTimers = true,
  })  : _apiClient = apiClient ?? ApiClient(baseUrl: defaultServerUrl),
        _wsService = wsService ?? WsService(),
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

  static const String defaultServerUrl = 'http://127.0.0.1:8000';
  static const String _prefServerUrl = 'server_url';
  static const String _prefApiToken = 'api_token';
  static const String _prefDemoMode = 'demo_mode';

  final ApiClient _apiClient;
  final WsService _wsService;
  final DemoSimulator _demo;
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

  Future<void> initialize() async {
    if (_enablePersistence) {
      try {
        final prefs = await SharedPreferences.getInstance();
        _serverUrl = prefs.getString(_prefServerUrl) ?? defaultServerUrl;
        _apiToken = prefs.getString(_prefApiToken) ?? '';
        _demoMode = prefs.getBool(_prefDemoMode) ?? _demoMode;
      } catch (_) {
        // Fallback cleanly if SharedPreferences is unavailable.
      }
    }

    _apiClient.updateConnection(baseUrl: _serverUrl, apiToken: _apiToken);

    if (_demoMode) {
      _connectionStatus = ConnectionStatus.demo;
      await refreshAll();
    } else {
      _wsService.connect(baseUrl: _serverUrl, apiToken: _apiToken);
      await refreshAll();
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
      _lastNotice = 'Conectando ao servidor $_serverUrl';
    }
    notifyListeners();
    await refreshAll();
  }

  Future<void> saveConnection({
    required String serverUrl,
    required String apiToken,
  }) async {
    _serverUrl = serverUrl.trim().isEmpty ? defaultServerUrl : serverUrl.trim();
    _apiToken = apiToken.trim();
    _apiClient.updateConnection(baseUrl: _serverUrl, apiToken: _apiToken);

    if (_enablePersistence) {
      try {
        final prefs = await SharedPreferences.getInstance();
        await prefs.setString(_prefServerUrl, _serverUrl);
        await prefs.setString(_prefApiToken, _apiToken);
      } catch (_) {}
    }

    if (!_demoMode) {
      _wsService.connect(baseUrl: _serverUrl, apiToken: _apiToken);
      await refreshAll();
    } else {
      notifyListeners();
    }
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
      _lastError = 'Falha ao conectar em $_serverUrl: $e';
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
      _connectionStatus = ConnectionStatus.live;
      _lastError = null;
    } catch (e) {
      _connectionStatus = ConnectionStatus.offline;
      _lastError = e.toString();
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

  Future<void> _runAction(Future<void> Function() action) async {
    _isBusyAction = true;
    _lastError = null;
    notifyListeners();
    try {
      await action();
    } catch (e) {
      _lastError = e.toString();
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
