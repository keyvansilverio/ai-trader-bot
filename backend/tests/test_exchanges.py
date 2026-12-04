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

from app.brokers.binance import BinanceBroker  # noqa: E402
from app.brokers.bybit import BybitBroker  # noqa: E402
from app.brokers.factory import create_broker  # noqa: E402
from app.brokers.foxbit import FoxbitBroker, to_foxbit_market  # noqa: E402
from app.brokers.kraken import KrakenBroker, from_kraken_asset, to_kraken_pair  # noqa: E402
from app.brokers.mercadobitcoin import MercadoBitcoinBroker, to_mb_symbol  # noqa: E402
from app.brokers.mt5_bridge_broker import B3Mt5Broker, ToroMt5Broker  # noqa: E402
from app.brokers.okx import OkxBroker  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.crypto_vault import CredentialsVault, mask_api_key  # noqa: E402
from app.db.database import Database, normalize_symbol  # noqa: E402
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
# 7. B3 Stock (.SA yfinance), Toro/B3 MT5 Bridge, Mercado Bitcoin & Foxbit
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_b3_stock_normalization_and_yfinance_sa_suffix(tmp_path: Path) -> None:
    assert normalize_symbol("petr4.sa", MarketType.B3_STOCK) == "PETR4"
    assert normalize_symbol("vale3", MarketType.B3_STOCK) == "VALE3"

    seen_symbols: list[str] = []

    def fake_yf_quote(yf_sym: str) -> Quote:
        seen_symbols.append(yf_sym)
        return Quote(
            symbol=yf_sym,
            market=MarketType.US_STOCK,
            price=38.75,
            timestamp=datetime.now(UTC),
            source="yfinance",
        )

    def fake_yf_candles(yf_sym: str, timeframe: str, limit: int) -> list[Candle]:
        seen_symbols.append(yf_sym)
        return [
            Candle(
                symbol=yf_sym,
                market=MarketType.US_STOCK,
                timeframe=timeframe,
                timestamp=datetime.now(UTC),
                open=38.0,
                high=39.0,
                low=37.8,
                close=38.75,
                volume=100000.0,
            )
        ]

    pf = PriceFetcher(
        settings=_make_settings(tmp_path),
        yf_quote_fn=fake_yf_quote,
        yf_candles_fn=fake_yf_candles,
    )
    q = await pf.get_quote("PETR4", MarketType.B3_STOCK)
    assert q.symbol == "PETR4"
    assert q.market == MarketType.B3_STOCK
    assert q.price == pytest.approx(38.75)

    candles = await pf.get_candles("PETR4", MarketType.B3_STOCK, "15m", 10)
    assert len(candles) == 1
    assert candles[0].symbol == "PETR4"
    assert candles[0].market == MarketType.B3_STOCK
    assert seen_symbols == ["PETR4.SA", "PETR4.SA"]
    await pf.aclose()


