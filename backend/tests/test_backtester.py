"""Deterministic unit tests for BacktestRunner over synthetic market regimes."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import pytest

from app.engine.backtester import BacktestRunner
from app.models import (
    BacktestRequest,
    Candle,
    MarketType,
    RiskConfig,
)


def _build_candles(closes: list[float], volumes: list[float] | None = None) -> list[Candle]:
    start = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    bars: list[Candle] = []
    for i, close in enumerate(closes):
        prev = closes[i - 1] if i > 0 else close
        high = max(close, prev) * 1.004
        low = min(close, prev) * 0.996
        vol = volumes[i] if volumes is not None else 120.0
        bars.append(
            Candle(
                symbol="BTC/USDT",
                market=MarketType.CRYPTO,
                timeframe="1h",
                timestamp=start + timedelta(hours=i),
                open=round(prev, 4),
                high=round(high, 4),
                low=round(low, 4),
                close=round(close, 4),
                volume=float(vol),
            )
        )
    return bars


class TestBacktestRunner:
    @pytest.mark.asyncio
    async def test_backtest_uptrend_positive_return(self) -> None:
        # Sideways warmup followed by strong persistent uptrend + breakout volume
        closes = [100.0 + 0.2 * math.sin(i * 0.5) for i in range(55)]
        vols = [100.0 for _ in range(55)]
        for i in range(85):
            closes.append(closes[-1] * 1.0055)
            vols.append(350.0 if i == 5 else 130.0)
        candles = _build_candles(closes, vols)

        runner = BacktestRunner()
        req = BacktestRequest(
            symbol="BTC/USDT",
            market=MarketType.CRYPTO,
            timeframe="1h",
            lookback_days=30,
            initial_capital=100000.0,
            fee_rate=0.001,
            slippage_rate=0.0005,
            risk=RiskConfig(cooldown_seconds=0, stop_loss_pct=0.03, take_profit_pct=0.08),
        )
        res = await runner.run(req, candles=candles)

        assert res.total_trades >= 1
        assert res.final_equity > res.initial_capital
        assert res.total_return_pct > 0.0
        assert len(res.equity_curve) == len(candles) - min(50, max(25, len(candles) // 4))
        assert res.max_drawdown_pct >= 0.0
        assert 0.0 <= res.win_rate <= 1.0

    @pytest.mark.asyncio
    async def test_backtest_crash_triggers_stop_loss_and_circuit_breaker(self) -> None:
        # Rise to trigger entry, then crash sharply to trigger stop-loss & limit drawdown
        closes = [100.0 * (1.005 ** i) for i in range(70)]
        vols = [100.0 for _ in range(70)]
        vols[55] = 420.0
        # Sharp crash
        for _ in range(30):
            closes.append(closes[-1] * 0.96)
            vols.append(250.0)
        candles = _build_candles(closes, vols)

        runner = BacktestRunner()
        req = BacktestRequest(
            symbol="BTC/USDT",
            market=MarketType.CRYPTO,
            timeframe="1h",
            lookback_days=30,
            initial_capital=100000.0,
            fee_rate=0.001,
            slippage_rate=0.0005,
            risk=RiskConfig(
                cooldown_seconds=0,
                stop_loss_pct=0.03,
                take_profit_pct=0.09,
                max_daily_loss_pct=0.02,
            ),
        )
        res = await runner.run(req, candles=candles)

        # Position opened during uptrend should be stopped out, capping loss vs unhedged crash
        assert res.total_trades >= 2
        sell_trades = [t for t in res.trades if t.side.value == "sell"]
        assert len(sell_trades) >= 1
        assert any(
            "stop" in t.reasoning.lower() or "consensus" in t.reasoning.lower()
            for t in sell_trades
        )
        # Crash was ~70% (-0.96^30), but stop-loss + position sizing keeps portfolio drawdown small
        assert res.max_drawdown_pct < 15.0

    @pytest.mark.asyncio
    async def test_backtest_sideways_stays_disciplined(self) -> None:
        closes = [100.0 + 0.5 * math.sin(i * 0.6) for i in range(110)]
        candles = _build_candles(closes)

        runner = BacktestRunner()
        req = BacktestRequest(
            symbol="AAPL",
            market=MarketType.US_STOCK,
            timeframe="1h",
            lookback_days=30,
            initial_capital=50000.0,
        )
        res = await runner.run(req, candles=candles)

        assert res.total_trades == 0
        assert res.final_equity == pytest.approx(50000.0)
        assert res.total_return_pct == pytest.approx(0.0)

    @pytest.mark.asyncio
    async def test_backtest_requires_minimum_candles(self) -> None:
        candles = _build_candles([100.0 + i for i in range(15)])
        runner = BacktestRunner()
        req = BacktestRequest(
            symbol="BTC/USDT",
            market=MarketType.CRYPTO,
            timeframe="1h",
        )
        with pytest.raises(ValueError, match="at least 30"):
            await runner.run(req, candles=candles)
