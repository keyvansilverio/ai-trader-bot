// ignore: deprecated_member_use
import 'package:flutter/material.dart';

import '../models/models.dart';
import '../state/trader_controller.dart';
import '../theme/terminal_theme.dart';
import 'status_badges.dart';

const List<BrokerInfo> kFallbackBrokers = [
  BrokerInfo(
    provider: 'toro',
    displayName: 'Toro',
    modes: [BrokerMode.toroDemo, BrokerMode.toroLive],
    supportedMarkets: [MarketType.b3Stock],
    requiresPassphrase: false,
    notes:
        'Toro Investimentos (B3 Brasil) via Bridge MetaTrader 5 gratuito com corretagem zero.',
  ),
  BrokerInfo(
    provider: 'b3_mt5',
    displayName: 'Clear/Rico/XP (MT5)',
    modes: [BrokerMode.b3Mt5Demo, BrokerMode.b3Mt5Live],
    supportedMarkets: [MarketType.b3Stock],
    requiresPassphrase: false,
    notes: 'Clear, Rico, XP ou Genial na B3 via Bridge MetaTrader 5 gratuito.',
  ),
  BrokerInfo(
    provider: 'mercadobitcoin',
    displayName: 'Mercado Bitcoin',
    modes: [BrokerMode.mercadobitcoinLive],
    supportedMarkets: [MarketType.crypto],
    baseUrlLive: 'https://api.mercadobitcoin.net/api/v4',
    requiresPassphrase: false,
    notes: 'Exchange brasileira (API v4): opera pares em BRL via Login/Password API v4.',
  ),
  BrokerInfo(
    provider: 'foxbit',
    displayName: 'Foxbit',
    modes: [BrokerMode.foxbitLive],
    supportedMarkets: [MarketType.crypto],
    baseUrlLive: 'https://api.foxbit.com.br/rest/v3',
    requiresPassphrase: false,
    notes: 'Exchange brasileira (API v3): opera pares em BRL via API Key e Secret.',
  ),
  BrokerInfo(
    provider: 'binance',
    displayName: 'Binance',
    modes: [BrokerMode.binanceTestnet, BrokerMode.binanceLive],
    supportedMarkets: [MarketType.crypto],
    baseUrlTestnet: 'https://testnet.binance.vision',
    baseUrlLive: 'https://api.binance.com',
    requiresPassphrase: false,
    notes:
        'Spot Testnet, Global ou Binance.US (use URL Base https://api.binance.us se necessário).',
  ),
  BrokerInfo(
    provider: 'okx',
    displayName: 'OKX',
    modes: [BrokerMode.okxDemo, BrokerMode.okxLive],
    supportedMarkets: [MarketType.crypto],
    baseUrlTestnet: 'https://www.okx.com',
    baseUrlLive: 'https://www.okx.com',
    requiresPassphrase: true,
    notes: 'OKX V5 Spot exige API Key, Secret e Passphrase.',
  ),
  BrokerInfo(
    provider: 'bybit',
    displayName: 'Bybit',
    modes: [BrokerMode.bybitTestnet, BrokerMode.bybitLive],
    supportedMarkets: [MarketType.crypto],
    baseUrlTestnet: 'https://api-testnet.bybit.com',
    baseUrlLive: 'https://api.bybit.com',
    requiresPassphrase: false,
    notes: 'Bybit V5 Unified Spot (Testnet e Live).',
  ),
  BrokerInfo(
    provider: 'kraken',
    displayName: 'Kraken',
    modes: [BrokerMode.krakenLive],
    supportedMarkets: [MarketType.crypto],
    baseUrlLive: 'https://api.kraken.com',
    requiresPassphrase: false,
    notes: 'Kraken Spot opera apenas em modo Live (sem Testnet oficial).',
  ),
];

class BrokerVaultCard extends StatefulWidget {
  const BrokerVaultCard({super.key, required this.controller});

  final TraderController controller;

  @override
  State<BrokerVaultCard> createState() => _BrokerVaultCardState();
}

class _BrokerVaultCardState extends State<BrokerVaultCard> {
  String _selectedProvider = 'toro';
  bool _isTestnet = true;
  bool _obscureSecret = true;
  bool _obscurePassphrase = true;

  final TextEditingController _apiKeyCtrl = TextEditingController();
  final TextEditingController _apiSecretCtrl = TextEditingController();
  final TextEditingController _passphraseCtrl = TextEditingController();
  final TextEditingController _baseUrlCtrl = TextEditingController();

