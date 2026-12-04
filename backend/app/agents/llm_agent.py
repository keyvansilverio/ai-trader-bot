"""Optional LLM analyst agent supporting OpenAI/Gemini-compatible endpoints via httpx."""

from __future__ import annotations

import json
import logging
from typing import Any, Optional, Sequence

import httpx

from app.agents.base import TradingAgent
from app.models import AgentVote, Candle, MarketType, Position, SignalAction

logger = logging.getLogger(__name__)

_DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
_DEFAULT_MODEL = "gpt-4o-mini"


class LLMAgent(TradingAgent):
    """Optional LLM market analyst; degrades cleanly to weight=0.0 HOLD when disabled."""

    name: str = "llm_agent"
    default_weight: float = 0.8

    def __init__(
        self,
        enabled: bool = False,
        api_key: str = "",
        base_url: str = "",
        model: Optional[str] = None,
        weight: Optional[float] = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        super().__init__(weight=weight)
        self.enabled = bool(enabled)
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or _DEFAULT_OPENAI_BASE_URL).strip().rstrip("/")
        self.model = (model or _DEFAULT_MODEL).strip()
        self.timeout_seconds = timeout_seconds

    def configure(
        self,
        enabled: bool,
        api_key: str = "",
        base_url: str = "",
        model: Optional[str] = None,
    ) -> None:
        """Update runtime LLM settings (e.g. after PUT /api/config)."""
        self.enabled = bool(enabled)
        self.api_key = (api_key or "").strip()
        if base_url.strip():
            self.base_url = base_url.strip().rstrip("/")
        if model and model.strip():
            self.model = model.strip()

    @property
    def is_active(self) -> bool:
        """Return True only when LLM evaluation is enabled and an API key exists."""
        return self.enabled and bool(self.api_key)

    async def evaluate(
        self,
        symbol: str,
        market: MarketType,
        candles: Sequence[Candle],
        features: dict[str, float],
        current_position: Optional[Position] = None,
    ) -> AgentVote:
        if not self.is_active:
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.HOLD,
                confidence=0.5,
                weight=0.0,
                reasoning="LLM analyst disabled or API key not configured.",
                indicators={},
            )

        payload = self._build_request_payload(symbol, market, features, current_position)
        endpoint = (
            self.base_url
            if self.base_url.endswith("/chat/completions")
            else f"{self.base_url}/chat/completions"
        )
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(endpoint, headers=headers, json=payload)
                response.raise_for_status()
                body = response.json()
            return self._parse_response(body)
        except Exception as exc:
            logger.warning("LLMAgent call failed for %s: %s", symbol, exc)
            return AgentVote(
                agent_name=self.name,
                action=SignalAction.HOLD,
                confidence=0.5,
                weight=0.0,
                reasoning=f"LLM analyst unavailable ({type(exc).__name__}); ignored.",
                indicators={},
            )

    def _build_request_payload(
        self,
        symbol: str,
        market: MarketType,
        features: dict[str, float],
        current_position: Optional[Position],
    ) -> dict[str, Any]:
        compact_features = {
            k: round(float(v), 5)
            for k, v in features.items()
            if k
            in {
                "close",
                "ema_9",
                "ema_21",
                "ema_50",
                "rsi_14",
                "macd_hist",
                "adx_14",
                "bb_pos",
                "atr_pct",
                "volume_zscore",
                "return_1",
                "return_5",
            }
        }
        pos_info = (
            {
                "quantity": current_position.quantity,
                "avg_entry_price": current_position.avg_entry_price,
                "unrealized_pnl_pct": current_position.unrealized_pnl_pct,
            }
            if current_position is not None
            else None
        )
        user_prompt = json.dumps(
            {
                "symbol": symbol,
                "market": market.value,
                "features": compact_features,
                "current_position": pos_info,
                "instruction": (
                    "Return strict JSON only: "
                    '{"action": "buy"|"sell"|"hold", "confidence": 0.0..1.0, "reasoning": "short rationale"}'
                ),
            }
        )
        return {
            "model": self.model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a quantitative trading analyst. Evaluate the technical snapshot "
                        "and respond ONLY with valid JSON containing action, confidence, and reasoning."
                    ),
                },
                {"role": "user", "content": user_prompt},
            ],
        }

    def _parse_response(self, body: dict[str, Any]) -> AgentVote:
        choices = body.get("choices") or []
        if not choices:
            raise ValueError("Missing choices in LLM response")
        content = choices[0].get("message", {}).get("content", "")
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        parsed = json.loads(content)
        raw_action = str(parsed.get("action", "hold")).lower().strip()
        action = (
            SignalAction(raw_action)
            if raw_action in {"buy", "sell", "hold"}
            else SignalAction.HOLD
        )
        confidence = max(0.0, min(1.0, float(parsed.get("confidence", 0.5))))
        reasoning = str(parsed.get("reasoning", "LLM technical evaluation"))[:300]
        return AgentVote(
            agent_name=self.name,
            action=action,
            confidence=round(confidence, 4),
            weight=self.weight,
            reasoning=reasoning,
            indicators={},
        )
