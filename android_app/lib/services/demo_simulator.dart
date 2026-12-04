import 'dart:math';

import '../models/models.dart';

class DemoSimulator {
  DemoSimulator() {
    _seedInitialState();
  }

  final Random _rng = Random(42);

  bool _botRunning = true;
  bool _killSwitchActive = false;
  int _tickCount = 14;
  DateTime? _lastTickAt;

  late BotConfig _config;
  late double _initialCapital;
  late double _cashBalance;
  double _realizedPnl = 1420.35;
  double _maxEquitySeen = 102850.0;
  double _maxDrawdownPct = 1.18;

  final List<Position> _positions = [];
  final List<TradeRecord> _trades = [];
  final List<ConsensusSignal> _signals = [];
  final List<ProfitPoint> _profitHistory = [];
  final Map<String, Quote> _quotes = {};
  final List<BrokerInfo> _brokers = [];

  void _seedInitialState() {
    final now = DateTime.now().toUtc();
    _initialCapital = 100000.0;
    _lastTickAt = now.subtract(const Duration(minutes: 2));

    _config = const BotConfig(
      broker: BrokerMode.paper,
      liveTradingEnabled: false,
      tickIntervalSeconds: 60,
      useLlmAgent: true,
      llmModel: 'gemini-2.5-flash',
      paperInitialCapital: 100000.0,
      watchlist: [
        WatchlistItem(symbol: 'BTC/USDT', market: MarketType.crypto),
        WatchlistItem(symbol: 'ETH/USDT', market: MarketType.crypto),
        WatchlistItem(symbol: 'SOL/USDT', market: MarketType.crypto),
        WatchlistItem(symbol: 'PETR4', market: MarketType.b3Stock),
        WatchlistItem(symbol: 'VALE3', market: MarketType.b3Stock),
        WatchlistItem(symbol: 'ITUB4', market: MarketType.b3Stock),
        WatchlistItem(symbol: 'BOVA11', market: MarketType.b3Stock),
        WatchlistItem(symbol: 'AAPL', market: MarketType.usStock),
        WatchlistItem(symbol: 'NVDA', market: MarketType.usStock),
        WatchlistItem(symbol: 'MSFT', market: MarketType.usStock),
        WatchlistItem(symbol: 'SPY', market: MarketType.usStock),
      ],
      risk: RiskConfig(),
    );

    _quotes.clear();
    _quotes.addAll({
      'BTC/USDT': Quote(
        symbol: 'BTC/USDT',
        market: MarketType.crypto,
        price: 96840.0,
        bid: 96832.0,
        ask: 96848.0,
        change24hPct: 2.84,
        volume24h: 24310.5,
        timestamp: now,
        source: 'demo_sim',
      ),
      'ETH/USDT': Quote(
        symbol: 'ETH/USDT',
        market: MarketType.crypto,
        price: 3542.5,
        bid: 3541.8,
        ask: 3543.2,
        change24hPct: 1.92,
        volume24h: 118420.0,
        timestamp: now,
        source: 'demo_sim',
      ),
      'SOL/USDT': Quote(
        symbol: 'SOL/USDT',
        market: MarketType.crypto,
        price: 218.4,
        bid: 218.3,
        ask: 218.5,
        change24hPct: -0.74,
        volume24h: 542100.0,
        timestamp: now,
        source: 'demo_sim',
      ),
      'PETR4': Quote(
        symbol: 'PETR4',
        market: MarketType.b3Stock,
        price: 38.45,
        bid: 38.43,
        ask: 38.47,
        change24hPct: 1.62,
        volume24h: 32500000.0,
        timestamp: now,
        source: 'demo_sim',
      ),
      'VALE3': Quote(
        symbol: 'VALE3',
        market: MarketType.b3Stock,
        price: 61.20,
        bid: 61.17,
        ask: 61.23,
        change24hPct: 0.88,
        volume24h: 21400000.0,
        timestamp: now,
        source: 'demo_sim',
      ),
      'ITUB4': Quote(
        symbol: 'ITUB4',
        market: MarketType.b3Stock,
        price: 35.10,
        bid: 35.08,
        ask: 35.12,
        change24hPct: -0.31,
        volume24h: 18700000.0,
        timestamp: now,
        source: 'demo_sim',
      ),
      'BOVA11': Quote(
        symbol: 'BOVA11',
        market: MarketType.b3Stock,
        price: 126.50,
        bid: 126.46,
        ask: 126.54,
        change24hPct: 0.95,
        volume24h: 6800000.0,
        timestamp: now,
        source: 'demo_sim',
      ),
      'AAPL': Quote(
        symbol: 'AAPL',
        market: MarketType.usStock,
        price: 242.65,
        bid: 242.62,
        ask: 242.68,
        change24hPct: 1.15,
        volume24h: 41200000.0,
        timestamp: now,
        source: 'demo_sim',
      ),
      'NVDA': Quote(
        symbol: 'NVDA',
        market: MarketType.usStock,
        price: 146.80,
        bid: 146.76,
        ask: 146.84,
        change24hPct: 3.42,
        volume24h: 68900000.0,
        timestamp: now,
        source: 'demo_sim',
      ),
      'MSFT': Quote(
        symbol: 'MSFT',
        market: MarketType.usStock,
        price: 438.20,
        bid: 438.15,
        ask: 438.25,
        change24hPct: 0.48,
        volume24h: 19400000.0,
        timestamp: now,
        source: 'demo_sim',
      ),
      'SPY': Quote(
        symbol: 'SPY',
        market: MarketType.usStock,
        price: 604.10,
        bid: 604.06,
        ask: 604.14,
        change24hPct: 0.62,
        volume24h: 52300000.0,
        timestamp: now,
        source: 'demo_sim',
      ),
    });

    _positions
      ..clear()
      ..addAll([
        Position(
          symbol: 'BTC/USDT',
          market: MarketType.crypto,
          side: OrderSide.buy,
          quantity: 0.12,
          avgEntryPrice: 94200.0,
          currentPrice: 96840.0,
          marketValue: 0.12 * 96840.0,
          costBasis: 0.12 * 94200.0,
          unrealizedPnl: 0.12 * (96840.0 - 94200.0),
          unrealizedPnlPct: ((96840.0 - 94200.0) / 94200.0) * 100.0,
          stopLoss: 91374.0,
          takeProfit: 99852.0,
          broker: BrokerMode.paper,
          openedAt: now.subtract(const Duration(hours: 6)),
          updatedAt: now,
        ),
        Position(
          symbol: 'NVDA',
          market: MarketType.usStock,
          side: OrderSide.buy,
          quantity: 65.0,
          avgEntryPrice: 141.50,
          currentPrice: 146.80,
          marketValue: 65.0 * 146.80,
          costBasis: 65.0 * 141.50,
          unrealizedPnl: 65.0 * (146.80 - 141.50),
          unrealizedPnlPct: ((146.80 - 141.50) / 141.50) * 100.0,
          stopLoss: 137.26,
          takeProfit: 149.99,
          broker: BrokerMode.paper,
          openedAt: now.subtract(const Duration(hours: 4)),
          updatedAt: now,
        ),
      ]);

    _cashBalance = _initialCapital +
        _realizedPnl -
        _positions.fold<double>(0.0, (s, p) => s + p.costBasis);

    _trades
      ..clear()
      ..addAll([
        TradeRecord(
          id: 'trd_demo_005',
          symbol: 'NVDA',
          market: MarketType.usStock,
          side: OrderSide.buy,
          quantity: 65.0,
          price: 141.50,
          notional: 9197.5,
          fee: 9.20,
          slippage: 4.60,
          realizedPnl: null,
          broker: BrokerMode.paper,
          orderId: 'ord_demo_005',
          signalId: 'sig_demo_001',
          isManual: false,
          reasoning: 'Consenso COMPRA (0.81): Trend + Breakout + LLM',
          executedAt: now.subtract(const Duration(hours: 4)),
        ),
        TradeRecord(
          id: 'trd_demo_004',
          symbol: 'ETH/USDT',
          market: MarketType.crypto,
          side: OrderSide.sell,
          quantity: 2.5,
          price: 3538.0,
          notional: 8845.0,
          fee: 8.85,
          slippage: 4.42,
          realizedPnl: 618.40,
          broker: BrokerMode.paper,
          orderId: 'ord_demo_004',
          signalId: 'sig_demo_000',
          isManual: false,
          reasoning: 'Take-profit atingido (+6.1%)',
          executedAt: now.subtract(const Duration(hours: 5)),
        ),
        TradeRecord(
          id: 'trd_demo_003',
          symbol: 'BTC/USDT',
          market: MarketType.crypto,
          side: OrderSide.buy,
          quantity: 0.12,
          price: 94200.0,
          notional: 11304.0,
          fee: 11.30,
          slippage: 5.65,
          realizedPnl: null,
          broker: BrokerMode.paper,
          orderId: 'ord_demo_003',
          signalId: 'sig_demo_002',
          isManual: false,
          reasoning: 'Consenso COMPRA (0.78): Cruzamento EMA + Rompimento',
          executedAt: now.subtract(const Duration(hours: 6)),
        ),
        TradeRecord(
          id: 'trd_demo_002',
          symbol: 'AAPL',
          market: MarketType.usStock,
          side: OrderSide.sell,
          quantity: 40.0,
          price: 241.90,
          notional: 9676.0,
          fee: 9.68,
          slippage: 4.84,
          realizedPnl: 801.95,
          broker: BrokerMode.paper,
          orderId: 'ord_demo_002',
          signalId: null,
          isManual: true,
          reasoning: 'Fechamento parcial com lucro',
          executedAt: now.subtract(const Duration(hours: 9)),
        ),
      ]);

    _signals
      ..clear()
      ..addAll([
        ConsensusSignal(
          id: 'sig_demo_001',
          symbol: 'NVDA',
          market: MarketType.usStock,
          action: SignalAction.buy,
          confidence: 0.81,
          priceAtSignal: 146.80,
          targetQuantity: 65.0,
          stopLoss: 137.26,
          takeProfit: 149.99,
          riskApproved: true,
          executed: true,
          reasoningSummary:
              'Consenso COMPRA (81%): Trend e Breakout alinhados com LLM favorável.',
          createdAt: now.subtract(const Duration(minutes: 4)),
          votes: const [
            AgentVote(
              agentName: 'trend_agent',
              action: SignalAction.buy,
              confidence: 0.84,
              weight: 1.0,
              reasoning: 'EMA 12 > EMA 26; ADX 31.2 indica tendência forte.',
              indicators: {'rsi': 61.4, 'adx': 31.2},
            ),
            AgentVote(
              agentName: 'mean_reversion_agent',
              action: SignalAction.hold,
              confidence: 0.52,
              weight: 0.8,
              reasoning: 'Z-score +0.88 dentro da banda normal.',
              indicators: {'z_score': 0.88},
            ),
            AgentVote(
              agentName: 'breakout_agent',
              action: SignalAction.buy,
              confidence: 0.88,
              weight: 1.0,
              reasoning: 'Rompimento de máxima de 20 períodos com volume 1.7x.',
              indicators: {'volume_ratio': 1.72},
            ),
            AgentVote(
              agentName: 'llm_agent',
              action: SignalAction.buy,
              confidence: 0.79,
              weight: 0.9,
              reasoning: 'Fluxo comprador institucional e momentum positivo.',
            ),
          ],
        ),
        ConsensusSignal(
          id: 'sig_demo_002',
          symbol: 'SOL/USDT',
          market: MarketType.crypto,
          action: SignalAction.sell,
          confidence: 0.54,
          priceAtSignal: 218.40,
          riskApproved: false,
          riskRejectionReason:
              'Confiança (54%) abaixo do mínimo configurado (60%)',
          executed: false,
          reasoningSummary:
              'Sinal VENDA bloqueado pelo RiskGuardian: confiança insuficiente.',
          createdAt: now.subtract(const Duration(minutes: 11)),
          votes: const [
            AgentVote(
              agentName: 'trend_agent',
              action: SignalAction.sell,
              confidence: 0.61,
              weight: 1.0,
              reasoning: 'Perda de suporte intraday em 220.0.',
            ),
            AgentVote(
              agentName: 'mean_reversion_agent',
              action: SignalAction.buy,
              confidence: 0.58,
              weight: 0.8,
              reasoning: 'RSI 36 próximo de sobrevenda.',
            ),
            AgentVote(
              agentName: 'breakout_agent',
              action: SignalAction.hold,
              confidence: 0.50,
              weight: 1.0,
              reasoning: 'Sem confirmação de volume vendedor.',
            ),
            AgentVote(
              agentName: 'llm_agent',
              action: SignalAction.sell,
              confidence: 0.56,
              weight: 0.9,
              reasoning: 'Consolidação lateral com leve viés baixista.',
            ),
          ],
        ),
      ]);

    _profitHistory.clear();
    var equityCursor = _initialCapital;
    for (var i = 29; i >= 0; i--) {
      final ts = now.subtract(Duration(hours: i));
      final drift = i == 0 ? 0.0 : ((_rng.nextDouble() - 0.42) * 320.0);
      equityCursor = i == 0
          ? _computeTotalEquity()
          : (equityCursor + drift).clamp(97500.0, 108000.0);
      final pnl = equityCursor - _initialCapital;
      _maxEquitySeen = max(_maxEquitySeen, equityCursor);
      final dd = ((_maxEquitySeen - equityCursor) / _maxEquitySeen) * 100.0;
      _maxDrawdownPct = max(_maxDrawdownPct, dd);
      _profitHistory.add(
        ProfitPoint(
          timestamp: ts,
          equity: equityCursor,
          cash: _cashBalance,
          positionsValue: equityCursor - _cashBalance,
          realizedPnl: _realizedPnl,
          unrealizedPnl: pnl - _realizedPnl,
          totalPnl: pnl,
          totalPnlPct: (pnl / _initialCapital) * 100.0,
          drawdownPct: dd,
        ),
      );
    }

    _seedBrokers();
  }

