// ignore: deprecated_member_use
import 'package:flutter/material.dart';

import '../models/models.dart';
import '../state/trader_controller.dart';
import '../theme/terminal_theme.dart';
import '../widgets/equity_chart.dart';
import '../widgets/status_badges.dart';

class AnalyticsScreen extends StatefulWidget {
  const AnalyticsScreen({super.key, required this.controller});

  final TraderController controller;

  @override
  State<AnalyticsScreen> createState() => _AnalyticsScreenState();
}

class _AnalyticsScreenState extends State<AnalyticsScreen> {
  String _symbol = 'BTC/USDT';
  MarketType _market = MarketType.crypto;
  String _timeframe = '1h';
  int _lookbackDays = 90;
  double _initialCapital = 100000.0;

  static const _symbolOptions = <(String, MarketType)>[
    ('BTC/USDT', MarketType.crypto),
    ('ETH/USDT', MarketType.crypto),
    ('SOL/USDT', MarketType.crypto),
    ('PETR4', MarketType.b3Stock),
    ('VALE3', MarketType.b3Stock),
    ('ITUB4', MarketType.b3Stock),
    ('BOVA11', MarketType.b3Stock),
    ('AAPL', MarketType.usStock),
    ('NVDA', MarketType.usStock),
    ('MSFT', MarketType.usStock),
    ('SPY', MarketType.usStock),
  ];

  Future<void> _runBacktest() async {
    final req = BacktestRequest(
      symbol: _symbol,
      market: _market,
      timeframe: _timeframe,
      lookbackDays: _lookbackDays,
      initialCapital: _initialCapital,
      risk: widget.controller.config.risk,
    );
    await widget.controller.runBacktest(req);
  }

