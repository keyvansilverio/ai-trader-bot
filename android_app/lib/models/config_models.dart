import 'enums.dart';
import 'market_models.dart';
import 'trading_models.dart';

class RiskConfig {
  const RiskConfig({
    this.maxPositionPct = 0.15,
    this.maxTotalExposurePct = 0.80,
    this.maxDailyLossPct = 0.05,
    this.maxDrawdownPct = 0.15,
    this.maxOpenPositions = 8,
    this.stopLossPct = 0.03,
    this.takeProfitPct = 0.06,
    this.minSignalConfidence = 0.60,
    this.cooldownSeconds = 300,
  });

  final double maxPositionPct;
  final double maxTotalExposurePct;
  final double maxDailyLossPct;
  final double maxDrawdownPct;
  final int maxOpenPositions;
  final double stopLossPct;
  final double takeProfitPct;
  final double minSignalConfidence;
  final int cooldownSeconds;

  RiskConfig copyWith({
    double? maxPositionPct,
    double? maxTotalExposurePct,
    double? maxDailyLossPct,
    double? maxDrawdownPct,
    int? maxOpenPositions,
    double? stopLossPct,
    double? takeProfitPct,
    double? minSignalConfidence,
    int? cooldownSeconds,
  }) {
    return RiskConfig(
      maxPositionPct: maxPositionPct ?? this.maxPositionPct,
      maxTotalExposurePct: maxTotalExposurePct ?? this.maxTotalExposurePct,
      maxDailyLossPct: maxDailyLossPct ?? this.maxDailyLossPct,
      maxDrawdownPct: maxDrawdownPct ?? this.maxDrawdownPct,
      maxOpenPositions: maxOpenPositions ?? this.maxOpenPositions,
      stopLossPct: stopLossPct ?? this.stopLossPct,
      takeProfitPct: takeProfitPct ?? this.takeProfitPct,
      minSignalConfidence: minSignalConfidence ?? this.minSignalConfidence,
      cooldownSeconds: cooldownSeconds ?? this.cooldownSeconds,
    );
  }

  factory RiskConfig.fromJson(Map<String, dynamic> json) {
    return RiskConfig(
      maxPositionPct: parseDouble(json['max_position_pct'], 0.15),
      maxTotalExposurePct: parseDouble(json['max_total_exposure_pct'], 0.80),
      maxDailyLossPct: parseDouble(json['max_daily_loss_pct'], 0.05),
      maxDrawdownPct: parseDouble(json['max_drawdown_pct'], 0.15),
      maxOpenPositions: parseInt(json['max_open_positions'], 8),
      stopLossPct: parseDouble(json['stop_loss_pct'], 0.03),
      takeProfitPct: parseDouble(json['take_profit_pct'], 0.06),
      minSignalConfidence: parseDouble(json['min_signal_confidence'], 0.60),
      cooldownSeconds: parseInt(json['cooldown_seconds'], 300),
    );
  }

  Map<String, dynamic> toJson() => {
        'max_position_pct': maxPositionPct,
        'max_total_exposure_pct': maxTotalExposurePct,
        'max_daily_loss_pct': maxDailyLossPct,
        'max_drawdown_pct': maxDrawdownPct,
        'max_open_positions': maxOpenPositions,
        'stop_loss_pct': stopLossPct,
        'take_profit_pct': takeProfitPct,
        'min_signal_confidence': minSignalConfidence,
        'cooldown_seconds': cooldownSeconds,
      };
}

class WatchlistItem {
  const WatchlistItem({
    required this.symbol,
    required this.market,
    this.enabled = true,
    this.timeframe = '15m',
    this.maxAllocationPct,
  });

  final String symbol;
  final MarketType market;
  final bool enabled;
  final String timeframe;
  final double? maxAllocationPct;

  factory WatchlistItem.fromJson(Map<String, dynamic> json) {
    return WatchlistItem(
      symbol: json['symbol']?.toString() ?? '',
      market: MarketType.fromApi(json['market']?.toString()),
      enabled: json['enabled'] != false,
      timeframe: json['timeframe']?.toString() ?? '15m',
      maxAllocationPct: parseNullableDouble(json['max_allocation_pct']),
    );
  }

  Map<String, dynamic> toJson() => {
        'symbol': symbol,
        'market': market.apiValue,
        'enabled': enabled,
        'timeframe': timeframe,
        'max_allocation_pct': maxAllocationPct,
      };
}

class BotConfig {
  const BotConfig({
    this.broker = BrokerMode.paper,
    this.liveTradingEnabled = false,
    this.tickIntervalSeconds = 60,
    this.useLlmAgent = false,
    this.llmModel,
    this.paperInitialCapital = 100000.0,
    this.watchlist = const [],
    this.risk = const RiskConfig(),
  });

  final BrokerMode broker;
  final bool liveTradingEnabled;
  final int tickIntervalSeconds;
  final bool useLlmAgent;
  final String? llmModel;
  final double paperInitialCapital;
  final List<WatchlistItem> watchlist;
  final RiskConfig risk;