  void _seedBrokers() {
    _brokers
      ..clear()
      ..addAll(const [
        BrokerInfo(
          provider: 'toro',
          displayName: 'Toro',
          modes: [BrokerMode.toroDemo, BrokerMode.toroLive],
          supportedMarkets: [MarketType.b3Stock],
          requiresPassphrase: false,
          notes:
              'Toro Investimentos (B3 Brasil) via Bridge MetaTrader 5 gratuito com corretagem zero.',
        ),
        BrokerInfo(
          provider: 'b3_mt5',
          displayName: 'Clear/Rico/XP (MT5)',
          modes: [BrokerMode.b3Mt5Demo, BrokerMode.b3Mt5Live],
          supportedMarkets: [MarketType.b3Stock],
          requiresPassphrase: false,
          notes:
              'Clear, Rico, XP ou Genial na B3 via Bridge MetaTrader 5 gratuito.',
        ),
        BrokerInfo(
          provider: 'mercadobitcoin',
          displayName: 'Mercado Bitcoin',
          modes: [BrokerMode.mercadobitcoinLive],
          supportedMarkets: [MarketType.crypto],
          baseUrlLive: 'https://api.mercadobitcoin.net/api/v4',
          requiresPassphrase: false,
          notes:
              'Exchange brasileira (API v4): opera pares em BRL via Login/Password API v4.',
        ),
        BrokerInfo(
          provider: 'foxbit',
          displayName: 'Foxbit',
          modes: [BrokerMode.foxbitLive],
          supportedMarkets: [MarketType.crypto],
          baseUrlLive: 'https://api.foxbit.com.br/rest/v3',
          requiresPassphrase: false,
          notes:
              'Exchange brasileira (API v3): opera pares em BRL via API Key e Secret.',
        ),
        BrokerInfo(
          provider: 'binance',
          displayName: 'Binance',
          modes: [BrokerMode.binanceTestnet, BrokerMode.binanceLive],
          supportedMarkets: [MarketType.crypto],
          configuredTestnet: true,
          maskedApiKeyTestnet: 'demo****8891',
          baseUrlTestnet: 'https://testnet.binance.vision',
          baseUrlLive: 'https://api.binance.com',
          requiresPassphrase: false,
          notes:
              'Spot Testnet, Global ou Binance.US (informe URL Base https://api.binance.us se necessário).',
        ),
        BrokerInfo(
          provider: 'okx',
          displayName: 'OKX',
          modes: [BrokerMode.okxDemo, BrokerMode.okxLive],
          supportedMarkets: [MarketType.crypto],
          baseUrlTestnet: 'https://www.okx.com',
          baseUrlLive: 'https://www.okx.com',
          requiresPassphrase: true,
          notes:
              'OKX V5 Spot exige API Key, Secret e Passphrase (x-simulated-trading no Demo).',
        ),
        BrokerInfo(
          provider: 'bybit',
          displayName: 'Bybit',
          modes: [BrokerMode.bybitTestnet, BrokerMode.bybitLive],
          supportedMarkets: [MarketType.crypto],
          baseUrlTestnet: 'https://api-testnet.bybit.com',
          baseUrlLive: 'https://api.bybit.com',
          requiresPassphrase: false,
          notes: 'Bybit V5 Unified Spot (Testnet e Live).',
        ),
        BrokerInfo(
          provider: 'kraken',
          displayName: 'Kraken',
          modes: [BrokerMode.krakenLive],
          supportedMarkets: [MarketType.crypto],
          baseUrlLive: 'https://api.kraken.com',
          requiresPassphrase: false,
          notes: 'Kraken Spot opera apenas em modo Live (sem Testnet oficial).',
        ),
      ]);
  }

