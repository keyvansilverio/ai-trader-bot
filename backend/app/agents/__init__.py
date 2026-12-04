"""Multi-agent analytical strategy modules inspired by HKUDS/AI-Trader."""

from app.agents.base import TradingAgent
from app.agents.breakout_agent import BreakoutAgent
from app.agents.consensus import SignalAggregator
from app.agents.llm_agent import LLMAgent
from app.agents.mean_reversion_agent import MeanReversionAgent
from app.agents.trend_agent import TrendAgent

__all__ = [
    "BreakoutAgent",
    "LLMAgent",
    "MeanReversionAgent",
    "SignalAggregator",
    "TradingAgent",
    "TrendAgent",
]