  BotConfig copyWith({
    BrokerMode? broker,
    bool? liveTradingEnabled,
    int? tickIntervalSeconds,
    bool? useLlmAgent,
    String? llmModel,
    double? paperInitialCapital,
    List<WatchlistItem>? watchlist,
    RiskConfig? risk,
  }) {
    return BotConfig(
      broker: broker ?? this.broker,
      liveTradingEnabled: liveTradingEnabled ?? this.liveTradingEnabled,
      tickIntervalSeconds: tickIntervalSeconds ?? this.tickIntervalSeconds,
      useLlmAgent: useLlmAgent ?? this.useLlmAgent,
      llmModel: llmModel ?? this.llmModel,
      paperInitialCapital: paperInitialCapital ?? this.paperInitialCapital,
      watchlist: watchlist ?? this.watchlist,
      risk: risk ?? this.risk,
    );
  }

  factory BotConfig.fromJson(Map<String, dynamic> json) {
    final rawWatchlist = json['watchlist'];
    final watchlist = rawWatchlist is List
        ? rawWatchlist
            .whereType<Map<String, dynamic>>()
            .map(WatchlistItem.fromJson)
            .toList()
        : <WatchlistItem>[];
    return BotConfig(
      broker: BrokerMode.fromApi(json['broker']?.toString()),
      liveTradingEnabled: json['live_trading_enabled'] == true,
      tickIntervalSeconds: parseInt(json['tick_interval_seconds'], 60),
      useLlmAgent: json['use_llm_agent'] == true,
      llmModel: json['llm_model']?.toString(),
      paperInitialCapital: parseDouble(json['paper_initial_capital'], 100000.0),
      watchlist: watchlist,
      risk: json['risk'] is Map<String, dynamic>
          ? RiskConfig.fromJson(json['risk'] as Map<String, dynamic>)
          : const RiskConfig(),
    );
  }

  Map<String, dynamic> toJson() => {
        'broker': broker.apiValue,
        'live_trading_enabled': liveTradingEnabled,
        'tick_interval_seconds': tickIntervalSeconds,
        'use_llm_agent': useLlmAgent,
        'llm_model': llmModel,
        'paper_initial_capital': paperInitialCapital,
        'watchlist': watchlist.map((w) => w.toJson()).toList(),
        'risk': risk.toJson(),
      };
}

class BacktestRequest {
  const BacktestRequest({
    required this.symbol,
    required this.market,
    this.timeframe = '1h',
    this.lookbackDays = 90,
    this.initialCapital = 100000.0,
    this.feeRate = 0.001,
    this.slippageRate = 0.0005,
    this.risk,
  });

  final String symbol;
  final MarketType market;
  final String timeframe;
  final int lookbackDays;
  final double initialCapital;
  final double feeRate;
  final double slippageRate;
  final RiskConfig? risk;

  Map<String, dynamic> toJson() => {
        'symbol': symbol,
        'market': market.apiValue,
        'timeframe': timeframe,
        'lookback_days': lookbackDays,
        'initial_capital': initialCapital,
        'fee_rate': feeRate,
        'slippage_rate': slippageRate,
        'risk': risk?.toJson(),
      };
}

class BacktestResult {
  const BacktestResult({
    required this.symbol,
    required this.market,
    required this.timeframe,
    required this.startAt,
    required this.endAt,
    required this.initialCapital,
    required this.finalEquity,
    required this.totalReturnPct,
    required this.maxDrawdownPct,
    required this.sharpeRatio,
    required this.winRate,
    required this.totalTrades,
    required this.profitFactor,
    this.equityCurve = const [],
    this.trades = const [],
  });

  final String symbol;
  final MarketType market;
  final String timeframe;
  final DateTime startAt;
  final DateTime endAt;
  final double initialCapital;
  final double finalEquity;
  final double totalReturnPct;
  final double maxDrawdownPct;
  final double sharpeRatio;
  final double winRate;
  final int totalTrades;
  final double profitFactor;
  final List<ProfitPoint> equityCurve;
  final List<TradeRecord> trades;

  factory BacktestResult.fromJson(Map<String, dynamic> json) {
    final rawCurve = json['equity_curve'];
    final curve = rawCurve is List
        ? rawCurve
            .whereType<Map<String, dynamic>>()
            .map(ProfitPoint.fromJson)
            .toList()
        : <ProfitPoint>[];
    final rawTrades = json['trades'];
    final trades = rawTrades is List
        ? rawTrades
            .whereType<Map<String, dynamic>>()
            .map(TradeRecord.fromJson)
            .toList()
        : <TradeRecord>[];

    return BacktestResult(
      symbol: json['symbol']?.toString() ?? '',
      market: MarketType.fromApi(json['market']?.toString()),
      timeframe: json['timeframe']?.toString() ?? '1h',
      startAt: parseDateTime(json['start_at']),
      endAt: parseDateTime(json['end_at']),
      initialCapital: parseDouble(json['initial_capital'], 100000.0),
      finalEquity: parseDouble(json['final_equity'], 100000.0),
      totalReturnPct: parseDouble(json['total_return_pct']),
      maxDrawdownPct: parseDouble(json['max_drawdown_pct']),
      sharpeRatio: parseDouble(json['sharpe_ratio']),
      winRate: parseDouble(json['win_rate']),
      totalTrades: parseInt(json['total_trades']),
      profitFactor: parseDouble(json['profit_factor']),
      equityCurve: curve,
      trades: trades,
    );
  }
}