  double _computePositionsValue() =>
      _positions.fold<double>(0.0, (s, p) => s + p.marketValue);

  double _computeUnrealizedPnl() =>
      _positions.fold<double>(0.0, (s, p) => s + p.unrealizedPnl);

  double _computeTotalEquity() => _cashBalance + _computePositionsValue();

  void _stepQuotes() {
    final now = DateTime.now().toUtc();
    for (final symbol in _quotes.keys.toList()) {
      final old = _quotes[symbol]!;
      final deltaPct = (_rng.nextDouble() - 0.49) * 0.004; // +-0.2%
      final newPrice = max(0.01, old.price * (1.0 + deltaPct));
      final spread = newPrice * 0.0004;
      _quotes[symbol] = Quote(
        symbol: old.symbol,
        market: old.market,
        price: double.parse(newPrice.toStringAsFixed(2)),
        bid: double.parse((newPrice - spread).toStringAsFixed(2)),
        ask: double.parse((newPrice + spread).toStringAsFixed(2)),
        change24hPct:
            double.parse((old.change24hPct + deltaPct * 100).toStringAsFixed(2)),
        volume24h: old.volume24h * (1 + _rng.nextDouble() * 0.01),
        timestamp: now,
        source: 'demo_sim',
      );
    }

    for (var i = 0; i < _positions.length; i++) {
      final p = _positions[i];
      final q = _quotes[p.symbol];
      if (q == null) continue;
      final current = q.price;
      final mv = p.quantity * current;
      final uPnl = (current - p.avgEntryPrice) * p.quantity;
      final uPnlPct = ((current - p.avgEntryPrice) / p.avgEntryPrice) * 100.0;
      _positions[i] = Position(
        symbol: p.symbol,
        market: p.market,
        side: p.side,
        quantity: p.quantity,
        avgEntryPrice: p.avgEntryPrice,
        currentPrice: current,
        marketValue: mv,
        costBasis: p.costBasis,
        unrealizedPnl: uPnl,
        unrealizedPnlPct: uPnlPct,
        stopLoss: p.stopLoss,
        takeProfit: p.takeProfit,
        broker: _config.broker,
        openedAt: p.openedAt,
        updatedAt: now,
      );
    }
  }