@pytest.mark.asyncio
async def test_toro_and_b3_mt5_bridge_brokers_and_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(tmp_path, live_trading_enabled=True)

    # Missing base_url returns clean PT-BR guidance without throwing
    unconfigured = ToroMt5Broker(
        settings=settings,
        mode=BrokerMode.TORO_DEMO,
        api_key="tok",
        api_secret="sec",
        base_url="",
    )
    unconfigured_res = await unconfigured.test_connection()
    assert unconfigured_res.reachable is False
    assert "Bridge MT5" in unconfigured_res.message
    await unconfigured.aclose()

    # Test mt5_bridge FastAPI server directly with mocked MetaTrader5
    repo_root = BACKEND_DIR.parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from mt5_bridge import mt5_bridge as mt5_mod  # noqa: E402

    class _FakeAccountInfo:
        login = 998877
        server = "Toro-Demo"
        currency = "BRL"
        balance = 25000.0
        equity = 25150.0
        margin_free = 21000.0
        trade_mode = 0

    class _FakeTick:
        ask = 38.55
        bid = 38.50

    class _FakePos:
        ticket = 101
        symbol = "PETR4"
        type = 0
        volume = 100.0
        price_open = 38.0
        price_current = 38.55
        profit = 55.0
        sl = 36.5
        tp = 42.0

    class _FakeResult:
        retcode = 10009
        order = 55501
        volume = 100.0
        price = 38.55
        comment = "done"

    class _FakeMT5:
        POSITION_TYPE_BUY = 0
        ORDER_TYPE_BUY = 0
        ORDER_TYPE_SELL = 1
        TRADE_ACTION_DEAL = 1
        ORDER_TIME_GTC = 0
        ORDER_FILLING_RETURN = 2
        TRADE_RETCODE_DONE = 10009

        @staticmethod
        def initialize() -> bool:
            return True

        @staticmethod
        def last_error() -> tuple[int, str]:
            return (0, "ok")

        @staticmethod
        def account_info() -> _FakeAccountInfo:
            return _FakeAccountInfo()

        @staticmethod
        def positions_get(symbol: str | None = None) -> list[_FakePos]:
            if symbol and symbol != "PETR4":
                return []
            return [_FakePos()]

        @staticmethod
        def symbol_select(symbol: str, enable: bool) -> bool:
            return symbol == "PETR4" and enable

        @staticmethod
        def symbol_info_tick(symbol: str) -> _FakeTick:
            return _FakeTick()

        @staticmethod
        def order_send(payload: dict[str, object]) -> _FakeResult:
            return _FakeResult()

    monkeypatch.setenv("MT5_BRIDGE_TOKEN", "bridge-tok-123")
    monkeypatch.setenv("MT5_BRIDGE_SECRET", "bridge-sec-456")
    monkeypatch.setattr(mt5_mod, "_mt5_pkg", _FakeMT5())

    bridge_app = mt5_mod.create_bridge_app()
    bridge_client = TestClient(bridge_app)
    assert bridge_client.get("/health").status_code == 200
    assert bridge_client.get("/account").status_code == 401
    assert (
        bridge_client.get(
            "/account",
            headers={"Authorization": "Bearer bridge-tok-123", "X-MT5-Secret": "wrong"},
        ).status_code
        == 403
    )

    transport = httpx.ASGITransport(app=bridge_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://mt5.local") as async_client:
        b3_broker = B3Mt5Broker(
            settings=settings,
            mode=BrokerMode.B3_MT5_LIVE,
            client=async_client,
            api_key="bridge-tok-123",
            api_secret="bridge-sec-456",
            base_url="http://mt5.local",
        )
        conn = await b3_broker.test_connection()
        assert conn.reachable is True
        assert conn.authenticated is True
        assert conn.balance_summary["BRL"] == pytest.approx(25000.0)

        trade, pos = await b3_broker.execute_order(
            "PETR4", MarketType.B3_STOCK, OrderSide.BUY, quantity=100.0
        )
        assert trade.order_id == "55501"
        assert pos is not None and pos.symbol == "PETR4"

        closed = await b3_broker.close_position("PETR4")
        assert closed is not None and closed.order_id == "55501"


@pytest.mark.asyncio
async def test_mercadobitcoin_v4_auth_orders_and_waf_403(tmp_path: Path) -> None:
    assert to_mb_symbol("BTC/USDT") == "BTC-BRL"
    assert to_mb_symbol("ETH/BRL") == "ETH-BRL"

    settings = _make_settings(tmp_path, live_trading_enabled=True)
    db = Database(db_path=settings.database_path)
    db.init_schema()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.mercadobitcoin.net"
        if request.url.path == "/api/v4/symbols":
            return httpx.Response(200, json={"symbol": ["BTC-BRL"]})
        if request.method == "POST" and request.url.path == "/api/v4/authorize":
            body = json.loads(request.content.decode("utf-8"))
            assert body == {"login": "mb-login", "password": "mb-password"}
            return httpx.Response(
                200,
                json={"access_token": "mb_jwt_tok", "expiration": int(time.time()) + 3600},
            )
        assert request.headers.get("Authorization") == "Bearer mb_jwt_tok"
        if request.method == "GET" and request.url.path == "/api/v4/accounts":
            return httpx.Response(200, json=[{"id": "acc_mb_1", "currency": "BRL"}])
        if request.method == "GET" and request.url.path == "/api/v4/accounts/acc_mb_1/balances":
            return httpx.Response(
                200,
                json=[
                    {"symbol": "BRL", "available": "15000.0", "total": "15000.0"},
                    {"symbol": "BTC", "available": "0.02", "total": "0.02"},
                ],
            )
        if request.method == "POST" and request.url.path == "/api/v4/accounts/acc_mb_1/BTC-BRL/orders":
            return httpx.Response(200, json={"orderId": "mb_ord_77"})
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pf = _StubPF({"BTC/USDT": 550000.0})
    broker = MercadoBitcoinBroker(
        settings=settings,
        mode=BrokerMode.MERCADOBITCOIN_LIVE,
        price_fetcher=pf,  # type: ignore[arg-type]
        client=client,
        db=db,
        api_key="mb-login",
        api_secret="mb-password",
    )
    trade, pos = await broker.execute_order(
        "BTC/USDT", MarketType.CRYPTO, OrderSide.BUY, quantity=0.02
    )
    assert trade.order_id == "mb_ord_77"
    assert pos is not None and pos.quantity == pytest.approx(0.02)

    test_res = await broker.test_connection()
    assert test_res.reachable is True
    assert test_res.authenticated is True
    assert test_res.balance_summary["BRL"] == pytest.approx(15000.0)
    await client.aclose()

    waf_client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(403)))
    waf_broker = MercadoBitcoinBroker(
        settings=settings,
        mode=BrokerMode.MERCADOBITCOIN_LIVE,
        client=waf_client,
        api_key="mb-login",
        api_secret="mb-password",
    )
    waf_res = await waf_broker.test_connection()
    assert waf_res.geo_restricted is True
    await waf_client.aclose()
    db.close()


