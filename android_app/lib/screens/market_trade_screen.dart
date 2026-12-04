// ignore: deprecated_member_use
import 'package:flutter/material.dart';

import '../models/models.dart';
import '../state/trader_controller.dart';
import '../theme/terminal_theme.dart';
import '../widgets/equity_chart.dart';
import '../widgets/status_badges.dart';

class MarketTradeScreen extends StatefulWidget {
  const MarketTradeScreen({super.key, required this.controller});

  final TraderController controller;

  @override
  State<MarketTradeScreen> createState() => _MarketTradeScreenState();
}

class _MarketTradeScreenState extends State<MarketTradeScreen> {
  MarketType? _marketFilter;
  String _selectedSymbol = 'BTC/USDT';
  MarketType _selectedMarket = MarketType.crypto;
  String _timeframe = '15m';
  List<Candle> _candles = const [];
  bool _loadingCandles = false;

  OrderSide _orderSide = OrderSide.buy;
  bool _useUsdSizing = true;
  final TextEditingController _amountCtrl = TextEditingController(text: '2500');
  final TextEditingController _slCtrl = TextEditingController(text: '3.0');
  final TextEditingController _tpCtrl = TextEditingController(text: '6.0');

  @override
  void initState() {
    super.initState();
    _loadCandles();
  }

  @override
  void dispose() {
    _amountCtrl.dispose();
    _slCtrl.dispose();
    _tpCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadCandles() async {
    setState(() => _loadingCandles = true);
    try {
      final data = await widget.controller.fetchCandles(
        symbol: _selectedSymbol,
        market: _selectedMarket,
        timeframe: _timeframe,
        limit: 80,
      );
      if (mounted) {
        setState(() => _candles = data);
      }
    } catch (_) {
      if (mounted) {
        setState(() => _candles = const []);
      }
    } finally {
      if (mounted) {
        setState(() => _loadingCandles = false);
      }
    }
  }

  Future<void> _submitOrder() async {
    final rawAmt = double.tryParse(_amountCtrl.text.replaceAll(',', '.'));
    if (rawAmt == null || rawAmt <= 0) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Informe um valor ou quantidade válida.')),
      );
      return;
    }
    final slPct =
        (double.tryParse(_slCtrl.text.replaceAll(',', '.')) ?? 3.0) / 100.0;
    final tpPct =
        (double.tryParse(_tpCtrl.text.replaceAll(',', '.')) ?? 6.0) / 100.0;

    final req = ManualOrderRequest(
      symbol: _selectedSymbol,
      market: _selectedMarket,
      side: _orderSide,
      notionalUsd: _useUsdSizing ? rawAmt : null,
      quantity: _useUsdSizing ? null : rawAmt,
      stopLossPct: slPct.clamp(0.002, 0.5),
      takeProfitPct: tpPct.clamp(0.005, 2.0),
      reason: 'Ordem manual executada no Tab S8+',
    );

    final res = await widget.controller.placeManualOrder(req);
    if (!mounted) return;
    if (res != null && res.accepted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(res.message),
          backgroundColor: TerminalColors.profit,
        ),
      );
    } else if (widget.controller.lastError != null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(widget.controller.lastError!),
          backgroundColor: TerminalColors.loss,
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final quotes = widget.controller.quotes.where((q) {
      if (_marketFilter == null) return true;
      return q.market == _marketFilter;
    }).toList();

    final selectedQuote = widget.controller.quotes.cast<Quote?>().firstWhere(
          (q) => q?.symbol == _selectedSymbol,
          orElse: () => quotes.isNotEmpty ? quotes.first : null,
        );

    return LayoutBuilder(
      builder: (context, constraints) {
        final isWide = constraints.maxWidth >= 900;

        final watchlistPanel = _WatchlistCard(
          quotes: quotes,
          selectedSymbol: _selectedSymbol,
          marketFilter: _marketFilter,
          onFilterChanged: (m) => setState(() => _marketFilter = m),
          onSelectQuote: (q) {
            setState(() {
              _selectedSymbol = q.symbol;
              _selectedMarket = q.market;
            });
            _loadCandles();
          },
        );

        final chartAndOrder = Column(
          children: [
            _ChartCard(
              symbol: _selectedSymbol,
              quote: selectedQuote,
              timeframe: _timeframe,
              candles: _candles,
              loading: _loadingCandles,
              onTimeframeChanged: (tf) {
                setState(() => _timeframe = tf);
                _loadCandles();
              },
            ),
            const SizedBox(height: 16),
            _ManualOrderCard(
              symbol: _selectedSymbol,
              quote: selectedQuote,
              side: _orderSide,
              useUsdSizing: _useUsdSizing,
              amountCtrl: _amountCtrl,
              slCtrl: _slCtrl,
              tpCtrl: _tpCtrl,
              busy: widget.controller.isBusyAction,
              onSideChanged: (s) => setState(() => _orderSide = s),
              onSizingChanged: (v) => setState(() => _useUsdSizing = v),
              onSubmit: _submitOrder,
            ),
          ],
        );

        return SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: isWide
              ? Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(flex: 4, child: watchlistPanel),
                    const SizedBox(width: 16),
                    Expanded(flex: 6, child: chartAndOrder),
                  ],
                )
              : Column(
                  children: [
                    watchlistPanel,
                    const SizedBox(height: 16),
                    chartAndOrder,
                  ],
                ),
        );
      },
    );
  }
}

