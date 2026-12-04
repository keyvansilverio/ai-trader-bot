"""Unit tests for pure NumPy indicators, multi-agent consensus, RiskGuardian, and TradingEngine."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import uuid4

import httpx
import numpy as np
import pytest

from app.agents.breakout_agent import BreakoutAgent
from app.agents.consensus import SignalAggregator
from app.agents.llm_agent import LLMAgent
from app.agents.mean_reversion_agent import MeanReversionAgent
from app.agents.trend_agent import TrendAgent
from app.core.config import Settings
from app.db.database import Database
from app.engine.trading_engine import TradingEngine
from app.models import (
    AgentVote,
    BotConfig,
    BrokerMode,
    Candle,
    ConsensusSignal,
    KillSwitchRequest,
    ManualOrderRequest,
    MarketType,
    OrderSide,
    Position,
    Quote,
    ResetPaperRequest,
    RiskConfig,
    SignalAction,
    TradeRecord,
    WatchlistItem,
)
from app.risk.guardian import RiskGuardian
from app.strategy.indicators import (
    adx,
    atr,
    bollinger_bands,
    compute_feature_snapshot,
    ema,
    macd,
    rsi,
    volume_zscore,
)


def _make_candles(
    closes: list[float],
    *,
    symbol: str = "BTC/USDT",
    market: MarketType = MarketType.CRYPTO,
    timeframe: str = "1h",
    volumes: Optional[list[float]] = None,
    spread_pct: float = 0.004,
) -> list[Candle]:
    start = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    candles: list[Candle] = []
    for i, c in enumerate(closes):
        prev = closes[i - 1] if i > 0 else c
        hi = max(c, prev) * (1.0 + spread_pct)
        lo = min(c, prev) * (1.0 - spread_pct)
        vol = volumes[i] if volumes is not None else 100.0 + (i % 5) * 5.0
        candles.append(
            Candle(
                symbol=symbol,
                market=market,
                timeframe=timeframe,
                timestamp=start + timedelta(hours=i),
                open=round(prev, 4),
                high=round(hi, 4),
                low=round(lo, 4),
                close=round(c, 4),
                volume=float(vol),
            )
        )
    return candles


def _uptrend_candles(n: int = 90, base: float = 100.0) -> list[Candle]:
    closes = [base * ((1.006) ** i) for i in range(n)]
    vols = [100.0 + (i % 4) * 3.0 for i in range(n)]
    vols[-1] = 450.0  # Volume surge on breakout bar
    return _make_candles(closes, volumes=vols)


def _crash_candles(n: int = 90) -> list[Candle]:
    # 60 bars gentle rise followed by 30 bars sharp selloff
    closes = [100.0 + i * 0.3 for i in range(60)] + [
        118.0 * (0.975 ** (i + 1)) for i in range(n - 60)
    ]
    vols = [100.0 for _ in range(n)]
    vols[-1] = 500.0
    return _make_candles(closes, volumes=vols)


def _sideways_candles(n: int = 90, center: float = 100.0) -> list[Candle]:
    closes = [center + 0.6 * math.sin(i * 0.7) for i in range(n)]
    return _make_candles(closes, spread_pct=0.003)


class TestIndicators:
    def test_pure_numpy_indicators_and_snapshot(self) -> None:
        candles = _uptrend_candles(80)
        closes = [c.close for c in candles]
        highs = [c.high for c in candles]
        lows = [c.low for c in candles]
        vols = [c.volume for c in candles]

        e9 = ema(closes, 9)
        e21 = ema(closes, 21)
        assert e9[-1] > e21[-1]

        r = rsi(closes, 14)
        assert 50.0 < r[-1] <= 100.0

        m_line, s_line, hist = macd(closes)
        assert np.isfinite(m_line[-1]) and np.isfinite(s_line[-1]) and np.isfinite(hist[-1])
        assert m_line[-1] > 0

        bb_u, bb_m, bb_l = bollinger_bands(closes, 20, 2.0)
        assert bb_u[-1] > bb_m[-1] > bb_l[-1]

        a14 = atr(highs, lows, closes, 14)
        assert a14[-1] > 0

        adx_arr, p_di, m_di = adx(highs, lows, closes, 14)
        assert adx_arr[-1] > 20.0
        assert p_di[-1] > m_di[-1]

        vz = volume_zscore(vols, 20)
        assert vz[-1] > 1.2

        snap = compute_feature_snapshot(candles)
        expected_keys = {
            "close",
            "ema_9",
            "ema_21",
            "ema_50",
            "rsi_14",
            "macd_hist",
            "bb_upper",
            "bb_lower",
            "atr_14",
            "atr_pct",
            "adx_14",
            "volume_zscore",
            "range_high_20",
            "range_low_20",
        }
        assert expected_keys.issubset(snap.keys())


class TestAgentsAndConsensus:
    @pytest.mark.asyncio
    async def test_uptrend_produces_buy_consensus(self) -> None:
        candles = _uptrend_candles(90)
        features = compute_feature_snapshot(candles)

        trend_vote = await TrendAgent().evaluate("BTC/USDT", MarketType.CRYPTO, candles, features)
        breakout_vote = await BreakoutAgent().evaluate("BTC/USDT", MarketType.CRYPTO, candles, features)

        assert trend_vote.action == SignalAction.BUY
        assert breakout_vote.action == SignalAction.BUY

        aggregator = SignalAggregator()
        signal, _ = await aggregator.evaluate_symbol("BTC/USDT", MarketType.CRYPTO, candles)
        assert signal.action == SignalAction.BUY
        assert signal.confidence >= 0.60
        assert len(signal.votes) == 4

    @pytest.mark.asyncio
    async def test_crash_produces_sell_consensus(self) -> None:
        candles = _crash_candles(90)
        aggregator = SignalAggregator()
        signal, _ = await aggregator.evaluate_symbol("BTC/USDT", MarketType.CRYPTO, candles)
        assert signal.action == SignalAction.SELL
        assert signal.confidence >= 0.60

    @pytest.mark.asyncio
    async def test_sideways_produces_hold_consensus(self) -> None:
        candles = _sideways_candles(90)
        aggregator = SignalAggregator()
        signal, _ = await aggregator.evaluate_symbol("BTC/USDT", MarketType.CRYPTO, candles)
        assert signal.action == SignalAction.HOLD

    @pytest.mark.asyncio
    async def test_mean_reversion_oversold_buy_and_exhaustion_guard(self) -> None:
        # Gentle decline then stabilized dip -> oversold bounce without accelerating selloff
        closes = [100.0] * 35 + [99.0 - i * 0.45 for i in range(14)] + [92.6, 92.5, 92.6]
        candles = _make_candles(closes, spread_pct=0.002)
        features = compute_feature_snapshot(candles)
        # Force mild ADX so exhaustion guard does not suppress a range bounce
        features["adx_14"] = 22.0
        features["rsi_14"] = 26.0
        features["bb_pos"] = 0.04
        features["close"] = features["bb_lower"] * 0.998
        vote = await MeanReversionAgent().evaluate("AAPL", MarketType.US_STOCK, candles, features)
        assert vote.action == SignalAction.BUY
        assert vote.confidence >= 0.65

        # Exhaustion guard blocks accelerating strong crash
        features["adx_14"] = 42.0
        features["minus_di"] = 45.0
        features["plus_di"] = 10.0
        features["macd_hist"] = -1.5
        features["macd_hist_prev"] = -1.0
        features["rsi_14"] = 24.0
        features["rsi_14_prev"] = 28.0
        guarded = await MeanReversionAgent().evaluate("AAPL", MarketType.US_STOCK, candles, features)
        assert guarded.action == SignalAction.HOLD

    @pytest.mark.asyncio
    async def test_llm_agent_disabled_zero_network_and_enabled_mocked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        candles = _uptrend_candles(60)
        features = compute_feature_snapshot(candles)

        called = False

        async def _fail_if_called(*args: Any, **kwargs: Any) -> Any:
            nonlocal called
            called = True
            raise AssertionError("Network should not be called when LLMAgent is disabled")

        monkeypatch.setattr(httpx.AsyncClient, "post", _fail_if_called)

        disabled_agent = LLMAgent(enabled=False, api_key="")
        vote = await disabled_agent.evaluate("BTC/USDT", MarketType.CRYPTO, candles, features)
        assert vote.action == SignalAction.HOLD
        assert vote.weight == 0.0
        assert called is False

        # When enabled + key present, parses JSON completion
        async def _mock_post(self_client: Any, url: str, **kwargs: Any) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": '{"action": "buy", "confidence": 0.84, "reasoning": "Strong momentum"}'
                            }
                        }
                    ]
                },
                request=httpx.Request("POST", url),
            )

        monkeypatch.setattr(httpx.AsyncClient, "post", _mock_post)
        active_agent = LLMAgent(enabled=True, api_key="sk-test-123")
        vote2 = await active_agent.evaluate("BTC/USDT", MarketType.CRYPTO, candles, features)
        assert vote2.action == SignalAction.BUY
        assert vote2.confidence == pytest.approx(0.84)
        assert vote2.weight > 0.0


class TestRiskGuardian:
    def _buy_signal(self, symbol: str = "BTC/USDT", price: float = 50000.0, conf: float = 0.80) -> ConsensusSignal:
        return ConsensusSignal(
            id="sig_test",
            symbol=symbol,
            market=MarketType.CRYPTO,
            action=SignalAction.BUY,
            confidence=conf,
            price_at_signal=price,
            votes=[AgentVote(agent_name="trend_agent", action=SignalAction.BUY, confidence=conf)],
            created_at=datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc),
        )

    def test_risk_guardian_sizing_and_rr_ratio(self) -> None:
        guardian = RiskGuardian()
        risk = RiskConfig(stop_loss_pct=0.03, take_profit_pct=0.04)  # 0.04 < 1.8 * 0.03
        decision = guardian.evaluate_signal(
            self._buy_signal(price=100.0),
            risk,
            total_equity=100000.0,
            cash_balance=100000.0,
            initial_capital=100000.0,
            peak_equity=100000.0,
            daily_pnl=0.0,
            open_positions=[],
            features={"atr_pct": 0.015},
        )
        assert decision.approved is True
        assert decision.quantity > 0
        assert decision.stop_loss is not None and decision.take_profit is not None
        assert decision.trailing_stop_pct is not None and decision.trailing_stop_pct > 0
        risk_dist = 100.0 - decision.stop_loss
        reward_dist = decision.take_profit - 100.0
        assert reward_dist / risk_dist >= 1.79

    def test_risk_guardian_vetoes_all_safety_rules(self) -> None:
        guardian = RiskGuardian()
        risk = RiskConfig(
            max_daily_loss_pct=0.05,
            max_drawdown_pct=0.15,
            max_open_positions=2,
            max_position_pct=0.15,
            max_total_exposure_pct=0.30,
            min_signal_confidence=0.65,
            cooldown_seconds=300,
        )
        now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        sig = self._buy_signal(price=100.0, conf=0.80)

        # 1. Kill switch
        d = guardian.evaluate_signal(
            sig, risk, total_equity=100000, cash_balance=100000, initial_capital=100000,
            peak_equity=100000, daily_pnl=0, open_positions=[], kill_switch_active=True, now=now
        )
        assert not d.approved and "Kill switch" in (d.reason or "")

        # 2. Confidence below min
        d = guardian.evaluate_signal(
            self._buy_signal(price=100.0, conf=0.55), risk,
            total_equity=100000, cash_balance=100000, initial_capital=100000,
            peak_equity=100000, daily_pnl=0, open_positions=[], now=now
        )
        assert not d.approved and "confidence" in (d.reason or "").lower()

        # 3. Daily loss circuit breaker
        d = guardian.evaluate_signal(
            sig, risk, total_equity=94000, cash_balance=94000, initial_capital=100000,
            peak_equity=100000, daily_pnl=-5500, open_positions=[], now=now
        )
        assert not d.approved and "Daily loss" in (d.reason or "")

        # 4. Drawdown circuit breaker
        d = guardian.evaluate_signal(
            sig, risk, total_equity=84000, cash_balance=84000, initial_capital=100000,
            peak_equity=100000, daily_pnl=0, open_positions=[], now=now
        )
        assert not d.approved and "drawdown" in (d.reason or "").lower()

        # 5. Max open positions
        pos_a = Position(
            symbol="ETH/USDT", market=MarketType.CRYPTO, side=OrderSide.BUY,
            quantity=1, avg_entry_price=3000, current_price=3000, market_value=3000,
            cost_basis=3000, unrealized_pnl=0, unrealized_pnl_pct=0,
            opened_at=now, updated_at=now,
        )
        pos_b = pos_a.model_copy(update={"symbol": "SOL/USDT"})
        d = guardian.evaluate_signal(
            sig, risk, total_equity=100000, cash_balance=90000, initial_capital=100000,
            peak_equity=100000, daily_pnl=0, open_positions=[pos_a, pos_b], now=now
        )
        assert not d.approved and "Max open positions" in (d.reason or "")

        # 6. Minimum expected profit margin > 2.5x round-trip fee+slippage
        d = guardian.evaluate_signal(
            sig, risk, total_equity=100000, cash_balance=100000, initial_capital=100000,
            peak_equity=100000, daily_pnl=0, open_positions=[],
            fee_rate=0.015, slippage_rate=0.005, now=now  # round trip 4%, 2.5x = 10% > 6% TP
        )
        assert not d.approved and "2.5x" in (d.reason or "")

        # 7. Cooldown enforcement
        guardian.record_trade_time("BTC/USDT", now - timedelta(seconds=60))
        d = guardian.evaluate_signal(
            sig, risk, total_equity=100000, cash_balance=100000, initial_capital=100000,
            peak_equity=100000, daily_pnl=0, open_positions=[], now=now
        )
        assert not d.approved and "cooldown" in (d.reason or "").lower()


class _FakePriceFetcher:
    def __init__(self, quotes: dict[str, Quote], candles: dict[str, list[Candle]]) -> None:
        self.quotes = quotes
        self.candles = candles

    async def get_quote(self, symbol: str, market: MarketType) -> Quote:
        return self.quotes[symbol]

    async def get_quotes(self, items: list[tuple[str, MarketType]]) -> list[Quote]:
        return [self.quotes[sym] for sym, _ in items if sym in self.quotes]

    async def get_candles(
        self, symbol: str, market: MarketType, timeframe: str = "15m", limit: int = 120
    ) -> list[Candle]:
        return self.candles.get(symbol, [])


class _MockBroker:
    def __init__(self, db: Database, price_fetcher: _FakePriceFetcher) -> None:
        self.db = db
        self.price_fetcher = price_fetcher
        self._mode = BrokerMode.PAPER

    @property
    def mode(self) -> BrokerMode:
        return self._mode

    async def execute_order(
        self,
        symbol: str,
        market: MarketType,
        side: OrderSide,
        quantity: Optional[float] = None,
        notional_usd: Optional[float] = None,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None,
        trailing_stop_pct: Optional[float] = None,
        signal_id: Optional[str] = None,
        is_manual: bool = False,
        reasoning: str = "",
    ) -> tuple[TradeRecord, Optional[Position]]:
        q = await self.price_fetcher.get_quote(symbol, market)
        price = q.price
        qty = quantity if quantity is not None else float(notional_usd) / price
        notional = qty * price
        now = datetime.now(timezone.utc)
        acc = self.db.get_account(BrokerMode.PAPER)
        self.db.update_account(BrokerMode.PAPER, cash_balance=acc["cash_balance"] - notional)
        pos = Position(
            symbol=symbol, market=market, side=OrderSide.BUY,
            quantity=qty, avg_entry_price=price, current_price=price,
            market_value=notional, cost_basis=notional,
            unrealized_pnl=0.0, unrealized_pnl_pct=0.0,
            stop_loss=stop_loss, take_profit=take_profit,
            broker=BrokerMode.PAPER, opened_at=now, updated_at=now,
        )
        self.db.upsert_position(pos, trailing_stop_pct=trailing_stop_pct, high_water_mark=price)
        trade = TradeRecord(
            id=f"trd_{uuid4().hex[:10]}",
            symbol=symbol, market=market, side=side, quantity=qty, price=price,
            notional=notional, fee=0.0, slippage=0.0, realized_pnl=None,
            broker=BrokerMode.PAPER, order_id="ord_1", signal_id=signal_id,
            is_manual=is_manual, reasoning=reasoning, executed_at=now,
        )
        self.db.insert_trade(trade)
        return trade, pos

    async def close_position(
        self, symbol: str, market: Optional[MarketType] = None, reason: str = "Close"
    ) -> Optional[TradeRecord]:
        pos = self.db.get_position(symbol, market)
        if pos is None:
            return None
        q = await self.price_fetcher.get_quote(pos.symbol, pos.market)
        notional = pos.quantity * q.price
        pnl = notional - pos.cost_basis
        acc = self.db.get_account(BrokerMode.PAPER)
        self.db.update_account(
            BrokerMode.PAPER,
            cash_balance=acc["cash_balance"] + notional,
            realized_pnl=acc["realized_pnl"] + pnl,
        )
        self.db.delete_position(pos.symbol, pos.market)
        now = datetime.now(timezone.utc)
        trade = TradeRecord(
            id=f"trd_close_{uuid4().hex[:10]}",
            symbol=pos.symbol, market=pos.market, side=OrderSide.SELL,
            quantity=pos.quantity, price=q.price, notional=notional,
            fee=0.0, slippage=0.0, realized_pnl=pnl, broker=BrokerMode.PAPER,
            order_id="ord_close", signal_id=None, is_manual=False,
            reasoning=reason, executed_at=now,
        )
        self.db.insert_trade(trade)
        return trade

    async def get_positions(self, market: Optional[MarketType] = None) -> list[Position]:
        return self.db.list_positions(market=market)

    async def get_account_summary(self) -> dict[str, Any]:
        acc = self.db.get_account(BrokerMode.PAPER)
        positions = self.db.list_positions()
        pos_val = sum(p.market_value for p in positions)
        return {**acc, "total_equity": acc["cash_balance"] + pos_val}


class TestTradingEngine:
    @pytest.mark.asyncio
    async def test_engine_tick_trailing_stop_kill_switch_and_live_guard(self, tmp_path) -> None:
        db = Database(db_path=str(tmp_path / "test.db"), initial_capital=100000.0)
        db.init_schema()
        candles = _uptrend_candles(90)
        last_price = candles[-1].close
        now = datetime.now(timezone.utc)

        fetcher = _FakePriceFetcher(
            quotes={"BTC/USDT": Quote(symbol="BTC/USDT", market=MarketType.CRYPTO, price=last_price, timestamp=now)},
            candles={"BTC/USDT": candles},
        )
        broker = _MockBroker(db, fetcher)
        settings = Settings(database_path=str(tmp_path / "test.db"), live_trading_enabled=False)
        engine = TradingEngine(db=db, price_fetcher=fetcher, settings=settings, broker=broker)

        cfg = engine.get_config().model_copy(
            update={"watchlist": [WatchlistItem(symbol="BTC/USDT", market=MarketType.CRYPTO, enabled=True)]}
        )
        await engine.update_config(cfg)

        # Live broker safety lock
        with pytest.raises(PermissionError):
            await engine.update_config(
                cfg.model_copy(update={"broker": BrokerMode.BINANCE_LIVE, "live_trading_enabled": True})
            )

        queue = engine.subscribe_events()
        tick = await engine.run_tick()
        assert tick.quotes_updated == 1
        assert tick.signals_generated == 1
        assert tick.trades_executed == 1

        events = []
        while not queue.empty():
            events.append(queue.get_nowait().event_type)
        assert "quote_update" in events
        assert "signal_generated" in events
        assert "trade_executed" in events
        assert "tick_completed" in events
        engine.unsubscribe_events(queue)

        # Price surges then drops 5% -> triggers trailing stop
        surge_price = last_price * 1.05
        fetcher.quotes["BTC/USDT"] = Quote(
            symbol="BTC/USDT", market=MarketType.CRYPTO, price=surge_price, timestamp=now
        )
        await engine.run_tick()
        meta = db.get_position_meta("BTC/USDT", MarketType.CRYPTO)
        assert meta is not None and meta["high_water_mark"] >= surge_price

        # Crash below stop-loss / trailing stop
        crash_price = surge_price * 0.90
        fetcher.quotes["BTC/USDT"] = Quote(
            symbol="BTC/USDT", market=MarketType.CRYPTO, price=crash_price, timestamp=now
        )
        fetcher.candles["BTC/USDT"] = _sideways_candles(90, center=crash_price)
        tick_exit = await engine.run_tick()
        assert tick_exit.trades_executed >= 1
        assert len(db.list_positions()) == 0

        # Manual order + kill switch liquidation
        manual = await engine.execute_manual_order(
            ManualOrderRequest(
                symbol="BTC/USDT", market=MarketType.CRYPTO,
                side=OrderSide.BUY, notional_usd=2000.0,
            )
        )
        assert manual.accepted is True
        assert len(db.list_positions()) == 1

        ks = await engine.activate_kill_switch(KillSwitchRequest(activate=True, close_all_positions=True))
        assert ks.kill_switch_active is True
        assert ks.closed_symbols == ["BTC/USDT"]

        with pytest.raises(RuntimeError):
            await engine.start()

        with pytest.raises(PermissionError):
            await engine.execute_manual_order(
                ManualOrderRequest(
                    symbol="BTC/USDT", market=MarketType.CRYPTO,
                    side=OrderSide.BUY, notional_usd=1000.0,
                )
            )

        # Clear kill switch & reset paper
        await engine.activate_kill_switch(KillSwitchRequest(activate=False, close_all_positions=False))
        reset = await engine.reset_paper(ResetPaperRequest(initial_capital=50000.0))
        assert reset.reset is True
        assert reset.cash_balance == 50000.0

        # Start/stop loop + close_position + dashboard
        started = await engine.start()
        assert started.running is True
        stopped = await engine.stop()
        assert stopped.running is False

        manual2 = await engine.execute_manual_order(
            ManualOrderRequest(
                symbol="BTC/USDT", market=MarketType.CRYPTO,
                side=OrderSide.BUY, notional_usd=1500.0,
            )
        )
        assert manual2.accepted is True
        closed = await engine.close_position("BTC/USDT", MarketType.CRYPTO, reason="Test close")
        assert closed.closed is True
        missing = await engine.close_position("ETH/USDT", MarketType.CRYPTO)
        assert missing.closed is False

        dash = await engine.get_dashboard(signals_limit=5, trades_limit=5)
        assert dash.total_trades >= 2
        assert dash.open_positions_count == 0
        db.close()
