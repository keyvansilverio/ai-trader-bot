// ignore: deprecated_member_use
import 'package:flutter/material.dart';

import '../state/trader_controller.dart';
import '../theme/terminal_theme.dart';
import 'status_badges.dart';

Future<void> showKillSwitchDialog(
  BuildContext context,
  TraderController controller,
) async {
  final isCurrentlyActive = controller.dashboard?.killSwitchActive ?? false;
  var closeAllPositions = true;

  final confirmed = await showDialog<bool>(
    context: context,
    builder: (ctx) {
      return StatefulBuilder(
        builder: (ctx, setLocalState) {
          return AlertDialog(
            backgroundColor: TerminalColors.surface,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(14),
              side: BorderSide(
                color: isCurrentlyActive
                    ? TerminalColors.warning
                    : TerminalColors.loss,
                width: 1.5,
              ),
            ),
            title: Row(
              children: [
                Icon(
                  isCurrentlyActive
                      ? Icons.shield_outlined
                      : Icons.warning_amber_rounded,
                  color: isCurrentlyActive
                      ? TerminalColors.warning
                      : TerminalColors.loss,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    isCurrentlyActive
                        ? 'Desativar Kill Switch?'
                        : 'Acionar KILL SWITCH de Emergência?',
                    style: const TextStyle(
                      color: TerminalColors.textPrimary,
                      fontSize: 17,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ],
            ),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  isCurrentlyActive
                      ? 'Isso removerá o bloqueio de emergência. O robô permanecerá parado até você clicar em Iniciar.'
                      : 'Esta ação interrompe imediatamente o robô autônomo e bloqueia todas as novas ordens.',
                  style: const TextStyle(
                    color: TerminalColors.textSecondary,
                    fontSize: 13.5,
                  ),
                ),
                if (!isCurrentlyActive) ...[
                  const SizedBox(height: 12),
                  CheckboxListTile(
                    value: closeAllPositions,
                    onChanged: (v) =>
                        setLocalState(() => closeAllPositions = v ?? true),
                    contentPadding: EdgeInsets.zero,
                    activeColor: TerminalColors.loss,
                    title: const Text(
                      'Liquidar todas as posições abertas a mercado',
                      style: TextStyle(
                        color: TerminalColors.textPrimary,
                        fontSize: 13.5,
                      ),
                    ),
                  ),
                ],
              ],
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(ctx).pop(false),
                child: const Text('Cancelar'),
              ),
              FilledButton(
                style: FilledButton.styleFrom(
                  backgroundColor: isCurrentlyActive
                      ? TerminalColors.warning
                      : TerminalColors.loss,
                  foregroundColor: Colors.white,
                ),
                onPressed: () => Navigator.of(ctx).pop(true),
                child: Text(
                  isCurrentlyActive
                      ? 'Desativar Bloqueio'
                      : 'CONFIRMAR KILL SWITCH',
                ),
              ),
            ],
          );
        },
      );
    },
  );

  if (confirmed == true) {
    await controller.triggerKillSwitch(
      activate: !isCurrentlyActive,
      closeAllPositions: closeAllPositions,
    );
  }
}

class TabletShell extends StatelessWidget {
  const TabletShell({
    super.key,
    required this.controller,
    required this.selectedIndex,
    required this.onSelectIndex,
    required this.body,
  });

  final TraderController controller;
  final int selectedIndex;
  final ValueChanged<int> onSelectIndex;
  final Widget body;

  static const _destinations = [
    (icon: Icons.dashboard_outlined, activeIcon: Icons.dashboard, label: 'Dashboard'),
    (
      icon: Icons.candlestick_chart_outlined,
      activeIcon: Icons.candlestick_chart,
      label: 'Mercado & Ordens'
    ),
    (
      icon: Icons.analytics_outlined,
      activeIcon: Icons.analytics,
      label: 'Análises & Backtest'
    ),
    (
      icon: Icons.settings_outlined,
      activeIcon: Icons.settings,
      label: 'Configurações'
    ),
  ];

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final isWideTablet = constraints.maxWidth >= 900;