  @override
  void dispose() {
    _apiKeyCtrl.dispose();
    _apiSecretCtrl.dispose();
    _passphraseCtrl.dispose();
    _baseUrlCtrl.dispose();
    super.dispose();
  }

  List<BrokerInfo> get _brokers =>
      widget.controller.brokers.isNotEmpty ? widget.controller.brokers : kFallbackBrokers;

  BrokerInfo get _selectedInfo {
    final list = _brokers;
    return list.firstWhere(
      (b) => b.provider == _selectedProvider,
      orElse: () => list.first,
    );
  }

  void _selectProvider(String provider) {
    setState(() {
      _selectedProvider = provider;
      final info = _selectedInfo;
      if (!info.supportsTestnet) {
        _isTestnet = false;
      }
      _apiKeyCtrl.clear();
      _apiSecretCtrl.clear();
      _passphraseCtrl.clear();
      _baseUrlCtrl.clear();
    });
  }

  Future<void> _saveCredentials(BrokerInfo info, bool effectiveIsTestnet) async {
    final apiKey = _apiKeyCtrl.text.trim();
    final apiSecret = _apiSecretCtrl.text.trim();
    final passphrase = _passphraseCtrl.text.trim();
    final baseUrl = _baseUrlCtrl.text.trim();

    if (apiKey.length < 4 || apiSecret.length < 4) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Informe API Key e API Secret válidas (mín. 4 caracteres).'),
          backgroundColor: TerminalColors.loss,
        ),
      );
      return;
    }

    if (info.requiresPassphrase && passphrase.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('${info.displayName} exige Passphrase além de Key e Secret.'),
          backgroundColor: TerminalColors.loss,
        ),
      );
      return;
    }

    final updated = await widget.controller.saveBrokerCredentials(
      info.provider,
      BrokerCredentialsInput(
        apiKey: apiKey,
        apiSecret: apiSecret,
        passphrase: info.requiresPassphrase ? passphrase : null,
        isTestnet: effectiveIsTestnet,
        baseUrl: baseUrl.isEmpty ? null : baseUrl,
      ),
    );

    if (!mounted) return;
    if (updated != null) {
      _apiKeyCtrl.clear();
      _apiSecretCtrl.clear();
      _passphraseCtrl.clear();
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            'Chaves de ${updated.displayName} (${effectiveIsTestnet ? 'Testnet/Demo' : 'Live'}) salvas no cofre AES-256.',
          ),
          backgroundColor: TerminalColors.profit,
        ),
      );
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            widget.controller.lastError ?? 'Falha ao salvar credenciais.',
          ),
          backgroundColor: TerminalColors.loss,
        ),
      );
    }
  }

  Future<void> _testBroker(BrokerInfo info, bool effectiveIsTestnet) async {
    final mode = effectiveIsTestnet ? info.testnetMode : info.liveMode;
    await widget.controller.testBrokerConnection(info.provider, mode);
    if (!mounted) return;
    final err = widget.controller.lastError;
    if (err != null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(err),
          backgroundColor: TerminalColors.loss,
        ),
      );
    }
  }

  Future<void> _confirmDeleteCredentials(
    BrokerInfo info,
    bool effectiveIsTestnet,
  ) async {
    final envLabel = effectiveIsTestnet ? 'Testnet / Demo' : 'Live (Real)';
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: TerminalColors.surface,
        title: Text('Remover chaves ${info.displayName}?'),
        content: Text(
          'As credenciais criptografadas de ${info.displayName} ($envLabel) serão removidas do cofre AES-256 do servidor.',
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
            child: const Text('Remover Chaves'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;

    final updated = await widget.controller.deleteBrokerCredentials(
      info.provider,
      isTestnet: effectiveIsTestnet,
    );
    if (!mounted) return;
    if (updated != null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Chaves de ${updated.displayName} ($envLabel) removidas.'),
          backgroundColor: TerminalColors.warning,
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
    final brokers = _brokers;
    final info = _selectedInfo;
    final effectiveIsTestnet = info.supportsTestnet ? _isTestnet : false;
    final isConfiguredForEnv =
        effectiveIsTestnet ? info.configuredTestnet : info.configuredLive;
    final maskedKeyForEnv =
        effectiveIsTestnet ? info.maskedApiKeyTestnet : info.maskedApiKeyLive;
    final defaultUrlHint =
        effectiveIsTestnet ? info.baseUrlTestnet : info.baseUrlLive;
    final testResult = widget.controller.lastBrokerTestResult;
    final showTestResult =
        testResult != null && testResult.provider == info.provider;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const TerminalSectionHeader(
              title: 'Integração com Corretoras (Cofre AES-256)',
              subtitle:
                  'Configure chaves de API criptografadas no servidor e teste conectividade em tempo real',
            ),
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: brokers.map((b) {
                final selected = b.provider == info.provider;
                return ChoiceChip(
                  selected: selected,
                  onSelected: (_) => _selectProvider(b.provider),
                  selectedColor: TerminalColors.accent.withValues(alpha: 0.2),
                  backgroundColor: TerminalColors.bg,
                  side: BorderSide(
                    color: selected
                        ? TerminalColors.accent
                        : TerminalColors.border,
                  ),
                  label: Wrap(
                    spacing: 6,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Text(
                        b.displayName,
                        style: TextStyle(
                          color: selected
                              ? TerminalColors.textPrimary
                              : TerminalColors.textSecondary,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      if (b.configuredTestnet)
                        const _MiniVaultTag(
                          label: 'Testnet OK',
                          color: TerminalColors.profit,
                        ),
                      if (b.configuredLive)
                        const _MiniVaultTag(
                          label: 'Live OK',
                          color: TerminalColors.warning,
                        ),
                    ],
                  ),
                );
              }).toList(),
            ),
            const SizedBox(height: 12),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: TerminalColors.bg,
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: TerminalColors.border),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Wrap(
                    spacing: 8,
                    runSpacing: 6,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Text(
                        info.displayName,
                        style: const TextStyle(
                          color: TerminalColors.textPrimary,
                          fontWeight: FontWeight.w800,
                          fontSize: 14,
                        ),
                      ),
                      for (final market in info.supportedMarkets)
                        StatusPill(
                          label: market.labelPt,
                          color: TerminalColors.accent,
                          compact: true,
                        ),
                      if (info.configuredTestnet)
                        const StatusPill(
                          label: 'Testnet OK',
                          color: TerminalColors.profit,
                          compact: true,
                        ),
                      if (info.configuredLive)
                        const StatusPill(
                          label: 'Live OK',
                          color: TerminalColors.loss,
                          compact: true,
                        ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Text(
                    maskedKeyForEnv != null && maskedKeyForEnv.isNotEmpty
                        ? 'Chave ativa (${effectiveIsTestnet ? 'Testnet/Demo' : 'Live'}): $maskedKeyForEnv'
                        : 'Nenhuma chave salva para ${effectiveIsTestnet ? 'Testnet/Demo' : 'Live'}',
                    style: TerminalTheme.tabularStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.w600,
                      color: maskedKeyForEnv != null
                          ? TerminalColors.profit
                          : TerminalColors.textMuted,
                    ),
                  ),
                  if (info.notes.isNotEmpty) ...[
                    const SizedBox(height: 4),
                    Text(
                      info.notes,
                      style: const TextStyle(
                        color: TerminalColors.textSecondary,
                        fontSize: 12,
                      ),
                    ),
                  ],
                ],
              ),
            ),
            const SizedBox(height: 12),
            if (info.supportsTestnet) ...[
              const Text(
                'Ambiente das Credenciais',
                style: TextStyle(
                  color: TerminalColors.textSecondary,
                  fontSize: 12,
                  fontWeight: FontWeight.w600,
                ),
              ),
              const SizedBox(height: 6),
              SizedBox(
                width: double.infinity,
                child: SegmentedButton<bool>(
                  segments: const [
                    ButtonSegment<bool>(
                      value: true,
                      label: Text('Testnet / Demo'),
                      icon: Icon(Icons.science_outlined, size: 17),
                    ),
                    ButtonSegment<bool>(
                      value: false,
                      label: Text('Live (Real)'),
                      icon: Icon(Icons.bolt, size: 17),
                    ),
                  ],
                  selected: {effectiveIsTestnet},
                  onSelectionChanged: (selection) {
                    setState(() => _isTestnet = selection.first);
                  },
                ),
              ),
            ] else
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: 12,
                  vertical: 8,
                ),
                decoration: BoxDecoration(
                  color: TerminalColors.warning.withValues(alpha: 0.12),
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(
                    color: TerminalColors.warning.withValues(alpha: 0.45),
                  ),
                ),
                child: Text(
                  '${info.displayName} opera exclusivamente em modo Live (Real).',
                  style: const TextStyle(
                    color: TerminalColors.warning,
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
            const SizedBox(height: 12),
            TextField(
              key: const Key('broker_api_key_field'),
              controller: _apiKeyCtrl,
              decoration: InputDecoration(
                labelText: _apiKeyLabel(info.provider),
                hintText: _apiKeyHint(info.provider),
                prefixIcon: const Icon(Icons.vpn_key_outlined),
              ),
            ),
            const SizedBox(height: 10),
            TextField(
              key: const Key('broker_api_secret_field'),
              controller: _apiSecretCtrl,
              obscureText: _obscureSecret,
              decoration: InputDecoration(
                labelText: _apiSecretLabel(info.provider),
                hintText: 'Nunca exibida após salvamento no cofre',
                prefixIcon: const Icon(Icons.lock_outline),
                suffixIcon: IconButton(
                  onPressed: () =>
                      setState(() => _obscureSecret = !_obscureSecret),
                  icon: Icon(
                    _obscureSecret ? Icons.visibility : Icons.visibility_off,
                  ),
                ),
              ),
            ),
            if (info.requiresPassphrase) ...[
              const SizedBox(height: 10),
              TextField(
                key: const Key('broker_passphrase_field'),
                controller: _passphraseCtrl,
                obscureText: _obscurePassphrase,
                decoration: InputDecoration(
                  labelText: 'Passphrase (${info.displayName})',
                  hintText: 'Obrigatória para autenticação ${info.displayName}',
                  prefixIcon: const Icon(Icons.password_outlined),
                  suffixIcon: IconButton(
                    onPressed: () => setState(
                      () => _obscurePassphrase = !_obscurePassphrase,
                    ),
                    icon: Icon(
                      _obscurePassphrase
                          ? Icons.visibility
                          : Icons.visibility_off,
                    ),
                  ),
                ),
              ),
            ],
            const SizedBox(height: 10),
            TextField(
              key: const Key('broker_base_url_field'),
              controller: _baseUrlCtrl,
              decoration: InputDecoration(
                labelText: _baseUrlLabel(info.provider),
                hintText: _baseUrlHint(info.provider, defaultUrlHint),
                helperText: _baseUrlHelper(info.provider),
                helperMaxLines: 2,
                prefixIcon: const Icon(Icons.link),
              ),
            ),
            const SizedBox(height: 14),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                FilledButton.icon(
                  onPressed: widget.controller.isBusyAction
                      ? null
                      : () => _saveCredentials(info, effectiveIsTestnet),
                  icon: const Icon(Icons.enhanced_encryption_outlined, size: 18),
                  label: const Text('Salvar Chaves'),
                ),
                OutlinedButton.icon(
                  onPressed: widget.controller.testingBroker
                      ? null
                      : () => _testBroker(info, effectiveIsTestnet),
                  icon: widget.controller.testingBroker
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.wifi_tethering, size: 18),
                  label: const Text('Testar Corretora'),
                ),
                OutlinedButton.icon(
                  onPressed: (!isConfiguredForEnv || widget.controller.isBusyAction)
                      ? null
                      : () => _confirmDeleteCredentials(
                            info,
                            effectiveIsTestnet,
                          ),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: TerminalColors.loss,
                    side: BorderSide(
                      color: isConfiguredForEnv
                          ? TerminalColors.loss.withValues(alpha: 0.55)
                          : TerminalColors.border,
                    ),
                  ),
                  icon: const Icon(Icons.delete_outline, size: 18),
                  label: const Text('Remover Chaves'),
                ),
              ],
            ),
            if (showTestResult) ...[
              const SizedBox(height: 14),
              _BrokerTestResultPanel(result: testResult),
            ],
          ],
        ),
      ),
    );
  }

  String _apiKeyLabel(String provider) => switch (provider) {
        'toro' || 'b3_mt5' => 'Bridge Token',
        'mercadobitcoin' => 'Login API v4',
        _ => 'API Key',
      };

  String _apiKeyHint(String provider) => switch (provider) {
        'toro' || 'b3_mt5' => 'Token Bearer configurado no Bridge MT5',
        'mercadobitcoin' => 'ID/Login da conta API v4 do Mercado Bitcoin',
        _ => 'Cole sua API Key da corretora',
      };

  String _apiSecretLabel(String provider) => switch (provider) {
        'toro' || 'b3_mt5' => 'Bridge Secret',
        'mercadobitcoin' => 'Password API v4',
        _ => 'API Secret',
      };

  String _baseUrlLabel(String provider) => switch (provider) {
        'toro' || 'b3_mt5' => 'URL do Bridge MT5',
        _ => 'URL Base Opcional',
      };

  String _baseUrlHint(String provider, String? defaultUrlHint) =>
      switch (provider) {
        'toro' || 'b3_mt5' => 'Ex: https://mt5.seudominio.com (ou http://100.x.x.x:8090)',
        _ => defaultUrlHint != null
            ? 'Ex: https://api.binance.us (padrão: $defaultUrlHint)'
            : 'Ex: https://api.binance.us',
      };

  String? _baseUrlHelper(String provider) => switch (provider) {
        'toro' || 'b3_mt5' =>
          'URL do serviço mt5_bridge conectado ao MetaTrader 5 (Toro / Clear / Rico / XP / Genial).',
        _ => null,
      };
}

