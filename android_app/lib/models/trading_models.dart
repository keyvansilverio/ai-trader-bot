import 'enums.dart';

class Position {
  const Position({
    required this.symbol,
    required this.market,
    this.side = OrderSide.buy,
    required this.quantity,
    required this.avgEntryPrice,
    required this.currentPrice,
    required this.marketValue,
    required this.costBasis,
    required this.unrealizedPnl,
    required this.unrealizedPnlPct,
    this.stopLoss,
    this.takeProfit,
    this.broker = BrokerMode.paper,
    required this.openedAt,
    required this.updatedAt,
  });

  final String symbol;
  final MarketType market;
  final OrderSide side;
  final double quantity;
  final double avgEntryPrice;
  final double currentPrice;
  final double marketValue;
  final double costBasis;
  final double unrealizedPnl;
  final double unrealizedPnlPct;
  final double? stopLoss;
  final double? takeProfit;
  final BrokerMode broker;
  final DateTime openedAt;
  final DateTime updatedAt;

  factory Position.fromJson(Map<String, dynamic> json) {
    return Position(
      symbol: json['symbol']?.toString() ?? '',
      market: MarketType.fromApi(json['market']?.toString()),
      side: OrderSide.fromApi(json['side']?.toString()),
      quantity: parseDouble(json['quantity']),
      avgEntryPrice: parseDouble(json['avg_entry_price']),
      currentPrice: parseDouble(json['current_price']),
      marketValue: parseDouble(json['market_value']),
      costBasis: parseDouble(json['cost_basis']),
      unrealizedPnl: parseDouble(json['unrealized_pnl']),
      unrealizedPnlPct: parseDouble(json['unrealized_pnl_pct']),
      stopLoss: parseNullableDouble(json['stop_loss']),
      takeProfit: parseNullableDouble(json['take_profit']),
      broker: BrokerMode.fromApi(json['broker']?.toString()),
      openedAt: parseDateTime(json['opened_at']),
      updatedAt: parseDateTime(json['updated_at']),
    );
  }

  Map<String, dynamic> toJson() => {
        'symbol': symbol,
        'market': market.apiValue,
        'side': side.apiValue,
        'quantity': quantity,
        'avg_entry_price': avgEntryPrice,
        'current_price': currentPrice,
        'market_value': marketValue,
        'cost_basis': costBasis,
        'unrealized_pnl': unrealizedPnl,
        'unrealized_pnl_pct': unrealizedPnlPct,
        'stop_loss': stopLoss,
        'take_profit': takeProfit,
        'broker': broker.apiValue,
        'opened_at': openedAt.toIso8601String(),
        'updated_at': updatedAt.toIso8601String(),
      };
}

class TradeRecord {
  const TradeRecord({
    required this.id,
    required this.symbol,
    required this.market,
    required this.side,
    required this.quantity,
    required this.price,
    required this.notional,
    this.fee = 0.0,
    this.slippage = 0.0,
    this.realizedPnl,
    this.broker = BrokerMode.paper,
    this.orderId,
    this.signalId,
    this.isManual = false,
    this.reasoning = '',
    required this.executedAt,
  });

  final String id;
  final String symbol;
  final MarketType market;
  final OrderSide side;
  final double quantity;
  final double price;
  final double notional;
  final double fee;
  final double slippage;
  final double? realizedPnl;
  final BrokerMode broker;
  final String? orderId;
  final String? signalId;
  final bool isManual;
  final String reasoning;
  final DateTime executedAt;

  factory TradeRecord.fromJson(Map<String, dynamic> json) {
    return TradeRecord(
      id: json['id']?.toString() ?? '',
      symbol: json['symbol']?.toString() ?? '',
      market: MarketType.fromApi(json['market']?.toString()),
      side: OrderSide.fromApi(json['side']?.toString()),
      quantity: parseDouble(json['quantity']),
      price: parseDouble(json['price']),
      notional: parseDouble(json['notional']),
      fee: parseDouble(json['fee']),
      slippage: parseDouble(json['slippage']),
      realizedPnl: parseNullableDouble(json['realized_pnl']),
      broker: BrokerMode.fromApi(json['broker']?.toString()),
      orderId: json['order_id']?.toString(),
      signalId: json['signal_id']?.toString(),
      isManual: json['is_manual'] == true,
      reasoning: json['reasoning']?.toString() ?? '',
      executedAt: parseDateTime(json['executed_at']),
    );
  }

  Map<String, dynamic> toJson() => {
        'id': id,
        'symbol': symbol,
        'market': market.apiValue,
        'side': side.apiValue,
        'quantity': quantity,
        'price': price,
        'notional': notional,
        'fee': fee,
        'slippage': slippage,
        'realized_pnl': realizedPnl,
        'broker': broker.apiValue,
        'order_id': orderId,
        'signal_id': signalId,
        'is_manual': isManual,
        'reasoning': reasoning,
        'executed_at': executedAt.toIso8601String(),
      };
}

class AgentVote {
  const AgentVote({
    required this.agentName,
    required this.action,
    required this.confidence,
    this.weight = 1.0,
    this.reasoning = '',
    this.indicators = const {},
  });

  final String agentName;
  final SignalAction action;
  final double confidence;
  final double weight;
  final String reasoning;
  final Map<String, double> indicators;

  String get displayName {
    final lower = agentName.toLowerCase();
    if (lower.contains('trend') || lower.contains('momentum')) return 'Trend';
    if (lower.contains('mean')) return 'MeanReversion';
    if (lower.contains('breakout')) return 'Breakout';
    if (lower.contains('llm')) return 'LLM';
    return agentName;
  }

