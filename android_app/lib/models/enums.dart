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
  paper('paper', 'PAPER', 'Simulador Paper'),
  binanceTestnet('binance_testnet', 'TESTNET', 'Binance Testnet'),
  binanceLive('binance_live', 'LIVE', 'Binance Live (Real)'),
  alpacaPaper('alpaca_paper', 'PAPER', 'Alpaca Paper'),
  alpacaLive('alpaca_live', 'LIVE', 'Alpaca Live (Real)');

  const BrokerMode(this.apiValue, this.shortBadge, this.labelPt);

  final String apiValue;
  final String shortBadge;
  final String labelPt;

  bool get isLive =>
      this == BrokerMode.binanceLive || this == BrokerMode.alpacaLive;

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
