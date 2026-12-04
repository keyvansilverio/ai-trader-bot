import 'dart:math';

import 'package:fl_chart/fl_chart.dart';
// ignore: deprecated_member_use
import 'package:flutter/material.dart';

import '../models/models.dart';
import '../theme/terminal_theme.dart';

class EquityCurveChart extends StatelessWidget {
  const EquityCurveChart({
    super.key,
    required this.points,
    this.height = 240,
    this.emptyMessage = 'Sem histórico de patrimônio ainda.',
  });

  final List<ProfitPoint> points;
  final double height;
  final String emptyMessage;

  @override
  Widget build(BuildContext context) {
    if (points.length < 2) {
      return SizedBox(
        height: height,
        child: Center(
          child: Text(
            emptyMessage,
            style: const TextStyle(color: TerminalColors.textSecondary),
          ),
        ),
      );
    }

    final spots = <FlSpot>[
      for (var i = 0; i < points.length; i++)
        FlSpot(i.toDouble(), points[i].equity),
    ];

    final equities = points.map((p) => p.equity);
    final minY = equities.reduce(min);
    final maxY = equities.reduce(max);
    final range = (maxY - minY).abs();
    final pad = range < 1.0 ? max(10.0, minY * 0.005) : range * 0.14;
    final positive = points.last.equity >= points.first.equity;
    final lineColor = positive ? TerminalColors.profit : TerminalColors.loss;

    return SizedBox(
      height: height,
      child: LineChart(
        LineChartData(
          minY: minY - pad,
          maxY: maxY + pad,
          gridData: FlGridData(
            show: true,
            drawVerticalLine: false,
            horizontalInterval: max(1.0, (maxY - minY + 2 * pad) / 4),
            getDrawingHorizontalLine: (_) => const FlLine(
              color: TerminalColors.border,
              strokeWidth: 0.7,
            ),
          ),
          borderData: FlBorderData(show: false),
          titlesData: FlTitlesData(
            topTitles:
                const AxisTitles(sideTitles: SideTitles(showTitles: false)),
            rightTitles:
                const AxisTitles(sideTitles: SideTitles(showTitles: false)),
            bottomTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 24,
                interval: max(1.0, (points.length / 4).floorToDouble()),
                getTitlesWidget: (val, meta) {
                  final idx = val.toInt();
                  if (idx < 0 || idx >= points.length) {
                    return const SizedBox.shrink();
                  }
                  return Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Text(
                      TerminalFormatters.dateTimeShort(points[idx].timestamp),
                      style: const TextStyle(
                        color: TerminalColors.textMuted,
                        fontSize: 10,
                      ),
                    ),
                  );
                },
              ),
            ),
            leftTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 66,
                getTitlesWidget: (val, meta) => Text(
                  TerminalFormatters.usd(val),
                  style: TerminalTheme.tabularStyle(
                    fontSize: 10,
                    fontWeight: FontWeight.w500,
                    color: TerminalColors.textSecondary,
                  ),
                ),
              ),
            ),
          ),
          lineTouchData: LineTouchData(
            touchTooltipData: LineTouchTooltipData(
              getTooltipColor: (_) => TerminalColors.surfaceElevated,
              getTooltipItems: (touchedSpots) {
                return touchedSpots.map((spot) {
                  final idx = spot.x.toInt().clamp(0, points.length - 1);
                  final pt = points[idx];
                  return LineTooltipItem(
                    '${TerminalFormatters.usd(pt.equity)}\n'
                    '${TerminalFormatters.pct(pt.totalPnlPct)} • ${TerminalFormatters.dateTimeShort(pt.timestamp)}',
                    TerminalTheme.tabularStyle(
                      fontSize: 11.5,
                      color: TerminalColors.textPrimary,
                    ),
                  );
                }).toList();
              },
            ),
          ),
          lineBarsData: [
            LineChartBarData(
              spots: spots,
              isCurved: true,
              curveSmoothness: 0.22,
              color: lineColor,
              barWidth: 2.5,
              dotData: const FlDotData(show: false),
              belowBarData: BarAreaData(
                show: true,
                gradient: LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: [
                    lineColor.withValues(alpha: 0.28),
                    lineColor.withValues(alpha: 0.01),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class PriceHistoryChart extends StatelessWidget {
  const PriceHistoryChart({
    super.key,
    required this.candles,
    this.height = 250,
  });

  final List<Candle> candles;
  final double height;

  @override
  Widget build(BuildContext context) {
    if (candles.length < 2) {
      return SizedBox(
        height: height,
        child: const Center(
          child: Text(
            'Carregando candles...',
            style: TextStyle(color: TerminalColors.textSecondary),
          ),
        ),
      );
    }

    final spots = <FlSpot>[
      for (var i = 0; i < candles.length; i++)
        FlSpot(i.toDouble(), candles[i].close),
    ];
    final lows = candles.map((c) => c.low);
    final highs = candles.map((c) => c.high);
    final minY = lows.reduce(min);
    final maxY = highs.reduce(max);
    final range = (maxY - minY).abs();
    final pad = range < 0.01 ? max(1.0, minY * 0.01) : range * 0.1;
    final bullish = candles.last.close >= candles.first.open;
    final color = bullish ? TerminalColors.profit : TerminalColors.loss;

    return SizedBox(
      height: height,
      child: LineChart(
        LineChartData(
          minY: minY - pad,
          maxY: maxY + pad,
          gridData: FlGridData(
            show: true,
            drawVerticalLine: false,
            getDrawingHorizontalLine: (_) => const FlLine(
              color: TerminalColors.border,
              strokeWidth: 0.7,
            ),
          ),
          borderData: FlBorderData(show: false),
          titlesData: FlTitlesData(
            topTitles:
                const AxisTitles(sideTitles: SideTitles(showTitles: false)),
            rightTitles:
                const AxisTitles(sideTitles: SideTitles(showTitles: false)),
            bottomTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 22,
                interval: max(1.0, (candles.length / 4).floorToDouble()),
                getTitlesWidget: (val, meta) {
                  final idx = val.toInt();
                  if (idx < 0 || idx >= candles.length) {
                    return const SizedBox.shrink();
                  }
                  return Padding(
                    padding: const EdgeInsets.only(top: 5),
                    child: Text(
                      TerminalFormatters.dateTimeShort(candles[idx].timestamp),
                      style: const TextStyle(
                        color: TerminalColors.textMuted,
                        fontSize: 10,
                      ),
                    ),
                  );
                },
              ),
            ),
            leftTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 68,
                getTitlesWidget: (val, meta) => Text(
                  TerminalFormatters.price(val),
                  style: TerminalTheme.tabularStyle(
                    fontSize: 10,
                    fontWeight: FontWeight.w500,
                    color: TerminalColors.textSecondary,
                  ),
                ),
              ),
            ),
          ),
          lineTouchData: LineTouchData(
            touchTooltipData: LineTouchTooltipData(
              getTooltipColor: (_) => TerminalColors.surfaceElevated,
              getTooltipItems: (touchedSpots) {
                return touchedSpots.map((spot) {
                  final idx = spot.x.toInt().clamp(0, candles.length - 1);
                  final c = candles[idx];
                  return LineTooltipItem(
                    'Fechamento: ${TerminalFormatters.price(c.close)}\n'
                    'Máx: ${TerminalFormatters.price(c.high)} | Mín: ${TerminalFormatters.price(c.low)}',
                    TerminalTheme.tabularStyle(
                      fontSize: 11,
                      color: TerminalColors.textPrimary,
                    ),
                  );
                }).toList();
              },
            ),
          ),
          lineBarsData: [
            LineChartBarData(
              spots: spots,
              isCurved: false,
              color: color,
              barWidth: 2.2,
              dotData: const FlDotData(show: false),
              belowBarData: BarAreaData(
                show: true,
                gradient: LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: [
                    color.withValues(alpha: 0.24),
                    color.withValues(alpha: 0.01),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
