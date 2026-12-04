enum MarketType {
  crypto('crypto', 'Cripto'),
  usStock('us_stock', 'Ações EUA');

  const MarketType(this.apiValue, this.labelPt);

  final String apiValue;
  final String labelPt;

  static MarketType fromApi(String? value) {
    return MarketType.values.firstWhere(
      (e) => e.apiValue == value,
      orElse: () => MarketType.crypto,
    );
  }
}

enum OrderSide {
  buy('buy', 'COMPRA'),
  sell('sell', 'VENDA');

  const OrderSide(this.apiValue, this.labelPt);

  final String apiValue;
  final String labelPt;

  static OrderSide fromApi(String? value) {
    return OrderSide.values.firstWhere(
      (e) => e.apiValue == value,
      orElse: () => OrderSide.buy,
    );
  }
}

enum SignalAction {
  buy('buy', 'COMPRA'),
  sell('sell', 'VENDA'),
  hold('hold', 'MANTER');

  const SignalAction(this.apiValue, this.labelPt);

  final String apiValue;
  final String labelPt;

  static SignalAction fromApi(String? value) {
    return SignalAction.values.firstWhere(
      (e) => e.apiValue == value,
      orElse: () => SignalAction.hold,
    );
  }
}

enum BrokerMode {
  paper('paper', 'PAPER', 'Paper'),
  binanceTestnet('binance_testnet', 'BINANCE TESTNET', 'Binance Testnet'),
  binanceLive('binance_live', 'BINANCE LIVE', 'Binance Live'),
  bybitTestnet('bybit_testnet', 'BYBIT TESTNET', 'Bybit Testnet'),
  bybitLive('bybit_live', 'BYBIT LIVE', 'Bybit Live'),
  okxDemo('okx_demo', 'OKX DEMO', 'OKX Demo'),
  okxLive('okx_live', 'OKX LIVE', 'OKX Live'),
  krakenLive('kraken_live', 'KRAKEN LIVE', 'Kraken Live'),
  alpacaPaper('alpaca_paper', 'ALPACA PAPER', 'Alpaca Paper'),
  alpacaLive('alpaca_live', 'ALPACA LIVE', 'Alpaca Live');

  const BrokerMode(this.apiValue, this.shortBadge, this.labelPt);

  final String apiValue;
  final String shortBadge;
  final String labelPt;

  bool get isLive =>
      this == BrokerMode.binanceLive ||
      this == BrokerMode.bybitLive ||
      this == BrokerMode.okxLive ||
      this == BrokerMode.krakenLive ||
      this == BrokerMode.alpacaLive;

  bool get isTestnetOrDemo =>
      this == BrokerMode.binanceTestnet ||
      this == BrokerMode.bybitTestnet ||
      this == BrokerMode.okxDemo ||
      this == BrokerMode.alpacaPaper;

  static BrokerMode fromApi(String? value) {
    return BrokerMode.values.firstWhere(
      (e) => e.apiValue == value,
      orElse: () => BrokerMode.paper,
    );
  }
}

double parseDouble(dynamic value, [double fallback = 0.0]) {
  if (value == null) return fallback;
  if (value is num) return value.toDouble();
  return double.tryParse(value.toString()) ?? fallback;
}

double? parseNullableDouble(dynamic value) {
  if (value == null) return null;
  if (value is num) return value.toDouble();
  return double.tryParse(value.toString());
}

int parseInt(dynamic value, [int fallback = 0]) {
  if (value == null) return fallback;
  if (value is int) return value;
  if (value is num) return value.toInt();
  return int.tryParse(value.toString()) ?? fallback;
}

DateTime parseDateTime(dynamic value) {
  if (value is DateTime) return value.toUtc();
  if (value is String && value.isNotEmpty) {
    return DateTime.tryParse(value)?.toUtc() ?? DateTime.now().toUtc();
  }
  return DateTime.now().toUtc();
}

DateTime? parseNullableDateTime(dynamic value) {
  if (value == null) return null;
  if (value is DateTime) return value.toUtc();
  if (value is String && value.isNotEmpty) {
    return DateTime.tryParse(value)?.toUtc();
  }
  return null;
}
