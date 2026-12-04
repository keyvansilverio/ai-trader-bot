"""Comprehensive mocked tests for Wave 6 multi-exchange brokers, vault, and REST APIs."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
from cryptography.exceptions import InvalidTag
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.brokers.alpaca import AlpacaBroker  # noqa: E402
from app.brokers.binance import BinanceBroker  # noqa: E402
from app.brokers.bybit import BybitBroker  # noqa: E402
from app.brokers.factory import create_broker  # noqa: E402
from app.brokers.kraken import KrakenBroker, from_kraken_asset, to_kraken_pair  # noqa: E402
from app.brokers.okx import OkxBroker  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.crypto_vault import CredentialsVault, mask_api_key  # noqa: E402
from app.db.database import Database  # noqa: E402
from app.engine.trading_engine import TradingEngine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.market.price_fetcher import PriceFetcher  # noqa: E402
from app.models import (  # noqa: E402
    LIVE_BROKER_MODES,
    BrokerMode,
    Candle,
    MarketType,
    OrderSide,
    Quote,
    WatchlistItem,
)

_TOKEN = "T" * 40
_KRAKEN_B64_SECRET = base64.b64encode(b"super-secret-kraken-key-material-1234").decode("ascii")


def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "database_path": str(tmp_path / "exchanges.db"),
        "paper_initial_capital": 100000.0,
        "live_trading_enabled": False,
        "credentials_encryption_key": "vault-master-key-for-tests-32chars",
        "app_api_token": "",
        "rate_limit_enabled": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


class _StubPF:
    def __init__(self, quotes: dict[str, float]) -> None:
        self.quotes = quotes

    async def get_quote(self, symbol: str, market: MarketType) -> Quote:
        return Quote(
            symbol=symbol,
            market=market,
            price=self.quotes[symbol],
            timestamp=datetime.now(UTC),
            source="stub",
        )

    async def get_quotes(self, items: list[tuple[str, MarketType]]) -> list[Quote]:
        return [await self.get_quote(sym, mkt) for sym, mkt in items if sym in self.quotes]

    async def get_candles(
        self, symbol: str, market: MarketType, timeframe: str = "15m", limit: int = 120
    ) -> list[Candle]:
        raise AssertionError(f"Unexpected candle fetch for {symbol} ({market})")


# ---------------------------------------------------------------------------
# 1. AES-256-GCM CredentialsVault & SQLite CRUD
# ---------------------------------------------------------------------------


def test_crypto_vault_aes256_gcm_and_db_crud(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    vault = CredentialsVault(settings=settings)

    payload = {"api_key": "ab12345678xy89", "api_secret": "sec-9999", "passphrase": "pass"}
    enc1 = vault.encrypt_payload(payload)
    enc2 = vault.encrypt_payload(payload)
    assert enc1 != enc2  # random salt + nonce every encryption
    assert "sec-9999" not in enc1
    assert "ab12345678xy89" not in enc1

    dec = vault.decrypt_payload(enc1)
    assert dec == payload

    wrong_vault = CredentialsVault(secret="wrong-key")
    with pytest.raises(InvalidTag):
        wrong_vault.decrypt_payload(enc1)

    assert mask_api_key("ab12345678xy89") == "ab12****xy89"
    assert mask_api_key("1234") == "****"
    assert mask_api_key("") == ""

    db = Database(db_path=settings.database_path)
    db.init_schema()
    db.upsert_broker_credentials("binance", True, enc1, base_url="https://api.binance.us")
    row = db.get_broker_credentials("binance", True)
    assert row is not None
    assert row["base_url"] == "https://api.binance.us"
    assert row["encrypted_payload"] == enc1

    meta = db.list_broker_credentials_meta()
    assert len(meta) == 1
    assert "encrypted_payload" not in meta[0]
    assert meta[0]["provider"] == "binance"
    assert meta[0]["is_testnet"] is True

    assert db.delete_broker_credentials("binance", True) is True
    assert db.get_broker_credentials("binance", True) is None
    db.close()


# ---------------------------------------------------------------------------
# 2. PriceFetcher: data-api.binance.vision Fallback on HTTP 451
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_price_fetcher_binance_vision_fallback_on_451(tmp_path: Path) -> None:
    seen_hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_hosts.append(request.url.host)
        if request.url.host == "api.binance.com":
            return httpx.Response(451, json={"msg": "Restricted location"})
        if request.url.host == "data-api.binance.vision":
            if request.url.path == "/api/v3/ticker/24hr":
                return httpx.Response(
                    200,
                    json={
                        "symbol": "BTCUSDT",
                        "lastPrice": "96250.0",
                        "bidPrice": "96240.0",
                        "askPrice": "96260.0",
                        "priceChangePercent": "1.2",
                        "volume": "4200.0",
                        "closeTime": 1764871200000,
                    },
                )
            if request.url.path == "/api/v3/klines":
                return httpx.Response(
                    200,
                    json=[
                        [1764870300000, "95900", "96300", "95800", "96100", "10.0"],
                        [1764871200000, "96100", "96400", "96000", "96250", "12.0"],
                    ],
                )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pf = PriceFetcher(
        settings=_make_settings(tmp_path),
        client=client,
        max_retries=1,
        backoff_base=0.0,
    )
    quote = await pf.get_quote("BTC/USDT", MarketType.CRYPTO)
    assert quote.source == "binance_vision"
    assert quote.price == pytest.approx(96250.0)
    assert pf.is_in_cooldown("binance_public") is True

    candles = await pf.get_candles("BTC/USDT", MarketType.CRYPTO, "15m", limit=2)
    assert len(candles) == 2
    assert candles[-1].close == pytest.approx(96250.0)
    assert "data-api.binance.vision" in seen_hosts
    await client.aclose()


# ---------------------------------------------------------------------------
# 3. Binance: Time Sync, stepSize Rounding, SQLite Persistence & 451 Detection
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_binance_step_size_time_sync_db_persistence_and_geo_451(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, live_trading_enabled=True)
    db = Database(db_path=settings.database_path)
    db.init_schema()
    captured: dict[str, object] = {"order_calls": 0, "timestamps": []}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.binance.us"
        if request.url.path == "/api/v3/time":
            server_ms = int(time.time() * 1000) + 5000
            return httpx.Response(200, json={"serverTime": server_ms})
        if request.url.path == "/api/v3/exchangeInfo":
            return httpx.Response(
                200,
                json={
                    "symbols": [
                        {
                            "symbol": "BTCUSDT",
                            "filters": [
                                {"filterType": "LOT_SIZE", "minQty": "0.001", "stepSize": "0.001"},
                                {"filterType": "MIN_NOTIONAL", "minNotional": "10.0"},
                            ],
                        }
                    ]
                },
            )
        if request.url.path == "/api/v3/order":
            captured["order_calls"] = int(captured["order_calls"]) + 1  # type: ignore[arg-type]
            qs = parse_qs(request.url.query.decode("utf-8"))
            captured["qty"] = qs["quantity"][0]
            captured["recvWindow"] = qs["recvWindow"][0]
            return httpx.Response(
                200,
                json={
                    "orderId": 9001,
                    "executedQty": qs["quantity"][0],
                    "cummulativeQuoteQty": str(float(qs["quantity"][0]) * 95000.0),
                    "fills": [{"price": "95000.0", "commission": "1.2"}],
                },
            )
        if request.url.path == "/api/v3/account":
            return httpx.Response(
                200,
                json={
                    "balances": [
                        {"asset": "USDT", "free": "5000.0", "locked": "0.0"},
                        {"asset": "BTC", "free": "0.123", "locked": "0.0"},
                    ]
                },
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pf = _StubPF({"BTC/USDT": 96000.0})
    broker = BinanceBroker(
        settings=settings,
        mode=BrokerMode.BINANCE_LIVE,
        price_fetcher=pf,  # type: ignore[arg-type]
        client=client,
        db=db,
        api_key="b-key-1234",
        api_secret="b-secret-1234",
        base_url="https://api.binance.us",
    )

    # Quantity 0.123999 rounds DOWN to stepSize=0.001 -> "0.123"
    trade, pos = await broker.execute_order(
        symbol="BTC/USDT",
        market=MarketType.CRYPTO,
        side=OrderSide.BUY,
        quantity=0.123999,
        stop_loss=91000.0,
        take_profit=105000.0,
    )
    assert captured["qty"] == "0.123"
    assert captured["recvWindow"] == "10000"
    assert broker._time_synced is True
    assert trade.quantity == pytest.approx(0.123)
    assert pos is not None
    assert pos.stop_loss == pytest.approx(91000.0)

    # Below minQty -> ValueError
    with pytest.raises(ValueError, match="minQty"):
        await broker.execute_order("BTC/USDT", MarketType.CRYPTO, OrderSide.BUY, quantity=0.0005)

    # Position metadata (avg_entry_price, SL, TP) survives get_positions() via SQLite
    positions = await broker.get_positions()
    assert len(positions) == 1
    assert positions[0].avg_entry_price == pytest.approx(95000.0)
    assert positions[0].current_price == pytest.approx(96000.0)
    assert positions[0].stop_loss == pytest.approx(91000.0)
    assert positions[0].take_profit == pytest.approx(105000.0)
    assert positions[0].unrealized_pnl > 0

    test_ok = await broker.test_connection()
    assert test_ok.reachable is True
    assert test_ok.authenticated is True
    assert test_ok.geo_restricted is False
    assert test_ok.balance_summary["USDT"] == pytest.approx(5000.0)
    await client.aclose()

    # HTTP 451 geo-restriction detection
    geo_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(451, json={"msg": "restricted"}))
    )
    geo_broker = BinanceBroker(
        settings=settings,
        mode=BrokerMode.BINANCE_TESTNET,
        client=geo_client,
        api_key="b-key-1234",
        api_secret="b-secret-1234",
    )
    geo_res = await geo_broker.test_connection()
    assert geo_res.reachable is False
    assert geo_res.authenticated is False
    assert geo_res.geo_restricted is True
    assert "451" in geo_res.message
    await geo_client.aclose()
    db.close()


# ---------------------------------------------------------------------------
# 4. Bybit V5 Testnet / Live / Geo-Block
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bybit_v5_signing_orders_and_geo_403(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    db = Database(db_path=settings.database_path)
    db.init_schema()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api-testnet.bybit.com"
        if request.url.path == "/v5/market/time":
            return httpx.Response(
                200, json={"retCode": 0, "result": {"timeSecond": str(int(time.time()))}}
            )
        if request.url.path == "/v5/market/instruments-info":
            return httpx.Response(
                200,
                json={
                    "retCode": 0,
                    "result": {
                        "list": [
                            {
                                "symbol": "BTCUSDT",
                                "lotSizeFilter": {
                                    "basePrecision": "0.001",
                                    "minOrderQty": "0.001",
                                    "minOrderAmt": "5",
                                },
                            }
                        ]
                    },
                },
            )
        # Verify Bybit V5 HMAC-SHA256 headers
        ts = request.headers["X-BAPI-TIMESTAMP"]
        api_key = request.headers["X-BAPI-API-KEY"]
        rw = request.headers["X-BAPI-RECV-WINDOW"]
        sig = request.headers["X-BAPI-SIGN"]
        payload_str = (
            request.url.query.decode("utf-8")
            if request.method == "GET"
            else request.content.decode("utf-8")
        )
        expected = hmac.new(
            b"bybit-secret",
            f"{ts}{api_key}{rw}{payload_str}".encode(),
            hashlib.sha256,
        ).hexdigest()
        assert sig == expected

        if request.url.path == "/v5/order/create":
            body = json.loads(request.content.decode("utf-8"))
            assert body["category"] == "spot"
            assert body["qty"] == "0.25"
            return httpx.Response(200, json={"retCode": 0, "result": {"orderId": "byb_123"}})
        if request.url.path == "/v5/account/wallet-balance":
            return httpx.Response(
                200,
                json={
                    "retCode": 0,
                    "result": {
                        "list": [
                            {
                                "coin": [
                                    {"coin": "USDT", "walletBalance": "4000.0"},
                                    {"coin": "BTC", "walletBalance": "0.25"},
                                ]
                            }
                        ]
                    },
                },
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pf = _StubPF({"BTC/USDT": 95000.0})
    broker = BybitBroker(
        settings=settings,
        mode=BrokerMode.BYBIT_TESTNET,
        price_fetcher=pf,  # type: ignore[arg-type]
        client=client,
        db=db,
        api_key="bybit-key",
        api_secret="bybit-secret",
    )
    trade, pos = await broker.execute_order(
        "BTC/USDT", MarketType.CRYPTO, OrderSide.BUY, quantity=0.2509
    )
    assert trade.order_id == "byb_123"
    assert trade.broker == BrokerMode.BYBIT_TESTNET
    assert pos is not None and pos.quantity == pytest.approx(0.25)

    test_res = await broker.test_connection()
    assert test_res.reachable is True
    assert test_res.authenticated is True
    assert test_res.balance_summary["USDT"] == pytest.approx(4000.0)
    await client.aclose()

    # 403 Geo-block test
    geo_client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(403)))
    geo_broker = BybitBroker(
        settings=settings,
        mode=BrokerMode.BYBIT_TESTNET,
        client=geo_client,
        api_key="k",
        api_secret="s",
    )
    geo_res = await geo_broker.test_connection()
    assert geo_res.geo_restricted is True
    await geo_client.aclose()
    db.close()


# ---------------------------------------------------------------------------
# 5. OKX V5 Demo & Live
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_okx_v5_demo_header_signing_and_orders(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, live_trading_enabled=True)
    db = Database(db_path=settings.database_path)
    db.init_schema()
    seen_demo_headers: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "www.okx.com"
        if request.url.path == "/api/v5/public/time":
            return httpx.Response(200, json={"code": "0", "data": [{"ts": "1764871200000"}]})

        seen_demo_headers.append(request.headers.get("x-simulated-trading"))
        ts = request.headers["OK-ACCESS-TIMESTAMP"]
        assert request.headers["OK-ACCESS-PASSPHRASE"] == "okx-pass"
        req_path = request.url.raw_path.decode("utf-8")
        body_str = request.content.decode("utf-8") if request.method == "POST" else ""
        prehash = f"{ts}{request.method}{req_path}{body_str}"
        expected_sign = base64.b64encode(
            hmac.new(b"okx-secret", prehash.encode("utf-8"), hashlib.sha256).digest()
        ).decode("ascii")
        assert request.headers["OK-ACCESS-SIGN"] == expected_sign

        if request.url.path == "/api/v5/trade/order":
            body = json.loads(body_str)
            assert body["instId"] == "BTC-USDT"
            assert body["tdMode"] == "cash"
            return httpx.Response(
                200, json={"code": "0", "data": [{"ordId": "okx_99", "sCode": "0"}]}
            )
        if request.url.path == "/api/v5/account/balance":
            return httpx.Response(
                200,
                json={
                    "code": "0",
                    "data": [
                        {
                            "details": [
                                {"ccy": "USDT", "cashBal": "8000.0", "eq": "8000.0"},
                                {"ccy": "ETH", "cashBal": "1.5", "eq": "1.5"},
                            ]
                        }
                    ],
                },
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pf = _StubPF({"BTC/USDT": 95000.0, "ETH/USDT": 3500.0})

    demo_broker = OkxBroker(
        settings=settings,
        mode=BrokerMode.OKX_DEMO,
        price_fetcher=pf,  # type: ignore[arg-type]
        client=client,
        db=db,
        api_key="okx-key",
        api_secret="okx-secret",
        passphrase="okx-pass",
    )
    trade, _ = await demo_broker.execute_order(
        "BTC/USDT", MarketType.CRYPTO, OrderSide.BUY, quantity=0.05
    )
    assert trade.order_id == "okx_99"
    assert seen_demo_headers[-1] == "1"

    test_demo = await demo_broker.test_connection()
    assert test_demo.authenticated is True
    assert test_demo.balance_summary["USDT"] == pytest.approx(8000.0)

    live_broker = OkxBroker(
        settings=settings,
        mode=BrokerMode.OKX_LIVE,
        price_fetcher=pf,  # type: ignore[arg-type]
        client=client,
        db=db,
        api_key="okx-key",
        api_secret="okx-secret",
        passphrase="okx-pass",
    )
    await live_broker.test_connection()
    assert seen_demo_headers[-1] is None  # no simulated-trading header on Live!
    await client.aclose()
    db.close()


# ---------------------------------------------------------------------------
# 6. Kraken Spot
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_kraken_hmac_sha512_pair_mapping_and_orders(tmp_path: Path) -> None:
    assert to_kraken_pair("BTC/USDT") == "XBTUSDT"
    assert to_kraken_pair("DOGE/USDT") == "XDGUSDT"
    assert from_kraken_asset("XXBT") == "BTC"
    assert from_kraken_asset("ZUSD") == "USD"

    settings = _make_settings(tmp_path, live_trading_enabled=True)
    db = Database(db_path=settings.database_path)
    db.init_schema()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.kraken.com"
        if request.url.path == "/0/public/Time":
            return httpx.Response(200, json={"error": [], "result": {"unixtime": 1764871200}})

        postdata = request.content.decode("utf-8")
        parsed = parse_qs(postdata)
        nonce = parsed["nonce"][0]
        encoded = (nonce + postdata).encode("utf-8")
        msg = request.url.path.encode("utf-8") + hashlib.sha256(encoded).digest()
        expected_sig = base64.b64encode(
            hmac.new(base64.b64decode(_KRAKEN_B64_SECRET), msg, hashlib.sha512).digest()
        ).decode("ascii")
        assert request.headers["API-Key"] == "kraken-key"
        assert request.headers["API-Sign"] == expected_sig

        if request.url.path == "/0/private/AddOrder":
            assert parsed["pair"] == ["XBTUSDT"]
            assert parsed["type"] == ["buy"]
            return httpx.Response(
                200, json={"error": [], "result": {"txid": ["KRAK-TX-1"]}}
            )
        if request.url.path == "/0/private/Balance":
            return httpx.Response(
                200,
                json={"error": [], "result": {"ZUSD": "12000.0", "XXBT": "0.15"}},
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pf = _StubPF({"BTC/USDT": 95000.0})
    broker = KrakenBroker(
        settings=settings,
        mode=BrokerMode.KRAKEN_LIVE,
        price_fetcher=pf,  # type: ignore[arg-type]
        client=client,
        db=db,
        api_key="kraken-key",
        api_secret=_KRAKEN_B64_SECRET,
    )
    trade, pos = await broker.execute_order(
        "BTC/USDT", MarketType.CRYPTO, OrderSide.BUY, quantity=0.15
    )
    assert trade.order_id == "KRAK-TX-1"
    assert pos is not None and pos.quantity == pytest.approx(0.15)

    test_res = await broker.test_connection()
    assert test_res.authenticated is True
    assert test_res.balance_summary["USD"] == pytest.approx(12000.0)
    assert test_res.balance_summary["BTC"] == pytest.approx(0.15)
    await client.aclose()
    db.close()


# ---------------------------------------------------------------------------
# 7. Alpaca Crypto + US Stocks
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_alpaca_crypto_and_stock_orders_and_test_connection(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    seen_payloads: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v2/orders":
            body = json.loads(request.content.decode("utf-8"))
            seen_payloads.append(body)
            return httpx.Response(
                200,
                json={
                    "id": f"alp_{len(seen_payloads)}",
                    "filled_qty": body.get("qty", "0.02"),
                    "filled_avg_price": "95000.0" if body["symbol"] == "BTC/USD" else "240.0",
                },
            )
        if request.method == "GET" and request.url.path == "/v2/account":
            return httpx.Response(
                200, json={"cash": "50000.0", "equity": "52000.0", "buying_power": "100000.0"}
            )
        if request.method == "DELETE" and request.url.path == "/v2/positions/BTCUSD":
            return httpx.Response(
                200, json={"id": "close_1", "filled_qty": "0.02", "filled_avg_price": "96000.0"}
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    broker = AlpacaBroker(
        settings=settings,
        mode=BrokerMode.ALPACA_PAPER,
        client=client,
        api_key="alp-key",
        api_secret="alp-sec",
    )
    assert broker.supported_markets == frozenset({MarketType.US_STOCK, MarketType.CRYPTO})

    t_crypto, _ = await broker.execute_order(
        "BTC/USDT", MarketType.CRYPTO, OrderSide.BUY, quantity=0.02
    )
    assert seen_payloads[-1]["symbol"] == "BTC/USD"
    assert seen_payloads[-1]["time_in_force"] == "gtc"
    assert t_crypto.market == MarketType.CRYPTO

    t_stock, _ = await broker.execute_order(
        "AAPL", MarketType.US_STOCK, OrderSide.BUY, quantity=5.0
    )
    assert seen_payloads[-1]["symbol"] == "AAPL"
    assert seen_payloads[-1]["time_in_force"] == "day"
    assert t_stock.market == MarketType.US_STOCK

    closed = await broker.close_position("BTC/USDT", market=MarketType.CRYPTO)
    assert closed is not None and closed.order_id == "close_1"

    test_res = await broker.test_connection()
    assert test_res.reachable is True
    assert test_res.authenticated is True
    assert test_res.balance_summary["EQUITY"] == pytest.approx(52000.0)
    await client.aclose()


# ---------------------------------------------------------------------------
# 8. TradingEngine: Market Filtering & Double Lock on All 5 Live Modes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_engine_market_filtering_and_double_lock_all_5_live_modes(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, live_trading_enabled=False)
    db = Database(db_path=settings.database_path)
    db.init_schema()

    # Check factory + engine double lock on all 5 LIVE_BROKER_MODES
    assert len(LIVE_BROKER_MODES) == 5
    for live_mode in LIVE_BROKER_MODES:
        with pytest.raises(PermissionError):
            create_broker(live_mode, db, None, settings)

    # Crypto-only broker in TradingEngine must skip US_STOCK watchlist items in run_tick()
    def binance_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v3/time":
            return httpx.Response(200, json={"serverTime": int(time.time() * 1000)})
        if request.url.path == "/api/v3/account":
            return httpx.Response(
                200, json={"balances": [{"asset": "USDT", "free": "10000.0", "locked": "0.0"}]}
            )
        return httpx.Response(404)

    class _CryptoOnlyPF(_StubPF):
        async def get_candles(
            self, symbol: str, market: MarketType, timeframe: str = "15m", limit: int = 120
        ) -> list[Candle]:
            if market != MarketType.CRYPTO:
                raise AssertionError("US_STOCK candles should be skipped for crypto-only broker!")
            now = datetime.now(UTC)
            return [
                Candle(
                    symbol=symbol,
                    market=market,
                    timeframe=timeframe,
                    timestamp=now,
                    open=95000.0,
                    high=95100.0,
                    low=94900.0,
                    close=95050.0,
                    volume=100.0,
                )
                for _ in range(30)
            ]

    pf = _CryptoOnlyPF({"BTC/USDT": 95000.0})
    client = httpx.AsyncClient(transport=httpx.MockTransport(binance_handler))
    binance_broker = BinanceBroker(
        settings=settings,
        mode=BrokerMode.BINANCE_TESTNET,
        price_fetcher=pf,  # type: ignore[arg-type]
        client=client,
        db=db,
        api_key="k1234",
        api_secret="s1234",
    )
    engine = TradingEngine(
        db=db,
        price_fetcher=pf,  # type: ignore[arg-type]
        settings=settings,
        broker=binance_broker,
    )
    cfg = engine.get_config().model_copy(
        update={
            "watchlist": [
                WatchlistItem(symbol="BTC/USDT", market=MarketType.CRYPTO, enabled=True),
                WatchlistItem(symbol="AAPL", market=MarketType.US_STOCK, enabled=True),
            ]
        }
    )
    await engine.update_config(cfg)

    for live_mode in LIVE_BROKER_MODES:
        with pytest.raises(PermissionError):
            await engine.update_config(
                cfg.model_copy(update={"broker": live_mode, "live_trading_enabled": True})
            )

    tick = await engine.run_tick()
    assert tick.quotes_updated == 1
    assert tick.signals_generated == 1
    assert tick.signals[0].symbol == "BTC/USDT"

    await client.aclose()
    db.close()


# ---------------------------------------------------------------------------
# 9. REST Endpoints `/api/brokers*` + Security + Reload
# ---------------------------------------------------------------------------


def test_brokers_rest_endpoints_vault_reload_and_security(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(
        tmp_path,
        app_api_token=_TOKEN,
        live_trading_enabled=False,
        rate_limit_enabled=True,
        rate_limit_sensitive_per_minute=20,
    )
    headers = {"Authorization": f"Bearer {_TOKEN}"}

    with TestClient(create_app(settings=settings)) as client:
        # Unauthenticated rejected
        assert client.get("/api/brokers").status_code == 401

        # GET /api/brokers lists all 5 providers
        res = client.get("/api/brokers", headers=headers)
        assert res.status_code == 200
        assert res.headers.get("Cache-Control") == "no-store"
        providers = [item["provider"] for item in res.json()]
        assert providers == ["binance", "bybit", "okx", "kraken", "alpaca"]

        # OKX requires passphrase
        bad_okx = client.put(
            "/api/brokers/okx/credentials",
            headers=headers,
            json={"api_key": "okx_12345678", "api_secret": "okx_sec_9999", "is_testnet": True},
        )
        assert bad_okx.status_code == 400

        # Save Binance credentials with custom base_url
        put_res = client.put(
            "/api/brokers/binance/credentials",
            headers=headers,
            json={
                "api_key": "bn12345678xy89",
                "api_secret": "super-secret-value",
                "is_testnet": True,
                "base_url": "https://api.binance.us",
            },
        )
        assert put_res.status_code == 200
        assert put_res.headers.get("Cache-Control") == "no-store"
        body = put_res.json()
        assert body["configured_testnet"] is True
        assert body["masked_api_key_testnet"] == "bn12****xy89"
        assert body["base_url_testnet"] == "https://api.binance.us"
        assert "super-secret-value" not in put_res.text

        # Reloaded credentials used when switching TradingEngine to binance_testnet
        cfg = client.get("/api/config", headers=headers).json()
        cfg["broker"] = "binance_testnet"
        assert client.put("/api/config", headers=headers, json=cfg).status_code == 200

        # Double live-safety lock on all 5 live modes via PUT /api/config
        for live_mode in ("binance_live", "bybit_live", "okx_live", "kraken_live", "alpaca_live"):
            live_cfg = dict(cfg)
            live_cfg["broker"] = live_mode
            live_cfg["live_trading_enabled"] = True
            assert client.put("/api/config", headers=headers, json=live_cfg).status_code == 403

        # POST /api/brokers/binance/test detects mocked 451 geo-restriction
        async def fake_test_conn(self: BinanceBroker):
            from app.models import BrokerTestResponse

            return BrokerTestResponse(
                provider="binance",
                mode=self.mode,
                reachable=False,
                authenticated=False,
                latency_ms=12.5,
                balance_summary={},
                geo_restricted=True,
                message="HTTP 451 geo-restricted",
            )

        monkeypatch.setattr(BinanceBroker, "test_connection", fake_test_conn)
        test_res = client.post(
            "/api/brokers/binance/test",
            headers=headers,
            json={"mode": "binance_testnet"},
        )
        assert test_res.status_code == 200
        assert test_res.json()["geo_restricted"] is True

        # DELETE /api/brokers/binance/credentials removes testnet key
        del_res = client.delete(
            "/api/brokers/binance/credentials?is_testnet=true",
            headers=headers,
        )
        assert del_res.status_code == 200
        assert del_res.json()["configured_testnet"] is False
        assert del_res.json()["masked_api_key_testnet"] is None