  DashboardSummary getDashboard() {
    _stepQuotes();
    final now = DateTime.now().toUtc();
    final totalEquity = _computeTotalEquity();
    final totalPnl = totalEquity - _initialCapital;
    final closedTrades = _trades.where((t) => t.realizedPnl != null).toList();
    final wins = closedTrades.where((t) => (t.realizedPnl ?? 0) > 0).length;
    final winRate = closedTrades.isEmpty ? 0.65 : wins / closedTrades.length;

    return DashboardSummary(
      botRunning: _botRunning,
      killSwitchActive: _killSwitchActive,
      broker: _config.broker,
      liveTradingEnabled: _config.liveTradingEnabled,
      initialCapital: _initialCapital,
      cashBalance: _cashBalance,
      positionsValue: _computePositionsValue(),
      totalEquity: totalEquity,
      realizedPnl: _realizedPnl,
      unrealizedPnl: _computeUnrealizedPnl(),
      totalPnl: totalPnl,
      totalPnlPct: (totalPnl / _initialCapital) * 100.0,
      dailyPnl: totalPnl * 0.42,
      dailyPnlPct: ((totalPnl * 0.42) / _initialCapital) * 100.0,
      maxDrawdownPct: _maxDrawdownPct,
      winRate: winRate,
      totalTrades: _trades.length,
      openPositionsCount: _positions.length,
      lastTickAt: _lastTickAt,
      positions: List.unmodifiable(_positions),
      recentSignals: List.unmodifiable(_signals.take(12)),
      recentTrades: List.unmodifiable(_trades.take(12)),
      quotes: _quotes.values.toList(),
      updatedAt: now,
    );
  }

  List<ProfitPoint> getProfitHistory() => List.unmodifiable(_profitHistory);

  List<TradeRecord> getTrades() => List.unmodifiable(_trades);

  List<Quote> getQuotes() {
    _stepQuotes();
    return _quotes.values.toList();
  }

  BotConfig getConfig() => _config;

  BotConfig updateConfig(BotConfig next) {
    _config = next;
    return _config;
  }