class _WatchlistCard extends StatelessWidget {
  const _WatchlistCard({
    required this.quotes,
    required this.selectedSymbol,
    required this.marketFilter,
    required this.onFilterChanged,
    required this.onSelectQuote,
  });

  final List<Quote> quotes;
  final String selectedSymbol;
  final MarketType? marketFilter;
  final ValueChanged<MarketType?> onFilterChanged;
  final ValueChanged<Quote> onSelectQuote;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const TerminalSectionHeader(
              title: 'Watchlist Multi-Mercado',
              subtitle: 'Cripto (24/7), B3 (Brasil) e Ações EUA em tempo real',
            ),
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                ChoiceChip(
                  label: const Text('Todos'),
                  selected: marketFilter == null,
                  onSelected: (_) => onFilterChanged(null),
                ),
                ChoiceChip(
                  label: const Text('Cripto'),
                  selected: marketFilter == MarketType.crypto,
                  onSelected: (_) => onFilterChanged(MarketType.crypto),
                ),
                ChoiceChip(
                  label: const Text('B3 (Brasil)'),
                  selected: marketFilter == MarketType.b3Stock,
                  onSelected: (_) => onFilterChanged(MarketType.b3Stock),
                ),
                ChoiceChip(
                  label: const Text('Ações EUA'),
                  selected: marketFilter == MarketType.usStock,
                  onSelected: (_) => onFilterChanged(MarketType.usStock),
                ),
              ],
            ),
            const SizedBox(height: 12),
            if (quotes.isEmpty)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 28),
                child: Center(
                  child: Text(
                    'Nenhuma cotação disponível. Ative o Modo Demo ou conecte o servidor.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: TerminalColors.textSecondary),
                  ),
                ),
              )
            else
              ListView.separated(
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                itemCount: quotes.length,
                separatorBuilder: (_, _) =>
                    const Divider(height: 1, color: TerminalColors.border),
                itemBuilder: (context, index) {
                  final q = quotes[index];
                  final selected = q.symbol == selectedSymbol;
                  final chgColor = q.change24hPct >= 0
                      ? TerminalColors.profit
                      : TerminalColors.loss;
                  return ListTile(
                    selected: selected,
                    selectedTileColor:
                        TerminalColors.accent.withValues(alpha: 0.10),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(8),
                    ),
                    onTap: () => onSelectQuote(q),
                    title: Text(
                      q.symbol,
                      style: const TextStyle(
                        color: TerminalColors.textPrimary,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    subtitle: Text(
                      q.market.labelPt,
                      style: const TextStyle(
                        color: TerminalColors.textMuted,
                        fontSize: 11.5,
                      ),
                    ),
                    trailing: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      crossAxisAlignment: CrossAxisAlignment.end,
                      children: [
                        Text(
                          TerminalFormatters.price(q.price),
                          style: TerminalTheme.tabularStyle(fontSize: 14),
                        ),
                        Text(
                          TerminalFormatters.pct(q.change24hPct),
                          style: TerminalTheme.tabularStyle(
                            fontSize: 11.5,
                            color: chgColor,
                          ),
                        ),
                      ],
                    ),
                  );
                },
              ),
          ],
        ),
      ),
    );
  }
}

class _ChartCard extends StatelessWidget {
  const _ChartCard({
    required this.symbol,
    required this.quote,
    required this.timeframe,
    required this.candles,
    required this.loading,
    required this.onTimeframeChanged,
  });

  final String symbol;
  final Quote? quote;
  final String timeframe;
  final List<Candle> candles;
  final bool loading;
  final ValueChanged<String> onTimeframeChanged;

  static const _timeframes = ['5m', '15m', '1h', '4h', '1d'];

