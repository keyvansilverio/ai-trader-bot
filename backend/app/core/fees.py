"""Fee and slippage helpers inspired by HKUDS/AI-Trader fees.py."""

from __future__ import annotations

from typing import Optional

from app.core.config import get_settings
from app.models import OrderSide


def calculate_fee(notional: float, fee_rate: Optional[float] = None) -> float:
    """Calculate trading commission fee for a given order notional value."""
    if notional < 0:
        raise ValueError("notional must be non-negative")
    rate = get_settings().trade_fee_rate if fee_rate is None else float(fee_rate)
    if rate < 0:
        raise ValueError("fee_rate must be non-negative")
    return float(notional) * rate


def apply_slippage(
    price: float,
    side: OrderSide | str,
    slippage_rate: Optional[float] = None,
) -> float:
    """Apply directional market-impact slippage to an execution price.

    Buys execute slightly higher; sells execute slightly lower.
    """
    if price <= 0:
        raise ValueError("price must be strictly positive")
    rate = get_settings().slippage_rate if slippage_rate is None else float(slippage_rate)
    if rate < 0 or rate >= 1.0:
        raise ValueError("slippage_rate must be in [0, 1)")

    normalized_side = side.value if isinstance(side, OrderSide) else str(side).strip().lower()
    if normalized_side == OrderSide.BUY.value:
        return float(price) * (1.0 + rate)
    if normalized_side == OrderSide.SELL.value:
        return float(price) * (1.0 - rate)
    raise ValueError(f"Unsupported order side: {side!r}")