  List<Candle> getCandles({
    required String symbol,
    required MarketType market,
    String timeframe = '15m',
    int limit = 80,
  }) {
    final basePrice = _quotes[symbol]?.price ?? 100.0;
    final now = DateTime.now().toUtc();
    final candles = <Candle>[];
    var cursor = basePrice * 0.96;
    final stepMinutes = switch (timeframe) {
      '1m' => 1,
      '5m' => 5,
      '15m' => 15,
      '1h' => 60,
      '4h' => 240,
      '1d' => 1440,
      _ => 15,
    };

    final localRng = Random(symbol.hashCode ^ timeframe.hashCode);
    for (var i = limit - 1; i >= 0; i--) {
      final ts = now.subtract(Duration(minutes: i * stepMinutes));
      final pctMove = (localRng.nextDouble() - 0.48) * 0.015;
      final open = cursor;
      final close =
          i == 0 ? basePrice : max(0.01, open * (1.0 + pctMove));
      final high = max(open, close) * (1.0 + localRng.nextDouble() * 0.006);
      final low = min(open, close) * (1.0 - localRng.nextDouble() * 0.006);
      final volume = (localRng.nextDouble() * 800 + 120);
      candles.add(
        Candle(
          symbol: symbol,
          market: market,
          timeframe: timeframe,
          timestamp: ts,
          open: double.parse(open.toStringAsFixed(2)),
          high: double.parse(high.toStringAsFixed(2)),
          low: double.parse(low.toStringAsFixed(2)),
          close: double.parse(close.toStringAsFixed(2)),
          volume: double.parse(volume.toStringAsFixed(1)),
        ),
      );
      cursor = close;
    }
    return candles;
  }

  BotStatusResponse startBot() {
    if (_killSwitchActive) {
      throw StateError('Kill Switch ativo! Desative-o antes de iniciar o bot.');
    }
    _botRunning = true;
    return BotStatusResponse(
      running: true,
      killSwitchActive: _killSwitchActive,
      broker: _config.broker,
      tickCount: _tickCount,
      lastTickAt: _lastTickAt,
      message: 'Bot iniciado (Modo Demo Offline)',
      timestamp: DateTime.now().toUtc(),
    );
  }

  BotStatusResponse stopBot() {
    _botRunning = false;
    return BotStatusResponse(
      running: false,
      killSwitchActive: _killSwitchActive,
      broker: _config.broker,
      tickCount: _tickCount,
      lastTickAt: _lastTickAt,
      message: 'Bot pausado (Modo Demo Offline)',
      timestamp: DateTime.now().toUtc(),
    );
  }

  TickResponse runTick() {
    if (_killSwitchActive) {
      throw StateError('Kill Switch ativo! Operações bloqueadas.');
    }
    _stepQuotes();
    final now = DateTime.now().toUtc();
    _tickCount++;
    _lastTickAt = now;

    final watchlistSymbols =
        _config.watchlist.where((w) => w.enabled).map((w) => w.symbol).toList();
    final targetSym = watchlistSymbols.isNotEmpty
        ? watchlistSymbols[_tickCount % watchlistSymbols.length]
        : 'ETH/USDT';
    final quote = _quotes[targetSym] ?? _quotes.values.first;
    final bullish = _rng.nextDouble() > 0.38;
    final action = bullish ? SignalAction.buy : SignalAction.hold;
    final confidence =
        bullish ? 0.68 + _rng.nextDouble() * 0.22 : 0.48 + _rng.nextDouble() * 0.1;
    final approved =
        bullish && confidence >= _config.risk.minSignalConfidence;

    final newSignal = ConsensusSignal(
      id: 'sig_demo_$_tickCount',
      symbol: quote.symbol,
      market: quote.market,
      action: action,
      confidence: double.parse(confidence.toStringAsFixed(2)),
      priceAtSignal: quote.price,
      riskApproved: approved,
      riskRejectionReason: approved
          ? null
          : 'Aguardando confirmação acima de ${(_config.risk.minSignalConfidence * 100).toStringAsFixed(0)}%',
      executed: false,
      reasoningSummary: approved
          ? 'Ciclo #$_tickCount: consenso ${action.labelPt} aprovado pelo RiskGuardian.'
          : 'Ciclo #$_tickCount: mercado neutro ou abaixo do limiar de risco.',
      createdAt: now,
      votes: [
        AgentVote(
          agentName: 'trend_agent',
          action: bullish ? SignalAction.buy : SignalAction.hold,
          confidence: double.parse((confidence + 0.04).clamp(0.0, 0.99).toStringAsFixed(2)),
          reasoning: bullish ? 'Médias móveis em alinhamento de alta.' : 'Tendência lateral.',
        ),
        AgentVote(
          agentName: 'mean_reversion_agent',
          action: SignalAction.hold,
          confidence: 0.55,
          reasoning: 'RSI em zona neutra.',
        ),
        AgentVote(
          agentName: 'breakout_agent',
          action: bullish ? SignalAction.buy : SignalAction.hold,
          confidence: double.parse(confidence.toStringAsFixed(2)),
          reasoning: bullish ? 'Pressão compradora acima da resistência.' : 'Sem rompimento.',
        ),
        AgentVote(
          agentName: 'llm_agent',
          action: bullish ? SignalAction.buy : SignalAction.hold,
          confidence: double.parse((confidence - 0.02).clamp(0.0, 0.99).toStringAsFixed(2)),
          reasoning: 'Contexto macro e fluxo consistentes.',
        ),
      ],
    );
    _signals.insert(0, newSignal);

    final eq = _computeTotalEquity();
    final pnl = eq - _initialCapital;
    _maxEquitySeen = max(_maxEquitySeen, eq);
    final dd = ((_maxEquitySeen - eq) / _maxEquitySeen) * 100.0;
    _maxDrawdownPct = max(_maxDrawdownPct, dd);
    _profitHistory.add(
      ProfitPoint(
        timestamp: now,
        equity: eq,
        cash: _cashBalance,
        positionsValue: _computePositionsValue(),
        realizedPnl: _realizedPnl,
        unrealizedPnl: _computeUnrealizedPnl(),
        totalPnl: pnl,
        totalPnlPct: (pnl / _initialCapital) * 100.0,
        drawdownPct: dd,
      ),
    );

    return TickResponse(
      tickAt: now,
      quotesUpdated: _quotes.length,
      signalsGenerated: 1,
      tradesExecuted: 0,
      signals: [newSignal],
      message: 'Ciclo #$_tickCount concluído (Demo Offline)',
    );
  }