  @override
  Widget build(BuildContext context) {
    final result = widget.controller.lastBacktest;
    final trades = widget.controller.trades;

    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const TerminalSectionHeader(
                    title: 'Laboratório de Backtest Multi-Agente',
                    subtitle:
                        'Simule a estratégia histórica com taxas, slippage e regras do RiskGuardian',
                  ),
                  const SizedBox(height: 14),
                  Wrap(
                    spacing: 12,
                    runSpacing: 12,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      SizedBox(
                        width: 220,
                        child: DropdownButtonFormField<String>(
                          isExpanded: true,
                          initialValue: _symbol,
                          decoration:
                              const InputDecoration(labelText: 'Ativo'),
                          items: _symbolOptions
                              .map(
                                (item) => DropdownMenuItem(
                                  value: item.$1,
                                  child: Text(
                                    '${item.$1} (${item.$2.labelPt})',
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ),
                              )
                              .toList(),
                          onChanged: (val) {
                            if (val == null) return;
                            final found = _symbolOptions.firstWhere(
                              (e) => e.$1 == val,
                            );
                            setState(() {
                              _symbol = found.$1;
                              _market = found.$2;
                            });
                          },
                        ),
                      ),
                      SizedBox(
                        width: 140,
                        child: DropdownButtonFormField<String>(
                          isExpanded: true,
                          initialValue: _timeframe,
                          decoration:
                              const InputDecoration(labelText: 'Timeframe'),
                          items: const ['15m', '1h', '4h', '1d']
                              .map(
                                (tf) => DropdownMenuItem(
                                  value: tf,
                                  child: Text(tf, overflow: TextOverflow.ellipsis),
                                ),
                              )
                              .toList(),
                          onChanged: (v) {
                            if (v != null) setState(() => _timeframe = v);
                          },
                        ),
                      ),
                      SizedBox(
                        width: 160,
                        child: DropdownButtonFormField<int>(
                          isExpanded: true,
                          initialValue: _lookbackDays,
                          decoration:
                              const InputDecoration(labelText: 'Período'),
                          items: const [30, 90, 180, 365]
                              .map(
                                (d) => DropdownMenuItem(
                                  value: d,
                                  child: Text('$d dias', overflow: TextOverflow.ellipsis),
                                ),
                              )
                              .toList(),
                          onChanged: (v) {
                            if (v != null) setState(() => _lookbackDays = v);
                          },
                        ),
                      ),
                      SizedBox(
                        width: 180,
                        child: DropdownButtonFormField<double>(
                          isExpanded: true,
                          initialValue: _initialCapital,
                          decoration:
                              const InputDecoration(labelText: 'Capital'),
                          items: const [10000.0, 50000.0, 100000.0]
                              .map(
                                (c) => DropdownMenuItem(
                                  value: c,
                                  child: Text(
                                    TerminalFormatters.usd(c),
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ),
                              )
                              .toList(),
                          onChanged: (v) {
                            if (v != null) setState(() => _initialCapital = v);
                          },
                        ),
                      ),
                      FilledButton.icon(
                        onPressed:
                            widget.controller.isBusyAction ? null : _runBacktest,
                        style: FilledButton.styleFrom(
                          backgroundColor: TerminalColors.accent,
                          foregroundColor: const Color(0xFF04131E),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 18,
                            vertical: 14,
                          ),
                        ),
                        icon: const Icon(Icons.play_arrow_rounded),
                        label: const Text(
                          'Executar Backtest',
                          style: TextStyle(fontWeight: FontWeight.w700),
                        ),
                      ),
                    ],
                  ),
                  if (result != null) ...[
                    const SizedBox(height: 18),
                    LayoutBuilder(
                      builder: (ctx, box) {
                        final cols = box.maxWidth >= 900 ? 6 : 2;
                        const sp = 10.0;
                        final w = ((box.maxWidth - sp * (cols - 1)) / cols)
                            .clamp(130.0, 320.0);
                        final retColor = result.totalReturnPct >= 0
                            ? TerminalColors.profit
                            : TerminalColors.loss;
                        return Wrap(
                          spacing: sp,
                          runSpacing: sp,
                          children: [
                            SizedBox(
                              width: w,
                              child: KpiCard(
                                label: 'Retorno %',
                                value:
                                    TerminalFormatters.pct(result.totalReturnPct),
                                subtitle:
                                    TerminalFormatters.usd(result.finalEquity),
                                valueColor: retColor,
                              ),
                            ),
                            SizedBox(
                              width: w,
                              child: KpiCard(
                                label: 'Sharpe Ratio',
                                value: result.sharpeRatio.toStringAsFixed(2),
                                valueColor: TerminalColors.accent,
                              ),
                            ),
                            SizedBox(
                              width: w,
                              child: KpiCard(
                                label: 'Win Rate',
                                value:
                                    '${(result.winRate * 100).toStringAsFixed(1)}%',
                                valueColor: TerminalColors.profit,
                              ),
                            ),
                            SizedBox(
                              width: w,
                              child: KpiCard(
                                label: 'Profit Factor',
                                value: result.profitFactor.toStringAsFixed(2),
                                valueColor: TerminalColors.purple,
                              ),
                            ),
                            SizedBox(
                              width: w,
                              child: KpiCard(
                                label: 'Max Drawdown',
                                value:
                                    '-${result.maxDrawdownPct.toStringAsFixed(2)}%',
                                valueColor: TerminalColors.warning,
                              ),
                            ),
                            SizedBox(
                              width: w,
                              child: KpiCard(
                                label: 'Total Trades',
                                value: '${result.totalTrades}',
                                subtitle: '${result.symbol} (${result.timeframe})',
                              ),
                            ),
                          ],
                        );
                      },
                    ),
                    const SizedBox(height: 16),
                    EquityCurveChart(
                      points: result.equityCurve,
                      height: 220,
                    ),
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  TerminalSectionHeader(
                    title: 'Histórico Completo de Operações (${trades.length})',
                    subtitle:
                        'Detalhamento de notional, taxas, slippage e PnL líquido realizado',
                  ),
                  const SizedBox(height: 12),
                  if (trades.isEmpty)
                    const Padding(
                      padding: EdgeInsets.symmetric(vertical: 24),
                      child: Center(
                        child: Text(
                          'Nenhuma operação registrada ainda.',
                          style: TextStyle(color: TerminalColors.textSecondary),
                        ),
                      ),
                    )
                  else
                    SingleChildScrollView(
                      scrollDirection: Axis.horizontal,
                      child: DataTable(
                        headingRowHeight: 36,
                        dataRowMinHeight: 44,
                        dataRowMaxHeight: 54,
                        columnSpacing: 18,
                        headingTextStyle: const TextStyle(
                          color: TerminalColors.textSecondary,
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                        ),
                        columns: const [
                          DataColumn(label: Text('Data/Hora')),
                          DataColumn(label: Text('Ativo')),
                          DataColumn(label: Text('Lado')),
                          DataColumn(label: Text('Qtd'), numeric: true),
                          DataColumn(label: Text('Preço'), numeric: true),
                          DataColumn(label: Text('Notional'), numeric: true),
                          DataColumn(label: Text('Taxa'), numeric: true),
                          DataColumn(label: Text('Slippage'), numeric: true),
                          DataColumn(label: Text('PnL Líq.'), numeric: true),
                          DataColumn(label: Text('Origem')),
                        ],
                        rows: trades.map((tr) {
                          final sideColor = tr.side == OrderSide.buy
                              ? TerminalColors.profit
                              : TerminalColors.loss;
                          final pnl = tr.realizedPnl;
                          final pnlColor = pnl == null
                              ? TerminalColors.textMuted
                              : (pnl >= 0
                                  ? TerminalColors.profit
                                  : TerminalColors.loss);
                          return DataRow(
                            cells: [
                              DataCell(
                                Text(
                                  TerminalFormatters.dateTimeShort(
                                      tr.executedAt),
                                  style: TerminalTheme.tabularStyle(
                                    fontSize: 12,
                                    fontWeight: FontWeight.w500,
                                    color: TerminalColors.textSecondary,
                                  ),
                                ),
                              ),
                              DataCell(
                                Text(
                                  tr.symbol,
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w700,
                                    color: TerminalColors.textPrimary,
                                  ),
                                ),
                              ),
                              DataCell(
                                StatusPill(
                                  label: tr.side.labelPt,
                                  color: sideColor,
                                  compact: true,
                                ),
                              ),
                              DataCell(
                                Text(
                                  TerminalFormatters.qty(tr.quantity),
                                  style:
                                      TerminalTheme.tabularStyle(fontSize: 12.5),
                                ),
                              ),
                              DataCell(
                                Text(
                                  TerminalFormatters.price(tr.price),
                                  style:
                                      TerminalTheme.tabularStyle(fontSize: 12.5),
                                ),
                              ),
                              DataCell(
                                Text(
                                  TerminalFormatters.usd(tr.notional),
                                  style:
                                      TerminalTheme.tabularStyle(fontSize: 12.5),
                                ),
                              ),
                              DataCell(
                                Text(
                                  TerminalFormatters.usd(tr.fee),
                                  style: TerminalTheme.tabularStyle(
                                    fontSize: 12,
                                    color: TerminalColors.textSecondary,
                                  ),
                                ),
                              ),
                              DataCell(
                                Text(
                                  TerminalFormatters.usd(tr.slippage),
                                  style: TerminalTheme.tabularStyle(
                                    fontSize: 12,
                                    color: TerminalColors.textSecondary,
                                  ),
                                ),
                              ),
                              DataCell(
                                Text(
                                  pnl == null
                                      ? '-'
                                      : TerminalFormatters.usd(
                                          pnl,
                                          showSign: true,
                                        ),
                                  style: TerminalTheme.tabularStyle(
                                    fontSize: 12.5,
                                    color: pnlColor,
                                  ),
                                ),
                              ),
                              DataCell(
                                Text(
                                  tr.isManual ? 'Manual' : 'IA Bot',
                                  style: TextStyle(
                                    fontSize: 12,
                                    color: tr.isManual
                                        ? TerminalColors.accent
                                        : TerminalColors.purple,
                                    fontWeight: FontWeight.w600,
                                  ),
                                ),
                              ),
                            ],
                          );
                        }).toList(),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
