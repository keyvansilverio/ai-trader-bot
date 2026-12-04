"""Application configuration loaded from environment / .env via pydantic-settings."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.models import BotConfig, BrokerMode, MarketType, RiskConfig, WatchlistItem

_PLACEHOLDER_TOKENS = frozenset(
    {"changeme", "secret", "test", "default", "token", "dev-token"}
)

DEFAULT_WATCHLIST: list[WatchlistItem] = [
    WatchlistItem(symbol="BTC/USDT", market=MarketType.CRYPTO, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="ETH/USDT", market=MarketType.CRYPTO, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="SOL/USDT", market=MarketType.CRYPTO, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="PETR4", market=MarketType.B3_STOCK, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="VALE3", market=MarketType.B3_STOCK, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="ITUB4", market=MarketType.B3_STOCK, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="BOVA11", market=MarketType.B3_STOCK, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="AAPL", market=MarketType.US_STOCK, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="NVDA", market=MarketType.US_STOCK, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="MSFT", market=MarketType.US_STOCK, enabled=True, timeframe="15m"),
    WatchlistItem(symbol="SPY", market=MarketType.US_STOCK, enabled=True, timeframe="15m"),
]


def _parse_csv(raw: str) -> list[str]:
    stripped = raw.strip()
    if not stripped:
        return []
    if stripped.startswith("["):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                return [str(item).strip() for item in parsed if str(item).strip()]
        except json.JSONDecodeError:
            pass
    return [item.strip() for item in stripped.split(",") if item.strip()]


class Settings(BaseSettings):
    """Runtime settings for AI Trader Bot loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    cors_allowed_origins: str = "http://localhost:3000,http://127.0.0.1:8000"
    trusted_hosts: str = "localhost,127.0.0.1,testserver"
    trust_proxy_headers: bool = True
    max_request_body_bytes: int = 1_048_576
    rate_limit_enabled: bool = True
    rate_limit_default_per_minute: int = 120
    rate_limit_sensitive_per_minute: int = 20

    paper_initial_capital: float = 100000.0
    trade_fee_rate: float = 0.001
    slippage_rate: float = 0.0005
    default_broker: BrokerMode = BrokerMode.PAPER
    live_trading_enabled: bool = False

    credentials_encryption_key: str = ""

    binance_api_key: str = ""
    binance_api_secret: str = ""
    binance_testnet: bool = True
    binance_base_url: str = ""

    bybit_api_key: str = ""
    bybit_api_secret: str = ""
    bybit_testnet: bool = True

    okx_api_key: str = ""
    okx_api_secret: str = ""
    okx_passphrase: str = ""
    okx_demo: bool = True

    kraken_api_key: str = ""
    kraken_api_secret: str = ""

    toro_bridge_url: str = ""
    toro_bridge_token: str = ""
    toro_bridge_secret: str = ""

    b3_mt5_bridge_url: str = ""
    b3_mt5_bridge_token: str = ""
    b3_mt5_bridge_secret: str = ""

    mercadobitcoin_api_login: str = ""
    mercadobitcoin_api_password: str = ""

    foxbit_api_key: str = ""
    foxbit_api_secret: str = ""

    alpha_vantage_api_key: str = ""

    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = ""

    app_api_token: str = ""
    database_path: str = "./data/trader.db"

    @field_validator("app_env", mode="before")
    @classmethod
    def _normalize_app_env(cls, value: object) -> str:
        if isinstance(value, str):
            return value.strip().lower()
        return str(value)

    @property
    def is_production(self) -> bool:
        """Return True when running in production mode."""
        return self.app_env.lower() == "production"

    @property
    def docs_enabled(self) -> bool:
        """Disable interactive OpenAPI/Swagger docs in production."""
        return not self.is_production

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse cors_allowed_origins CSV into a list of origin strings."""
        return _parse_csv(self.cors_allowed_origins)

    @property
    def trusted_hosts_list(self) -> list[str]:
        """Parse trusted_hosts CSV into a list of allowed host patterns."""
        return _parse_csv(self.trusted_hosts)

    @model_validator(mode="after")
    def _validate_security_settings(self) -> Settings:
        if self.max_request_body_bytes < 1024:
            raise ValueError("max_request_body_bytes must be >= 1024 bytes.")
        if self.rate_limit_default_per_minute < 1 or self.rate_limit_sensitive_per_minute < 1:
            raise ValueError("Rate limit thresholds must be >= 1.")

        if self.is_production:
            token = self.app_api_token.strip()
            token_lower = token.lower()
            token_stem = token_lower.strip("0123456789-_")
            if (
                not token
                or len(token) < 32
                or token_lower in _PLACEHOLDER_TOKENS
                or token_stem in _PLACEHOLDER_TOKENS
            ):
                raise ValueError(
                    "APP_API_TOKEN is required in production, must be at least 32 characters, "
                    "and must not use placeholder values."
                )
            if "*" in self.cors_origins_list:
                raise ValueError("CORS_ALLOWED_ORIGINS cannot contain wildcard '*' in production.")
            if "*" in self.trusted_hosts_list:
                raise ValueError("TRUSTED_HOSTS cannot contain wildcard '*' in production.")
        return self


def default_bot_config(settings: Settings | None = None) -> BotConfig:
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
