"""Factory for instantiating the configured BrokerAdapter."""

from __future__ import annotations

from typing import Optional

from app.brokers.base import BrokerAdapter
from app.brokers.binance import BinanceBroker
from app.brokers.bybit import BybitBroker
from app.brokers.foxbit import FoxbitBroker
from app.brokers.helpers import resolve_broker_credentials
from app.brokers.kraken import KrakenBroker
from app.brokers.mercadobitcoin import MercadoBitcoinBroker
from app.brokers.mt5_bridge_broker import B3Mt5Broker, ToroMt5Broker
from app.brokers.okx import OkxBroker
from app.brokers.paper import PaperBroker
from app.core.config import Settings
from app.db.database import Database
from app.market.price_fetcher import PriceFetcher
from app.models import BrokerMode


def create_broker(
    mode: BrokerMode,
    db: Optional[Database],
    price_fetcher: Optional[PriceFetcher],
    settings: Settings,
    *,
    _allow_live_read_only_test: bool = False,
) -> BrokerAdapter:
    """Create and return the BrokerAdapter corresponding to `mode`."""
    broker_mode = mode if isinstance(mode, BrokerMode) else BrokerMode(mode)

    if broker_mode == BrokerMode.PAPER:
        assert db is not None and price_fetcher is not None
        return PaperBroker(db=db, price_fetcher=price_fetcher, settings=settings)

    if broker_mode in (BrokerMode.TORO_DEMO, BrokerMode.TORO_LIVE):
        is_demo = broker_mode == BrokerMode.TORO_DEMO
        api_key, api_secret, _, base_url = resolve_broker_credentials(
            "toro", is_demo, db, settings
        )
        return ToroMt5Broker(
            settings=settings,
            mode=broker_mode,
            price_fetcher=price_fetcher,
            db=db,
            api_key=api_key,
            api_secret=api_secret,
            base_url=base_url,
            _allow_live_read_only_test=_allow_live_read_only_test,
        )

    if broker_mode in (BrokerMode.B3_MT5_DEMO, BrokerMode.B3_MT5_LIVE):
        is_demo = broker_mode == BrokerMode.B3_MT5_DEMO
        api_key, api_secret, _, base_url = resolve_broker_credentials(
            "b3_mt5", is_demo, db, settings
        )
        return B3Mt5Broker(
            settings=settings,
            mode=broker_mode,
            price_fetcher=price_fetcher,
            db=db,
            api_key=api_key,
            api_secret=api_secret,
            base_url=base_url,
            _allow_live_read_only_test=_allow_live_read_only_test,
        )

    if broker_mode == BrokerMode.MERCADOBITCOIN_LIVE:
        api_key, api_secret, _, base_url = resolve_broker_credentials(
            "mercadobitcoin", False, db, settings
        )
        return MercadoBitcoinBroker(
            settings=settings,
            mode=broker_mode,
            price_fetcher=price_fetcher,
            db=db,
            api_key=api_key,
            api_secret=api_secret,
            base_url=base_url,
            _allow_live_read_only_test=_allow_live_read_only_test,
        )

    if broker_mode == BrokerMode.FOXBIT_LIVE:
        api_key, api_secret, _, base_url = resolve_broker_credentials(
            "foxbit", False, db, settings
        )
        return FoxbitBroker(
            settings=settings,
            mode=broker_mode,
            price_fetcher=price_fetcher,
            db=db,
            api_key=api_key,
            api_secret=api_secret,
            base_url=base_url,
            _allow_live_read_only_test=_allow_live_read_only_test,
        )

    if broker_mode in (BrokerMode.BINANCE_TESTNET, BrokerMode.BINANCE_LIVE):
        is_testnet = broker_mode == BrokerMode.BINANCE_TESTNET
        api_key, api_secret, _, base_url = resolve_broker_credentials(
            "binance", is_testnet, db, settings
        )
        return BinanceBroker(
            settings=settings,
            mode=broker_mode,
            price_fetcher=price_fetcher,
            db=db,
            api_key=api_key,
            api_secret=api_secret,
            base_url=base_url,
            _allow_live_read_only_test=_allow_live_read_only_test,
        )

    if broker_mode in (BrokerMode.BYBIT_TESTNET, BrokerMode.BYBIT_LIVE):
        is_testnet = broker_mode == BrokerMode.BYBIT_TESTNET
        api_key, api_secret, _, base_url = resolve_broker_credentials(
            "bybit", is_testnet, db, settings
        )
        return BybitBroker(
            settings=settings,
            mode=broker_mode,
            price_fetcher=price_fetcher,
            db=db,
            api_key=api_key,
            api_secret=api_secret,
            base_url=base_url,
            _allow_live_read_only_test=_allow_live_read_only_test,
        )

    if broker_mode in (BrokerMode.OKX_DEMO, BrokerMode.OKX_LIVE):
        is_demo = broker_mode == BrokerMode.OKX_DEMO
        api_key, api_secret, passphrase, base_url = resolve_broker_credentials(
            "okx", is_demo, db, settings
        )
        return OkxBroker(
            settings=settings,
            mode=broker_mode,
            price_fetcher=price_fetcher,
            db=db,
            api_key=api_key,
            api_secret=api_secret,
            passphrase=passphrase,
            base_url=base_url,
            _allow_live_read_only_test=_allow_live_read_only_test,
        )

    if broker_mode == BrokerMode.KRAKEN_LIVE:
        api_key, api_secret, _, base_url = resolve_broker_credentials(
            "kraken", False, db, settings
        )
        return KrakenBroker(
            settings=settings,
            mode=broker_mode,
            price_fetcher=price_fetcher,
            db=db,
            api_key=api_key,
            api_secret=api_secret,
            base_url=base_url,
            _allow_live_read_only_test=_allow_live_read_only_test,
        )

    raise ValueError(f"Unsupported broker mode: {mode!r}")
