"""Deterministic historical backtester running indicators, multi-agent consensus, and RiskGuardian."""

from __future__ import annotations

import math
from typing import Optional, Sequence
from uuid import uuid4

import numpy as np

from app.agents.consensus import SignalAggregator
from app.core.config import Settings, get_settings
from app.core.fees import apply_slippage, calculate_fee
from app.market.price_fetcher import PriceFetcher
from app.models import (
    BacktestRequest,
    BacktestResult,
    BrokerMode,
    Candle,
    OrderSide,
    Position,
    ProfitPoint,
    RiskConfig,
    SignalAction,
    TradeRecord,
)
from app.risk.guardian import RiskGuardian
from app.strategy.indicators import compute_feature_snapshot

_BARS_PER_YEAR: dict[str, float] = {
    "1m": 525600.0,
    "5m": 105120.0,
    "15m": 35040.0,
    "30m": 17520.0,
    "1h": 8760.0,
    "4h": 2190.0,
    "1d": 365.0,
}

_BARS_PER_DAY: dict[str, float] = {
    "1m": 1440.0,
    "5m": 288.0,
    "15m": 96.0,
    "30m": 48.0,
    "1h": 24.0,
    "4h": 6.0,
    "1d": 1.0,
}


class BacktestRunner:
    """Simulates multi-agent trading + RiskGuardian + fees/slippage + SL/TP/trailing over OHLCV history."""

    def __init__(
        self,
        price_fetcher: Optional[PriceFetcher] = None,
        settings: Optional[Settings] = None,
        aggregator: Optional[SignalAggregator] = None,
    ) -> None:
        self.price_fetcher = price_fetcher
        self.settings = settings or get_settings()
        self.aggregator = aggregator or SignalAggregator()

    async def run(
        self,
        request: BacktestRequest,
        candles: Optional[Sequence[Candle]] = None,
    ) -> BacktestResult:
        """Run a deterministic historical backtest using provided or fetched candles."""
        bar_list: list[Candle]
        if candles is not None:
            bar_list = list(candles)
        else:
            if self.price_fetcher is None:
                raise ValueError("PriceFetcher is required when candles are not provided.")
            bars_per_day = _BARS_PER_DAY.get(request.timeframe, 24.0)
            limit = min(1000, max(100, int(request.lookback_days * bars_per_day)))
            bar_list = await self.price_fetcher.get_candles(
                symbol=request.symbol,
                market=request.market,
                timeframe=request.timeframe,
                limit=limit,
            )

        if len(bar_list) < 30:
            raise ValueError(
                f"Need at least 30 candles for backtest, got {len(bar_list)}."
            )

        risk = request.risk or RiskConfig()
        guardian = RiskGuardian()

        cash = float(request.initial_capital)
        realized_pnl = 0.0
        peak_equity = float(request.initial_capital)
        max_drawdown_pct = 0.0

        open_pos: Optional[Position] = None
        high_water_mark = 0.0
        trailing_stop_pct: Optional[float] = None

        daily_anchor_date = bar_list[0].timestamp.date()
        daily_anchor_equity = float(request.initial_capital)

        trades: list[TradeRecord] = []
        equity_curve: list[ProfitPoint] = []

        warmup = min(50, max(25, len(bar_list) // 4))

        def _close_simulated_position(
            pos: Position,
            raw_exit_price: float,
            ts,
            reason: str,
            signal_id: Optional[str] = None,
        ) -> tuple[TradeRecord, float]:
            nonlocal cash, realized_pnl
            fill_price = apply_slippage(
                raw_exit_price, OrderSide.SELL, request.slippage_rate
            )
            notional = pos.quantity * fill_price
            fee = calculate_fee(notional, request.fee_rate)
            slippage_cost = abs(raw_exit_price - fill_price) * pos.quantity
            cash += max(0.0, notional - fee)
            pnl = (notional - fee) - pos.cost_basis
            realized_pnl += pnl

            rec = TradeRecord(
                id=f"bt_trd_{uuid4().hex[:10]}",
                symbol=pos.symbol,
                market=pos.market,
                side=OrderSide.SELL,
                quantity=pos.quantity,
                price=round(fill_price, 6),
                notional=round(notional, 4),
                fee=round(fee, 4),
                slippage=round(slippage_cost, 4),
                realized_pnl=round(pnl, 4),
                broker=BrokerMode.PAPER,
                order_id=f"bt_ord_{uuid4().hex[:8]}",
                signal_id=signal_id,
                is_manual=False,
                reasoning=reason,
                executed_at=ts,
            )
            guardian.record_trade_time(pos.symbol, ts)
            return rec, pnl

        for idx in range(warmup, len(bar_list)):
            bar = bar_list[idx]
            bar_date = bar.timestamp.date()
            current_mtm = cash + (open_pos.quantity * bar.open if open_pos else 0.0)
            if bar_date != daily_anchor_date:
                daily_anchor_date = bar_date
                daily_anchor_equity = current_mtm

            # 1. Check SL / TP / trailing stop intrabar if holding a position.
            if open_pos is not None:
                exit_price: Optional[float] = None
                exit_reason: Optional[str] = None

                trail_level = (
                    high_water_mark * (1.0 - trailing_stop_pct)
                    if trailing_stop_pct and high_water_mark > 0
                    else None
                )
                effective_stop = open_pos.stop_loss
                if trail_level is not None and (
                    effective_stop is None or trail_level > effective_stop
                ):
                    effective_stop = trail_level
                    stop_label = "Trailing stop"
                else:
                    stop_label = "Stop-loss"

                if effective_stop is not None and bar.low <= effective_stop:
                    exit_price = min(bar.open, effective_stop)
                    exit_reason = f"{stop_label} hit at {exit_price:.4f}"
                elif open_pos.take_profit is not None and bar.high >= open_pos.take_profit:
                    exit_price = max(bar.open, open_pos.take_profit)
                    exit_reason = f"Take-profit hit at {exit_price:.4f}"

                if exit_price is not None and exit_reason is not None:
                    trade, _ = _close_simulated_position(
                        open_pos, exit_price, bar.timestamp, exit_reason
                    )
                    trades.append(trade)
                    open_pos = None
                    high_water_mark = 0.0
                    trailing_stop_pct = None
                else:
                    high_water_mark = max(high_water_mark, bar.high)

            # 2. Evaluate multi-agent consensus on window ending at bar idx.
            window_start = max(0, idx + 1 - 150)
            window = bar_list[window_start : idx + 1]
            features = compute_feature_snapshot(window)
            signal, _ = await self.aggregator.evaluate_symbol(
                symbol=request.symbol,
                market=request.market,
                candles=window,
                current_position=open_pos,
                features=features,
            )

            if signal.action != SignalAction.HOLD:
                positions_val = open_pos.quantity * bar.close if open_pos else 0.0
                equity_now = cash + positions_val
                daily_pnl = equity_now - daily_anchor_equity
                open_list = (
                    [
                        open_pos.model_copy(
                            update={
                                "current_price": bar.close,
                                "market_value": positions_val,
                            }
                        )
                    ]
                    if open_pos is not None
                    else []
                )

                decision = guardian.evaluate_signal(
                    signal,
                    risk,
                    total_equity=equity_now,
                    cash_balance=cash,
                    initial_capital=request.initial_capital,
                    peak_equity=peak_equity,
                    daily_pnl=daily_pnl,
                    open_positions=open_list,
                    features=features,
                    kill_switch_active=False,
                    fee_rate=request.fee_rate,
                    slippage_rate=request.slippage_rate,
                    now=bar.timestamp,
                )

                if decision.approved:
                    if signal.action == SignalAction.BUY and decision.quantity > 0:
                        fill_price = apply_slippage(
                            bar.close, OrderSide.BUY, request.slippage_rate
                        )
                        max_affordable_qty = cash / (
                            fill_price * (1.0 + request.fee_rate)
                        )
                        qty = min(decision.quantity, max_affordable_qty * 0.9999)
                        if qty > 0:
                            notional = qty * fill_price
                            fee = calculate_fee(notional, request.fee_rate)
                            total_cost = notional + fee
                            if total_cost <= cash + 1e-6:
                                cash = max(0.0, cash - total_cost)
                                slippage_cost = abs(fill_price - bar.close) * qty
                                if open_pos is None:
                                    open_pos = Position(
                                        symbol=request.symbol,
                                        market=request.market,
                                        side=OrderSide.BUY,
                                        quantity=qty,
                                        avg_entry_price=fill_price,
                                        current_price=bar.close,
                                        market_value=qty * bar.close,
                                        cost_basis=total_cost,
                                        unrealized_pnl=(qty * bar.close) - total_cost,
                                        unrealized_pnl_pct=0.0,
                                        stop_loss=decision.stop_loss,
                                        take_profit=decision.take_profit,
                                        broker=BrokerMode.PAPER,
                                        opened_at=bar.timestamp,
                                        updated_at=bar.timestamp,
                                    )
                                    high_water_mark = bar.close
                                    trailing_stop_pct = decision.trailing_stop_pct
                                else:
                                    new_qty = open_pos.quantity + qty
                                    new_cost_basis = open_pos.cost_basis + total_cost
                                    new_avg = new_cost_basis / new_qty
                                    open_pos = open_pos.model_copy(
                                        update={
                                            "quantity": new_qty,
                                            "avg_entry_price": new_avg,
                                            "cost_basis": new_cost_basis,
                                            "current_price": bar.close,
                                            "market_value": new_qty * bar.close,
                                            "stop_loss": decision.stop_loss or open_pos.stop_loss,
                                            "take_profit": decision.take_profit or open_pos.take_profit,
                                            "updated_at": bar.timestamp,
                                        }
                                    )
                                    high_water_mark = max(high_water_mark, bar.close)

                                trades.append(
                                    TradeRecord(
                                        id=f"bt_trd_{uuid4().hex[:10]}",
                                        symbol=request.symbol,
                                        market=request.market,
                                        side=OrderSide.BUY,
                                        quantity=round(qty, 8),
                                        price=round(fill_price, 6),
                                        notional=round(notional, 4),
                                        fee=round(fee, 4),
                                        slippage=round(slippage_cost, 4),
                                        realized_pnl=None,
                                        broker=BrokerMode.PAPER,
                                        order_id=f"bt_ord_{uuid4().hex[:8]}",
                                        signal_id=signal.id,
                                        is_manual=False,
                                        reasoning=signal.reasoning_summary,
                                        executed_at=bar.timestamp,
                                    )
                                )
                                guardian.record_trade_time(request.symbol, bar.timestamp)
                    elif signal.action == SignalAction.SELL and open_pos is not None:
                        trade, _ = _close_simulated_position(
                            open_pos,
                            bar.close,
                            bar.timestamp,
                            signal.reasoning_summary,
                            signal_id=signal.id,
                        )
                        trades.append(trade)
                        open_pos = None
                        high_water_mark = 0.0
                        trailing_stop_pct = None

            # 3. End-of-bar mark-to-market snapshot.
            positions_value = open_pos.quantity * bar.close if open_pos else 0.0
            unrealized_pnl = (
                (positions_value - open_pos.cost_basis) if open_pos is not None else 0.0
            )
            equity = cash + positions_value
            peak_equity = max(peak_equity, equity)
            dd_pct = ((peak_equity - equity) / peak_equity) * 100.0 if peak_equity > 0 else 0.0
            max_drawdown_pct = max(max_drawdown_pct, dd_pct)
            total_pnl = equity - request.initial_capital
            total_pnl_pct = (
                (total_pnl / request.initial_capital) * 100.0
                if request.initial_capital > 0
                else 0.0
            )

            equity_curve.append(
                ProfitPoint(
                    timestamp=bar.timestamp,
                    equity=round(equity, 4),
                    cash=round(cash, 4),
                    positions_value=round(positions_value, 4),
                    realized_pnl=round(realized_pnl, 4),
                    unrealized_pnl=round(unrealized_pnl, 4),
                    total_pnl=round(total_pnl, 4),
                    total_pnl_pct=round(total_pnl_pct, 4),
                    drawdown_pct=round(max(0.0, dd_pct), 4),
                )
            )

        final_equity = (
            equity_curve[-1].equity if equity_curve else float(request.initial_capital)
        )
        total_return_pct = (
            ((final_equity - request.initial_capital) / request.initial_capital) * 100.0
            if request.initial_capital > 0
            else 0.0
        )

        closed_trades = [t for t in trades if t.realized_pnl is not None]
        wins = [t for t in closed_trades if (t.realized_pnl or 0.0) > 0.0]
        losses = [t for t in closed_trades if (t.realized_pnl or 0.0) < 0.0]
        win_rate = len(wins) / len(closed_trades) if closed_trades else 0.0

        gross_profit = sum((t.realized_pnl or 0.0) for t in wins)
        gross_loss = abs(sum((t.realized_pnl or 0.0) for t in losses))
        if gross_loss > 0.0:
            profit_factor = gross_profit / gross_loss
        elif gross_profit > 0.0:
            profit_factor = min(999.0, gross_profit)
        else:
            profit_factor = 0.0

        sharpe_ratio = self._compute_sharpe(equity_curve, request.timeframe)

        return BacktestResult(
            symbol=request.symbol,
            market=request.market,
            timeframe=request.timeframe,
            start_at=bar_list[0].timestamp,
            end_at=bar_list[-1].timestamp,
            initial_capital=round(float(request.initial_capital), 4),
            final_equity=round(final_equity, 4),
            total_return_pct=round(total_return_pct, 4),
            max_drawdown_pct=round(max_drawdown_pct, 4),
            sharpe_ratio=round(sharpe_ratio, 4),
            win_rate=round(win_rate, 4),
            total_trades=len(trades),
            profit_factor=round(profit_factor, 4),
            equity_curve=equity_curve,
            trades=trades,
        )

    @staticmethod
    def _compute_sharpe(equity_curve: Sequence[ProfitPoint], timeframe: str) -> float:
        if len(equity_curve) < 3:
            return 0.0
        equities = np.array([p.equity for p in equity_curve], dtype=np.float64)
        prev = equities[:-1]
        valid = prev > 0.0
        if not np.any(valid):
            return 0.0
        returns = np.diff(equities)[valid] / prev[valid]
        if returns.size < 2:
            return 0.0
        std = float(np.std(returns, ddof=1))
        if std <= 1e-12:
            return 0.0
        mean = float(np.mean(returns))
        ann_factor = math.sqrt(_BARS_PER_YEAR.get(timeframe, 8760.0))
        return (mean / std) * ann_factor
