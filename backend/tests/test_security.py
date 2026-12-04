"""OWASP API Top 10 security, hardening, and observability tests."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from app.core.config import Settings
from app.core.logging import SecretRedactionFilter, redact_secrets
from app.main import create_app
from app.models import BrokerMode

_STRONG_TOKEN = "S" * 48


def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "database_path": str(tmp_path / "sec_trader.db"),
        "paper_initial_capital": 100000.0,
        "default_broker": BrokerMode.PAPER,
        "live_trading_enabled": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_production_config_rejects_weak_tokens_and_wildcards() -> None:
    # Empty token
    with pytest.raises(ValidationError):
        Settings(app_env="production", app_api_token="")

    # Short token (< 32 chars)
    with pytest.raises(ValidationError):
        Settings(app_env="production", app_api_token="short-secret-token")

    # Obvious placeholder tokens
    for placeholder in ("changeme", "secret", "test", "default", "token", "dev-token"):
        with pytest.raises(ValidationError):
            Settings(app_env="production", app_api_token=placeholder)
        with pytest.raises(ValidationError):
            Settings(app_env="production", app_api_token=f"{placeholder}-0000000000000000000000000000")

    # Wildcard CORS in production
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            app_api_token=_STRONG_TOKEN,
            cors_allowed_origins="*",
            trusted_hosts="trader.example.com",
        )

    # Wildcard TrustedHosts in production
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            app_api_token=_STRONG_TOKEN,
            cors_allowed_origins="https://trader.example.com",
            trusted_hosts="*",
        )

    # Valid production config succeeds
    prod = Settings(
        app_env="production",
        app_api_token=_STRONG_TOKEN,
        cors_allowed_origins="https://trader.example.com,https://admin.example.com",
        trusted_hosts="trader.example.com,127.0.0.1",
    )
    assert prod.is_production is True
    assert prod.docs_enabled is False
    assert prod.cors_origins_list == ["https://trader.example.com", "https://admin.example.com"]
    assert prod.trusted_hosts_list == ["trader.example.com", "127.0.0.1"]


def test_docs_disabled_in_production_and_enabled_in_dev(tmp_path: Path) -> None:
    prod_settings = _make_settings(
        tmp_path,
        app_env="production",
        app_api_token=_STRONG_TOKEN,
        cors_allowed_origins="https://trader.example.com",
        trusted_hosts="testserver,127.0.0.1",
    )
    with TestClient(create_app(settings=prod_settings)) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404

    dev_settings = _make_settings(tmp_path, app_env="development")
    with TestClient(create_app(settings=dev_settings)) as dev_client:
        assert dev_client.get("/openapi.json").status_code == 200
        docs_res = dev_client.get("/docs")
        assert docs_res.status_code == 200
        assert "script-src 'self'" in docs_res.headers["Content-Security-Policy"]


def test_security_headers_hsts_no_store_and_correlation_id_sanitization(tmp_path: Path) -> None:
    dev_settings = _make_settings(tmp_path, app_env="development", trust_proxy_headers=True)
    with TestClient(create_app(settings=dev_settings)) as client:
        res = client.get("/health/live", headers={"X-Correlation-ID": "valid-cid_123"})
        assert res.status_code == 200
        assert res.headers["X-Correlation-ID"] == "valid-cid_123"
        assert res.headers["X-Request-ID"] == "valid-cid_123"
        assert res.headers["X-Content-Type-Options"] == "nosniff"
        assert res.headers["X-Frame-Options"] == "DENY"
        assert res.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        assert "geolocation=()" in res.headers["Permissions-Policy"]
        assert res.headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert res.headers["Cross-Origin-Resource-Policy"] == "same-origin"
        assert res.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
        assert "Strict-Transport-Security" not in res.headers

        # CRLF injection in X-Correlation-ID must be replaced with clean UUIDv4
        evil = client.get("/health/live", headers={"X-Correlation-ID": "bad\r\nX-Injected: 1"})
        assert evil.status_code == 200
        assert len(evil.headers["X-Correlation-ID"]) == 36
        assert evil.headers["X-Correlation-ID"] == evil.headers["X-Request-ID"]

        # HSTS emitted when X-Forwarded-Proto=https
        https_res = client.get("/health/live", headers={"X-Forwarded-Proto": "https"})
        assert https_res.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"

        # Sensitive trading/config routes must disable caching
        for sensitive_path in ("/api/config", "/api/bot/stop", "/api/orders/manual"):
            r = client.get(sensitive_path) if sensitive_path == "/api/config" else client.post(sensitive_path)
            assert r.headers.get("Cache-Control") == "no-store"
            assert r.headers.get("Pragma") == "no-cache"

    # HSTS always emitted in production regardless of proxy header
    prod_settings = _make_settings(
        tmp_path,
        app_env="production",
        app_api_token=_STRONG_TOKEN,
        cors_allowed_origins="https://trader.example.com",
        trusted_hosts="testserver,127.0.0.1",
    )
    with TestClient(create_app(settings=prod_settings)) as prod_client:
        prod_res = prod_client.get("/health/live")
        assert prod_res.status_code == 200
        assert prod_res.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"


def test_trusted_host_rejection(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, trusted_hosts="localhost,127.0.0.1,testserver")
    with TestClient(create_app(settings=settings)) as client:
        ok = client.get("/health/live", headers={"Host": "testserver"})
        assert ok.status_code == 200

        blocked = client.get("/health/live", headers={"Host": "evil.attacker.com"})
        assert blocked.status_code == 400
        assert blocked.headers["X-Content-Type-Options"] == "nosniff"


def test_cors_blocks_arbitrary_origin_and_allows_configured_origin(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, cors_allowed_origins="https://trusted.example.com")
    with TestClient(create_app(settings=settings)) as client:
        evil_preflight = client.options(
            "/api/dashboard",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert evil_preflight.headers.get("access-control-allow-origin") != "https://evil.example.com"
        assert evil_preflight.headers.get("access-control-allow-credentials") != "true"

        good_preflight = client.options(
            "/api/dashboard",
            headers={
                "Origin": "https://trusted.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert good_preflight.status_code == 200
        assert good_preflight.headers.get("access-control-allow-origin") == "https://trusted.example.com"
        assert good_preflight.headers.get("access-control-allow-credentials") != "true"


def test_body_size_limit_and_invalid_content_length(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, max_request_body_bytes=2048)
    with TestClient(create_app(settings=settings)) as client:
        bad_len = client.post(
            "/api/orders/manual",
            content=b"{}",
            headers={"Content-Type": "application/json", "Content-Length": "not-an-int"},
        )
        assert bad_len.status_code == 400
        assert bad_len.json()["error"]["code"] == "INVALID_CONTENT_LENGTH"
        assert bad_len.json()["error"]["correlation_id"]

        oversized = client.post(
            "/api/orders/manual",
            content=b'{"reason":"' + (b"x" * 3000) + b'"}',
            headers={"Content-Type": "application/json"},
        )
        assert oversized.status_code == 413
        assert oversized.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
        assert oversized.json()["error"]["correlation_id"]


def test_rate_limiting_enforced_while_health_endpoints_stay_exempt(tmp_path: Path) -> None:
    settings = _make_settings(
        tmp_path,
        rate_limit_enabled=True,
        rate_limit_default_per_minute=6,
        rate_limit_sensitive_per_minute=3,
    )
    with TestClient(create_app(settings=settings)) as client:
        # Sensitive POST /api/bot/stop limited to 3 per minute
        for _ in range(3):
            ok = client.post("/api/bot/stop")
            assert ok.status_code == 200
            assert ok.headers["X-RateLimit-Limit"] == "3"

        blocked = client.post("/api/bot/stop")
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers
        assert blocked.headers["X-RateLimit-Limit"] == "3"
        assert blocked.headers["X-RateLimit-Remaining"] == "0"
        assert blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
        assert blocked.json()["error"]["correlation_id"]

        # Exhaust default rate limit as well (6 requests)
        for _ in range(6):
            assert client.get("/api/positions").status_code == 200
        assert client.get("/api/positions").status_code == 429

        # Health endpoints and OPTIONS remain completely exempt
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 200
        assert client.get("/api/health").status_code == 200
        assert (
            client.options(
                "/api/positions",
                headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
            ).status_code
            == 200
        )


def test_bearer_auth_enforced_on_rest_and_websocket(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, app_api_token=_STRONG_TOKEN)
    with TestClient(create_app(settings=settings)) as client:
        assert client.get("/api/dashboard").status_code == 401
        assert client.get("/api/dashboard", headers={"Authorization": "Basic abc123"}).status_code == 401
        assert client.get("/api/dashboard", headers={"Authorization": "Bearer wrong"}).status_code == 401

        ok = client.get("/api/dashboard", headers={"Authorization": f"Bearer {_STRONG_TOKEN}"})
        assert ok.status_code == 200

        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/live"):
                pass

        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/live?token=invalid"):
                pass

        with client.websocket_connect(f"/ws/live?token={_STRONG_TOKEN}") as ws:
            msg = ws.receive_json()
            assert msg["event_type"] == "connected"


def test_live_broker_double_lock_returns_403(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, app_api_token=_STRONG_TOKEN, live_trading_enabled=False)
    headers = {"Authorization": f"Bearer {_STRONG_TOKEN}"}
    with TestClient(create_app(settings=settings)) as client:
        cfg = client.get("/api/config", headers=headers).json()
        cfg["broker"] = "binance_live"
        cfg["live_trading_enabled"] = True

        resp = client.put("/api/config", headers=headers, json=cfg)
        assert resp.status_code == 403
        body = resp.json()
        assert body["error"]["code"] == "HTTP_403"
        assert body["error"]["correlation_id"]


def test_validation_nan_negative_and_sanitized_errors_and_log_redaction(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, app_api_token=_STRONG_TOKEN)
    headers = {"Authorization": f"Bearer {_STRONG_TOKEN}"}
    application = create_app(settings=settings)

    @application.get("/api/_test_boom")
    async def _boom() -> dict[str, str]:
        raise RuntimeError(f"boom with Bearer {_STRONG_TOKEN} and api_secret=super-secret-xyz")

    with TestClient(application, raise_server_exceptions=False) as client:
        # Negative notional_usd -> 422 sanitized validation error
        neg = client.post(
            "/api/orders/manual",
            headers=headers,
            json={"symbol": "BTC/USDT", "market": "crypto", "side": "buy", "notional_usd": -50.0},
        )
        assert neg.status_code == 422
        assert neg.json()["error"]["code"] == "VALIDATION_ERROR"
        assert neg.json()["error"]["correlation_id"]
        assert "Traceback" not in neg.text

        # NaN string / non-finite quantity -> 422 without 500
        nan_req = client.post(
            "/api/orders/manual",
            headers=headers,
            json={"symbol": "BTC/USDT", "market": "crypto", "side": "buy", "quantity": "NaN"},
        )
        assert nan_req.status_code == 422

        # Unhandled exception -> 500 without leaking traceback, message, or token
        boom_res = client.get("/api/_test_boom", headers=headers)
        assert boom_res.status_code == 500
        boom_body = boom_res.json()
        assert boom_body["error"]["code"] == "INTERNAL_SERVER_ERROR"
        assert boom_body["error"]["correlation_id"]
        assert _STRONG_TOKEN not in boom_res.text
        assert "super-secret-xyz" not in boom_res.text
        assert "RuntimeError" not in boom_res.text

    # Verify secret redaction helper & logging filter
    sample = f"auth failed Bearer {_STRONG_TOKEN} ws?token=mysecret123 api_key=abc123"
    redacted = redact_secrets(sample)
    assert _STRONG_TOKEN not in redacted
    assert "mysecret123" not in redacted
    assert "abc123" not in redacted
    assert "[REDACTED]" in redacted

    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Header Authorization: Bearer %s",
        args=("secret-token-value-1234",),
        exc_info=None,
    )
    assert SecretRedactionFilter().filter(record) is True
    assert "secret-token-value-1234" not in record.getMessage()


def test_health_live_and_ready_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _make_settings(tmp_path, app_api_token=_STRONG_TOKEN)
    with TestClient(create_app(settings=settings)) as client:
        live = client.get("/health/live")
        assert live.status_code == 200
        assert live.json() == {"status": "alive"}

        ready = client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json() == {"status": "ready", "database_ok": True}

        monkeypatch.setattr(client.app.state.container.db, "ping", lambda: False)
        not_ready = client.get("/health/ready")
        assert not_ready.status_code == 503
        assert not_ready.json() == {"status": "not_ready", "database_ok": False}
