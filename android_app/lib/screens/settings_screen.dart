// ignore: deprecated_member_use
import 'package:flutter/material.dart';

import '../models/models.dart';
import '../state/trader_controller.dart';
import '../theme/terminal_theme.dart';
import '../widgets/broker_vault_card.dart';
import '../widgets/status_badges.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key, required this.controller});

  final TraderController controller;

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  late TextEditingController _urlCtrl;
  late TextEditingController _tokenCtrl;
  late String _lastSyncedUrl;
  late String _lastSyncedToken;
  bool _obscureToken = true;

  late BrokerMode _broker;
  late bool _liveTradingEnabled;
  late bool _useLlmAgent;
  late double _tickIntervalSeconds;
  late double _stopLossPct;
  late double _takeProfitPct;
  late double _maxPositionPct;
  late double _maxTotalExposurePct;
  late double _maxDailyLossPct;
  late double _minSignalConfidence;

  @override
  void initState() {
    super.initState();
    _lastSyncedUrl = widget.controller.serverUrl;
    _lastSyncedToken = widget.controller.apiToken;
    _urlCtrl = TextEditingController(text: _lastSyncedUrl);
    _tokenCtrl = TextEditingController(text: _lastSyncedToken);
    _syncFromConfig(widget.controller.config);
  }

  @override
  void didUpdateWidget(covariant SettingsScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.controller.serverUrl != _lastSyncedUrl &&
        _urlCtrl.text == _lastSyncedUrl) {
      _lastSyncedUrl = widget.controller.serverUrl;
      _urlCtrl.text = _lastSyncedUrl;
    }
    if (widget.controller.apiToken != _lastSyncedToken &&
        _tokenCtrl.text == _lastSyncedToken) {
      _lastSyncedToken = widget.controller.apiToken;
      _tokenCtrl.text = _lastSyncedToken;
    }
  }

  void _syncFromConfig(BotConfig cfg) {
    _broker = cfg.broker;
    _liveTradingEnabled = cfg.liveTradingEnabled;
    _useLlmAgent = cfg.useLlmAgent;
    _tickIntervalSeconds = cfg.tickIntervalSeconds.toDouble().clamp(5, 300);
    _stopLossPct = (cfg.risk.stopLossPct * 100).clamp(0.5, 25.0);
    _takeProfitPct = (cfg.risk.takeProfitPct * 100).clamp(1.0, 50.0);
    _maxPositionPct = (cfg.risk.maxPositionPct * 100).clamp(2.0, 50.0);
    _maxTotalExposurePct =
        (cfg.risk.maxTotalExposurePct * 100).clamp(10.0, 100.0);
    _maxDailyLossPct = (cfg.risk.maxDailyLossPct * 100).clamp(0.5, 20.0);
    _minSignalConfidence =
        (cfg.risk.minSignalConfidence * 100).clamp(20.0, 95.0);
  }

  @override
  void dispose() {
    _urlCtrl.dispose();
    _tokenCtrl.dispose();
    super.dispose();
  }

  Future<void> _saveConnection() async {
    final ok = await widget.controller.saveConnection(
      serverUrl: _urlCtrl.text,
      apiToken: _tokenCtrl.text,
    );
    if (!mounted) return;
    if (ok) {
      _lastSyncedUrl = widget.controller.serverUrl;
      _lastSyncedToken = widget.controller.apiToken;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Endereço e token seguro atualizados.'),
          backgroundColor: TerminalColors.profit,
        ),
      );
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            widget.controller.lastError ?? 'URL do servidor inválida.',
          ),
          backgroundColor: TerminalColors.loss,
        ),
      );
    }
  }

  Future<void> _testConnection() async {
    final ok = await widget.controller.saveConnection(
      serverUrl: _urlCtrl.text,
      apiToken: _tokenCtrl.text,
    );
    if (!ok) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            widget.controller.lastError ?? 'URL do servidor inválida.',
          ),
          backgroundColor: TerminalColors.loss,
        ),
      );
      return;
    }
    _lastSyncedUrl = widget.controller.serverUrl;
    _lastSyncedToken = widget.controller.apiToken;
    final res = await widget.controller.testConnection();
    if (!mounted) return;
    if (res != null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            'Conectado! Status: ${res.status} • Broker: ${res.broker.shortBadge}',
          ),
          backgroundColor: TerminalColors.profit,
        ),
      );
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            widget.controller.lastError ?? 'Falha ao conectar no servidor.',
          ),
          backgroundColor: TerminalColors.loss,
        ),
      );
    }
  }

  Future<void> _onBrokerSelected(BrokerMode next) async {
    if (next == _broker) return;
    if (!next.isLive) {
      setState(() {
        _broker = next;
        _liveTradingEnabled = false;
      });
      return;
    }

    final firstConfirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: TerminalColors.surface,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(14),
          side: const BorderSide(color: TerminalColors.loss, width: 1.5),
        ),
        title: Row(
          children: [
            const Icon(Icons.warning_amber_rounded, color: TerminalColors.loss),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                'Selecionar ${next.labelPt}?',
                style: const TextStyle(color: TerminalColors.textPrimary),
              ),
            ),
          ],
        ),
        content: Text(
          'Atenção (1ª Confirmação): o modo ${next.labelPt} executa ordens reais com dinheiro da sua conta na corretora.\n\n'
          'Para ativar, você também precisará marcar a confirmação de Live Trading e confirmar novamente ao salvar.',
          style: const TextStyle(
            color: TerminalColors.textSecondary,
            fontSize: 13.5,
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancelar'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: TerminalColors.loss,
              foregroundColor: Colors.white,
            ),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Prosseguir para Modo LIVE'),
          ),
        ],
      ),
    );

    if (firstConfirmed == true && mounted) {
      setState(() {
        _broker = next;
      });
    }
  }

  Future<void> _saveBotConfig() async {
    if (_broker.isLive) {
      if (!_liveTradingEnabled) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Marque a caixa de confirmação de conta REAL antes de ativar o modo LIVE.',
            ),
            backgroundColor: TerminalColors.loss,
          ),
        );
        return;
      }

      final secondConfirmed = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          backgroundColor: TerminalColors.surface,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(14),
            side: const BorderSide(color: TerminalColors.loss, width: 1.5),
          ),
          title: const Row(
            children: [
              Icon(Icons.gpp_maybe, color: TerminalColors.loss),
              SizedBox(width: 8),
              Expanded(
                child: Text(
                  'Confirmação Final — Modo LIVE',
                  style: TextStyle(color: TerminalColors.textPrimary),
                ),
              ),
            ],
          ),
          content: Text(
            '2ª Confirmação obrigatória: você está prestes a ativar "${_broker.labelPt}" com capital REAL.\n\n'
            'Certifique-se de que os limites do RiskGuardian e LIVE_TRADING_ENABLED=true estão corretos.',
            style: const TextStyle(
              color: TerminalColors.textSecondary,
              fontSize: 13.5,
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: const Text('Cancelar'),
            ),
            FilledButton(
              style: FilledButton.styleFrom(
                backgroundColor: TerminalColors.loss,
                foregroundColor: Colors.white,
              ),
              onPressed: () => Navigator.of(ctx).pop(true),
              child: Text('ATIVAR ${_broker.shortBadge}'),
            ),
          ],
        ),
      );

      if (secondConfirmed != true || !mounted) return;
    }

    final current = widget.controller.config;
    final updated = current.copyWith(
      broker: _broker,
      liveTradingEnabled: _broker.isLive ? _liveTradingEnabled : false,
      tickIntervalSeconds: _tickIntervalSeconds.round(),
      useLlmAgent: _useLlmAgent,
      risk: current.risk.copyWith(
        stopLossPct: _stopLossPct / 100.0,
        takeProfitPct: _takeProfitPct / 100.0,
        maxPositionPct: _maxPositionPct / 100.0,
        maxTotalExposurePct: _maxTotalExposurePct / 100.0,
        maxDailyLossPct: _maxDailyLossPct / 100.0,
        minSignalConfidence: _minSignalConfidence / 100.0,
      ),
    );
    await widget.controller.saveConfig(updated);
    if (!mounted) return;
    final err = widget.controller.lastError;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(err ?? 'Parâmetros de risco e corretora salvos.'),
        backgroundColor:
            err != null ? TerminalColors.loss : TerminalColors.profit,
      ),
    );
  }

  Future<void> _confirmResetPaper() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: TerminalColors.surface,
        title: const Text('Resetar Carteira Paper?'),
        content: const Text(
          'Todas as posições, trades e histórico paper serão reiniciados para o capital inicial.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancelar'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: TerminalColors.warning,
              foregroundColor: const Color(0xFF06130E),
            ),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Resetar Carteira'),
          ),
        ],
      ),
    );
    if (confirmed == true) {
      await widget.controller.resetPaperPortfolio();
      if (!mounted) return;
      final msg = widget.controller.lastError ??
          widget.controller.lastNotice ??
          'Carteira resetada.';
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));
    }
  }

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final isWide = constraints.maxWidth >= 900;

        final connectionColumn = Column(
          children: [
            _ConnectionCard(
              controller: widget.controller,
              urlCtrl: _urlCtrl,
              tokenCtrl: _tokenCtrl,
              obscureToken: _obscureToken,
              onToggleObscure: () =>
                  setState(() => _obscureToken = !_obscureToken),
              onSave: _saveConnection,
              onTest: _testConnection,
            ),
            const SizedBox(height: 16),
            const _OciHttpsGuideCard(),
            const SizedBox(height: 16),
            const _TabS8GuideCard(),
          ],
        );

        final riskAndBrokerColumn = Column(
          children: [
            _BrokerCard(
              broker: _broker,
              liveTradingEnabled: _liveTradingEnabled,
              useLlmAgent: _useLlmAgent,
              onBrokerChanged: _onBrokerSelected,
              onLiveEnabledChanged: (v) =>
                  setState(() => _liveTradingEnabled = v),
              onUseLlmChanged: (v) => setState(() => _useLlmAgent = v),
            ),
            const SizedBox(height: 16),
            BrokerVaultCard(controller: widget.controller),
            const SizedBox(height: 16),
            _RiskSlidersCard(
              stopLossPct: _stopLossPct,
              takeProfitPct: _takeProfitPct,
              maxPositionPct: _maxPositionPct,
              maxTotalExposurePct: _maxTotalExposurePct,
              maxDailyLossPct: _maxDailyLossPct,
              minSignalConfidence: _minSignalConfidence,
              tickIntervalSeconds: _tickIntervalSeconds,
              busy: widget.controller.isBusyAction,
              onStopLossChanged: (v) => setState(() => _stopLossPct = v),
              onTakeProfitChanged: (v) => setState(() => _takeProfitPct = v),
              onMaxPosChanged: (v) => setState(() => _maxPositionPct = v),
              onMaxExpChanged: (v) => setState(() => _maxTotalExposurePct = v),
              onMaxDailyLossChanged: (v) =>
                  setState(() => _maxDailyLossPct = v),
              onMinConfChanged: (v) =>
                  setState(() => _minSignalConfidence = v),
              onIntervalChanged: (v) =>
                  setState(() => _tickIntervalSeconds = v),
              onSave: _saveBotConfig,
              onResetPaper: _confirmResetPaper,
            ),
          ],
        );

        return SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: isWide
              ? Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(flex: 5, child: connectionColumn),
                    const SizedBox(width: 16),
                    Expanded(flex: 5, child: riskAndBrokerColumn),
                  ],
                )
              : Column(
                  children: [
                    connectionColumn,
                    const SizedBox(height: 16),
                    riskAndBrokerColumn,
                  ],
                ),
        );
      },
    );
  }
}

