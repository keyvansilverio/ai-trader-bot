// ignore: deprecated_member_use
import 'package:flutter/material.dart';

import '../models/models.dart';
import '../state/trader_controller.dart';
import '../theme/terminal_theme.dart';
import '../widgets/equity_chart.dart';
import '../widgets/status_badges.dart';
import '../widgets/tablet_shell.dart';

class DashboardScreen extends StatelessWidget {
  const DashboardScreen({
    super.key,
    required this.controller,
    required this.onNavigateToSettings,
  });

  final TraderController controller;
  final VoidCallback onNavigateToSettings;

  @override
  Widget build(BuildContext context) {
    final dash = controller.dashboard;
    final positions = dash?.positions ?? const <Position>[];
    final signals = dash?.recentSignals ?? const <ConsensusSignal>[];

    return LayoutBuilder(
      builder: (context, constraints) {
        final isWide = constraints.maxWidth >= 900;

        return RefreshIndicator(
          onRefresh: () => controller.refreshAll(),
          child: SingleChildScrollView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (!controller.demoMode &&
                    controller.connectionStatus == ConnectionStatus.offline)
                  _OfflineBanner(
                    error: controller.lastError,
                    onEnableDemo: () => controller.setDemoMode(true),
                    onOpenSettings: onNavigateToSettings,
                  ),
                _ActionToolbar(controller: controller),
                const SizedBox(height: 14),
                _KpiRibbon(dash: dash, availableWidth: constraints.maxWidth),
                const SizedBox(height: 16),
                if (isWide)
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(
                        flex: 6,
                        child: Column(
                          children: [
                            _EquityPanel(
                              points: controller.profitHistory,
                              dash: dash,
                            ),
                            const SizedBox(height: 16),
                            _PositionsPanel(
                              positions: positions,
                              controller: controller,
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 16),
                      Expanded(
                        flex: 4,
                        child: _ConsensusFeedPanel(signals: signals),
                      ),
                    ],
                  )
                else ...[
                  _EquityPanel(
                    points: controller.profitHistory,
                    dash: dash,
                  ),
                  const SizedBox(height: 16),
                  _PositionsPanel(
                    positions: positions,
                    controller: controller,
                  ),
                  const SizedBox(height: 16),
                  _ConsensusFeedPanel(signals: signals),
                ],
              ],
            ),
          ),
        );
      },
    );
  }
}

class _OfflineBanner extends StatelessWidget {
  const _OfflineBanner({
    required this.error,
    required this.onEnableDemo,
    required this.onOpenSettings,
  });

  final String? error;
  final VoidCallback onEnableDemo;
  final VoidCallback onOpenSettings;

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.only(bottom: 14),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: TerminalColors.warning.withValues(alpha: 0.10),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(
          color: TerminalColors.warning.withValues(alpha: 0.45),
        ),
      ),
      child: Wrap(
        spacing: 12,
        runSpacing: 10,
        crossAxisAlignment: WrapCrossAlignment.center,
        alignment: WrapAlignment.spaceBetween,
        children: [
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.cloud_off, color: TerminalColors.warning),
              const SizedBox(width: 10),
              ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 520),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Backend offline ou inacessível',
                      style: TextStyle(
                        color: TerminalColors.textPrimary,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    Text(
                      error ??
                          'Conecte-se ao servidor FastAPI ou ative o Modo Demo Offline para testar no tablet.',
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        color: TerminalColors.textSecondary,
                        fontSize: 12,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              FilledButton.icon(
                onPressed: onEnableDemo,
                style: FilledButton.styleFrom(
                  backgroundColor: TerminalColors.accent,
                  foregroundColor: const Color(0xFF04131E),
                ),
                icon: const Icon(Icons.science_outlined, size: 17),
                label: const Text('Ativar Modo Demo Offline'),
              ),
              OutlinedButton(
                onPressed: onOpenSettings,
                child: const Text('Configurar Servidor'),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _ActionToolbar extends StatelessWidget {
  const _ActionToolbar({required this.controller});

  final TraderController controller;

  @override
  Widget build(BuildContext context) {
    final running = controller.dashboard?.botRunning ?? false;
    final lastTick = controller.dashboard?.lastTickAt;

    return Wrap(
      spacing: 10,
      runSpacing: 10,
      crossAxisAlignment: WrapCrossAlignment.center,
      alignment: WrapAlignment.spaceBetween,
      children: [
        Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Visão Geral do Portfólio',
              style: TextStyle(
                color: TerminalColors.textPrimary,
                fontSize: 19,
                fontWeight: FontWeight.w800,
              ),
            ),
            Text(
              lastTick != null
                  ? 'Último ciclo: ${TerminalFormatters.dateTimeShort(lastTick)}'
                  : 'Aguardando execução do ciclo multi-agente',
              style: const TextStyle(
                color: TerminalColors.textSecondary,
                fontSize: 12,
              ),
            ),
          ],
        ),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            FilledButton.icon(
              onPressed: controller.isBusyAction
                  ? null
                  : () => controller.toggleBotRunning(),
              style: FilledButton.styleFrom(
                backgroundColor:
                    running ? TerminalColors.warning : TerminalColors.profit,
                foregroundColor: const Color(0xFF06130E),
              ),
              icon: Icon(
                running ? Icons.pause_circle_outline : Icons.play_circle_outline,
                size: 18,
              ),
              label: Text(running ? 'Pausar Bot' : 'Iniciar Bot'),
            ),
            OutlinedButton.icon(
              onPressed: controller.isBusyAction
                  ? null
                  : () => controller.executeTickNow(),
              icon: const Icon(Icons.bolt, size: 18),
              label: const Text('Executar Ciclo Agora'),
            ),
            OutlinedButton.icon(
              onPressed: controller.isLoading
                  ? null
                  : () => controller.refreshAll(),
              icon: const Icon(Icons.refresh, size: 18),
              label: const Text('Atualizar'),
            ),
            FilledButton.icon(
              onPressed: controller.isBusyAction
                  ? null
                  : () => showKillSwitchDialog(context, controller),
              style: FilledButton.styleFrom(
                backgroundColor: TerminalColors.loss,
                foregroundColor: Colors.white,
              ),
              icon: const Icon(Icons.gpp_maybe, size: 18),
              label: const Text('Kill Switch'),
            ),
          ],
        ),
      ],
    );
  }
}