  @override
  Widget build(BuildContext context) {
    final price = quote?.price ?? (candles.isNotEmpty ? candles.last.close : 0.0);
    final chg = quote?.change24hPct ?? 0.0;
    final chgColor = chg >= 0 ? TerminalColors.profit : TerminalColors.loss;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Wrap(
              spacing: 12,
              runSpacing: 8,
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          symbol,
                          style: const TextStyle(
                            color: TerminalColors.textPrimary,
                            fontSize: 19,
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                        const SizedBox(width: 10),
                        Text(
                          TerminalFormatters.price(price),
                          style: TerminalTheme.tabularStyle(
                            fontSize: 18,
                            color: TerminalColors.accent,
                          ),
                        ),
                        const SizedBox(width: 8),
                        StatusPill(
                          label: TerminalFormatters.pct(chg),
                          color: chgColor,
                          compact: true,
                        ),
                      ],
                    ),
                    if (quote?.bid != null && quote?.ask != null)
                      Text(
                        'Bid: ${TerminalFormatters.price(quote!.bid!)}  •  Ask: ${TerminalFormatters.price(quote!.ask!)}',
                        style: TerminalTheme.tabularStyle(
                          fontSize: 11.5,
                          fontWeight: FontWeight.w500,
                          color: TerminalColors.textSecondary,
                        ),
                      ),
                  ],
                ),
                Wrap(
                  spacing: 6,
                  children: _timeframes.map((tf) {
                    return ChoiceChip(
                      label: Text(tf),
                      selected: timeframe == tf,
                      onSelected: (_) => onTimeframeChanged(tf),
                    );
                  }).toList(),
                ),
              ],
            ),
            const SizedBox(height: 16),
            if (loading)
              const SizedBox(
                height: 240,
                child: Center(child: CircularProgressIndicator()),
              )
            else
              PriceHistoryChart(candles: candles, height: 240),
          ],
        ),
      ),
    );
  }
}

class _ManualOrderCard extends StatelessWidget {
  const _ManualOrderCard({
    required this.symbol,
    required this.quote,
    required this.side,
    required this.useUsdSizing,
    required this.amountCtrl,
    required this.slCtrl,
    required this.tpCtrl,
    required this.busy,
    required this.onSideChanged,
    required this.onSizingChanged,
    required this.onSubmit,
  });

  final String symbol;
  final Quote? quote;
  final OrderSide side;
  final bool useUsdSizing;
  final TextEditingController amountCtrl;
  final TextEditingController slCtrl;
  final TextEditingController tpCtrl;
  final bool busy;
  final ValueChanged<OrderSide> onSideChanged;
  final ValueChanged<bool> onSizingChanged;
  final VoidCallback onSubmit;

  @override
  Widget build(BuildContext context) {
    final isBuy = side == OrderSide.buy;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            TerminalSectionHeader(
              title: 'Boleta de Ordem Manual — $symbol',
              subtitle:
                  'Execução a mercado sujeita às travas do RiskGuardian',
            ),
            const SizedBox(height: 14),
            Row(
              children: [
                Expanded(
                  child: SegmentedButton<OrderSide>(
                    segments: const [
                      ButtonSegment(
                        value: OrderSide.buy,
                        label: Text('COMPRAR'),
                        icon: Icon(Icons.arrow_upward),
                      ),
                      ButtonSegment(
                        value: OrderSide.sell,
                        label: Text('VENDER'),
                        icon: Icon(Icons.arrow_downward),
                      ),
                    ],
                    selected: {side},
                    onSelectionChanged: (set) => onSideChanged(set.first),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 14),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                ChoiceChip(
                  label: const Text('Valor em USD'),
                  selected: useUsdSizing,
                  onSelected: (_) => onSizingChanged(true),
                ),
                ChoiceChip(
                  label: const Text('Quantidade (Unidades)'),
                  selected: !useUsdSizing,
                  onSelected: (_) => onSizingChanged(false),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  flex: 2,
                  child: TextField(
                    controller: amountCtrl,
                    keyboardType:
                        const TextInputType.numberWithOptions(decimal: true),
                    decoration: InputDecoration(
                      labelText:
                          useUsdSizing ? 'Valor (USD)' : 'Quantidade ($symbol)',
                      prefixText: useUsdSizing ? r'$ ' : null,
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: TextField(
                    controller: slCtrl,
                    keyboardType:
                        const TextInputType.numberWithOptions(decimal: true),
                    decoration: const InputDecoration(
                      labelText: 'Stop-Loss %',
                      suffixText: '%',
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: TextField(
                    controller: tpCtrl,
                    keyboardType:
                        const TextInputType.numberWithOptions(decimal: true),
                    decoration: const InputDecoration(
                      labelText: 'Take-Profit %',
                      suffixText: '%',
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 14),
            SizedBox(
              width: double.infinity,
              height: 46,
              child: FilledButton.icon(
                onPressed: busy ? null : onSubmit,
                style: FilledButton.styleFrom(
                  backgroundColor:
                      isBuy ? TerminalColors.profit : TerminalColors.loss,
                  foregroundColor: isBuy ? const Color(0xFF031911) : Colors.white,
                ),
                icon: Icon(isBuy ? Icons.shopping_cart_checkout : Icons.sell),
                label: Text(
                  isBuy
                      ? 'Enviar Ordem de COMPRA ($symbol)'
                      : 'Enviar Ordem de VENDA ($symbol)',
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
