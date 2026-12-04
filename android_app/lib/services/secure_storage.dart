import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Abstração de armazenamento criptografado para tokens e segredos sensíveis.
abstract class SecureStore {
  static const String tokenKey = 'api_token';

  Future<String?> readToken();
  Future<void> writeToken(String value);
  Future<void> deleteToken();

  Future<String?> readString(String key);
  Future<void> writeString(String key, String value);
  Future<void> delete(String key);

  /// Migra qualquer token legado armazenado em texto puro no SharedPreferences
  /// para o armazenamento seguro e remove a chave legada em seguida.
  Future<String?> migrateLegacyToken({
    SharedPreferences? prefs,
    String legacyKey = tokenKey,
  }) async {
    final existingSecure = (await readToken())?.trim();
    try {
      final sp = prefs ?? await SharedPreferences.getInstance();
      final legacy = sp.getString(legacyKey)?.trim();
      if ((existingSecure == null || existingSecure.isEmpty) &&
          legacy != null &&
          legacy.isNotEmpty) {
        await writeToken(legacy);
      }
      if (sp.containsKey(legacyKey)) {
        await sp.remove(legacyKey);
      }
      if (existingSecure != null && existingSecure.isNotEmpty) {
        return existingSecure;
      }
      if (legacy != null && legacy.isNotEmpty) {
        return legacy;
      }
    } catch (_) {
      // Se SharedPreferences não estiver disponível, preserva apenas o valor seguro.
    }
    return existingSecure;
  }
}

/// Implementação usando Android Keystore / iOS Keychain via FlutterSecureStorage.
class FlutterSecureStore extends SecureStore {
  FlutterSecureStore({FlutterSecureStorage? storage})
      : _storage = storage ?? const FlutterSecureStorage();

  final FlutterSecureStorage _storage;

  @override
  Future<String?> readToken() => readString(SecureStore.tokenKey);

  @override
  Future<void> writeToken(String value) async {
    final trimmed = value.trim();
    if (trimmed.isEmpty) {
      await deleteToken();
      return;
    }
    await writeString(SecureStore.tokenKey, trimmed);
  }

  @override
  Future<void> deleteToken() => delete(SecureStore.tokenKey);

  @override
  Future<String?> readString(String key) => _storage.read(key: key);

  @override
  Future<void> writeString(String key, String value) =>
      _storage.write(key: key, value: value);

  @override
  Future<void> delete(String key) => _storage.delete(key: key);
}

/// Armazenamento em memória isolado para testes unitários e de widget.
class InMemorySecureStore extends SecureStore {
  final Map<String, String> _data = {};

  @override
  Future<String?> readToken() => readString(SecureStore.tokenKey);

  @override
  Future<void> writeToken(String value) async {
    final trimmed = value.trim();
    if (trimmed.isEmpty) {
      await deleteToken();
      return;
    }
    await writeString(SecureStore.tokenKey, trimmed);
  }

  @override
  Future<void> deleteToken() => delete(SecureStore.tokenKey);

  @override
  Future<String?> readString(String key) async => _data[key];

  @override
  Future<void> writeString(String key, String value) async {
    _data[key] = value;
  }

  @override
  Future<void> delete(String key) async {
    _data.remove(key);
  }
}
