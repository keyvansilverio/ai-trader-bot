"""Core configuration and fee calculation utilities."""

from app.core.config import DEFAULT_WATCHLIST, Settings, default_bot_config, get_settings
from app.core.fees import apply_slippage, calculate_fee

__all__ = [
    "DEFAULT_WATCHLIST",
    "Settings",
    "apply_slippage",
    "calculate_fee",
    "default_bot_config",
    "get_settings",
]
