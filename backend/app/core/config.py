"""Application configuration loaded from environment / .env via pydantic-settings."""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.models import BotConfig, BrokerMode, MarketType, RiskConfig, WatchlistItem

DEFAULT_WATCHLIST: list[WatchlistItem] = [
    WatchlistItem(symbol="BTC/USDT", market=MarketType.CRYPTO, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="ETH/USDT", market=MarketType.CRYPTO, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="SOL/USDT", market=MarketType.CRYPTO, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="AAPL", market=MarketType.US_STOCK, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="NVDA", market=MarketType.US_STOCK, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="MSFT", market=MarketType.US_STOCK, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="SPY", market=MarketType.US_STOCK, enabled=True, timeframe="15m"),
]


class Settings(BaseSettings):
    """Runtime settings for AI Trader Bot loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    paper_initial_capital: float = 100000.0
    trade_fee_rate: float = 0.001
    slippage_rate: float = 0.0005
    default_broker: BrokerMode = BrokerMode.PAPER
    live_trading_enabled: bool = False

    binance_api_key: str = ""
    binance_api_secret: str = ""
    binance_testnet: bool = True

    alpaca_api_key: str = ""
    alpaca_api_secret: str = ""
    alpaca_paper: bool = True

    alpha_vantage_api_key: str = ""

    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = ""

    app_api_token: str = ""
    database_path: str = "./data/trader.db"


def default_bot_config(settings: Optional[Settings] = None) -> BotConfig:
    """Build a default BotConfig using the provided or cached Settings."""
    cfg = settings or get_settings()
    return BotConfig(
        broker=cfg.default_broker,
        live_trading_enabled=cfg.live_trading_enabled,
        tick_interval_seconds=60,
        use_llm_agent=False,
        llm_model=cfg.llm_model or None,
        paper_initial_capital=cfg.paper_initial_capital,
        watchlist=[item.model_copy() for item in DEFAULT_WATCHLIST],
        risk=RiskConfig(),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