class _MiniVaultTag extends StatelessWidget {
  const _MiniVaultTag({required this.label, required this.color});

  final String label;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.16),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: color.withValues(alpha: 0.5)),
      ),
      child: Text(
        label,
        style: TextStyle(
          color: color,
          fontSize: 10.5,
          fontWeight: FontWeight.w700,
        ),
      ),
    );
  }
}

class _BrokerTestResultPanel extends StatelessWidget {
  const _BrokerTestResultPanel({required this.result});

  final BrokerTestResponse result;

  @override
  Widget build(BuildContext context) {
    final okColor = result.authenticated
        ? TerminalColors.profit
        : (result.reachable ? TerminalColors.warning : TerminalColors.loss);

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: TerminalColors.bg,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(
          color: result.geoRestricted
              ? TerminalColors.loss
              : okColor.withValues(alpha: 0.6),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (result.geoRestricted) ...[
            Container(
              width: double.infinity,
              margin: const EdgeInsets.only(bottom: 10),
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: TerminalColors.loss.withValues(alpha: 0.14),
                borderRadius: BorderRadius.circular(8),
                border: Border.all(
                  color: TerminalColors.loss.withValues(alpha: 0.65),
                ),
              ),
              child: const Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(Icons.public_off, color: TerminalColors.loss, size: 18),
                  SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'Restrição Geográfica Detectada (HTTP 451 / 403): o IP atual do servidor está bloqueado pela corretora. Use Toro/B3 MT5, Mercado Bitcoin, Foxbit, OKX, Kraken, Binance.US ou execute o backend localmente no Brasil.',
                      style: TextStyle(
                        color: TerminalColors.loss,
                        fontSize: 12,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
          Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              StatusPill(
                label: result.reachable ? 'Alcançável' : 'Inacessível',
                color: result.reachable
                    ? TerminalColors.profit
                    : TerminalColors.loss,
                compact: true,
              ),
              StatusPill(
                label: result.authenticated
                    ? 'Autenticado'
                    : 'Não autenticado',
                color: result.authenticated
                    ? TerminalColors.profit
                    : TerminalColors.warning,
                compact: true,
              ),
              StatusPill(
                label: '${result.latencyMs.toStringAsFixed(0)} ms',
                color: TerminalColors.accent,
                icon: Icons.speed,
                compact: true,
              ),
              StatusPill(
                label: result.mode.labelPt,
                color: result.mode.isLive
                    ? TerminalColors.loss
                    : TerminalColors.accent,
                compact: true,
              ),
            ],
          ),
          const SizedBox(height: 8),
          Text(
            result.message,
            style: const TextStyle(
              color: TerminalColors.textPrimary,
              fontSize: 12.5,
            ),
          ),
          if (result.balanceSummary.isNotEmpty) ...[
            const SizedBox(height: 8),
            const Text(
              'Saldos detectados:',
              style: TextStyle(
                color: TerminalColors.textSecondary,
                fontSize: 11.5,
                fontWeight: FontWeight.w600,
              ),
            ),
            const SizedBox(height: 6),
            Wrap(
              spacing: 8,
              runSpacing: 6,
              children: result.balanceSummary.entries.map((entry) {
                return Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 8,
                    vertical: 4,
                  ),
                  decoration: BoxDecoration(
                    color: TerminalColors.surface,
                    borderRadius: BorderRadius.circular(6),
                    border: Border.all(color: TerminalColors.border),
                  ),
                  child: Text(
                    '${entry.key}: ${entry.value >= 100 ? entry.value.toStringAsFixed(2) : entry.value.toStringAsFixed(4)}',
                    style: TerminalTheme.tabularStyle(
                      fontSize: 12,
                      color: TerminalColors.profit,
                    ),
                  ),
                );
              }).toList(),
            ),
          ],
        ],
      ),
    );
  }
}