        return Scaffold(
          backgroundColor: TerminalColors.bg,
          bottomNavigationBar: isWideTablet
              ? null
              : NavigationBar(
                  selectedIndex: selectedIndex,
                  onDestinationSelected: onSelectIndex,
                  destinations: [
                    for (final d in _destinations)
                      NavigationDestination(
                        icon: Icon(d.icon),
                        selectedIcon: Icon(d.activeIcon),
                        label: d.label,
                      ),
                  ],
                ),
          body: SafeArea(
            child: Column(
              children: [
                _TopStatusBar(
                  controller: controller,
                  compact: !isWideTablet,
                ),
                const Divider(height: 1, color: TerminalColors.border),
                Expanded(
                  child: Row(
                    children: [
                      if (isWideTablet) ...[
                        NavigationRail(
                          extended: true,
                          minExtendedWidth: 218,
                          selectedIndex: selectedIndex,
                          onDestinationSelected: onSelectIndex,
                          leading: Padding(
                            padding: const EdgeInsets.fromLTRB(16, 14, 16, 10),
                            child: Row(
                              children: [
                                Container(
                                  width: 30,
                                  height: 30,
                                  decoration: BoxDecoration(
                                    color: TerminalColors.accent
                                        .withValues(alpha: 0.16),
                                    borderRadius: BorderRadius.circular(8),
                                    border: Border.all(
                                      color: TerminalColors.accent
                                          .withValues(alpha: 0.5),
                                    ),
                                  ),
                                  child: const Icon(
                                    Icons.auto_graph,
                                    size: 18,
                                    color: TerminalColors.accent,
                                  ),
                                ),
                                const SizedBox(width: 10),
                                const Text(
                                  'AI TRADER',
                                  style: TextStyle(
                                    color: TerminalColors.textPrimary,
                                    fontWeight: FontWeight.w800,
                                    fontSize: 14,
                                    letterSpacing: 1.0,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          destinations: [
                            for (final d in _destinations)
                              NavigationRailDestination(
                                icon: Icon(d.icon),
                                selectedIcon: Icon(d.activeIcon),
                                label: Text(d.label),
                              ),
                          ],
                        ),
                        const VerticalDivider(
                          width: 1,
                          color: TerminalColors.border,
                        ),
                      ],
                      Expanded(child: body),
                    ],
                  ),
                ),
              ],
            ),
          ),
        );
      },
    );
  }
}

class _TopStatusBar extends StatelessWidget {
  const _TopStatusBar({
    required this.controller,
    required this.compact,
  });

  final TraderController controller;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final dash = controller.dashboard;
    final status = controller.connectionStatus;
    final statusColor = switch (status) {
      ConnectionStatus.live => TerminalColors.profit,
      ConnectionStatus.demo => TerminalColors.accent,
      ConnectionStatus.offline => TerminalColors.loss,
    };

    final broker = dash?.broker ?? controller.config.broker;
    final brokerColor = broker.isLive
        ? TerminalColors.loss
        : (broker.isTestnetOrDemo
            ? TerminalColors.warning
            : TerminalColors.accent);

    final running = dash?.botRunning ?? false;
    final killActive = dash?.killSwitchActive ?? false;
    final equity = dash?.totalEquity ?? 0.0;

    return Container(
      color: TerminalColors.surface,
      padding: EdgeInsets.symmetric(
        horizontal: compact ? 10 : 16,
        vertical: 8,
      ),
      child: Row(
        children: [
          if (compact) ...[
            const Icon(
              Icons.auto_graph,
              size: 18,
              color: TerminalColors.accent,
            ),
            const SizedBox(width: 6),
          ],
          Expanded(
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  StatusPill(
                    label: status.label,
                    color: statusColor,
                    icon: status == ConnectionStatus.live
                        ? Icons.wifi
                        : (status == ConnectionStatus.demo
                            ? Icons.science_outlined
                            : Icons.cloud_off),
                    compact: compact,
                  ),
                  const SizedBox(width: 8),
                  StatusPill(
                    label: broker.shortBadge,
                    color: brokerColor,
                    icon: broker.isLive
                        ? Icons.bolt
                        : (broker.isTestnetOrDemo
                            ? Icons.science_outlined
                            : null),
                    compact: compact,
                  ),
                  const SizedBox(width: 12),
                  Text(
                    'Patrimônio: ',
                    style: TextStyle(
                      color: TerminalColors.textSecondary,
                      fontSize: compact ? 12 : 13,
                    ),
                  ),
                  Text(
                    TerminalFormatters.usd(equity),
                    style: TerminalTheme.tabularStyle(
                      fontSize: compact ? 13 : 15,
                      fontWeight: FontWeight.w700,
                      color: TerminalColors.textPrimary,
                    ),
                  ),
                  if (killActive) ...[
                    const SizedBox(width: 10),
                    StatusPill(
                      label: 'KILL SWITCH ATIVO',
                      color: TerminalColors.loss,
                      icon: Icons.gpp_bad,
                      compact: compact,
                    ),
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(width: 8),
          FilledButton.tonalIcon(
            onPressed: controller.isBusyAction
                ? null
                : () => controller.toggleBotRunning(),
            style: FilledButton.styleFrom(
              backgroundColor: running
                  ? TerminalColors.warning.withValues(alpha: 0.16)
                  : TerminalColors.profit.withValues(alpha: 0.16),
              foregroundColor:
                  running ? TerminalColors.warning : TerminalColors.profit,
              padding: EdgeInsets.symmetric(
                horizontal: compact ? 10 : 14,
                vertical: 8,
              ),
            ),
            icon: Icon(
              running ? Icons.pause_rounded : Icons.play_arrow_rounded,
              size: 18,
            ),
            label: Text(
              running ? 'Pausar' : 'Iniciar',
              style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 12.5),
            ),
          ),
          const SizedBox(width: 8),
          FilledButton.icon(
            onPressed: controller.isBusyAction
                ? null
                : () => showKillSwitchDialog(context, controller),
            style: FilledButton.styleFrom(
              backgroundColor: TerminalColors.loss,
              foregroundColor: Colors.white,
              padding: EdgeInsets.symmetric(
                horizontal: compact ? 10 : 14,
                vertical: 8,
              ),
            ),
            icon: const Icon(Icons.power_settings_new, size: 17),
            label: Text(
              compact ? 'KILL' : 'KILL SWITCH',
              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 12),
            ),
          ),
        ],
      ),
    );
  }
}