@pytest.mark.asyncio
async def test_foxbit_v3_hmac_signing_and_orders(tmp_path: Path) -> None:
    assert to_foxbit_market("BTC/USDT") == "btcbrl"
    assert to_foxbit_market("USDT/BRL") == "usdtbrl"

    settings = _make_settings(tmp_path, live_trading_enabled=True)
    db = Database(db_path=settings.database_path)
    db.init_schema()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.foxbit.com.br"
        if request.url.path == "/rest/v3/system/time":
            return httpx.Response(200, json={"timestamp": "2026-12-04T22:00:00Z"})

        ts = request.headers["X-FB-ACCESS-TIMESTAMP"]
        assert request.headers["X-FB-ACCESS-KEY"] == "fb-key"
        body_str = request.content.decode("utf-8") if request.method == "POST" else ""
        full_path = request.url.raw_path.decode("utf-8")
        prehash = f"{ts}{request.method}{full_path}{body_str}"
        expected_sig = hmac.new(
            b"fb-secret", prehash.encode(), hashlib.sha256
        ).hexdigest()
        assert request.headers["X-FB-ACCESS-SIGNATURE"] == expected_sig

        if request.url.path == "/rest/v3/orders":
            body = json.loads(body_str)
            assert body["market_symbol"] == "btcbrl"
            return httpx.Response(200, json={"id": 8881, "sn": "FB-SN-1"})
        if request.url.path == "/rest/v3/me/accounts":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"currency_symbol": "brl", "balance": "9200.0"},
                        {"currency_symbol": "btc", "balance": "0.01"},
                    ]
                },
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pf = _StubPF({"BTC/USDT": 550000.0})
    broker = FoxbitBroker(
        settings=settings,
        mode=BrokerMode.FOXBIT_LIVE,
        price_fetcher=pf,  # type: ignore[arg-type]
        client=client,
        db=db,
        api_key="fb-key",
        api_secret="fb-secret",
    )
    trade, pos = await broker.execute_order(
        "BTC/USDT", MarketType.CRYPTO, OrderSide.BUY, quantity=0.01
    )
    assert trade.order_id == "8881"
    assert pos is not None and pos.quantity == pytest.approx(0.01)

    test_res = await broker.test_connection()
    assert test_res.reachable is True
    assert test_res.authenticated is True
    assert test_res.balance_summary["BRL"] == pytest.approx(9200.0)
    await client.aclose()
    db.close()


# ---------------------------------------------------------------------------
# 8. TradingEngine: Market Filtering & Double Lock on All 8 Live Modes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_engine_market_filtering_and_double_lock_all_8_live_modes(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, live_trading_enabled=False)
    db = Database(db_path=settings.database_path)
    db.init_schema()

    # Check factory + engine double lock on all 8 LIVE_BROKER_MODES
    assert len(LIVE_BROKER_MODES) == 8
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

        # GET /api/brokers lists all 8 providers in Brazil-first order
        res = client.get("/api/brokers", headers=headers)
        assert res.status_code == 200
        assert res.headers.get("Cache-Control") == "no-store"
        providers = [item["provider"] for item in res.json()]
        assert providers == [
            "toro",
            "b3_mt5",
            "mercadobitcoin",
            "foxbit",
            "binance",
            "okx",
            "bybit",
            "kraken",
        ]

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

        # Double live-safety lock on all 8 live modes via PUT /api/config
        for live_mode in (
            "toro_live",
            "b3_mt5_live",
            "mercadobitcoin_live",
            "foxbit_live",
            "binance_live",
            "bybit_live",
            "okx_live",
            "kraken_live",
        ):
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
