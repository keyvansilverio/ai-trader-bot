"""AES-256-GCM credential encryption vault backed by PBKDF2-HMAC-SHA256."""

from __future__ import annotations

import base64
import json
import os
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from app.core.config import Settings, get_settings

_PBKDF2_ITERATIONS = 200_000
_SALT_SIZE = 16
_NONCE_SIZE = 12
_KEY_SIZE = 32
_TOKEN_PREFIX = "v1:"


def mask_api_key(key: str | None) -> str:
    """Return a masked representation of an API key (e.g., ``ab12****xy89``)."""
    cleaned = (key or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 4:
        return "*" * len(cleaned)
    if len(cleaned) <= 8:
        return f"{cleaned[:2]}****{cleaned[-2:]}"
    return f"{cleaned[:4]}****{cleaned[-4:]}"


class CredentialsVault:
    """Encrypt and decrypt JSON broker credentials using AES-256-GCM."""

    def __init__(
        self,
        settings: Settings | None = None,
        secret: str | None = None,
    ) -> None:
        cfg = settings or get_settings()
        raw_secret = (
            secret
            if secret is not None
            else (
                (cfg.credentials_encryption_key or "").strip()
                or (cfg.app_api_token or "").strip()
                or "dev-local-vault-key"
            )
        )
        self._secret_bytes = raw_secret.encode("utf-8")

    @staticmethod
    def _derive_key(secret_bytes: bytes, salt: bytes) -> bytes:
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=_KEY_SIZE,
            salt=salt,
            iterations=_PBKDF2_ITERATIONS,
        )
        return kdf.derive(secret_bytes)

    def encrypt_payload(self, payload: dict[str, Any]) -> str:
        """Serialize and encrypt a JSON-serializable credential dictionary."""
        salt = os.urandom(_SALT_SIZE)
        nonce = os.urandom(_NONCE_SIZE)
        key = self._derive_key(self._secret_bytes, salt)
        plaintext = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ciphertext = AESGCM(key).encrypt(nonce, plaintext, None)
        envelope = base64.urlsafe_b64encode(salt + nonce + ciphertext).decode("ascii")
        return f"{_TOKEN_PREFIX}{envelope}"

    def decrypt_payload(self, token: str) -> dict[str, Any]:
        """Decrypt and deserialize an encrypted credential token."""
        if not token or not token.startswith(_TOKEN_PREFIX):
            raise ValueError("Invalid encrypted credential payload format")
        encoded = token[len(_TOKEN_PREFIX) :]
        raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
        min_len = _SALT_SIZE + _NONCE_SIZE + 16
        if len(raw) < min_len:
            raise ValueError("Truncated encrypted credential payload")
        salt = raw[:_SALT_SIZE]
        nonce = raw[_SALT_SIZE : _SALT_SIZE + _NONCE_SIZE]
        ciphertext = raw[_SALT_SIZE + _NONCE_SIZE :]
        key = self._derive_key(self._secret_bytes, salt)
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, None)
        loaded = json.loads(plaintext.decode("utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("Decrypted credential payload must be a JSON object")
        return loaded
