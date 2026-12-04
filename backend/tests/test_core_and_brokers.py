"""Deterministic unit tests for core config, fees, SQLite DB, PriceFetcher, and brokers."""

from __future__ import annotations

import hashlib
import hmac
import json
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.brokers.binance import BinanceBroker
from app.brokers.factory import create_broker
from app.brokers.mt5_bridge_broker import B3Mt5Broker, ToroMt5Broker
from app.brokers.paper import PaperBroker
from app.core.config import DEFAULT_WATCHLIST, Settings, default_bot_config
from app.core.fees import apply_slippage, calculate_fee
from app.db.database import Database, normalize_symbol
from app.market.price_fetcher import PriceFetcher, PriceFetchError
from app.models import (
    AgentVote,
    BotEvent,
    BrokerMode,
    Candle,
    ConsensusSignal,
    MarketType,
    OrderSide,
    Position,
    ProfitPoint,
    Quote,
    SignalAction,
    TradeRecord,
)


def _now() -> datetime:
    return datetime(2026, 12, 4, 18, 0, 0, tzinfo=timezone.utc)


def _make_settings(tmp_path: Path, **overrides) -> Settings:
    defaults = {
        "database_path": str(tmp_path / "nested" / "trader.db"),
        "paper_initial_capital": 100000.0,
        "trade_fee_rate": 0.001,
        "slippage_rate": 0.0005,
        "live_trading_enabled": False,
        "binance_api_key": "test-b-key",
        "binance_api_secret": "test-b-secret",
        "toro_bridge_url": "http://127.0.0.1:8090",
        "toro_bridge_token": "test-toro-tok",
        "toro_bridge_secret": "test-toro-sec",
        "alpha_vantage_api_key": "test-av-key",
    }
    defaults.update(overrides)
    return Settings(**defaults)


# ---------------------------------------------------------------------------
# Config & Fees
# ---------------------------------------------------------------------------


