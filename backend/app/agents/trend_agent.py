"""Trend-following specialist agent using EMA 9/21/50 alignment, MACD, and ADX."""

from __future__ import annotations

from typing import Optional, Sequence

from app.agents.base import TradingAgent
from app.models import AgentVote, Candle, MarketType, Position, SignalAction


class TrendAgent(TradingAgent):
    """Evaluates multi-horizon EMA alignment filtered by ADX trend strength and MACD."""

    name: str = "trend_agent"
    default_weight: float = 1.2

    async def evaluate(
        self,
        symbol: str,
        market: MarketType,
        candles: Sequence[Candle],
        features: dict[str, float],
        current_position: Optional[Position] = None,
    ) -> AgentVote:
        if len(candles) < 30 or not features:
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.HOLD,
                confidence=0.5,
                weight=self.weight,
                reasoning="Insufficient candle history for trend evaluation.",
                indicators={},
            )

        close = features["close"]
        ema_9 = features["ema_9"]
        ema_21 = features["ema_21"]
        ema_50 = features["ema_50"]
        macd_hist = features["macd_hist"]
        macd_hist_prev = features["macd_hist_prev"]
        adx_14 = features["adx_14"]
        plus_di = features["plus_di"]
        minus_di = features["minus_di"]

        indicators = {
            "ema_9": round(ema_9, 4),
            "ema_21": round(ema_21, 4),
            "ema_50": round(ema_50, 4),
            "macd_hist": round(macd_hist, 6),
            "adx_14": round(adx_14, 2),
        }

        if adx_14 < 18.0:
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.HOLD,
                confidence=0.5,
                weight=self.weight,
                reasoning=f"Weak trend regime (ADX={adx_14:.1f} < 18); staying neutral.",
                indicators=indicators,
            )

        bull_stack = ema_9 > ema_21 > ema_50 and close > ema_21
        bear_stack = ema_9 < ema_21 < ema_50 and close < ema_21
        macd_bull = macd_hist > 0.0 or macd_hist > macd_hist_prev
        macd_bear = macd_hist < 0.0 or macd_hist < macd_hist_prev

        adx_boost = min(0.22, max(0.0, (adx_14 - 18.0) / 80.0))
        ema_spread = abs(ema_9 - ema_50) / close if close > 0 else 0.0
        spread_boost = min(0.12, ema_spread * 3.0)

        if bull_stack and macd_bull and plus_di >= minus_di * 0.9:
            conf = min(0.95, 0.64 + adx_boost + spread_boost)
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.BUY,
                confidence=round(conf, 4),
                weight=self.weight,
                reasoning=(
                    f"Bullish EMA 9>21>50 alignment, MACD hist={macd_hist:.4f}, "
                    f"ADX={adx_14:.1f} (+DI={plus_di:.1f})."
                ),
                indicators=indicators,
            )

        if bear_stack and macd_bear and minus_di >= plus_di * 0.9:
            conf = min(0.95, 0.64 + adx_boost + spread_boost)
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.SELL,
                confidence=round(conf, 4),
                weight=self.weight,
                reasoning=(
                    f"Bearish EMA 9<21<50 alignment, MACD hist={macd_hist:.4f}, "
                    f"ADX={adx_14:.1f} (-DI={minus_di:.1f})."
                ),
                indicators=indicators,
            )

        # Partial fast-EMA crossover with ADX and MACD confirmation.
        if ema_9 > ema_21 and close > ema_9 and macd_hist > 0.0 and plus_di > minus_di and adx_14 >= 22.0:
            conf = min(0.76, 0.58 + adx_boost)
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.BUY,
                confidence=round(conf, 4),
                weight=self.weight,
                reasoning=f"Early bullish EMA 9>21 crossover with MACD>0 and ADX={adx_14:.1f}.",
                indicators=indicators,
            )

        if ema_9 < ema_21 and close < ema_9 and macd_hist < 0.0 and minus_di > plus_di and adx_14 >= 22.0:
            conf = min(0.76, 0.58 + adx_boost)
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.SELL,
                confidence=round(conf, 4),
                weight=self.weight,
                reasoning=f"Early bearish EMA 9<21 crossover with MACD<0 and ADX={adx_14:.1f}.",
                indicators=indicators,
            )

        return AgentVote(
            agent_name=self.name,
            action=SignalAction.HOLD,
            confidence=0.5,
            weight=self.weight,
            reasoning=f"Mixed EMA/MACD alignment (ADX={adx_14:.1f}); holding.",
            indicators=indicators,
        )
