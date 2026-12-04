"""Mean-reversion specialist agent using RSI extremes, Bollinger Bands, and exhaustion guard."""

from __future__ import annotations

from typing import Optional, Sequence

from app.agents.base import TradingAgent
from app.models import AgentVote, Candle, MarketType, Position, SignalAction


class MeanReversionAgent(TradingAgent):
    """Detects oversold/overbought extremes while guarding against runaway trends."""

    name: str = "mean_reversion_agent"
    default_weight: float = 0.9

    async def evaluate(
        self,
        symbol: str,
        market: MarketType,
        candles: Sequence[Candle],
        features: dict[str, float],
        current_position: Optional[Position] = None,
    ) -> AgentVote:
        if len(candles) < 20 or not features:
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.HOLD,
                confidence=0.5,
                weight=self.weight,
                reasoning="Insufficient candle history for mean-reversion evaluation.",
                indicators={},
            )

        close = features["close"]
        rsi_14 = features["rsi_14"]
        rsi_prev = features["rsi_14_prev"]
        bb_upper = features["bb_upper"]
        bb_lower = features["bb_lower"]
        bb_pos = features["bb_pos"]
        adx_14 = features["adx_14"]
        plus_di = features["plus_di"]
        minus_di = features["minus_di"]
        macd_hist = features["macd_hist"]
        macd_hist_prev = features["macd_hist_prev"]

        indicators = {
            "rsi_14": round(rsi_14, 2),
            "bb_pos": round(bb_pos, 4),
            "bb_upper": round(bb_upper, 4),
            "bb_lower": round(bb_lower, 4),
            "adx_14": round(adx_14, 2),
        }

        oversold = rsi_14 < 32.0 and (close <= bb_lower * 1.005 or bb_pos <= 0.12)
        overbought = rsi_14 > 68.0 and (close >= bb_upper * 0.995 or bb_pos >= 0.88)

        if oversold:
            # Trend exhaustion guard: avoid buying into an accelerating strong downtrend.
            accelerating_selloff = (
                adx_14 > 32.0
                and minus_di > plus_di * 1.35
                and macd_hist < macd_hist_prev
                and rsi_14 < rsi_prev
            )
            if accelerating_selloff:
                return AgentVote(
                    agent_name=self.name,
                    action=SignalAction.HOLD,
                    confidence=0.55,
                    weight=self.weight,
                    reasoning=(
                        f"Oversold (RSI={rsi_14:.1f}) blocked by trend exhaustion guard "
                        f"(ADX={adx_14:.1f} selloff still accelerating)."
                    ),
                    indicators=indicators,
                )

            rsi_strength = min(0.22, (32.0 - rsi_14) / 40.0)
            band_strength = min(0.10, max(0.0, (0.15 - bb_pos) * 0.5))
            conf = min(0.92, 0.65 + rsi_strength + band_strength)
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.BUY,
                confidence=round(conf, 4),
                weight=self.weight,
                reasoning=(
                    f"Oversold mean-reversion setup: RSI={rsi_14:.1f} (<32), "
                    f"BB position={bb_pos:.2f}."
                ),
                indicators=indicators,
            )

        if overbought:
            # Trend exhaustion guard: avoid shorting/exiting prematurely into runaway melt-up.
            accelerating_rally = (
                adx_14 > 32.0
                and plus_di > minus_di * 1.35
                and macd_hist > macd_hist_prev
                and rsi_14 > rsi_prev
            )
            if accelerating_rally:
                return AgentVote(
                    agent_name=self.name,
                    action=SignalAction.HOLD,
                    confidence=0.55,
                    weight=self.weight,
                    reasoning=(
                        f"Overbought (RSI={rsi_14:.1f}) blocked by trend exhaustion guard "
                        f"(ADX={adx_14:.1f} rally still accelerating)."
                    ),
                    indicators=indicators,
                )

            rsi_strength = min(0.22, (rsi_14 - 68.0) / 40.0)
            band_strength = min(0.10, max(0.0, (bb_pos - 0.85) * 0.5))
            conf = min(0.92, 0.65 + rsi_strength + band_strength)
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.SELL,
                confidence=round(conf, 4),
                weight=self.weight,
                reasoning=(
                    f"Overbought mean-reversion setup: RSI={rsi_14:.1f} (>68), "
                    f"BB position={bb_pos:.2f}."
                ),
                indicators=indicators,
            )

        return AgentVote(
            agent_name=self.name,
            action=SignalAction.HOLD,
            confidence=0.5,
            weight=self.weight,
            reasoning=f"RSI={rsi_14:.1f} and BB pos={bb_pos:.2f} within normal range.",
            indicators=indicators,
        )
