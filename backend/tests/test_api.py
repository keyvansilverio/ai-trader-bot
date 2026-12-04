"""API integration tests for AI Trader Bot REST and WebSocket endpoints."""

from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api import routes  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.market.price_fetcher import PriceFetcher  # noqa: E402
from app.models import (  # noqa: E402
    BotConfig,
    BotEvent,
    BrokerMode,
    Candle,
    MarketType,
    Quote,
    utc_now,
)

_BASE_PRICES: dict[str, float] = {
    "BTC/USDT": 95000.0,
    "ETH/USDT": 3500.0,
    "SOL/USDT": 180.0,
    "AAPL": 240.0,
    "NVDA": 140.0,
    "MSFT": 420.0,
    "SPY": 600.0,
}


def _make_quote(symbol: str, market: MarketType) -> Quote:
    price = _BASE_PRICES.get(symbol, 100.0)
    return Quote(
        symbol=symbol,
        market=market,
        price=price,
        bid=round(price * 0.9995, 4),
        ask=round(price * 1.0005, 4),
        change_24h_pct=1.75,
        volume_24h=12500.0,
        timestamp=utc_now(),
        source="mock_market",
    )


def _make_candles(symbol: str, market: MarketType, timeframe: str, limit: int) -> list[Candle]:
    base = _BASE_PRICES.get(symbol, 100.0)
    step = timedelta(hours=1) if timeframe.endswith("h") else timedelta(minutes=15)
    start = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    candles: list[Candle] = []
    for idx in range(limit):
        trend = 1.0 + 0.0012 * idx + 0.015 * math.sin(idx / 5.0)
        close = round(base * trend, 4)
        open_p = round(close * (1.0 - 0.002 * math.cos(idx / 3.0)), 4)
        high = round(max(open_p, close) * 1.004, 4)
        low = round(min(open_p, close) * 0.996, 4)
        candles.append(
            Candle(
                symbol=symbol,
                market=market,
                timeframe=timeframe,
                timestamp=start + idx * step,
                open=open_p,
                high=high,
                low=low,
                close=close,
                volume=1000.0 + (idx % 12) * 150.0,
            )
        )
    return candles


