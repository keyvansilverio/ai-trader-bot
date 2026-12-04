import 'enums.dart';

class Candle {
  const Candle({
    required this.symbol,
    required this.market,
    required this.timeframe,
    required this.timestamp,
    required this.open,
    required this.high,
    required this.low,
    required this.close,
    required this.volume,
  });

  final String symbol;
  final MarketType market;
  final String timeframe;
  final DateTime timestamp;
  final double open;
  final double high;
  final double low;
  final double close;
  final double volume;

  factory Candle.fromJson(Map<String, dynamic> json) {
    return Candle(
      symbol: json['symbol']?.toString() ?? '',
      market: MarketType.fromApi(json['market']?.toString()),
      timeframe: json['timeframe']?.toString() ?? '15m',
      timestamp: parseDateTime(json['timestamp']),
      open: parseDouble(json['open']),
      high: parseDouble(json['high']),
      low: parseDouble(json['low']),
      close: parseDouble(json['close']),
      volume: parseDouble(json['volume']),
    );
  }

  Map<String, dynamic> toJson() => {
        'symbol': symbol,
        'market': market.apiValue,
        'timeframe': timeframe,
        'timestamp': timestamp.toIso8601String(),
        'open': open,
        'high': high,
        'low': low,
        'close': close,
        'volume': volume,
      };
}

class Quote {
  const Quote({
    required this.symbol,
    required this.market,
    required this.price,
    this.bid,
    this.ask,
    this.change24hPct = 0.0,
    this.volume24h = 0.0,
    required this.timestamp,
    this.source = 'market',
  });

  final String symbol;
  final MarketType market;
  final double price;
  final double? bid;
  final double? ask;
  final double change24hPct;
  final double volume24h;
  final DateTime timestamp;
  final String source;

  factory Quote.fromJson(Map<String, dynamic> json) {
    return Quote(
      symbol: json['symbol']?.toString() ?? '',
      market: MarketType.fromApi(json['market']?.toString()),
      price: parseDouble(json['price']),
      bid: parseNullableDouble(json['bid']),
      ask: parseNullableDouble(json['ask']),
      change24hPct: parseDouble(json['change_24h_pct']),
      volume24h: parseDouble(json['volume_24h']),
      timestamp: parseDateTime(json['timestamp']),
      source: json['source']?.toString() ?? 'market',
    );
  }

  Map<String, dynamic> toJson() => {
        'symbol': symbol,
        'market': market.apiValue,
        'price': price,
        'bid': bid,
        'ask': ask,
        'change_24h_pct': change24hPct,
        'volume_24h': volume24h,
        'timestamp': timestamp.toIso8601String(),
        'source': source,
      };
}

class ProfitPoint {
  const ProfitPoint({
    required this.timestamp,
    required this.equity,
    required this.cash,
    required this.positionsValue,
    required this.realizedPnl,
    required this.unrealizedPnl,
    required this.totalPnl,
    required this.totalPnlPct,
    this.drawdownPct = 0.0,
  });

  final DateTime timestamp;
  final double equity;
  final double cash;
  final double positionsValue;
  final double realizedPnl;
  final double unrealizedPnl;
  final double totalPnl;
  final double totalPnlPct;
  final double drawdownPct;

  factory ProfitPoint.fromJson(Map<String, dynamic> json) {
    return ProfitPoint(
      timestamp: parseDateTime(json['timestamp']),
      equity: parseDouble(json['equity']),
      cash: parseDouble(json['cash']),
      positionsValue: parseDouble(json['positions_value']),
      realizedPnl: parseDouble(json['realized_pnl']),
      unrealizedPnl: parseDouble(json['unrealized_pnl']),
      totalPnl: parseDouble(json['total_pnl']),
      totalPnlPct: parseDouble(json['total_pnl_pct']),
      drawdownPct: parseDouble(json['drawdown_pct']),
    );
  }

  Map<String, dynamic> toJson() => {
        'timestamp': timestamp.toIso8601String(),
        'equity': equity,
        'cash': cash,
        'positions_value': positionsValue,
        'realized_pnl': realizedPnl,
        'unrealized_pnl': unrealizedPnl,
        'total_pnl': totalPnl,
        'total_pnl_pct': totalPnlPct,
        'drawdown_pct': drawdownPct,
      };
}
