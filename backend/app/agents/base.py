"""Abstract base class for analytical trading agents."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional, Sequence

from app.models import AgentVote, Candle, MarketType, Position


class TradingAgent(ABC):
    """Base interface for each specialist analytical agent."""

    name: str = "base_agent"
    default_weight: float = 1.0

    def __init__(self, weight: Optional[float] = None) -> None:
        self.weight: float = self.default_weight if weight is None else float(weight)

    @abstractmethod
    async def evaluate(
        self,
        symbol: str,
        market: MarketType,
        candles: Sequence[Candle],
        features: dict[str, float],
        current_position: Optional[Position] = None,
    ) -> AgentVote:
        """Analyze market state and return a structured AgentVote."""