class _ConnectionCard extends StatelessWidget {
  const _ConnectionCard({
    required this.controller,
    required this.urlCtrl,
    required this.tokenCtrl,
    required this.obscureToken,
    required this.onToggleObscure,
    required this.onSave,
    required this.onTest,
  });

  final TraderController controller;
  final TextEditingController urlCtrl;
  final TextEditingController tokenCtrl;
  final bool obscureToken;
  final VoidCallback onToggleObscure;
  final VoidCallback onSave;
  final VoidCallback onTest;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const TerminalSectionHeader(
              title: 'Conexão com Servidor & Modo Demo',
              subtitle: 'Conecte o Samsung Tab S8+ ao backend FastAPI no Mac Mini',
            ),
            const SizedBox(height: 12),
            SwitchListTile(
              value: controller.demoMode,
              onChanged: (v) => controller.setDemoMode(v),
              contentPadding: EdgeInsets.zero,
              activeThumbColor: TerminalColors.accent,
              title: const Text(
                'Modo Demo Offline',
                style: TextStyle(
                  color: TerminalColors.textPrimary,
                  fontWeight: FontWeight.w700,
                ),
              ),
              subtitle: const Text(
                'Simula cotações, votos multi-agente, ordens e backtest localmente sem servidor',
                style: TextStyle(
                  color: TerminalColors.textSecondary,
                  fontSize: 12,
                ),
              ),
            ),
            const Divider(color: TerminalColors.border),
            const SizedBox(height: 10),
            TextField(
              controller: urlCtrl,
              decoration: const InputDecoration(
                labelText: 'URL do Servidor (Backend API)',
                hintText:
                    'https://seu-dominio.nip.io ou http://127.0.0.1:8000',
                prefixIcon: Icon(Icons.dns_outlined),
              ),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: tokenCtrl,
              obscureText: obscureToken,
              decoration: InputDecoration(
                labelText: 'Bearer API Token (48+ chars — Android Keystore)',
                hintText:
                    'Token salvo criptografado no Keystore (APP_API_TOKEN)',
                prefixIcon: const Icon(Icons.key_outlined),
                suffixIcon: IconButton(
                  onPressed: onToggleObscure,
                  icon: Icon(
                    obscureToken ? Icons.visibility : Icons.visibility_off,
                  ),
                ),
              ),
            ),
            const SizedBox(height: 14),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                FilledButton.icon(
                  onPressed: onSave,
                  icon: const Icon(Icons.save_outlined, size: 18),
                  label: const Text('Salvar Endereço'),
                ),
                OutlinedButton.icon(
                  onPressed: onTest,
                  icon: const Icon(Icons.network_check, size: 18),
                  label: const Text('Testar Conexão'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _OciHttpsGuideCard extends StatelessWidget {
  const _OciHttpsGuideCard();

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: const [
            TerminalSectionHeader(
              title: 'Oracle Cloud (OCI HTTPS + Bearer Token)',
              subtitle:
                  'Conexão criptografada de produção para o Samsung Tab S8+',
            ),
            SizedBox(height: 12),
            Text(
              '1. Endpoint HTTPS obrigatório em Release:',
              style: TextStyle(
                color: TerminalColors.profit,
                fontWeight: FontWeight.w700,
              ),
            ),
            SizedBox(height: 4),
            Text(
              '• Informe `https://<dominio-ou-ip>.nip.io` (ou `https://trader.seudominio.com`) com TLS válido na OCI.\n'
              '• Builds APK Release bloqueiam HTTP remoto automaticamente (OWASP MASVS), permitindo `http://127.0.0.1:8000` apenas para `adb reverse` via cabo USB.',
              style: TextStyle(
                color: TerminalColors.textSecondary,
                fontSize: 12.5,
                height: 1.45,
              ),
            ),
            SizedBox(height: 12),
            Text(
              '2. Bearer Token (48+ caracteres) no Android Keystore:',
              style: TextStyle(
                color: TerminalColors.accent,
                fontWeight: FontWeight.w700,
              ),
            ),
            SizedBox(height: 4),
            Text(
              '• Gere um token forte com 48+ caracteres (`APP_API_TOKEN` no `.env` do servidor OCI).\n'
              '• Cole no campo acima e toque em "Testar Conexão". O token é armazenado exclusivamente no Android Keystore criptografado (`FlutterSecureStorage`) e enviado via `Authorization: Bearer` + `wss://`.',
              style: TextStyle(
                color: TerminalColors.textSecondary,
                fontSize: 12.5,
                height: 1.45,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TabS8GuideCard extends StatelessWidget {
  const _TabS8GuideCard();

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: const [
            TerminalSectionHeader(
              title: 'Guia Rápido — Samsung Galaxy Tab S8+',
              subtitle: 'Duas formas fáceis de conectar ao Mac Mini',
            ),
            SizedBox(height: 12),
            Text(
              '1. Via Wi-Fi LAN (sem cabo):',
              style: TextStyle(
                color: TerminalColors.accent,
                fontWeight: FontWeight.w700,
              ),
            ),
            SizedBox(height: 4),
            Text(
              '• No Mac Mini, descubra o IP local (Ajustes > Rede ou `ipconfig getifaddr en0`).\n'
              '• Inicie o backend escutando em `0.0.0.0:8000`.\n'
              '• Preencha acima: `http://<IP-DO-MAC>:8000` e toque em "Testar Conexão".',
              style: TextStyle(
                color: TerminalColors.textSecondary,
                fontSize: 12.5,
                height: 1.45,
              ),
            ),
            SizedBox(height: 12),
            Text(
              '2. Via Cabo USB (adb reverse):',
              style: TextStyle(
                color: TerminalColors.profit,
                fontWeight: FontWeight.w700,
              ),
            ),
            SizedBox(height: 4),
            Text(
              '• Conecte o Tab S8+ via USB-C com Depuração USB ativada.\n'
              '• Rode no Mac Mini: `adb reverse tcp:8000 tcp:8000`\n'
              '• Use a URL padrão `http://127.0.0.1:8000` aqui no aplicativo.',
              style: TextStyle(
                color: TerminalColors.textSecondary,
                fontSize: 12.5,
                height: 1.45,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _BrokerCard extends StatelessWidget {
  const _BrokerCard({
    required this.broker,
    required this.liveTradingEnabled,
    required this.useLlmAgent,
    required this.onBrokerChanged,
    required this.onLiveEnabledChanged,
    required this.onUseLlmChanged,
  });

  final BrokerMode broker;
  final bool liveTradingEnabled;
  final bool useLlmAgent;
  final ValueChanged<BrokerMode> onBrokerChanged;
  final ValueChanged<bool> onLiveEnabledChanged;
  final ValueChanged<bool> onUseLlmChanged;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const TerminalSectionHeader(
              title: 'Corretora & Agente LLM',
              subtitle: 'Escolha o ambiente de execução e inteligência',
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<BrokerMode>(
              key: const Key('broker_mode_dropdown'),
              isExpanded: true,
              initialValue: broker,
              decoration: const InputDecoration(labelText: 'Modo de Execução'),
              items: BrokerMode.values
                  .map(
                    (b) => DropdownMenuItem(
                      value: b,
                      child: Row(
                        children: [
                          Expanded(
                            child: Text(
                              b.labelPt,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          const SizedBox(width: 8),
                          StatusPill(
                            label: b.isLive
                                ? 'LIVE'
                                : (b.isTestnetOrDemo ? 'TESTNET/DEMO' : 'PAPER'),
                            color: b.isLive
                                ? TerminalColors.loss
                                : (b.isTestnetOrDemo
                                    ? TerminalColors.warning
                                    : TerminalColors.accent),
                            compact: true,
                          ),
                        ],
                      ),
                    ),
                  )
                  .toList(),
              onChanged: (v) {
                if (v != null) onBrokerChanged(v);
              },
            ),
            if (broker.isLive) ...[
              const SizedBox(height: 12),
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: TerminalColors.loss.withValues(alpha: 0.14),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(
                    color: TerminalColors.loss.withValues(alpha: 0.6),
                  ),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Row(
                      children: [
                        Icon(Icons.warning_amber_rounded,
                            color: TerminalColors.loss),
                        SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            'ATENÇÃO: Modo LIVE utiliza dinheiro REAL!',
                            style: TextStyle(
                              color: TerminalColors.loss,
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    const Text(
                      'Exige LIVE_TRADING_ENABLED=true no .env do servidor além da confirmação abaixo.',
                      style: TextStyle(
                        color: TerminalColors.textSecondary,
                        fontSize: 12,
                      ),
                    ),
                    Material(
                      type: MaterialType.transparency,
                      child: CheckboxListTile(
                        value: liveTradingEnabled,
                        onChanged: (v) => onLiveEnabledChanged(v ?? false),
                        contentPadding: EdgeInsets.zero,
                        activeColor: TerminalColors.loss,
                        title: const Text(
                          'Confirmo operação em conta REAL (Live Trading)',
                          style: TextStyle(fontSize: 13),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ],
            const SizedBox(height: 8),
            SwitchListTile(
              value: useLlmAgent,
              onChanged: onUseLlmChanged,
              contentPadding: EdgeInsets.zero,
              title: const Text('Ativar Agente LLM no Consenso'),
              subtitle: const Text(
                'Combina análise qualitativa LLM com Trend, MeanReversion e Breakout',
                style: TextStyle(
                  color: TerminalColors.textSecondary,
                  fontSize: 12,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _RiskSlidersCard extends StatelessWidget {
  const _RiskSlidersCard({
    required this.stopLossPct,
    required this.takeProfitPct,
    required this.maxPositionPct,
    required this.maxTotalExposurePct,
    required this.maxDailyLossPct,
    required this.minSignalConfidence,
    required this.tickIntervalSeconds,
    required this.busy,
    required this.onStopLossChanged,
    required this.onTakeProfitChanged,
    required this.onMaxPosChanged,
    required this.onMaxExpChanged,
    required this.onMaxDailyLossChanged,
    required this.onMinConfChanged,
    required this.onIntervalChanged,
    required this.onSave,
    required this.onResetPaper,
  });

  final double stopLossPct;
  final double takeProfitPct;
  final double maxPositionPct;
  final double maxTotalExposurePct;
  final double maxDailyLossPct;
  final double minSignalConfidence;
  final double tickIntervalSeconds;
  final bool busy;

  final ValueChanged<double> onStopLossChanged;
  final ValueChanged<double> onTakeProfitChanged;
  final ValueChanged<double> onMaxPosChanged;
  final ValueChanged<double> onMaxExpChanged;
  final ValueChanged<double> onMaxDailyLossChanged;
  final ValueChanged<double> onMinConfChanged;
  final ValueChanged<double> onIntervalChanged;
  final VoidCallback onSave;
  final VoidCallback onResetPaper;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const TerminalSectionHeader(
              title: 'Gerenciamento de Risco (RiskGuardian)',
              subtitle: 'Limites rígidos aplicados antes de qualquer execução',
            ),
            const SizedBox(height: 12),
            _SliderRow(
              label: 'Stop-Loss %',
              valueLabel: '${stopLossPct.toStringAsFixed(1)}%',
              value: stopLossPct,
              min: 0.5,
              max: 20.0,
              divisions: 39,
              onChanged: onStopLossChanged,
            ),
            _SliderRow(
              label: 'Take-Profit %',
              valueLabel: '${takeProfitPct.toStringAsFixed(1)}%',
              value: takeProfitPct,
              min: 1.0,
              max: 40.0,
              divisions: 78,
              onChanged: onTakeProfitChanged,
            ),
            _SliderRow(
              label: 'Max Posição %',
              valueLabel: '${maxPositionPct.toStringAsFixed(0)}%',
              value: maxPositionPct,
              min: 2.0,
              max: 50.0,
              divisions: 48,
              onChanged: onMaxPosChanged,
            ),
            _SliderRow(
              label: 'Max Exposição %',
              valueLabel: '${maxTotalExposurePct.toStringAsFixed(0)}%',
              value: maxTotalExposurePct,
              min: 10.0,
              max: 100.0,
              divisions: 18,
              onChanged: onMaxExpChanged,
            ),
            _SliderRow(
              label: 'Perda Diária Máx %',
              valueLabel: '${maxDailyLossPct.toStringAsFixed(1)}%',
              value: maxDailyLossPct,
              min: 0.5,
              max: 15.0,
              divisions: 29,
              onChanged: onMaxDailyLossChanged,
            ),
            _SliderRow(
              label: 'Confiança Mínima',
              valueLabel: '${minSignalConfidence.toStringAsFixed(0)}%',
              value: minSignalConfidence,
              min: 25.0,
              max: 95.0,
              divisions: 14,
              onChanged: onMinConfChanged,
            ),
            _SliderRow(
              label: 'Intervalo do Bot',
              valueLabel: '${tickIntervalSeconds.round()}s',
              value: tickIntervalSeconds,
              min: 5.0,
              max: 300.0,
              divisions: 59,
              onChanged: onIntervalChanged,
            ),
            const SizedBox(height: 12),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                FilledButton.icon(
                  onPressed: busy ? null : onSave,
                  style: FilledButton.styleFrom(
                    backgroundColor: TerminalColors.profit,
                    foregroundColor: const Color(0xFF031911),
                  ),
                  icon: const Icon(Icons.check_circle_outline),
                  label: const Text(
                    'Salvar Configurações',
                    style: TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
                OutlinedButton.icon(
                  onPressed: busy ? null : onResetPaper,
                  style: OutlinedButton.styleFrom(
                    foregroundColor: TerminalColors.warning,
                    side: BorderSide(
                      color: TerminalColors.warning.withValues(alpha: 0.5),
                    ),
                  ),
                  icon: const Icon(Icons.restart_alt),
                  label: const Text('Resetar Carteira Paper'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _SliderRow extends StatelessWidget {
  const _SliderRow({
    required this.label,
    required this.valueLabel,
    required this.value,
    required this.min,
    required this.max,
    required this.divisions,
    required this.onChanged,
  });

  final String label;
  final String valueLabel;
  final double value;
  final double min;
  final double max;
  final int divisions;
  final ValueChanged<double> onChanged;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Text(
              label,
              style: const TextStyle(
                color: TerminalColors.textSecondary,
                fontSize: 13,
              ),
            ),
            Text(
              valueLabel,
              style: TerminalTheme.tabularStyle(
                fontSize: 13.5,
                color: TerminalColors.accent,
              ),
            ),
          ],
        ),
        Slider(
          value: value.clamp(min, max),
          min: min,
          max: max,
          divisions: divisions,
          onChanged: onChanged,
        ),
      ],
    );
  }
}