def test_settings_and_default_watchlist(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    cfg = default_bot_config(settings)
    symbols = {(w.symbol, w.market) for w in DEFAULT_WATCHLIST}
    assert ("BTC/USDT", MarketType.CRYPTO) in symbols
    assert ("ETH/USDT", MarketType.CRYPTO) in symbols
    assert ("SOL/USDT", MarketType.CRYPTO) in symbols
    assert ("PETR4", MarketType.B3_STOCK) in symbols
    assert ("VALE3", MarketType.B3_STOCK) in symbols
    assert ("ITUB4", MarketType.B3_STOCK) in symbols
    assert ("BOVA11", MarketType.B3_STOCK) in symbols
    assert ("AAPL", MarketType.US_STOCK) in symbols
    assert ("NVDA", MarketType.US_STOCK) in symbols
    assert ("MSFT", MarketType.US_STOCK) in symbols
    assert ("SPY", MarketType.US_STOCK) in symbols
    assert cfg.broker == BrokerMode.PAPER
    assert cfg.live_trading_enabled is False
    assert len(cfg.watchlist) == 11


def test_fees_and_slippage_math() -> None:
    assert calculate_fee(10000.0, 0.001) == pytest.approx(10.0)
    assert calculate_fee(0.0, 0.001) == pytest.approx(0.0)
    assert apply_slippage(100.0, OrderSide.BUY, 0.0005) == pytest.approx(100.05)
    assert apply_slippage(100.0, OrderSide.SELL, 0.0005) == pytest.approx(99.95)
    assert apply_slippage(100.0, "buy", 0.001) == pytest.approx(100.1)

    with pytest.raises(ValueError):
        calculate_fee(-10.0, 0.001)
    with pytest.raises(ValueError):
        apply_slippage(0.0, OrderSide.BUY, 0.001)
    with pytest.raises(ValueError):
        apply_slippage(100.0, "invalid_side", 0.001)


# ---------------------------------------------------------------------------
# Database Persistence, Normalization & Reset
# ---------------------------------------------------------------------------


def test_database_wal_normalization_and_crud(tmp_path: Path) -> None:
    db_path = tmp_path / "subdir" / "test.db"
    db = Database(db_path=str(db_path), initial_capital=50000.0)
    db.init_schema()

    assert db_path.exists()
    assert db.ping() is True
    assert normalize_symbol("btc-usdt") == "BTC/USDT"
    assert normalize_symbol("BTC%2FUSDT") == "BTC/USDT"
    assert normalize_symbol("aapl", MarketType.US_STOCK) == "AAPL"

    acct = db.get_account()
    assert acct["initial_capital"] == 50000.0
    assert acct["cash_balance"] == 50000.0

    now = _now()
    pos = Position(
        symbol="BTC-USDT",
        market=MarketType.CRYPTO,
        side=OrderSide.BUY,
        quantity=0.5,
        avg_entry_price=90000.0,
        current_price=92000.0,
        market_value=46000.0,
        cost_basis=45000.0,
        unrealized_pnl=1000.0,
        unrealized_pnl_pct=2.22,
        stop_loss=88000.0,
        take_profit=98000.0,
        broker=BrokerMode.PAPER,
        opened_at=now,
        updated_at=now,
    )
    db.upsert_position(pos, trailing_stop_pct=0.02, high_water_mark=93000.0)

    loaded_pos = db.get_position("BTC/USDT")
    assert loaded_pos is not None
    assert loaded_pos.symbol == "BTC/USDT"
    assert db.get_position("BTC-USDT") is not None

    meta = db.get_position_meta("BTC-USDT")
    assert meta is not None
    assert meta["trailing_stop_pct"] == pytest.approx(0.02)
    assert meta["high_water_mark"] == pytest.approx(93000.0)

    # Updating position without passing trailing_stop_pct preserves metadata
    db.upsert_position(loaded_pos.model_copy(update={"current_price": 94000.0}))
    meta2 = db.get_position_meta("BTC/USDT")
    assert meta2 is not None
    assert meta2["trailing_stop_pct"] == pytest.approx(0.02)

    # Trades newest-first & filtering
    t1 = TradeRecord(
        id="trd_1",
        symbol="BTC-USDT",
        market=MarketType.CRYPTO,
        side=OrderSide.BUY,
        quantity=0.5,
        price=90000.0,
        notional=45000.0,
        fee=45.0,
        slippage=22.5,
        broker=BrokerMode.PAPER,
        executed_at=now,
    )
    t2 = TradeRecord(
        id="trd_2",
        symbol="AAPL",
        market=MarketType.US_STOCK,
        side=OrderSide.BUY,
        quantity=10.0,
        price=200.0,
        notional=2000.0,
        fee=2.0,
        slippage=1.0,
        broker=BrokerMode.PAPER,
        executed_at=now + timedelta(minutes=5),
    )
    db.insert_trade(t1)
    db.insert_trade(t2)
    trades = db.list_trades()
    assert [t.id for t in trades] == ["trd_2", "trd_1"]
    assert len(db.list_trades(symbol="BTC-USDT")) == 1
    assert len(db.list_trades(market=MarketType.US_STOCK)) == 1

    # Profit history oldest-first
    db.insert_profit_snapshot(
        ProfitPoint(
            timestamp=now,
            equity=50000.0,
            cash=50000.0,
            positions_value=0.0,
            realized_pnl=0.0,
            unrealized_pnl=0.0,
            total_pnl=0.0,
            total_pnl_pct=0.0,
            drawdown_pct=0.0,
        )
    )
    db.insert_profit_snapshot(
        ProfitPoint(
            timestamp=now + timedelta(minutes=1),
            equity=51000.0,
            cash=5000.0,
            positions_value=46000.0,
            realized_pnl=0.0,
            unrealized_pnl=1000.0,
            total_pnl=1000.0,
            total_pnl_pct=2.0,
            drawdown_pct=0.0,
        )
    )
    hist = db.list_profit_history(limit=10)
    assert [p.equity for p in hist] == [50000.0, 51000.0]

    # Signals
    sig = ConsensusSignal(
        id="sig_1",
        symbol="BTC-USDT",
        market=MarketType.CRYPTO,
        action=SignalAction.BUY,
        confidence=0.8,
        price_at_signal=90000.0,
        votes=[AgentVote(agent_name="trend", action=SignalAction.BUY, confidence=0.8)],
        created_at=now,
    )
    db.insert_signal(sig)
    assert len(db.list_signals(symbol="BTC/USDT", action=SignalAction.BUY)) == 1

    # Config, events, bot_state
    cfg = default_bot_config()
    loaded_cfg = db.load_config(cfg)
    assert loaded_cfg.paper_initial_capital == cfg.paper_initial_capital
    cfg.tick_interval_seconds = 30
    db.save_config(cfg)
    assert db.load_config(default_bot_config()).tick_interval_seconds == 30

    db.insert_event(BotEvent(event_type="tick_completed", message="ok", data={"n": 1}))
    db.set_bot_state("running", True)
    db.set_bot_state({"tick_count": 3})
    assert db.get_bot_state("running") is True
    assert db.get_bot_state()["tick_count"] == 3

    # Reset paper state
    reset_acct = db.reset_paper_state(75000.0)
    assert reset_acct["cash_balance"] == 75000.0
    assert reset_acct["initial_capital"] == 75000.0
    assert db.list_positions() == []
    assert db.list_trades() == []
    assert db.list_signals() == []
    assert db.list_profit_history() == []
    db.close()


def test_database_thread_safety(tmp_path: Path) -> None:
    db = Database(db_path=str(tmp_path / "threaded.db"))
    db.init_schema()
    errors: list[Exception] = []

    def worker(idx: int) -> None:
        try:
            for j in range(10):
                db.set_bot_state(f"k_{idx}_{j}", idx * 100 + j)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert len(db.get_bot_state()) == 40
    db.close()


# ---------------------------------------------------------------------------
# PriceFetcher: Cache, Cooldown, and Fallback
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_price_fetcher_binance_cache_cooldown_and_hyperliquid_fallback(
    tmp_path: Path,
) -> None:
    calls: list[str] = []
    binance_mode = {"status": 200}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if "api.binance.com/api/v3/ticker/24hr" in url:
            if binance_mode["status"] != 200:
                return httpx.Response(binance_mode["status"], json={"msg": "rate limited"})
            sym = request.url.params["symbol"]
            price = "95000.0" if sym == "BTCUSDT" else "3500.0"
            return httpx.Response(
                200,
                json={
                    "symbol": sym,
                    "lastPrice": price,
                    "bidPrice": price,
                    "askPrice": price,
                    "priceChangePercent": "2.5",
                    "volume": "1000.0",
                    "closeTime": 1764871200000,
                },
            )
        if "api.binance.com/api/v3/klines" in url:
            if binance_mode["status"] != 200:
                return httpx.Response(binance_mode["status"], json={"msg": "server err"})
            return httpx.Response(
                200,
                json=[
                    [1764870300000, "94000", "94500", "93900", "94400", "12.5"],
                    [1764871200000, "94400", "95100", "94300", "95000", "15.0"],
                ],
            )
        if "api.hyperliquid.xyz/info" in url:
            body = json.loads(request.content.decode("utf-8"))
            if body["type"] == "metaAndAssetCtxs":
                return httpx.Response(
                    200,
                    json=[
                        {"universe": [{"name": "BTC"}, {"name": "ETH"}]},
                        [
                            {
                                "midPx": "95123.0",
                                "prevDayPx": "90000.0",
                                "dayBaseVlm": "500.0",
                            },
                            {
                                "midPx": "3510.0",
                                "prevDayPx": "3400.0",
                                "dayBaseVlm": "2000.0",
                            },
                        ],
                    ],
                )
            if body["type"] == "candleSnapshot":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "t": 1764870300000,
                            "o": "94000",
                            "h": "94600",
                            "l": "93800",
                            "c": "94500",
                            "v": "20.0",
                        },
                        {
                            "t": 1764871200000,
                            "o": "94500",
                            "h": "95200",
                            "l": "94400",
                            "c": "95100",
                            "v": "25.0",
                        },
                    ],
                )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pf = PriceFetcher(
        settings=_make_settings(tmp_path),
        client=client,
        max_retries=1,
        backoff_base=0.0,
        cooldown_seconds=30.0,
        quote_ttl_seconds=60.0,
    )

    # 1. Primary Binance + TTL cache hit
    q1 = await pf.get_quote("BTC/USDT", MarketType.CRYPTO)
    assert q1.source == "binance_public"
    assert q1.price == 95000.0
    q1_cached = await pf.get_quote("BTC-USDT", MarketType.CRYPTO)
    assert q1_cached.price == 95000.0
    assert len(calls) == 1  # second call served from cache

    # 2. Binance 429 triggers retry, cooldown, and Hyperliquid fallback
    pf.clear_cache()
    calls.clear()
    binance_mode["status"] = 429
    q_fallback = await pf.get_quote("BTC/USDT", MarketType.CRYPTO)
    assert q_fallback.source == "hyperliquid"
    assert q_fallback.price == 95123.0
    assert pf.is_in_cooldown("binance_public") is True

    # 3. Subsequent uncached symbol skips Binance while in cooldown
    calls.clear()
    q_eth = await pf.get_quote("ETH/USDT", MarketType.CRYPTO)
    assert q_eth.source == "hyperliquid"
    assert q_eth.price == 3510.0
    assert all("api.binance.com" not in c for c in calls)

    # 4. Candles fallback also works via Hyperliquid
    candles = await pf.get_candles("BTC/USDT", MarketType.CRYPTO, timeframe="15m", limit=2)
    assert len(candles) == 2
    assert candles[0].timestamp < candles[1].timestamp
    assert candles[1].close == 95100.0

    # 5. Batch get_quotes
    batch = await pf.get_quotes([("BTC/USDT", MarketType.CRYPTO), ("ETH/USDT", MarketType.CRYPTO)])
    assert len(batch) == 2
    await client.aclose()


