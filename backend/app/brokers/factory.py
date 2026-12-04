"""Factory for instantiating the configured BrokerAdapter."""

from __future__ import annotations

from app.brokers.alpaca import AlpacaBroker
from app.brokers.base import BrokerAdapter
from app.brokers.binance import BinanceBroker
from app.brokers.paper import PaperBroker
from app.core.config import Settings
from app.db.database import Database
from app.market.price_fetcher import PriceFetcher
from app.models import BrokerMode


def create_broker(
    mode: BrokerMode,
    db: Database,
    price_fetcher: PriceFetcher,
    settings: Settings,
) -> BrokerAdapter:
    """Create and return the BrokerAdapter corresponding to `mode`."""
    broker_mode = mode if isinstance(mode, BrokerMode) else BrokerMode(mode)

    if broker_mode == BrokerMode.PAPER:
        return PaperBroker(db=db, price_fetcher=price_fetcher, settings=settings)

    if broker_mode in (BrokerMode.BINANCE_TESTNET, BrokerMode.BINANCE_LIVE):
        return BinanceBroker(
            settings=settings, mode=broker_mode, price_fetcher=price_fetcher
        )

    if broker_mode in (BrokerMode.ALPACA_PAPER, BrokerMode.ALPACA_LIVE):
        return AlpacaBroker(
            settings=settings, mode=broker_mode, price_fetcher=price_fetcher
        )

    raise ValueError(f"Unsupported broker mode: {mode!r}")