@pytest.fixture(autouse=True)
def mock_price_fetcher(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make PriceFetcher completely offline and deterministic for API tests."""

    async def fake_get_quote(self: PriceFetcher, symbol: str, market: MarketType) -> Quote:
        return _make_quote(symbol, market)

    async def fake_get_quotes(
        self: PriceFetcher, items: list[tuple[str, MarketType]]
    ) -> list[Quote]:
        return [_make_quote(sym, mkt) for sym, mkt in items]

    async def fake_get_candles(
        self: PriceFetcher,
        symbol: str,
        market: MarketType,
        timeframe: str = "15m",
        limit: int = 120,
    ) -> list[Candle]:
        return _make_candles(symbol, market, timeframe, limit)

    monkeypatch.setattr(PriceFetcher, "get_quote", fake_get_quote)
    monkeypatch.setattr(PriceFetcher, "get_quotes", fake_get_quotes)
    monkeypatch.setattr(PriceFetcher, "get_candles", fake_get_candles)


def _build_test_client(
    tmp_path: Path,
    *,
    app_api_token: str = "",
    live_trading_enabled: bool = False,
) -> TestClient:
    db_path = str(tmp_path / "test_trader.db")
    settings = Settings(
        database_path=db_path,
        paper_initial_capital=100000.0,
        app_api_token=app_api_token,
        live_trading_enabled=live_trading_enabled,
        default_broker=BrokerMode.PAPER,
    )
    app = create_app(settings=settings)
    return TestClient(app)


def test_health_unauthenticated_when_token_configured(tmp_path: Path) -> None:
    with _build_test_client(tmp_path, app_api_token="top-secret-token") as client:
        resp = client.get("/api/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["version"] == "0.1.0"
        assert body["broker"] == "paper"
        assert body["bot_running"] is False
        assert body["kill_switch_active"] is False
        assert body["database_ok"] is True


def test_api_token_enforcement_rest_and_websocket(tmp_path: Path) -> None:
    token = "tab-s8-secret"
    with _build_test_client(tmp_path, app_api_token=token) as client:
        # Missing / invalid token rejected on protected REST routes
        for method, path in [
            ("GET", "/api/dashboard"),
            ("GET", "/api/positions"),
            ("GET", "/api/trades"),
            ("GET", "/api/profit/history"),
            ("GET", "/api/signals"),
            ("GET", "/api/market/quotes"),
            ("GET", "/api/config"),
            ("POST", "/api/bot/tick"),
        ]:
            no_auth = client.request(method, path)
            assert no_auth.status_code == 401
            assert no_auth.json() == {"detail": "Invalid or missing API token"}

            bad_auth = client.request(
                method,
                path,
                headers={"Authorization": "Bearer wrong-token"},
            )
            assert bad_auth.status_code == 401
            assert bad_auth.json() == {"detail": "Invalid or missing API token"}

        # Valid token succeeds
        ok = client.get("/api/dashboard", headers={"Authorization": f"Bearer {token}"})
        assert ok.status_code == 200

        # WebSocket rejected without token or with wrong token
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/live"):
                pass

        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/live?token=wrong"):
                pass

        # WebSocket accepted with query param token
        with client.websocket_connect(f"/ws/live?token={token}") as ws:
            msg = ws.receive_json()
            assert msg["event_type"] == "connected"
            assert msg["data"]["broker"] == "paper"

        # WebSocket accepted with Authorization header
        with client.websocket_connect(
            "/ws/live",
            headers={"Authorization": f"Bearer {token}"},
        ) as ws:
            msg = ws.receive_json()
            assert msg["event_type"] == "connected"


def test_dashboard_positions_trades_signals_profit_and_market(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        dash = client.get("/api/dashboard?signals_limit=5&trades_limit=5")
        assert dash.status_code == 200
        d = dash.json()
        assert d["broker"] == "paper"
        assert d["initial_capital"] == 100000.0
        assert d["cash_balance"] == 100000.0
        assert d["total_equity"] == 100000.0
        assert d["bot_running"] is False

        quotes_default = client.get("/api/market/quotes")
        assert quotes_default.status_code == 200
        assert len(quotes_default.json()) >= 5

        quotes_custom = client.get("/api/market/quotes?symbols=BTC-USDT,AAPL")
        assert quotes_custom.status_code == 200
        q_syms = [q["symbol"] for q in quotes_custom.json()]
        assert q_syms == ["BTC/USDT", "AAPL"]

        candles = client.get(
            "/api/market/candles?symbol=BTC/USDT&market=crypto&timeframe=1h&limit=40"
        )
        assert candles.status_code == 200
        c_list = candles.json()
        assert len(c_list) == 40
        assert c_list[0]["timestamp"] < c_list[-1]["timestamp"]

        assert client.get("/api/positions").status_code == 200
        assert client.get("/api/trades").status_code == 200
        assert client.get("/api/profit/history").status_code == 200
        assert client.get("/api/signals").status_code == 200


def test_manual_order_and_close_position_normalization(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        # Place manual buy order for ETH/USDT
        order_resp = client.post(
            "/api/orders/manual",
            json={
                "symbol": "ETH/USDT",
                "market": "crypto",
                "side": "buy",
                "notional_usd": 2500.0,
                "stop_loss_pct": 0.03,
                "take_profit_pct": 0.06,
                "reason": "Manual test entry",
            },
        )
        assert order_resp.status_code == 200
        order_data = order_resp.json()
        assert order_data["accepted"] is True
        assert order_data["trade"]["symbol"] == "ETH/USDT"
        assert order_data["position"]["symbol"] == "ETH/USDT"

        # Verify open positions filtered by market
        pos_crypto = client.get("/api/positions?market=crypto")
        assert pos_crypto.status_code == 200
        assert len(pos_crypto.json()) == 1
        assert pos_crypto.json()[0]["symbol"] == "ETH/USDT"

        pos_stock = client.get("/api/positions?market=us_stock")
        assert pos_stock.status_code == 200
        assert pos_stock.json() == []

        # Verify trades list
        trades_resp = client.get("/api/trades?symbol=ETH-USDT&market=crypto&limit=10")
        assert trades_resp.status_code == 200
        assert len(trades_resp.json()) == 1

        # Close via dash-delimited symbol (ETH-USDT -> ETH/USDT)
        close_dash = client.post(
            "/api/positions/ETH-USDT/close",
            json={"market": "crypto", "reason": "Close via dash"},
        )
        assert close_dash.status_code == 200
        assert close_dash.json()["closed"] is True
        assert close_dash.json()["symbol"] == "ETH/USDT"

        # Closing again returns 404
        close_missing = client.post("/api/positions/ETH%2FUSDT/close")
        assert close_missing.status_code == 404

        # Buy BTC/USDT and close via URL-encoded slash (BTC%2FUSDT) without body
        buy_btc = client.post(
            "/api/orders/manual",
            json={
                "symbol": "BTC/USDT",
                "market": "crypto",
                "side": "buy",
                "quantity": 0.05,
            },
        )
        assert buy_btc.status_code == 200
        close_encoded = client.post("/api/positions/BTC%2FUSDT/close")
        assert close_encoded.status_code == 200
        assert close_encoded.json()["symbol"] == "BTC/USDT"
        assert close_encoded.json()["closed"] is True

        # Reject order exceeding available cash -> 409 Conflict
        too_big = client.post(
            "/api/orders/manual",
            json={
                "symbol": "BTC/USDT",
                "market": "crypto",
                "side": "buy",
                "notional_usd": 5_000_000.0,
            },
        )
        assert too_big.status_code == 409

        # Selling a symbol with no open position -> rejected by RiskGuardian (409 Conflict)
        sell_missing = client.post(
            "/api/orders/manual",
            json={
                "symbol": "SOL/USDT",
                "market": "crypto",
                "side": "sell",
                "quantity": 1.0,
            },
        )
        assert sell_missing.status_code == 409

        # Blank symbol -> 400 Bad Request
        blank_symbol = client.post(
            "/api/orders/manual",
            json={
                "symbol": "   ",
                "market": "crypto",
                "side": "buy",
                "notional_usd": 100.0,
            },
        )
        assert blank_symbol.status_code == 400

        # Invalid input (neither quantity nor notional_usd) -> 422 validation error
        bad_req = client.post(
            "/api/orders/manual",
            json={
                "symbol": "BTC/USDT",
                "market": "crypto",
                "side": "buy",
            },
        )
        assert bad_req.status_code == 422


def test_bot_lifecycle_tick_kill_switch_and_reset_paper(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        # Execute one deterministic tick
        tick = client.post("/api/bot/tick")
        assert tick.status_code == 200
        tick_body = tick.json()
        assert tick_body["quotes_updated"] >= 1
        assert tick_body["signals_generated"] >= 1

        # Signals & profit history recorded
        assert len(client.get("/api/signals").json()) >= 1
        assert len(client.get("/api/profit/history").json()) >= 1

        # Start bot
        started = client.post("/api/bot/start")
        assert started.status_code == 200
        assert started.json()["running"] is True

        # Reset paper refused while running -> 409
        reset_while_running = client.post("/api/bot/reset-paper")
        assert reset_while_running.status_code == 409

        # Stop bot
        stopped = client.post("/api/bot/stop")
        assert stopped.status_code == 200
        assert stopped.json()["running"] is False

        # Open a position, then trigger kill switch with liquidation
        order = client.post(
            "/api/orders/manual",
            json={
                "symbol": "AAPL",
                "market": "us_stock",
                "side": "buy",
                "notional_usd": 2400.0,
            },
        )
        assert order.status_code == 200

        ks_on = client.post("/api/bot/kill-switch")
        assert ks_on.status_code == 200
        ks_body = ks_on.json()
        assert ks_body["kill_switch_active"] is True
        assert ks_body["running"] is False
        assert "AAPL" in ks_body["closed_symbols"]

        # While kill switch active, start and manual orders return 409
        assert client.post("/api/bot/start").status_code == 409
        blocked_order = client.post(
            "/api/orders/manual",
            json={
                "symbol": "MSFT",
                "market": "us_stock",
                "side": "buy",
                "notional_usd": 1000.0,
            },
        )
        assert blocked_order.status_code == 409

        # Clear kill switch
        ks_off = client.post(
            "/api/bot/kill-switch",
            json={"activate": False, "close_all_positions": False, "reason": "Reset"},
        )
        assert ks_off.status_code == 200
        assert ks_off.json()["kill_switch_active"] is False

        # Reset paper portfolio when stopped
        reset_ok = client.post("/api/bot/reset-paper", json={"initial_capital": 50000.0})
        assert reset_ok.status_code == 200
        reset_body = reset_ok.json()
        assert reset_body["reset"] is True
        assert reset_body["initial_capital"] == 50000.0
        assert reset_body["cash_balance"] == 50000.0


def test_config_get_and_put_live_safety_lock(tmp_path: Path) -> None:
    with _build_test_client(tmp_path, live_trading_enabled=False) as client:
        cfg_resp = client.get("/api/config")
        assert cfg_resp.status_code == 200
        cfg = BotConfig(**cfg_resp.json())
        assert cfg.broker == BrokerMode.PAPER

        # Valid update
        updated = cfg.model_copy(update={"tick_interval_seconds": 30})
        put_ok = client.put("/api/config", json=updated.model_dump(mode="json"))
        assert put_ok.status_code == 200
        assert put_ok.json()["tick_interval_seconds"] == 30
        assert client.get("/api/config").json()["tick_interval_seconds"] == 30

        # Switching to live broker without live_trading_enabled -> 403
        live_attempt_1 = cfg.model_copy(
            update={"broker": BrokerMode.BINANCE_LIVE, "live_trading_enabled": False}
        )
        r1 = client.put("/api/config", json=live_attempt_1.model_dump(mode="json"))
        assert r1.status_code == 403

        # Even with payload live_trading_enabled=True, server env LIVE_TRADING_ENABLED=false -> 403
        live_attempt_2 = cfg.model_copy(
            update={"broker": BrokerMode.ALPACA_LIVE, "live_trading_enabled": True}
        )
        r2 = client.put("/api/config", json=live_attempt_2.model_dump(mode="json"))
        assert r2.status_code == 403


def test_backtest_endpoint(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        resp = client.post(
            "/api/backtest",
            json={
                "symbol": "BTC/USDT",
                "market": "crypto",
                "timeframe": "1h",
                "lookback_days": 30,
                "initial_capital": 100000.0,
                "fee_rate": 0.001,
                "slippage_rate": 0.0005,
            },
        )
        assert resp.status_code == 200
        result = resp.json()
        assert result["symbol"] == "BTC/USDT"
        assert result["market"] == "crypto"
        assert result["initial_capital"] == 100000.0
        assert result["final_equity"] > 0.0
        assert 0.0 <= result["win_rate"] <= 1.0
        assert len(result["equity_curve"]) > 0


def test_websocket_live_handshake_ping_heartbeat_and_events(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(routes, "WS_HEARTBEAT_INTERVAL_SECONDS", 0.15)
    with _build_test_client(tmp_path) as client:
        with client.websocket_connect("/ws/live") as ws:
            connected = ws.receive_json()
            assert connected["event_type"] == "connected"
            assert connected["data"]["broker"] == "paper"
            assert connected["data"]["bot_running"] is False

            # Explicit ping -> immediate heartbeat
            ws.send_json({"type": "ping"})
            pong = ws.receive_json()
            assert pong["event_type"] == "heartbeat"
            assert pong["message"] == "pong"

            # Periodic heartbeat when idle
            periodic = ws.receive_json()
            assert periodic["event_type"] == "heartbeat"

            # Trigger an engine action while connected and verify event relay
            tick_resp = client.post("/api/bot/tick")
            assert tick_resp.status_code == 200
            seen_types: list[str] = []
            for _ in range(25):
                ev = ws.receive_json()
                seen_types.append(ev["event_type"])
                if ev["event_type"] == "tick_completed":
                    break
            assert "tick_completed" in seen_types
