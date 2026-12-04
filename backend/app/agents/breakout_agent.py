"""Range breakout specialist agent confirmed by volume Z-score."""

from __future__ import annotations

from typing import Optional, Sequence

from app.agents.base import TradingAgent
from app.models import AgentVote, Candle, MarketType, Position, SignalAction


class BreakoutAgent(TradingAgent):
    """Detects 20-bar range breakouts confirmed by abnormal volume expansion."""

    name: str = "breakout_agent"
    default_weight: float = 1.0

    async def evaluate(
        self,
        symbol: str,
        market: MarketType,
        candles: Sequence[Candle],
        features: dict[str, float],
        current_position: Optional[Position] = None,
    ) -> AgentVote:
        if len(candles) < 21 or not features:
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.HOLD,
                confidence=0.5,
                weight=self.weight,
                reasoning="Insufficient candle history for 20-period breakout evaluation.",
                indicators={},
            )

        close = features["close"]
        range_high = features["range_high_20"]
        range_low = features["range_low_20"]
        vol_z = features["volume_zscore"]

        indicators = {
            "range_high_20": round(range_high, 4),
            "range_low_20": round(range_low, 4),
            "volume_zscore": round(vol_z, 3),
        }

        if close > range_high:
            if vol_z > 1.2:
                breakout_pct = (close - range_high) / range_high if range_high > 0 else 0.0
                vol_boost = min(0.18, (vol_z - 1.2) * 0.08)
                price_boost = min(0.10, breakout_pct * 8.0)
                conf = min(0.94, 0.68 + vol_boost + price_boost)
                return AgentVote(
                    agent_name=self.name,
                    action=SignalAction.BUY,
                    confidence=round(conf, 4),
                    weight=self.weight,
                    reasoning=(
                        f"Upside 20-bar breakout ({close:.2f} > {range_high:.2f}) "
                        f"confirmed by volume Z-score={vol_z:.2f}."
                    ),
                    indicators=indicators,
                )
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.HOLD,
                confidence=0.52,
                weight=self.weight,
                reasoning=(
                    f"Price above 20-bar high ({close:.2f} > {range_high:.2f}) "
                    f"without volume confirmation (Z={vol_z:.2f} <= 1.2)."
                ),
                indicators=indicators,
            )

        if close < range_low:
            if vol_z > 1.2:
                breakdown_pct = (range_low - close) / range_low if range_low > 0 else 0.0
                vol_boost = min(0.18, (vol_z - 1.2) * 0.08)
                price_boost = min(0.10, breakdown_pct * 8.0)
                conf = min(0.94, 0.68 + vol_boost + price_boost)
                return AgentVote(
                    agent_name=self.name,
                    action=SignalAction.SELL,
                    confidence=round(conf, 4),
                    weight=self.weight,
                    reasoning=(
                        f"Downside 20-bar breakdown ({close:.2f} < {range_low:.2f}) "
                        f"confirmed by volume Z-score={vol_z:.2f}."
                    ),
                    indicators=indicators,
                )
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.HOLD,
                confidence=0.52,
                weight=self.weight,
                reasoning=(
                    f"Price below 20-bar low ({close:.2f} < {range_low:.2f}) "
                    f"without volume confirmation (Z={vol_z:.2f} <= 1.2)."
                ),
                indicators=indicators,
            )

        return AgentVote(
            agent_name=self.name,
            action=SignalAction.HOLD,
            confidence=0.5,
            weight=self.weight,
            reasoning=f"Price inside 20-bar range [{range_low:.2f}, {range_high:.2f}].",
            indicators=indicators,
        )
