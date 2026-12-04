import 'enums.dart';
import 'market_models.dart';
import 'trading_models.dart';

class DashboardSummary {
  const DashboardSummary({
    required this.botRunning,
    required this.killSwitchActive,
    required this.broker,
    required this.liveTradingEnabled,
    required this.initialCapital,
    required this.cashBalance,
    required this.positionsValue,
    required this.totalEquity,
    required this.realizedPnl,
    required this.unrealizedPnl,
    required this.totalPnl,
    required this.totalPnlPct,
    required this.dailyPnl,
    required this.dailyPnlPct,
    required this.maxDrawdownPct,
    required this.winRate,
    required this.totalTrades,
    required this.openPositionsCount,
    this.lastTickAt,
    this.positions = const [],
    this.recentSignals = const [],
    this.recentTrades = const [],
    this.quotes = const [],
    required this.updatedAt,
  });

  final bool botRunning;
  final bool killSwitchActive;
  final BrokerMode broker;
  final bool liveTradingEnabled;
  final double initialCapital;
  final double cashBalance;
  final double positionsValue;
  final double totalEquity;
  final double realizedPnl;
  final double unrealizedPnl;
  final double totalPnl;
  final double totalPnlPct;
  final double dailyPnl;
  final double dailyPnlPct;
  final double maxDrawdownPct;
  final double winRate;
  final int totalTrades;
  final int openPositionsCount;
  final DateTime? lastTickAt;
  final List<Position> positions;
  final List<ConsensusSignal> recentSignals;
  final List<TradeRecord> recentTrades;
  final List<Quote> quotes;
  final DateTime updatedAt;

  factory DashboardSummary.fromJson(Map<String, dynamic> json) {
    final rawPositions = json['positions'];
    final rawSignals = json['recent_signals'];
    final rawTrades = json['recent_trades'];
    final rawQuotes = json['quotes'];

    return DashboardSummary(
      botRunning: json['bot_running'] == true,
      killSwitchActive: json['kill_switch_active'] == true,
      broker: BrokerMode.fromApi(json['broker']?.toString()),
      liveTradingEnabled: json['live_trading_enabled'] == true,
      initialCapital: parseDouble(json['initial_capital'], 100000.0),
      cashBalance: parseDouble(json['cash_balance'], 100000.0),
      positionsValue: parseDouble(json['positions_value']),
      totalEquity: parseDouble(json['total_equity'], 100000.0),
      realizedPnl: parseDouble(json['realized_pnl']),
      unrealizedPnl: parseDouble(json['unrealized_pnl']),
      totalPnl: parseDouble(json['total_pnl']),
      totalPnlPct: parseDouble(json['total_pnl_pct']),
      dailyPnl: parseDouble(json['daily_pnl']),
      dailyPnlPct: parseDouble(json['daily_pnl_pct']),
      maxDrawdownPct: parseDouble(json['max_drawdown_pct']),
      winRate: parseDouble(json['win_rate']),
      totalTrades: parseInt(json['total_trades']),
      openPositionsCount: parseInt(json['open_positions_count']),
      lastTickAt: parseNullableDateTime(json['last_tick_at']),
      positions: rawPositions is List
          ? rawPositions
              .whereType<Map<String, dynamic>>()
              .map(Position.fromJson)
              .toList()
          : const [],
      recentSignals: rawSignals is List
          ? rawSignals
              .whereType<Map<String, dynamic>>()
              .map(ConsensusSignal.fromJson)
              .toList()
          : const [],
      recentTrades: rawTrades is List
          ? rawTrades
              .whereType<Map<String, dynamic>>()
              .map(TradeRecord.fromJson)
              .toList()
          : const [],
      quotes: rawQuotes is List
          ? rawQuotes
              .whereType<Map<String, dynamic>>()
              .map(Quote.fromJson)
              .toList()
          : const [],
      updatedAt: parseDateTime(json['updated_at']),
    );
  }
}

class HealthResponse {
  const HealthResponse({
    required this.status,
    required this.version,
    required this.broker,
    required this.botRunning,
    required this.killSwitchActive,
    required this.databaseOk,
    required this.timestamp,
  });

  final String status;
  final String version;
  final BrokerMode broker;
  final bool botRunning;
  final bool killSwitchActive;
  final bool databaseOk;
  final DateTime timestamp;

  factory HealthResponse.fromJson(Map<String, dynamic> json) {
    return HealthResponse(
      status: json['status']?.toString() ?? 'ok',
      version: json['version']?.toString() ?? '0.1.0',
      broker: BrokerMode.fromApi(json['broker']?.toString()),
      botRunning: json['bot_running'] == true,
      killSwitchActive: json['kill_switch_active'] == true,
      databaseOk: json['database_ok'] != false,
      timestamp: parseDateTime(json['timestamp']),
    );
  }
}