  factory AgentVote.fromJson(Map<String, dynamic> json) {
    final rawIndicators = json['indicators'];
    final indicators = <String, double>{};
    if (rawIndicators is Map) {
      for (final entry in rawIndicators.entries) {
        indicators[entry.key.toString()] = parseDouble(entry.value);
      }
    }
    return AgentVote(
      agentName: json['agent_name']?.toString() ?? '',
      action: SignalAction.fromApi(json['action']?.toString()),
      confidence: parseDouble(json['confidence']),
      weight: parseDouble(json['weight'], 1.0),
      reasoning: json['reasoning']?.toString() ?? '',
      indicators: indicators,
    );
  }

  Map<String, dynamic> toJson() => {
        'agent_name': agentName,
        'action': action.apiValue,
        'confidence': confidence,
        'weight': weight,
        'reasoning': reasoning,
        'indicators': indicators,
      };
}

class ConsensusSignal {
  const ConsensusSignal({
    required this.id,
    required this.symbol,
    required this.market,
    required this.action,
    required this.confidence,
    required this.priceAtSignal,
    this.targetQuantity,
    this.stopLoss,
    this.takeProfit,
    this.votes = const [],
    this.riskApproved = true,
    this.riskRejectionReason,
    this.executed = false,
    this.reasoningSummary = '',
    required this.createdAt,
  });

  final String id;
  final String symbol;
  final MarketType market;
  final SignalAction action;
  final double confidence;
  final double priceAtSignal;
  final double? targetQuantity;
  final double? stopLoss;
  final double? takeProfit;
  final List<AgentVote> votes;
  final bool riskApproved;
  final String? riskRejectionReason;
  final bool executed;
  final String reasoningSummary;
  final DateTime createdAt;

  factory ConsensusSignal.fromJson(Map<String, dynamic> json) {
    final rawVotes = json['votes'];
    final votes = rawVotes is List
        ? rawVotes
            .whereType<Map<String, dynamic>>()
            .map(AgentVote.fromJson)
            .toList()
        : <AgentVote>[];
    return ConsensusSignal(
      id: json['id']?.toString() ?? '',
      symbol: json['symbol']?.toString() ?? '',
      market: MarketType.fromApi(json['market']?.toString()),
      action: SignalAction.fromApi(json['action']?.toString()),
      confidence: parseDouble(json['confidence']),
      priceAtSignal: parseDouble(json['price_at_signal']),
      targetQuantity: parseNullableDouble(json['target_quantity']),
      stopLoss: parseNullableDouble(json['stop_loss']),
      takeProfit: parseNullableDouble(json['take_profit']),
      votes: votes,
      riskApproved: json['risk_approved'] != false,
      riskRejectionReason: json['risk_rejection_reason']?.toString(),
      executed: json['executed'] == true,
      reasoningSummary: json['reasoning_summary']?.toString() ?? '',
      createdAt: parseDateTime(json['created_at']),
    );
  }

  Map<String, dynamic> toJson() => {
        'id': id,
        'symbol': symbol,
        'market': market.apiValue,
        'action': action.apiValue,
        'confidence': confidence,
        'price_at_signal': priceAtSignal,
        'target_quantity': targetQuantity,
        'stop_loss': stopLoss,
        'take_profit': takeProfit,
        'votes': votes.map((v) => v.toJson()).toList(),
        'risk_approved': riskApproved,
        'risk_rejection_reason': riskRejectionReason,
        'executed': executed,
        'reasoning_summary': reasoningSummary,
        'created_at': createdAt.toIso8601String(),
      };
}

class ManualOrderRequest {
  const ManualOrderRequest({
    required this.symbol,
    required this.market,
    required this.side,
    this.quantity,
    this.notionalUsd,
    this.stopLossPct,
    this.takeProfitPct,
    this.reason = 'Ordem manual via Tab S8+',
  });

  final String symbol;
  final MarketType market;
  final OrderSide side;
  final double? quantity;
  final double? notionalUsd;
  final double? stopLossPct;
  final double? takeProfitPct;
  final String reason;

  Map<String, dynamic> toJson() => {
        'symbol': symbol,
        'market': market.apiValue,
        'side': side.apiValue,
        'quantity': quantity,
        'notional_usd': notionalUsd,
        'stop_loss_pct': stopLossPct,
        'take_profit_pct': takeProfitPct,
        'reason': reason,
      };
}

class ManualOrderResponse {
  const ManualOrderResponse({
    required this.accepted,
    this.trade,
    this.position,
    required this.message,
  });

  final bool accepted;
  final TradeRecord? trade;
  final Position? position;
  final String message;

  factory ManualOrderResponse.fromJson(Map<String, dynamic> json) {
    return ManualOrderResponse(
      accepted: json['accepted'] == true,
      trade: json['trade'] is Map<String, dynamic>
          ? TradeRecord.fromJson(json['trade'] as Map<String, dynamic>)
          : null,
      position: json['position'] is Map<String, dynamic>
          ? Position.fromJson(json['position'] as Map<String, dynamic>)
          : null,
      message: json['message']?.toString() ?? '',
    );
  }
}

class ClosePositionResponse {
  const ClosePositionResponse({
    required this.symbol,
    required this.closed,
    this.trade,
    required this.message,
  });

  final String symbol;
  final bool closed;
  final TradeRecord? trade;
  final String message;

  factory ClosePositionResponse.fromJson(Map<String, dynamic> json) {
    return ClosePositionResponse(
      symbol: json['symbol']?.toString() ?? '',
      closed: json['closed'] == true,
      trade: json['trade'] is Map<String, dynamic>
          ? TradeRecord.fromJson(json['trade'] as Map<String, dynamic>)
          : null,
      message: json['message']?.toString() ?? '',
    );
  }
}
