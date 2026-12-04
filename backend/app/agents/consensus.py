"""Weighted multi-agent consensus aggregator."""

from __future__ import annotations

import inspect
from typing import Optional, Sequence
from uuid import uuid4

from app.agents.base import TradingAgent
from app.agents.breakout_agent import BreakoutAgent
from app.agents.llm_agent import LLMAgent
from app.agents.mean_reversion_agent import MeanReversionAgent
from app.agents.trend_agent import TrendAgent
from app.models import (
    AgentVote,
    Candle,
    ConsensusSignal,
    MarketType,
    Position,
    SignalAction,
    utc_now,
)
from app.strategy.indicators import compute_feature_snapshot


class SignalAggregator:
    """Combines multiple TradingAgent votes into a single ConsensusSignal."""

    def __init__(
        self,
        agents: Optional[Sequence[TradingAgent]] = None,
        direction_threshold: float = 0.22,
    ) -> None:
        self.agents: list[TradingAgent] = (
            list(agents)
            if agents is not None
            else [
                TrendAgent(),
                MeanReversionAgent(),
                BreakoutAgent(),
                LLMAgent(enabled=False),
            ]
        )
        self.direction_threshold = float(direction_threshold)

    async def evaluate_symbol(
        self,
        symbol: str,
        market: MarketType,
        candles: Sequence[Candle],
        current_position: Optional[Position] = None,
        features: Optional[dict[str, float]] = None,
    ) -> tuple[ConsensusSignal, dict[str, float]]:
        """Compute features, gather all agent votes, and return (ConsensusSignal, features)."""
        feat = features if features is not None else compute_feature_snapshot(candles)
        votes: list[AgentVote] = []
        for agent in self.agents:
            res = agent.evaluate(
                symbol=symbol,
                market=market,
                candles=candles,
                features=feat,
                current_position=current_position,
            )
            if inspect.isawaitable(res):
                vote = await res
            else:
                vote = res
            votes.append(vote)

        price = feat.get("close") or (candles[-1].close if candles else 1.0)
        signal = self.aggregate_votes(
            symbol=symbol,
            market=market,
            price_at_signal=float(price),
            votes=votes,
        )
        return signal, feat

    def aggregate_votes(
        self,
        symbol: str,
        market: MarketType,
        price_at_signal: float,
        votes: Sequence[AgentVote],
    ) -> ConsensusSignal:
        """Aggregate pre-computed AgentVotes into a weighted ConsensusSignal."""
        active_votes = [v for v in votes if v.weight > 0.0]
        total_weight = sum(v.weight for v in active_votes)

        if total_weight <= 0.0:
            return ConsensusSignal(
                id=f"sig_{uuid4().hex[:12]}",
                symbol=symbol,
                market=market,
                action=SignalAction.HOLD,
                confidence=0.5,
                price_at_signal=price_at_signal,
                votes=list(votes),
                risk_approved=True,
                reasoning_summary="No active agents with positive weight; holding.",
                created_at=utc_now(),
            )

        buy_score = sum(
            v.confidence * v.weight for v in active_votes if v.action == SignalAction.BUY
        )
        sell_score = sum(
            v.confidence * v.weight for v in active_votes if v.action == SignalAction.SELL
        )
        buy_weight = sum(v.weight for v in active_votes if v.action == SignalAction.BUY)
        sell_weight = sum(v.weight for v in active_votes if v.action == SignalAction.SELL)
        hold_weight = sum(v.weight for v in active_votes if v.action == SignalAction.HOLD)

        net_score = (buy_score - sell_score) / total_weight

        if net_score >= self.direction_threshold and buy_weight > 0.0:
            action = SignalAction.BUY
            avg_dir_conf = buy_score / buy_weight
            agreement = (buy_score - sell_score) / (
                buy_score + sell_score + 0.35 * hold_weight
            )
            confidence = avg_dir_conf * (0.55 + 0.45 * max(0.0, agreement))
        elif net_score <= -self.direction_threshold and sell_weight > 0.0:
            action = SignalAction.SELL
            avg_dir_conf = sell_score / sell_weight
            agreement = (sell_score - buy_score) / (
                buy_score + sell_score + 0.35 * hold_weight
            )
            confidence = avg_dir_conf * (0.55 + 0.45 * max(0.0, agreement))
        else:
            action = SignalAction.HOLD
            hold_votes = [v for v in active_votes if v.action == SignalAction.HOLD]
            if hold_votes:
                confidence = sum(v.confidence * v.weight for v in hold_votes) / sum(
                    v.weight for v in hold_votes
                )
            else:
                confidence = 0.5

        confidence = round(max(0.0, min(1.0, float(confidence))), 4)
        vote_bits = [
            f"{v.agent_name}={v.action.value}({v.confidence:.2f})"
            for v in votes
            if v.weight > 0.0
        ]
        summary = (
            f"Consenso {action.value.upper()} / Consensus {action.value.upper()} "
            f"(conf={confidence:.2f}, score={net_score:+.2f}): "
            + ", ".join(vote_bits)
        )

        return ConsensusSignal(
            id=f"sig_{uuid4().hex[:12]}",
            symbol=symbol,
            market=market,
            action=action,
            confidence=confidence,
            price_at_signal=price_at_signal,
            votes=list(votes),
            risk_approved=True,
            reasoning_summary=summary,
            created_at=utc_now(),
        )