  ManualOrderResponse placeManualOrder(ManualOrderRequest req) {
    if (_killSwitchActive) {
      throw StateError('Kill Switch ativo! Ordem manual bloqueada.');
    }
    _stepQuotes();
    final now = DateTime.now().toUtc();
    final quote = _quotes[req.symbol];
    final price = quote?.price ?? 100.0;
    final qty = req.quantity ?? ((req.notionalUsd ?? 1000.0) / price);
    final notional = qty * price;
    final fee = notional * 0.001;
    final slippage = notional * 0.0005;

    if (req.side == OrderSide.buy) {
      if (notional + fee > _cashBalance) {
        throw StateError('Saldo livre insuficiente para esta ordem.');
      }
      _cashBalance -= (notional + fee);

      final existingIdx =
          _positions.indexWhere((p) => p.symbol == req.symbol);
      Position updatedPos;
      if (existingIdx >= 0) {
        final old = _positions[existingIdx];
        final totalQty = old.quantity + qty;
        final totalCost = old.costBasis + notional + fee;
        final avgEntry = totalCost / totalQty;
        updatedPos = Position(
          symbol: req.symbol,
          market: req.market,
          side: OrderSide.buy,
          quantity: totalQty,
          avgEntryPrice: avgEntry,
          currentPrice: price,
          marketValue: totalQty * price,
          costBasis: totalCost,
          unrealizedPnl: (price - avgEntry) * totalQty,
          unrealizedPnlPct: ((price - avgEntry) / avgEntry) * 100.0,
          stopLoss: price * (1.0 - (req.stopLossPct ?? _config.risk.stopLossPct)),
          takeProfit:
              price * (1.0 + (req.takeProfitPct ?? _config.risk.takeProfitPct)),
          broker: _config.broker,
          openedAt: old.openedAt,
          updatedAt: now,
        );
        _positions[existingIdx] = updatedPos;
      } else {
        updatedPos = Position(
          symbol: req.symbol,
          market: req.market,
          side: OrderSide.buy,
          quantity: qty,
          avgEntryPrice: price,
          currentPrice: price,
          marketValue: notional,
          costBasis: notional + fee,
          unrealizedPnl: -fee,
          unrealizedPnlPct: (-fee / (notional + fee)) * 100.0,
          stopLoss: price * (1.0 - (req.stopLossPct ?? _config.risk.stopLossPct)),
          takeProfit:
              price * (1.0 + (req.takeProfitPct ?? _config.risk.takeProfitPct)),
          broker: _config.broker,
          openedAt: now,
          updatedAt: now,
        );
        _positions.add(updatedPos);
      }

      final trade = TradeRecord(
        id: 'trd_demo_${now.millisecondsSinceEpoch}',
        symbol: req.symbol,
        market: req.market,
        side: OrderSide.buy,
        quantity: qty,
        price: price,
        notional: notional,
        fee: fee,
        slippage: slippage,
        broker: _config.broker,
        orderId: 'ord_demo_${now.millisecondsSinceEpoch}',
        isManual: true,
        reasoning: req.reason,
        executedAt: now,
      );
      _trades.insert(0, trade);
      return ManualOrderResponse(
        accepted: true,
        trade: trade,
        position: updatedPos,
        message: 'Ordem manual de COMPRA executada para ${req.symbol}',
      );
    } else {
      final existingIdx =
          _positions.indexWhere((p) => p.symbol == req.symbol);
      double realized = 0.0;
      if (existingIdx >= 0) {
        final pos = _positions[existingIdx];
        final sellQty = min(qty, pos.quantity);
        final sellNotional = sellQty * price;
        final sellFee = sellNotional * 0.001;
        realized = (price - pos.avgEntryPrice) * sellQty - sellFee;
        _realizedPnl += realized;
        _cashBalance += (sellNotional - sellFee);

        if (sellQty >= pos.quantity - 1e-9) {
          _positions.removeAt(existingIdx);
        } else {
          final remQty = pos.quantity - sellQty;
          _positions[existingIdx] = Position(
            symbol: pos.symbol,
            market: pos.market,
            side: pos.side,
            quantity: remQty,
            avgEntryPrice: pos.avgEntryPrice,
            currentPrice: price,
            marketValue: remQty * price,
            costBasis: remQty * pos.avgEntryPrice,
            unrealizedPnl: (price - pos.avgEntryPrice) * remQty,
            unrealizedPnlPct:
                ((price - pos.avgEntryPrice) / pos.avgEntryPrice) * 100.0,
            stopLoss: pos.stopLoss,
            takeProfit: pos.takeProfit,
            broker: pos.broker,
            openedAt: pos.openedAt,
            updatedAt: now,
          );
        }
      } else {
        throw StateError('Sem posição aberta em ${req.symbol} para vender.');
      }

      final trade = TradeRecord(
        id: 'trd_demo_${now.millisecondsSinceEpoch}',
        symbol: req.symbol,
        market: req.market,
        side: OrderSide.sell,
        quantity: qty,
        price: price,
        notional: notional,
        fee: fee,
        slippage: slippage,
        realizedPnl: realized,
        broker: _config.broker,
        orderId: 'ord_demo_${now.millisecondsSinceEpoch}',
        isManual: true,
        reasoning: req.reason,
        executedAt: now,
      );
      _trades.insert(0, trade);
      return ManualOrderResponse(
        accepted: true,
        trade: trade,
        message: 'Ordem manual de VENDA executada para ${req.symbol}',
      );
    }
  }