class _KpiRibbon extends StatelessWidget {
  const _KpiRibbon({
    required this.dash,
    required this.availableWidth,
  });

  final DashboardSummary? dash;
  final double availableWidth;

  @override
  Widget build(BuildContext context) {
    final totalEquity = dash?.totalEquity ?? 0.0;
    final cash = dash?.cashBalance ?? 0.0;
    final totalPnlPct = dash?.totalPnlPct ?? 0.0;
    final totalPnl = dash?.totalPnl ?? 0.0;
    final dailyPnl = dash?.dailyPnl ?? 0.0;
    final dailyPnlPct = dash?.dailyPnlPct ?? 0.0;
    final winRate = (dash?.winRate ?? 0.0) * 100.0;
    final maxDd = dash?.maxDrawdownPct ?? 0.0;

    final cards = [
      KpiCard(
        label: 'Patrimônio Total',
        value: TerminalFormatters.usd(totalEquity),
        subtitle: '${dash?.openPositionsCount ?? 0} posições abertas',
        icon: Icons.account_balance_wallet_outlined,
      ),
      KpiCard(
        label: 'Caixa Livre',
        value: TerminalFormatters.usd(cash),
        subtitle:
            'Alocado: ${TerminalFormatters.usd(dash?.positionsValue ?? 0)}',
        icon: Icons.payments_outlined,
      ),
      KpiCard(
        label: 'Retorno %',
        value: TerminalFormatters.pct(totalPnlPct),
        subtitle: TerminalFormatters.usd(totalPnl, showSign: true),
        valueColor:
            totalPnl >= 0 ? TerminalColors.profit : TerminalColors.loss,
        icon: Icons.trending_up,
      ),
      KpiCard(
        label: 'PnL Diário',
        value: TerminalFormatters.usd(dailyPnl, showSign: true),
        subtitle: TerminalFormatters.pct(dailyPnlPct),
        valueColor:
            dailyPnl >= 0 ? TerminalColors.profit : TerminalColors.loss,
        icon: Icons.today_outlined,
      ),
      KpiCard(
        label: 'Win Rate',
        value: '${winRate.toStringAsFixed(1)}%',
        subtitle: '${dash?.totalTrades ?? 0} trades executados',
        valueColor: TerminalColors.accent,
        icon: Icons.verified_outlined,
      ),
      KpiCard(
        label: 'Max Drawdown',
        value: '-${maxDd.toStringAsFixed(2)}%',
        subtitle: 'Limite risco ativo',
        valueColor:
            maxDd > 5.0 ? TerminalColors.loss : TerminalColors.warning,
        icon: Icons.shield_outlined,
      ),
    ];

    final columns = availableWidth >= 1120
        ? 6
        : availableWidth >= 720
            ? 3
            : 2;
    const spacing = 10.0;
    final cardWidth =
        ((availableWidth - 32 - (spacing * (columns - 1))) / columns)
            .clamp(140.0, 400.0);

    return Wrap(
      spacing: spacing,
      runSpacing: spacing,
      children: [
        for (final card in cards)
          SizedBox(
            width: cardWidth,
            child: card,
          ),
      ],
    );
  }
}