@pytest.mark.asyncio
async def test_price_fetcher_stock_yfinance_and_alpha_vantage_fallback(
    tmp_path: Path,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "alphavantage.co/query" in str(request.url):
            fn = request.url.params["function"]
            if fn == "GLOBAL_QUOTE":
                return httpx.Response(
                    200,
                    json={
                        "Global Quote": {
                            "01. symbol": "AAPL",
                            "05. price": "242.50",
                            "06. volume": "5000000",
                            "10. change percent": "1.5%",
                        }
                    },
                )
            if fn == "TIME_SERIES_INTRADAY":
                return httpx.Response(
                    200,
                    json={
                        "Time Series (15min)": {
                            "2026-12-04 15:45:00": {
                                "1. open": "241.0",
                                "2. high": "242.0",
                                "3. low": "240.5",
                                "4. close": "241.8",
                                "5. volume": "10000",
                            },
                            "2026-12-04 16:00:00": {
                                "1. open": "241.8",
                                "2. high": "243.0",
                                "3. low": "241.5",
                                "4. close": "242.5",
                                "5. volume": "12000",
                            },
                        }
                    },
                )
        return httpx.Response(500)

    def failing_yf_quote(symbol: str) -> Quote:
        raise RuntimeError("429 Too Many Requests from yfinance")

    def failing_yf_candles(symbol: str, tf: str, limit: int) -> list[Candle]:
        raise RuntimeError("yfinance unavailable")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pf = PriceFetcher(
        settings=_make_settings(tmp_path, alpha_vantage_api_key="av-demo"),
        client=client,
        max_retries=0,
        backoff_base=0.0,
        yf_quote_fn=failing_yf_quote,
        yf_candles_fn=failing_yf_candles,
    )

    q = await pf.get_quote("AAPL", MarketType.US_STOCK)
    assert q.source == "alpha_vantage"
    assert q.price == pytest.approx(242.50)
    assert pf.is_in_cooldown("yfinance") is True

    candles = await pf.get_candles("AAPL", MarketType.US_STOCK, timeframe="15m", limit=2)
    assert len(candles) == 2
    assert candles[1].close == pytest.approx(242.5)

    # Without Alpha Vantage key and failing yfinance, raises PriceFetchError
    pf_no_key = PriceFetcher(
        settings=_make_settings(tmp_path, alpha_vantage_api_key=""),
        client=client,
        max_retries=0,
        backoff_base=0.0,
        yf_quote_fn=failing_yf_quote,
    )
    with pytest.raises(PriceFetchError):
        await pf_no_key.get_quote("AAPL", MarketType.US_STOCK)

    await client.aclose()


# ---------------------------------------------------------------------------
# PaperBroker: Buy, Scale-in, Partial Sell, Close, PnL & Drawdown
# ---------------------------------------------------------------------------


class _StubPriceFetcher(PriceFetcher):
    def __init__(self, settings: Settings, prices: dict[str, float]) -> None:
        super().__init__(settings=settings)
        self.prices = prices

    async def get_quote(self, symbol: str, market: MarketType | str) -> Quote:
        norm = normalize_symbol(symbol, market)
        return Quote(
            symbol=norm,
            market=market if isinstance(market, MarketType) else MarketType(market),
            price=self.prices[norm],
            timestamp=_now(),
            source="stub",
        )


@pytest.mark.asyncio
async def test_paper_broker_lifecycle_pnl_and_drawdown(tmp_path: Path) -> None:
    settings = _make_settings(
        tmp_path,
        paper_initial_capital=100000.0,
        trade_fee_rate=0.001,
        slippage_rate=0.0005,
    )
    db = Database(db_path=settings.database_path, initial_capital=100000.0)
    db.init_schema()
    pf = _StubPriceFetcher(settings, {"BTC/USDT": 10000.0})
    broker = PaperBroker(db=db, price_fetcher=pf, settings=settings)

    # 1. Buy 1.0 BTC @ 10000 -> exec price 10005.0, fee 10.005
    buy1, pos1 = await broker.execute_order(
        symbol="BTC-USDT",
        market=MarketType.CRYPTO,
        side=OrderSide.BUY,
        quantity=1.0,
        stop_loss=9500.0,
        take_profit=12000.0,
        trailing_stop_pct=0.03,
        reasoning="Initial entry",
    )
    assert buy1.symbol == "BTC/USDT"
    assert buy1.price == pytest.approx(10005.0)
    assert buy1.fee == pytest.approx(10.005)
    assert pos1 is not None
    assert pos1.quantity == pytest.approx(1.0)
    assert pos1.avg_entry_price == pytest.approx(10005.0)

    # 2. Scale-in: price rises to 12000 -> Buy 1.0 BTC @ 12006.0
    pf.prices["BTC/USDT"] = 12000.0
    buy2, pos2 = await broker.execute_order(
        symbol="BTC/USDT",
        market=MarketType.CRYPTO,
        side=OrderSide.BUY,
        quantity=1.0,
        reasoning="Scale in",
    )
    assert pos2 is not None
    assert pos2.quantity == pytest.approx(2.0)
    assert pos2.avg_entry_price == pytest.approx((10005.0 + 12006.0) / 2.0)
    summary_peak = await broker.get_account_summary()
    assert summary_peak["peak_equity"] > 100000.0

    # 3. Price drops to 9000 -> partial sell 1.0 BTC -> realized loss & drawdown recorded
    pf.prices["BTC/USDT"] = 9000.0
    sell1, pos3 = await broker.execute_order(
        symbol="BTC/USDT",
        market=MarketType.CRYPTO,
        side=OrderSide.SELL,
        quantity=1.0,
        reasoning="Partial trim",
    )
    assert sell1.realized_pnl is not None
    assert sell1.realized_pnl < 0
    assert pos3 is not None
    assert pos3.quantity == pytest.approx(1.0)
    summary_dd = await broker.get_account_summary()
    assert summary_dd["max_drawdown_pct"] > 0.0

    # 4. Close remaining position via dash notation
    pf.prices["BTC/USDT"] = 15000.0
    close_trade = await broker.close_position("BTC-USDT", reason="Take profit")
    assert close_trade is not None
    assert close_trade.realized_pnl is not None
    assert close_trade.realized_pnl > 0
    assert await broker.get_positions() == []

    # Accounting identity check: cash == initial_capital + realized_pnl
    final_summary = await broker.get_account_summary()
    assert final_summary["cash_balance"] == pytest.approx(
        100000.0 + final_summary["realized_pnl"], rel=1e-6
    )

    # Cannot sell when no position or buy beyond cash
    with pytest.raises(ValueError):
        await broker.execute_order(
            symbol="BTC/USDT",
            market=MarketType.CRYPTO,
            side=OrderSide.SELL,
            quantity=0.1,
        )
    with pytest.raises(ValueError):
        await broker.execute_order(
            symbol="BTC/USDT",
            market=MarketType.CRYPTO,
            side=OrderSide.BUY,
            notional_usd=500000.0,
        )

    await pf.aclose()
    db.close()


# ---------------------------------------------------------------------------
# Live-mode Safety Locks & Binance / Toro MT5 Adapters
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_live_mode_safety_locks_and_factory(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, live_trading_enabled=False)
    db = Database(db_path=settings.database_path)
    db.init_schema()
    pf = PriceFetcher(settings=settings)

    assert isinstance(create_broker(BrokerMode.PAPER, db, pf, settings), PaperBroker)
    assert isinstance(
        create_broker(BrokerMode.BINANCE_TESTNET, db, pf, settings), BinanceBroker
    )
    assert isinstance(
        create_broker(BrokerMode.TORO_DEMO, db, pf, settings), ToroMt5Broker
    )
    assert isinstance(
        create_broker(BrokerMode.B3_MT5_DEMO, db, pf, settings), B3Mt5Broker
    )

    with pytest.raises(PermissionError):
        create_broker(BrokerMode.BINANCE_LIVE, db, pf, settings)
    with pytest.raises(PermissionError):
        create_broker(BrokerMode.TORO_LIVE, db, pf, settings)
    with pytest.raises(PermissionError):
        BinanceBroker(settings=settings, mode=BrokerMode.BINANCE_LIVE)
    with pytest.raises(PermissionError):
        ToroMt5Broker(settings=settings, mode=BrokerMode.TORO_LIVE)

    # Also verify runtime mutation guard if settings flipped after init
    enabled_settings = _make_settings(tmp_path, live_trading_enabled=True)
    b_live = BinanceBroker(settings=enabled_settings, mode=BrokerMode.BINANCE_LIVE)
    t_live = ToroMt5Broker(settings=enabled_settings, mode=BrokerMode.TORO_LIVE)
    enabled_settings.live_trading_enabled = False
    with pytest.raises(PermissionError):
        await b_live.execute_order("BTC/USDT", MarketType.CRYPTO, OrderSide.BUY, quantity=0.1)
    with pytest.raises(PermissionError):
        await t_live.execute_order("PETR4", MarketType.B3_STOCK, OrderSide.BUY, quantity=100.0)

    await b_live.aclose()
    await t_live.aclose()
    await pf.aclose()
    db.close()


@pytest.mark.asyncio
async def test_binance_testnet_hmac_signing_and_order(tmp_path: Path) -> None:
    settings = _make_settings(
        tmp_path,
        binance_api_key="my_api_key",
        binance_api_secret="my_secret_key",
    )
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "testnet.binance.vision"
        if request.url.path == "/api/v3/time":
            return httpx.Response(200, json={"serverTime": int(datetime.now(timezone.utc).timestamp() * 1000)})
        if request.url.path == "/api/v3/exchangeInfo":
            return httpx.Response(
                200,
                json={
                    "symbols": [
                        {
                            "symbol": "BTCUSDT",
                            "filters": [
                                {"filterType": "LOT_SIZE", "minQty": "0.00001", "stepSize": "0.00001"},
                                {"filterType": "NOTIONAL", "minNotional": "5.0"},
                            ],
                        }
                    ]
                },
            )

        assert request.headers.get("X-MBX-APIKEY") == "my_api_key"
        query = request.url.query.decode("utf-8")
        raw_without_sig, sig_part = query.rsplit("&signature=", 1)
        expected_sig = hmac.new(
            b"my_secret_key", raw_without_sig.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        assert sig_part == expected_sig
        captured["path"] = request.url.path
        parsed = parse_qs(query)
        assert parsed.get("recvWindow") == ["10000"]
        if "symbol" in parsed:
            captured["symbol"] = parsed["symbol"][0]

        if request.url.path == "/api/v3/order":
            return httpx.Response(
                200,
                json={
                    "orderId": 12345,
                    "executedQty": "0.1",
                    "cummulativeQuoteQty": "9500.0",
                    "fills": [{"price": "95000.0", "commission": "9.5"}],
                },
            )
        if request.url.path == "/api/v3/account":
            return httpx.Response(
                200,
                json={
                    "balances": [
                        {"asset": "USDT", "free": "10000.0", "locked": "0.0"},
                        {"asset": "BTC", "free": "0.1", "locked": "0.0"},
                    ]
                },
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pf = _StubPriceFetcher(settings, {"BTC/USDT": 95000.0})
    broker = BinanceBroker(
        settings=settings,
        mode=BrokerMode.BINANCE_TESTNET,
        price_fetcher=pf,
        client=client,
    )

    trade, pos = await broker.execute_order(
        symbol="BTC/USDT",
        market=MarketType.CRYPTO,
        side=OrderSide.BUY,
        quantity=0.1,
    )
    assert captured["symbol"] == "BTCUSDT"
    assert trade.order_id == "12345"
    assert trade.price == pytest.approx(95000.0)
    assert trade.fee == pytest.approx(9.5)
    assert pos is not None and pos.quantity == pytest.approx(0.1)

    summary = await broker.get_account_summary()
    assert summary["cash_balance"] == pytest.approx(10000.0)
    assert summary["positions_value"] == pytest.approx(9500.0)
    assert summary["total_equity"] == pytest.approx(19500.0)
    await client.aclose()


@pytest.mark.asyncio
async def test_toro_mt5_demo_adapter(tmp_path: Path) -> None:
    settings = _make_settings(
        tmp_path,
        toro_bridge_url="http://127.0.0.1:8090",
        toro_bridge_token="toro_key",
        toro_bridge_secret="toro_secret",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer toro_key"
        assert request.headers.get("X-MT5-Secret") == "toro_secret"

        if request.method == "POST" and request.url.path == "/order":
            return httpx.Response(
                200,
                json={"order_id": "mt5_ord_1", "symbol": "PETR4", "filled_qty": 100, "price": 38.5},
            )
        if request.method == "GET" and request.url.path == "/positions":
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "PETR4",
                        "side": "buy",
                        "quantity": 100,
                        "avg_entry_price": 38.5,
                        "current_price": 39.2,
                        "unrealized_pnl": 70.0,
                    }
                ],
            )
        if request.method == "DELETE" and request.url.path == "/positions/VALE3":
            return httpx.Response(404)
        if request.method == "GET" and request.url.path == "/account":
            return httpx.Response(
                200,
                json={"balance": 50000.0, "equity": 50070.0, "free_margin": 46150.0, "currency": "BRL"},
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    broker = ToroMt5Broker(
        settings=settings,
        mode=BrokerMode.TORO_DEMO,
        client=client,
    )

    trade, _ = await broker.execute_order(
        symbol="PETR4",
        market=MarketType.B3_STOCK,
        side=OrderSide.BUY,
        quantity=100.0,
    )
    assert trade.order_id == "mt5_ord_1"
    assert trade.price == pytest.approx(38.5)

    positions = await broker.get_positions()
    assert len(positions) == 1
    assert positions[0].symbol == "PETR4"
    assert positions[0].unrealized_pnl == pytest.approx(70.0)

    assert await broker.close_position("VALE3") is None
    summary = await broker.get_account_summary()
    assert summary["total_equity"] == pytest.approx(50070.0)
    await client.aclose()