  ClosePositionResponse closePosition(String symbol) {
    final idx = _positions.indexWhere((p) => p.symbol == symbol);
    if (idx < 0) {
      throw StateError('Posição não encontrada para $symbol');
    }
    final pos = _positions.removeAt(idx);
    final now = DateTime.now().toUtc();
    final price = _quotes[symbol]?.price ?? pos.currentPrice;
    final notional = pos.quantity * price;
    final fee = notional * 0.001;
    final slippage = notional * 0.0005;
    final realized = (price - pos.avgEntryPrice) * pos.quantity - fee;
    _realizedPnl += realized;
    _cashBalance += (notional - fee);

    final trade = TradeRecord(
      id: 'trd_demo_close_${now.millisecondsSinceEpoch}',
      symbol: pos.symbol,
      market: pos.market,
      side: OrderSide.sell,
      quantity: pos.quantity,
      price: price,
      notional: notional,
      fee: fee,
      slippage: slippage,
      realizedPnl: realized,
      broker: _config.broker,
      orderId: 'ord_demo_close_${now.millisecondsSinceEpoch}',
      isManual: true,
      reasoning: 'Fechamento manual da posição',
      executedAt: now,
    );
    _trades.insert(0, trade);

    return ClosePositionResponse(
      symbol: symbol,
      closed: true,
      trade: trade,
      message: 'Posição $symbol encerrada com sucesso',
    );
  }

  KillSwitchResponse triggerKillSwitch({
    bool activate = true,
    bool closeAllPositions = true,
  }) {
    _killSwitchActive = activate;
    final closed = <String>[];
    if (activate) {
      _botRunning = false;
      if (closeAllPositions) {
        final symbols = _positions.map((p) => p.symbol).toList();
        for (final sym in symbols) {
          closePosition(sym);
          closed.add(sym);
        }
      }
    }
    return KillSwitchResponse(
      running: _botRunning,
      killSwitchActive: _killSwitchActive,
      broker: _config.broker,
      tickCount: _tickCount,
      lastTickAt: _lastTickAt,
      message: activate
          ? 'KILL SWITCH ATIVADO: ${closed.length} posições encerradas'
          : 'Kill Switch desativado. Bot permanece parado.',
      timestamp: DateTime.now().toUtc(),
      closedSymbols: closed,
    );
  }

  ResetPaperResponse resetPaper({double? initialCapital}) {
    if (_botRunning) {
      throw StateError('Pare o bot antes de resetar a carteira Paper.');
    }
    _seedInitialState();
    if (initialCapital != null && initialCapital > 0) {
      _initialCapital = initialCapital;
      _cashBalance = initialCapital;
      _positions.clear();
      _trades.clear();
      _realizedPnl = 0.0;
    }
    return ResetPaperResponse(
      reset: true,
      initialCapital: _initialCapital,
      cashBalance: _cashBalance,
      message: 'Carteira Paper resetada com sucesso',
      timestamp: DateTime.now().toUtc(),
    );
  }

  BacktestResult runBacktest(BacktestRequest req) {
    final now = DateTime.now().toUtc();
    final start = now.subtract(Duration(days: req.lookbackDays));
    final rng = Random(
      req.symbol.hashCode ^ req.timeframe.hashCode ^ req.lookbackDays,
    );

    final steps = min(120, max(24, req.lookbackDays));
    var equity = req.initialCapital;
    var peak = equity;
    var maxDd = 0.0;
    final curve = <ProfitPoint>[];
    final trades = <TradeRecord>[];

    var wins = 0;
    var grossWin = 0.0;
    var grossLoss = 0.0;

    for (var i = 0; i <= steps; i++) {
      final ts = start.add(
        Duration(
          hours: ((req.lookbackDays * 24) * i ~/ steps),
        ),
      );
      if (i > 0) {
        final ret = (rng.nextDouble() - 0.44) * 0.018;
        final pnl = equity * ret;
        equity += pnl;
        if (i % 6 == 0) {
          final isWin = pnl >= 0;
          if (isWin) {
            wins++;
            grossWin += pnl.abs();
          } else {
            grossLoss += pnl.abs();
          }
          final notional = equity * 0.14;
          final price = (_quotes[req.symbol]?.price ?? 100.0) *
              (0.92 + rng.nextDouble() * 0.16);
          trades.add(
            TradeRecord(
              id: 'bt_trd_$i',
              symbol: req.symbol,
              market: req.market,
              side: isWin ? OrderSide.sell : OrderSide.buy,
              quantity: notional / price,
              price: double.parse(price.toStringAsFixed(2)),
              notional: double.parse(notional.toStringAsFixed(2)),
              fee: double.parse((notional * req.feeRate).toStringAsFixed(2)),
              slippage: double.parse(
                  (notional * req.slippageRate).toStringAsFixed(2)),
              realizedPnl: double.parse(pnl.toStringAsFixed(2)),
              broker: BrokerMode.paper,
              reasoning: 'Simulação Backtest Multi-Agente',
              executedAt: ts,
            ),
          );
        }
      }

      peak = max(peak, equity);
      final dd = peak > 0 ? ((peak - equity) / peak) * 100.0 : 0.0;
      maxDd = max(maxDd, dd);

      final totalPnl = equity - req.initialCapital;
      curve.add(
        ProfitPoint(
          timestamp: ts,
          equity: double.parse(equity.toStringAsFixed(2)),
          cash: double.parse((equity * 0.85).toStringAsFixed(2)),
          positionsValue: double.parse((equity * 0.15).toStringAsFixed(2)),
          realizedPnl: double.parse(totalPnl.toStringAsFixed(2)),
          unrealizedPnl: 0.0,
          totalPnl: double.parse(totalPnl.toStringAsFixed(2)),
          totalPnlPct: (totalPnl / req.initialCapital) * 100.0,
          drawdownPct: double.parse(dd.toStringAsFixed(2)),
        ),
      );
    }

    final totalReturnPct =
        ((equity - req.initialCapital) / req.initialCapital) * 100.0;
    final totalTrades = trades.length;
    final winRate = totalTrades == 0 ? 0.0 : wins / totalTrades;
    final profitFactor =
        grossLoss <= 0 ? (grossWin > 0 ? 2.5 : 1.0) : grossWin / grossLoss;
    final sharpe =
        double.parse((0.9 + (totalReturnPct / 12.0)).clamp(-1.5, 3.8).toStringAsFixed(2));

    return BacktestResult(
      symbol: req.symbol,
      market: req.market,
      timeframe: req.timeframe,
      startAt: start,
      endAt: now,
      initialCapital: req.initialCapital,
      finalEquity: double.parse(equity.toStringAsFixed(2)),
      totalReturnPct: double.parse(totalReturnPct.toStringAsFixed(2)),
      maxDrawdownPct: double.parse(maxDd.toStringAsFixed(2)),
      sharpeRatio: sharpe,
      winRate: double.parse(winRate.toStringAsFixed(3)),
      totalTrades: totalTrades,
      profitFactor: double.parse(profitFactor.toStringAsFixed(2)),
      equityCurve: curve,
      trades: trades.reversed.toList(),
    );
  }

