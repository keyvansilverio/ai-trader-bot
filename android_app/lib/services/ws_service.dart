import 'dart:async';
import 'dart:convert';

import 'package:web_socket_channel/web_socket_channel.dart';

import '../models/models.dart';

class WsService {
  WsService();

  WebSocketChannel? _channel;
  StreamSubscription<dynamic>? _subscription;
  Timer? _pingTimer;
  Timer? _reconnectTimer;

  final _eventsController = StreamController<BotEvent>.broadcast();
  final _connectedController = StreamController<bool>.broadcast();

  Stream<BotEvent> get events => _eventsController.stream;
  Stream<bool> get connectionChanges => _connectedController.stream;

  bool _isConnected = false;
  bool _shouldReconnect = false;
  String _baseUrl = '';
  String _apiToken = '';

  bool get isConnected => _isConnected;

  Uri buildWsUri(String baseUrl, String apiToken) {
    var normalized = baseUrl.trim();
    if (!normalized.startsWith('http://') &&
        !normalized.startsWith('https://')) {
      normalized = 'http://$normalized';
    }
    final httpUri = Uri.parse(normalized);
    final scheme = httpUri.scheme == 'https' ? 'wss' : 'ws';
    final queryParams = <String, String>{
      if (apiToken.trim().isNotEmpty) 'token': apiToken.trim(),
    };
    return httpUri.replace(
      scheme: scheme,
      path: '${httpUri.path.endsWith('/') ? httpUri.path.substring(0, httpUri.path.length - 1) : httpUri.path}/ws/live',
      queryParameters: queryParams.isEmpty ? null : queryParams,
    );
  }

  void connect({required String baseUrl, String apiToken = ''}) {
    _baseUrl = baseUrl;
    _apiToken = apiToken;
    _shouldReconnect = true;
    _openSocket();
  }

  void _openSocket() {
    _cleanupSocket();
    if (!_shouldReconnect || _baseUrl.trim().isEmpty) return;

    try {
      final uri = buildWsUri(_baseUrl, _apiToken);
      _channel = WebSocketChannel.connect(uri);
      _subscription = _channel!.stream.listen(
        (dynamic message) {
          if (!_isConnected) {
            _isConnected = true;
            _connectedController.add(true);
          }
          if (message is String && message.isNotEmpty) {
            try {
              final decoded = jsonDecode(message);
              if (decoded is Map<String, dynamic>) {
                _eventsController.add(BotEvent.fromJson(decoded));
              }
            } catch (_) {
              // Ignore malformed frames cleanly.
            }
          }
        },
        onError: (_) {
          _handleDisconnect();
        },
        onDone: _handleDisconnect,
        cancelOnError: true,
      );

      _pingTimer = Timer.periodic(const Duration(seconds: 25), (_) {
        try {
          _channel?.sink.add(jsonEncode({'type': 'ping'}));
        } catch (_) {
          _handleDisconnect();
        }
      });
    } catch (_) {
      _handleDisconnect();
    }
  }

  void _handleDisconnect() {
    if (_isConnected) {
      _isConnected = false;
      _connectedController.add(false);
    }
    _cleanupSocket();
    if (_shouldReconnect) {
      _reconnectTimer?.cancel();
      _reconnectTimer = Timer(const Duration(seconds: 4), _openSocket);
    }
  }

  void _cleanupSocket() {
    _pingTimer?.cancel();
    _pingTimer = null;
    _subscription?.cancel();
    _subscription = null;
    _channel?.sink.close();
    _channel = null;
  }

  void disconnect() {
    _shouldReconnect = false;
    _reconnectTimer?.cancel();
    _reconnectTimer = null;
    _cleanupSocket();
    if (_isConnected) {
      _isConnected = false;
      _connectedController.add(false);
    }
  }

  void dispose() {
    disconnect();
    _eventsController.close();
    _connectedController.close();
  }
}
