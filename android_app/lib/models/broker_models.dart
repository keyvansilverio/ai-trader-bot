import 'enums.dart';

class BrokerInfo {
  const BrokerInfo({
    required this.provider,
    required this.displayName,
    required this.modes,
    required this.supportedMarkets,
    this.configuredTestnet = false,
    this.configuredLive = false,
    this.maskedApiKeyTestnet,
    this.maskedApiKeyLive,
    this.baseUrlTestnet,
    this.baseUrlLive,
    this.requiresPassphrase = false,
    this.notes = '',
  });

  final String provider;
  final String displayName;
  final List<BrokerMode> modes;
  final List<MarketType> supportedMarkets;
  final bool configuredTestnet;
  final bool configuredLive;
  final String? maskedApiKeyTestnet;
  final String? maskedApiKeyLive;
  final String? baseUrlTestnet;
  final String? baseUrlLive;
  final bool requiresPassphrase;
  final String notes;

  bool get supportsTestnet =>
      modes.any((m) => !m.isLive && m != BrokerMode.paper);

  bool get supportsLive => modes.any((m) => m.isLive);

  BrokerMode get testnetMode => modes.firstWhere(
        (m) => !m.isLive && m != BrokerMode.paper,
        orElse: () => modes.first,
      );

  BrokerMode get liveMode => modes.firstWhere(
        (m) => m.isLive,
        orElse: () => modes.first,
      );

  BrokerInfo copyWith({
    bool? configuredTestnet,
    bool? configuredLive,
    String? maskedApiKeyTestnet,
    bool clearMaskedApiKeyTestnet = false,
    String? maskedApiKeyLive,
    bool clearMaskedApiKeyLive = false,
    String? baseUrlTestnet,
    bool clearBaseUrlTestnet = false,
    String? baseUrlLive,
    bool clearBaseUrlLive = false,
    String? notes,
  }) {
    return BrokerInfo(
      provider: provider,
      displayName: displayName,
      modes: modes,
      supportedMarkets: supportedMarkets,
      configuredTestnet: configuredTestnet ?? this.configuredTestnet,
      configuredLive: configuredLive ?? this.configuredLive,
      maskedApiKeyTestnet: clearMaskedApiKeyTestnet
          ? null
          : (maskedApiKeyTestnet ?? this.maskedApiKeyTestnet),
      maskedApiKeyLive: clearMaskedApiKeyLive
          ? null
          : (maskedApiKeyLive ?? this.maskedApiKeyLive),
      baseUrlTestnet: clearBaseUrlTestnet
          ? null
          : (baseUrlTestnet ?? this.baseUrlTestnet),
      baseUrlLive:
          clearBaseUrlLive ? null : (baseUrlLive ?? this.baseUrlLive),
      requiresPassphrase: requiresPassphrase,
      notes: notes ?? this.notes,
    );
  }

  factory BrokerInfo.fromJson(Map<String, dynamic> json) {
    final rawModes = json['modes'];
    final modes = rawModes is List
        ? rawModes
            .map((e) => BrokerMode.fromApi(e?.toString()))
            .toList(growable: false)
        : const <BrokerMode>[];

    final rawMarkets = json['supported_markets'];
    final markets = rawMarkets is List
        ? rawMarkets
            .map((e) => MarketType.fromApi(e?.toString()))
            .toList(growable: false)
        : const <MarketType>[];

    return BrokerInfo(
      provider: json['provider']?.toString() ?? '',
      displayName: json['display_name']?.toString() ?? '',
      modes: modes,
      supportedMarkets: markets,
      configuredTestnet: json['configured_testnet'] == true,
      configuredLive: json['configured_live'] == true,
      maskedApiKeyTestnet: json['masked_api_key_testnet']?.toString(),
      maskedApiKeyLive: json['masked_api_key_live']?.toString(),
      baseUrlTestnet: json['base_url_testnet']?.toString(),
      baseUrlLive: json['base_url_live']?.toString(),
      requiresPassphrase: json['requires_passphrase'] == true,
      notes: json['notes']?.toString() ?? '',
    );
  }
}

class BrokerCredentialsInput {
  const BrokerCredentialsInput({
    required this.apiKey,
    required this.apiSecret,
    this.passphrase,
    this.isTestnet = true,
    this.baseUrl,
  });

  final String apiKey;
  final String apiSecret;
  final String? passphrase;
  final bool isTestnet;
  final String? baseUrl;

  Map<String, dynamic> toJson() => {
        'api_key': apiKey.trim(),
        'api_secret': apiSecret.trim(),
        if (passphrase != null && passphrase!.trim().isNotEmpty)
          'passphrase': passphrase!.trim(),
        'is_testnet': isTestnet,
        if (baseUrl != null && baseUrl!.trim().isNotEmpty)
          'base_url': baseUrl!.trim(),
      };
}

class BrokerTestResponse {
  const BrokerTestResponse({
    required this.provider,
    required this.mode,
    required this.reachable,
    required this.authenticated,
    required this.latencyMs,
    this.balanceSummary = const {},
    this.geoRestricted = false,
    required this.message,
  });

  final String provider;
  final BrokerMode mode;
  final bool reachable;
  final bool authenticated;
  final double latencyMs;
  final Map<String, double> balanceSummary;
  final bool geoRestricted;
  final String message;

  factory BrokerTestResponse.fromJson(Map<String, dynamic> json) {
    final rawBalances = json['balance_summary'];
    final balances = <String, double>{};
    if (rawBalances is Map) {
      for (final entry in rawBalances.entries) {
        balances[entry.key.toString()] = parseDouble(entry.value);
      }
    }

    return BrokerTestResponse(
      provider: json['provider']?.toString() ?? '',
      mode: BrokerMode.fromApi(json['mode']?.toString()),
      reachable: json['reachable'] == true,
      authenticated: json['authenticated'] == true,
      latencyMs: parseDouble(json['latency_ms']),
      balanceSummary: Map.unmodifiable(balances),
      geoRestricted: json['geo_restricted'] == true,
      message: json['message']?.toString() ?? '',
    );
  }
}