  List<BrokerInfo> getBrokers() => List.unmodifiable(_brokers);

  String _maskKey(String key) {
    final trimmed = key.trim();
    if (trimmed.length <= 8) return '****';
    return '${trimmed.substring(0, 4)}****${trimmed.substring(trimmed.length - 4)}';
  }

  BrokerInfo saveBrokerCredentials(
    String provider,
    BrokerCredentialsInput input,
  ) {
    final idx = _brokers.indexWhere((b) => b.provider == provider);
    if (idx < 0) {
      throw StateError('Corretora desconhecida: $provider');
    }
    final current = _brokers[idx];
    final effectiveTestnet = current.supportsTestnet ? input.isTestnet : false;
    final masked = _maskKey(input.apiKey);
    final customUrl =
        input.baseUrl != null && input.baseUrl!.trim().isNotEmpty
            ? input.baseUrl!.trim()
            : null;

    final updated = effectiveTestnet
        ? current.copyWith(
            configuredTestnet: true,
            maskedApiKeyTestnet: masked,
            baseUrlTestnet: customUrl ?? current.baseUrlTestnet,
          )
        : current.copyWith(
            configuredLive: true,
            maskedApiKeyLive: masked,
            baseUrlLive: customUrl ?? current.baseUrlLive,
          );
    _brokers[idx] = updated;
    return updated;
  }

  BrokerInfo deleteBrokerCredentials(
    String provider, {
    bool isTestnet = true,
  }) {
    final idx = _brokers.indexWhere((b) => b.provider == provider);
    if (idx < 0) {
      throw StateError('Corretora desconhecida: $provider');
    }
    final current = _brokers[idx];
    final effectiveTestnet = current.supportsTestnet ? isTestnet : false;
    final updated = effectiveTestnet
        ? current.copyWith(
            configuredTestnet: false,
            clearMaskedApiKeyTestnet: true,
          )
        : current.copyWith(
            configuredLive: false,
            clearMaskedApiKeyLive: true,
          );
    _brokers[idx] = updated;
    return updated;
  }

  BrokerTestResponse testBrokerConnection(String provider, BrokerMode mode) {
    final idx = _brokers.indexWhere((b) => b.provider == provider);
    if (idx < 0) {
      throw StateError('Corretora desconhecida: $provider');
    }
    final info = _brokers[idx];
    final isConfigured =
        mode.isLive ? info.configuredLive : info.configuredTestnet;
    final latency = 28.0 + _rng.nextDouble() * 45.0;

    if (!isConfigured) {
      return BrokerTestResponse(
        provider: provider,
        mode: mode,
        reachable: true,
        authenticated: false,
        latencyMs: double.parse(latency.toStringAsFixed(1)),
        balanceSummary: const {},
        geoRestricted: false,
        message:
            'Endpoint público ${info.displayName} acessível, mas sem credenciais salvas para ${mode.labelPt} (Demo Offline).',
      );
    }

    final balances = switch (provider) {
      'toro' || 'b3_mt5' => const {'BRL': 50000.0},
      'mercadobitcoin' || 'foxbit' => const {'BRL': 15000.0, 'BTC': 0.05},
      _ => const {'USDT': 10000.0, 'BTC': 0.12, 'ETH': 1.5},
    };

    return BrokerTestResponse(
      provider: provider,
      mode: mode,
      reachable: true,
      authenticated: true,
      latencyMs: double.parse(latency.toStringAsFixed(1)),
      balanceSummary: balances,
      geoRestricted: false,
      message:
          '${info.displayName} (${mode.labelPt}) conectada e autenticada com sucesso (Demo Offline).',
    );
  }
}
