"""Structured JSON logging with correlation ID context and secret redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
from contextvars import ContextVar, Token
from datetime import UTC, datetime

_correlation_id_ctx: ContextVar[str | None] = ContextVar("correlation_id", default=None)

_BEARER_PATTERN = re.compile(r"(?i)(bearer\s+)([A-Za-z0-9._\-+/=]{4,})")
_KV_SECRET_PATTERN = re.compile(
    r"(?i)\b(token|api_key|apikey|api_secret|secret|password|passphrase|"
    r"credentials_encryption_key|backup_encryption_key|authorization|app_api_token)"
    r"(\s*[=:]\s*)(?!Bearer\b)([^\s,;\"'&]+)"
)
_QUERY_TOKEN_PATTERN = re.compile(r"(?i)([?&](?:token|api_key|secret)=)([^&\s]+)")


def set_correlation_id(correlation_id: str | None) -> Token[str | None]:
    """Bind correlation_id to the current async/thread context."""
    return _correlation_id_ctx.set(correlation_id)


def get_correlation_id() -> str | None:
    """Return correlation_id from the current context, or None."""
    return _correlation_id_ctx.get()


def reset_correlation_id(token: Token[str | None]) -> None:
    """Restore the previous correlation_id context."""
    _correlation_id_ctx.reset(token)


def redact_secrets(text: str) -> str:
    """Redact Bearer tokens, query secrets, and key-value credentials from log/error text."""
    if not text:
        return text
    redacted = _BEARER_PATTERN.sub(r"\1[REDACTED]", text)
    redacted = _QUERY_TOKEN_PATTERN.sub(r"\1[REDACTED]", redacted)
    redacted = _KV_SECRET_PATTERN.sub(r"\1\2[REDACTED]", redacted)
    return redacted


class SecretRedactionFilter(logging.Filter):
    """Logging filter that strips tokens and secrets from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        record.msg = redact_secrets(rendered)
        record.args = None
        return True


class JsonFormatter(logging.Formatter):
    """Format log records as single-line JSON with correlation_id and secret redaction."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }
        cid = getattr(record, "correlation_id", None) or get_correlation_id()
        if cid:
            payload["correlation_id"] = cid
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger with JSON stdout output and secret redaction filter."""
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(SecretRedactionFilter())
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