class _EquityPanel extends StatelessWidget {
  const _EquityPanel({
    required this.points,
    required this.dash,
  });

  final List<ProfitPoint> points;
  final DashboardSummary? dash;

  @override
  Widget build(BuildContext context) {
    final realized = dash?.realizedPnl ?? 0.0;
    final unrealized = dash?.unrealizedPnl ?? 0.0;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            TerminalSectionHeader(
              title: 'Curva de Patrimônio (Equity Curve)',
              subtitle:
                  'Realizado: ${TerminalFormatters.usd(realized, showSign: true)}  •  Não realizado: ${TerminalFormatters.usd(unrealized, showSign: true)}',
            ),
            const SizedBox(height: 16),
            EquityCurveChart(points: points, height: 230),
          ],
        ),
      ),
    );
  }
}

class _PositionsPanel extends StatelessWidget {
  const _PositionsPanel({
    required this.positions,
    required this.controller,
  });

  final List<Position> positions;
  final TraderController controller;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            TerminalSectionHeader(
              title: 'Posições Abertas (${positions.length})',
              subtitle: 'Monitoramento em tempo real com Stop-Loss e Take-Profit',
            ),
            const SizedBox(height: 12),
            if (positions.isEmpty)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 20),
                child: Center(
                  child: Text(
                    'Nenhuma posição aberta no momento.',
                    style: TextStyle(color: TerminalColors.textSecondary),
                  ),
                ),
              )
            else
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: DataTable(
                  headingRowHeight: 36,
                  dataRowMinHeight: 46,
                  dataRowMaxHeight: 54,
                  columnSpacing: 18,
                  headingTextStyle: const TextStyle(
                    color: TerminalColors.textSecondary,
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                  ),
                  columns: const [
                    DataColumn(label: Text('Ativo')),
                    DataColumn(label: Text('Qtd'), numeric: true),
                    DataColumn(label: Text('Entrada'), numeric: true),
                    DataColumn(label: Text('Atual'), numeric: true),
                    DataColumn(label: Text('PnL'), numeric: true),
                    DataColumn(label: Text('SL / TP')),
                    DataColumn(label: Text('Ação')),
                  ],
                  rows: positions.map((pos) {
                    final pnlColor = pos.unrealizedPnl >= 0
                        ? TerminalColors.profit
                        : TerminalColors.loss;
                    return DataRow(
                      cells: [
                        DataCell(
                          Column(
                            mainAxisAlignment: MainAxisAlignment.center,
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                pos.symbol,
                                style: const TextStyle(
                                  color: TerminalColors.textPrimary,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                              Text(
                                pos.market.labelPt,
                                style: const TextStyle(
                                  color: TerminalColors.textMuted,
                                  fontSize: 11,
                                ),
                              ),
                            ],
                          ),
                        ),
                        DataCell(
                          Text(
                            TerminalFormatters.qty(pos.quantity),
                            style: TerminalTheme.tabularStyle(fontSize: 13),
                          ),
                        ),
                        DataCell(
                          Text(
                            TerminalFormatters.price(pos.avgEntryPrice),
                            style: TerminalTheme.tabularStyle(fontSize: 13),
                          ),
                        ),
                        DataCell(
                          Text(
                            TerminalFormatters.price(pos.currentPrice),
                            style: TerminalTheme.tabularStyle(fontSize: 13),
                          ),
                        ),
                        DataCell(
                          Column(
                            mainAxisAlignment: MainAxisAlignment.center,
                            crossAxisAlignment: CrossAxisAlignment.end,
                            children: [
                              Text(
                                TerminalFormatters.usd(
                                  pos.unrealizedPnl,
                                  showSign: true,
                                ),
                                style: TerminalTheme.tabularStyle(
                                  fontSize: 13,
                                  color: pnlColor,
                                ),
                              ),
                              Text(
                                TerminalFormatters.pct(pos.unrealizedPnlPct),
                                style: TerminalTheme.tabularStyle(
                                  fontSize: 11,
                                  color: pnlColor,
                                ),
                              ),
                            ],
                          ),
                        ),
                        DataCell(
                          Text(
                            'SL ${pos.stopLoss != null ? TerminalFormatters.price(pos.stopLoss!) : '-'}\n'
                            'TP ${pos.takeProfit != null ? TerminalFormatters.price(pos.takeProfit!) : '-'}',
                            style: TerminalTheme.tabularStyle(
                              fontSize: 11,
                              fontWeight: FontWeight.w500,
                              color: TerminalColors.textSecondary,
                            ),
                          ),
                        ),
                        DataCell(
                          OutlinedButton(
                            onPressed: controller.isBusyAction
                                ? null
                                : () => controller.closePosition(
                                      pos.symbol,
                                      pos.market,
                                    ),
                            style: OutlinedButton.styleFrom(
                              foregroundColor: TerminalColors.loss,
                              side: BorderSide(
                                color: TerminalColors.loss.withValues(alpha: 0.5),
                              ),
                              padding: const EdgeInsets.symmetric(
                                horizontal: 10,
                                vertical: 6,
                              ),
                            ),
                            child: const Text('Fechar'),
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
    );
  }
}

class _ConsensusFeedPanel extends StatelessWidget {
  const _ConsensusFeedPanel({required this.signals});

  final List<ConsensusSignal> signals;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const TerminalSectionHeader(
              title: 'Feed Multi-Agente IA',
              subtitle: 'Votos Trend, MeanReversion, Breakout, LLM + RiskGuardian',
            ),
            const SizedBox(height: 12),
            if (signals.isEmpty)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 24),
                child: Center(
                  child: Text(
                    'Nenhum sinal gerado ainda. Clique em "Executar Ciclo Agora".',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: TerminalColors.textSecondary),
                  ),
                ),
              )
            else
              ListView.separated(
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                itemCount: signals.length,
                separatorBuilder: (_, _) => const SizedBox(height: 10),
                itemBuilder: (context, index) {
                  final sig = signals[index];
                  final actionColor = switch (sig.action) {
                    SignalAction.buy => TerminalColors.profit,
                    SignalAction.sell => TerminalColors.loss,
                    SignalAction.hold => TerminalColors.textSecondary,
                  };
                  return Container(
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: TerminalColors.bg,
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: TerminalColors.border),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                '${sig.symbol} • ${TerminalFormatters.price(sig.priceAtSignal)}',
                                style: TerminalTheme.tabularStyle(
                                  fontSize: 14,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ),
                            StatusPill(
                              label:
                                  '${sig.action.labelPt} ${(sig.confidence * 100).toStringAsFixed(0)}%',
                              color: actionColor,
                              compact: true,
                            ),
                          ],
                        ),
                        const SizedBox(height: 8),
                        Wrap(
                          spacing: 6,
                          runSpacing: 6,
                          children: sig.votes.map((vote) {
                            final vc = switch (vote.action) {
                              SignalAction.buy => TerminalColors.profit,
                              SignalAction.sell => TerminalColors.loss,
                              SignalAction.hold => TerminalColors.textSecondary,
                            };
                            return Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 8,
                                vertical: 4,
                              ),
                              decoration: BoxDecoration(
                                color: TerminalColors.surface,
                                borderRadius: BorderRadius.circular(6),
                                border: Border.all(
                                  color: vc.withValues(alpha: 0.4),
                                ),
                              ),
                              child: Text(
                                '${vote.displayName}: ${vote.action.labelPt} (${(vote.confidence * 100).toStringAsFixed(0)}%)',
                                style: TerminalTheme.tabularStyle(
                                  fontSize: 11,
                                  fontWeight: FontWeight.w600,
                                  color: vc,
                                ),
                              ),
                            );
                          }).toList(),
                        ),
                        const SizedBox(height: 8),
                        Row(
                          children: [
                            Icon(
                              sig.riskApproved
                                  ? Icons.verified_user_outlined
                                  : Icons.block,
                              size: 15,
                              color: sig.riskApproved
                                  ? TerminalColors.profit
                                  : TerminalColors.warning,
                            ),
                            const SizedBox(width: 6),
                            Expanded(
                              child: Text(
                                sig.riskApproved
                                    ? 'RiskGuardian: Aprovado'
                                    : 'RiskGuardian: Bloqueado (${sig.riskRejectionReason ?? "regra de risco"})',
                                style: TextStyle(
                                  fontSize: 11.5,
                                  fontWeight: FontWeight.w600,
                                  color: sig.riskApproved
                                      ? TerminalColors.profit
                                      : TerminalColors.warning,
                                ),
                              ),
                            ),
                            Text(
                              TerminalFormatters.timeShort(sig.createdAt),
                              style: const TextStyle(
                                color: TerminalColors.textMuted,
                                fontSize: 11,
                              ),
                            ),
                          ],
                        ),
                        if (sig.reasoningSummary.isNotEmpty) ...[
                          const SizedBox(height: 6),
                          Text(
                            sig.reasoningSummary,
                            style: const TextStyle(
                              color: TerminalColors.textSecondary,
                              fontSize: 12,
                            ),
                          ),
                        ],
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
