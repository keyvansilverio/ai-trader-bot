"""Abstract base class for order execution brokers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Optional

from app.models import (
    BrokerMode,
    BrokerTestResponse,
    MarketType,
    OrderSide,
    Position,
    TradeRecord,
)


class BrokerAdapter(ABC):
    """Unified async interface implemented by Paper, Binance, Bybit, OKX, Kraken, and Alpaca brokers."""

    @property
    @abstractmethod
    def mode(self) -> BrokerMode:
        """Return the BrokerMode implemented by this adapter."""

    @property
    @abstractmethod
    def supported_markets(self) -> frozenset[MarketType]:
        """Return the set of MarketTypes supported by this adapter."""

    @abstractmethod
    async def test_connection(self) -> BrokerTestResponse:
        """Test public reachability, authentication, and geo-restrictions."""

    @abstractmethod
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
        """Execute a market order and return `(TradeRecord, updated Position | None)`."""

    @abstractmethod
    async def close_position(
        self,
        symbol: str,
        market: Optional[MarketType] = None,
        reason: str = "Close position",
    ) -> Optional[TradeRecord]:
        """Close an open position at market price, or return None if not found."""

    @abstractmethod
    async def get_positions(
        self, market: Optional[MarketType] = None
    ) -> list[Position]:
        """Return currently open positions, optionally filtered by market."""

    @abstractmethod
    async def get_account_summary(self) -> dict[str, Any]:
        """Return broker account balances, equity, and PnL summary."""
