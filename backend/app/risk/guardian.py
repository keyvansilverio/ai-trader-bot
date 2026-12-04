"""Deterministic RiskGuardian with final veto authority over all trading decisions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping, Optional, Sequence

from app.models import (
    ConsensusSignal,
    OrderSide,
    Position,
    RiskConfig,
    SignalAction,
    utc_now,
)


@dataclass
class RiskDecision:
    """Result of evaluating a ConsensusSignal against RiskGuardian rules."""

    approved: bool
    reason: Optional[str] = None
    quantity: float = 0.0
    notional_usd: float = 0.0
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    trailing_stop_pct: Optional[float] = None


class RiskGuardian:
    """Deterministic safety & position-sizing layer that always holds final veto."""

    def __init__(self) -> None:
        self._last_trade_at: dict[str, datetime] = {}

    @staticmethod
    def normalize_symbol(symbol: str) -> str:
        """Normalize BTC-USDT -> BTC/USDT and uppercase tickers."""
        s = symbol.strip().upper()
        if "-" in s and "/" not in s:
            s = s.replace("-", "/")
        return s

    def record_trade_time(self, symbol: str, timestamp: Optional[datetime] = None) -> None:
        """Record execution timestamp for per-symbol cooldown enforcement."""
        norm = self.normalize_symbol(symbol)
        self._last_trade_at[norm] = timestamp or utc_now()

    def clear_cooldowns(self) -> None:
        """Reset all tracked symbol cooldown timestamps."""
        self._last_trade_at.clear()

    def evaluate_signal(
        self,
        signal: ConsensusSignal,
        risk: RiskConfig,
        *,
        total_equity: float,
        cash_balance: float,
        initial_capital: float,
        peak_equity: float,
        daily_pnl: float,
        open_positions: Sequence[Position],
        features: Optional[Mapping[str, float]] = None,
        kill_switch_active: bool = False,
        fee_rate: float = 0.001,
        slippage_rate: float = 0.0005,
        symbol_max_allocation_pct: Optional[float] = None,
        now: Optional[datetime] = None,
        last_trade_at: Optional[datetime] = None,
    ) -> RiskDecision:
        """Evaluate a ConsensusSignal and return approval/veto plus ATR-aware sizing."""
        current_time = now or utc_now()
        norm_symbol = self.normalize_symbol(signal.symbol)

        if kill_switch_active:
            return RiskDecision(
                approved=False,
                reason="Kill switch is active; all trading orders are blocked.",
            )

        if signal.action == SignalAction.HOLD:
            return RiskDecision(approved=False, reason="Signal action is HOLD.")

        if signal.confidence < risk.min_signal_confidence:
            return RiskDecision(
                approved=False,
                reason=(
                    f"Signal confidence {signal.confidence:.2f} below minimum "
                    f"{risk.min_signal_confidence:.2f}."
                ),
            )

        last_ts = last_trade_at or self._last_trade_at.get(norm_symbol)
        if last_ts is not None and risk.cooldown_seconds > 0:
            elapsed = (current_time - last_ts).total_seconds()
            if elapsed < risk.cooldown_seconds:
                remaining = int(risk.cooldown_seconds - elapsed)
                return RiskDecision(
                    approved=False,
                    reason=(
                        f"Symbol {norm_symbol} in cooldown ({remaining}s remaining "
                        f"of {risk.cooldown_seconds}s)."
                    ),
                )

        existing_pos = next(
            (p for p in open_positions if self.normalize_symbol(p.symbol) == norm_symbol),
            None,
        )

        # Spot/long-only execution model: SELL signals close/exit an existing long position.
        if signal.action == SignalAction.SELL:
            if existing_pos is None or existing_pos.quantity <= 0:
                return RiskDecision(
                    approved=False,
                    reason=f"No open long position in {norm_symbol} to sell.",
                )
            return RiskDecision(
                approved=True,
                reason=None,
                quantity=existing_pos.quantity,
                notional_usd=existing_pos.quantity * signal.price_at_signal,
            )

        # Circuit breakers for opening/increasing exposure (BUY).
        ref_capital = max(initial_capital, 1e-9)
        daily_loss_ratio = max(0.0, -daily_pnl / ref_capital)
        if daily_loss_ratio >= risk.max_daily_loss_pct:
            return RiskDecision(
                approved=False,
                reason=(
                    f"Daily loss circuit breaker triggered: "
                    f"{daily_loss_ratio * 100:.2f}% >= {risk.max_daily_loss_pct * 100:.2f}%."
                ),
            )

        effective_peak = max(peak_equity, total_equity, 1e-9)
        drawdown_ratio = max(0.0, (effective_peak - total_equity) / effective_peak)
        if drawdown_ratio >= risk.max_drawdown_pct:
            return RiskDecision(
                approved=False,
                reason=(
                    f"Max drawdown circuit breaker triggered: "
                    f"{drawdown_ratio * 100:.2f}% >= {risk.max_drawdown_pct * 100:.2f}%."
                ),
            )

        if existing_pos is None and len(open_positions) >= risk.max_open_positions:
            return RiskDecision(
                approved=False,
                reason=(
                    f"Max open positions reached ({len(open_positions)}/"
                    f"{risk.max_open_positions})."
                ),
            )

        if total_equity <= 0 or cash_balance <= 0:
            return RiskDecision(
                approved=False,
                reason="Insufficient equity or cash balance to open position.",
            )

        price = float(signal.price_at_signal)
        if price <= 0:
            return RiskDecision(approved=False, reason="Invalid signal price <= 0.")

        # ATR-aware stop loss, take profit (R:R >= 1.8:1), and trailing stop.
        feat = features or {}
        atr_pct = float(feat.get("atr_pct", 0.0) or 0.0)
        if atr_pct > 0.0:
            atr_stop = 2.0 * atr_pct
            stop_pct = max(
                risk.stop_loss_pct * 0.5,
                min(risk.stop_loss_pct * 1.5, atr_stop),
            )
        else:
            stop_pct = float(risk.stop_loss_pct)

        stop_pct = max(0.002, min(0.50, stop_pct))
        tp_pct = max(float(risk.take_profit_pct), stop_pct * 1.8)
        trailing_stop_pct = round(
            max(0.005, min(stop_pct, 1.5 * atr_pct if atr_pct > 0.0 else stop_pct * 0.85)),
            6,
        )

        # Minimum expected profit margin must exceed 2.5x round-trip fee + slippage.
        round_trip_cost_pct = 2.0 * (max(0.0, fee_rate) + max(0.0, slippage_rate))
        min_required_margin_pct = 2.5 * round_trip_cost_pct
        if tp_pct <= min_required_margin_pct:
            return RiskDecision(
                approved=False,
                reason=(
                    f"Expected profit margin {tp_pct * 100:.2f}% does not exceed "
                    f"2.5x round-trip fee+slippage ({min_required_margin_pct * 100:.2f}%)."
                ),
            )

        # Exposure & concentration limits.
        current_exposure = sum(max(0.0, p.market_value) for p in open_positions)
        max_total_notional = total_equity * risk.max_total_exposure_pct
        remaining_total_exposure = max(0.0, max_total_notional - current_exposure)
        if remaining_total_exposure <= 1.0:
            return RiskDecision(
                approved=False,
                reason=(
                    f"Max total portfolio exposure reached "
                    f"({risk.max_total_exposure_pct * 100:.1f}%)."
                ),
            )

        alloc_cap = risk.max_position_pct
        if symbol_max_allocation_pct is not None:
            alloc_cap = min(alloc_cap, float(symbol_max_allocation_pct))
        max_symbol_notional = total_equity * alloc_cap
        existing_symbol_value = max(0.0, existing_pos.market_value) if existing_pos else 0.0
        remaining_symbol_notional = max(0.0, max_symbol_notional - existing_symbol_value)
        if remaining_symbol_notional <= 1.0:
            return RiskDecision(
                approved=False,
                reason=(
                    f"Position cap reached for {norm_symbol} "
                    f"({alloc_cap * 100:.1f}% of equity)."
                ),
            )

        # Volatility-adjusted target notional capped by cash & exposure limits.
        risk_budget_usd = total_equity * min(0.02, alloc_cap * 0.25)
        atr_target_notional = (risk_budget_usd / stop_pct) * (0.6 + 0.4 * signal.confidence)
        max_cash_notional = cash_balance / (1.0 + max(0.0, fee_rate) + max(0.0, slippage_rate))

        target_notional = min(
            atr_target_notional,
            remaining_symbol_notional,
            remaining_total_exposure,
            max_cash_notional,
        )
        if target_notional <= 1.0:
            return RiskDecision(
                approved=False,
                reason="Computed position size is below minimum tradable threshold.",
            )

        quantity = round(target_notional / price, 8)
        if quantity <= 0.0:
            return RiskDecision(approved=False, reason="Computed quantity <= 0.")

        stop_loss = round(price * (1.0 - stop_pct), 6)
        take_profit = round(price * (1.0 + tp_pct), 6)

        return RiskDecision(
            approved=True,
            reason=None,
            quantity=quantity,
            notional_usd=round(target_notional, 4),
            stop_loss=stop_loss,
            take_profit=take_profit,
            trailing_stop_pct=trailing_stop_pct,
        )

    def validate_manual_order(
        self,
        *,
        symbol: str,
        side: OrderSide,
        notional_usd: float,
        risk: RiskConfig,
        total_equity: float,
        cash_balance: float,
        open_positions: Sequence[Position],
        kill_switch_active: bool = False,
        fee_rate: float = 0.001,
        slippage_rate: float = 0.0005,
    ) -> Optional[str]:
        """Validate a manual order against kill-switch, cash, and position limits.

        Returns an error message if rejected, or None if approved.
        """
        if kill_switch_active:
            return "Kill switch is active; manual orders are blocked."

        norm_symbol = self.normalize_symbol(symbol)
        existing_pos = next(
            (p for p in open_positions if self.normalize_symbol(p.symbol) == norm_symbol),
            None,
        )

        if side == OrderSide.SELL:
            if existing_pos is None or existing_pos.quantity <= 0:
                return f"No open position found for {norm_symbol} to sell."
            return None

        required_cash = notional_usd * (1.0 + max(0.0, fee_rate) + max(0.0, slippage_rate))
        if required_cash > cash_balance + 1e-6:
            return (
                f"Insufficient cash balance (${cash_balance:.2f}) for manual BUY "
                f"requiring ${required_cash:.2f}."
            )

        if existing_pos is None and len(open_positions) >= risk.max_open_positions:
            return (
                f"Max open positions reached ({len(open_positions)}/{risk.max_open_positions})."
            )

        if total_equity > 0:
            max_symbol_notional = total_equity * risk.max_position_pct
            existing_val = existing_pos.market_value if existing_pos else 0.0
            if existing_val + notional_usd > max_symbol_notional * 1.001:
                return (
                    f"Order exceeds max_position_pct ({risk.max_position_pct * 100:.1f}%) "
                    f"for {norm_symbol}."
                )

            current_exposure = sum(max(0.0, p.market_value) for p in open_positions)
            if current_exposure + notional_usd > total_equity * risk.max_total_exposure_pct * 1.001:
                return (
                    f"Order exceeds max_total_exposure_pct "
                    f"({risk.max_total_exposure_pct * 100:.1f}%)."
                )

        return None