class BotStatusResponse {
  const BotStatusResponse({
    required this.running,
    required this.killSwitchActive,
    required this.broker,
    required this.tickCount,
    this.lastTickAt,
    required this.message,
    required this.timestamp,
  });

  final bool running;
  final bool killSwitchActive;
  final BrokerMode broker;
  final int tickCount;
  final DateTime? lastTickAt;
  final String message;
  final DateTime timestamp;

  factory BotStatusResponse.fromJson(Map<String, dynamic> json) {
    return BotStatusResponse(
      running: json['running'] == true,
      killSwitchActive: json['kill_switch_active'] == true,
      broker: BrokerMode.fromApi(json['broker']?.toString()),
      tickCount: parseInt(json['tick_count']),
      lastTickAt: parseNullableDateTime(json['last_tick_at']),
      message: json['message']?.toString() ?? '',
      timestamp: parseDateTime(json['timestamp']),
    );
  }
}

class TickResponse {
  const TickResponse({
    required this.tickAt,
    required this.quotesUpdated,
    required this.signalsGenerated,
    required this.tradesExecuted,
    this.signals = const [],
    this.trades = const [],
    required this.message,
  });

  final DateTime tickAt;
  final int quotesUpdated;
  final int signalsGenerated;
  final int tradesExecuted;
  final List<ConsensusSignal> signals;
  final List<TradeRecord> trades;
  final String message;

  factory TickResponse.fromJson(Map<String, dynamic> json) {
    final rawSignals = json['signals'];
    final rawTrades = json['trades'];
    return TickResponse(
      tickAt: parseDateTime(json['tick_at']),
      quotesUpdated: parseInt(json['quotes_updated']),
      signalsGenerated: parseInt(json['signals_generated']),
      tradesExecuted: parseInt(json['trades_executed']),
      signals: rawSignals is List
          ? rawSignals
              .whereType<Map<String, dynamic>>()
              .map(ConsensusSignal.fromJson)
              .toList()
          : const [],
      trades: rawTrades is List
          ? rawTrades
              .whereType<Map<String, dynamic>>()
              .map(TradeRecord.fromJson)
              .toList()
          : const [],
      message: json['message']?.toString() ?? '',
    );
  }
}

class KillSwitchResponse {
  const KillSwitchResponse({
    required this.running,
    required this.killSwitchActive,
    required this.broker,
    required this.tickCount,
    this.lastTickAt,
    required this.message,
    required this.timestamp,
    this.closedSymbols = const [],
  });

  final bool running;
  final bool killSwitchActive;
  final BrokerMode broker;
  final int tickCount;
  final DateTime? lastTickAt;
  final String message;
  final DateTime timestamp;
  final List<String> closedSymbols;

  factory KillSwitchResponse.fromJson(Map<String, dynamic> json) {
    final rawClosed = json['closed_symbols'];
    return KillSwitchResponse(
      running: json['running'] == true,
      killSwitchActive: json['kill_switch_active'] == true,
      broker: BrokerMode.fromApi(json['broker']?.toString()),
      tickCount: parseInt(json['tick_count']),
      lastTickAt: parseNullableDateTime(json['last_tick_at']),
      message: json['message']?.toString() ?? '',
      timestamp: parseDateTime(json['timestamp']),
      closedSymbols: rawClosed is List
          ? rawClosed.map((e) => e.toString()).toList()
          : const [],
    );
  }
}

class ResetPaperResponse {
  const ResetPaperResponse({
    required this.reset,
    required this.initialCapital,
    required this.cashBalance,
    required this.message,
    required this.timestamp,
  });

  final bool reset;
  final double initialCapital;
  final double cashBalance;
  final String message;
  final DateTime timestamp;

  factory ResetPaperResponse.fromJson(Map<String, dynamic> json) {
    return ResetPaperResponse(
      reset: json['reset'] == true,
      initialCapital: parseDouble(json['initial_capital'], 100000.0),
      cashBalance: parseDouble(json['cash_balance'], 100000.0),
      message: json['message']?.toString() ?? '',
      timestamp: parseDateTime(json['timestamp']),
    );
  }
}

class BotEvent {
  const BotEvent({
    required this.eventType,
    required this.timestamp,
    this.message = '',
    this.data = const {},
  });

  final String eventType;
  final DateTime timestamp;
  final String message;
  final Map<String, dynamic> data;

  factory BotEvent.fromJson(Map<String, dynamic> json) {
    final rawData = json['data'];
    return BotEvent(
      eventType: json['event_type']?.toString() ?? 'unknown',
      timestamp: parseDateTime(json['timestamp']),
      message: json['message']?.toString() ?? '',
      data: rawData is Map<String, dynamic> ? rawData : const {},
    );
  }
}
