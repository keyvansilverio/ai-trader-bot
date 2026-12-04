"""Alpaca US Equities & Crypto broker adapter supporting Paper and opt-in Live trading."""

from __future__ import annotations

import time
from typing import Any, Optional
from uuid import uuid4

import httpx

from app.brokers.base import BrokerAdapter
from app.brokers.helpers import (
    build_trade_and_position,
    enrich_position_from_db,
    persist_exchange_fill,
    resolve_broker_credentials,
)
from app.core.config import Settings, get_settings
from app.db.database import Database, normalize_symbol
from app.market.price_fetcher import PriceFetcher
from app.models import (
    BrokerMode,
    BrokerTestResponse,
    MarketType,
    OrderSide,
    Position,
    TradeRecord,
    utc_now,
)

_ALPACA_PAPER_URL = "https://paper-api.alpaca.markets"
_ALPACA_LIVE_URL = "https://api.alpaca.markets"
_STABLE_QUOTES = ("USDT", "USDC", "BUSD", "FDUSD")


def _to_alpaca_crypto_symbol(norm_symbol: str) -> str:
    """Convert `BTC/USDT` -> `BTC/USD` for Alpaca crypto order payloads."""
    if "/" not in norm_symbol:
        return f"{norm_symbol}/USD"
    base, quote = norm_symbol.split("/", 1)
    if quote in _STABLE_QUOTES:
        return f"{base}/USD"
    return f"{base}/{quote}"


class AlpacaBroker(BrokerAdapter):
    """Alpaca REST v2 broker adapter supporting US Stocks and Crypto with live safety lock."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        mode: Optional[BrokerMode] = None,
        price_fetcher: Optional[PriceFetcher] = None,
        client: Optional[httpx.AsyncClient] = None,
        db: Optional[Database] = None,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        base_url: Optional[str] = None,
        _allow_live_read_only_test: bool = False,
    ) -> None:
        self.settings = settings or get_settings()
        if mode is None:
            mode = (
                BrokerMode.ALPACA_PAPER
                if self.settings.alpaca_paper
                else BrokerMode.ALPACA_LIVE
            )
        if mode not in (BrokerMode.ALPACA_PAPER, BrokerMode.ALPACA_LIVE):
            raise ValueError(f"Invalid mode for AlpacaBroker: {mode}")

        self._mode = mode
        if not _allow_live_read_only_test:
            self._assert_live_allowed()

        self.db = db
        is_paper = mode == BrokerMode.ALPACA_PAPER
        res_key, res_secret, _, res_url = resolve_broker_credentials(
            "alpaca", is_paper, db, self.settings
        )
        self._api_key = (api_key if api_key is not None else res_key).strip()
        self._api_secret = (api_secret if api_secret is not None else res_secret).strip()

        default_url = _ALPACA_PAPER_URL if is_paper else _ALPACA_LIVE_URL
        chosen_url = (base_url if base_url is not None else res_url) or default_url
        self.base_url = chosen_url.rstrip("/")

        self.price_fetcher = price_fetcher
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0)

    @property
    def mode(self) -> BrokerMode:
        return self._mode

    @property
    def supported_markets(self) -> frozenset[MarketType]:
        return frozenset({MarketType.US_STOCK, MarketType.CRYPTO})

    def _assert_live_allowed(self) -> None:
        if (
            self._mode == BrokerMode.ALPACA_LIVE
            and not self.settings.live_trading_enabled
        ):
            raise PermissionError(
                "Alpaca live trading is disabled. Set LIVE_TRADING_ENABLED=true to enable."
            )

    def _headers(self) -> dict[str, str]:
        if not self._api_key or not self._api_secret:
            raise RuntimeError(
                "Alpaca API credentials (ALPACA_API_KEY / ALPACA_API_SECRET) are not configured."
            )
        return {
            "APCA-API-KEY-ID": self._api_key,
            "APCA-API-SECRET-KEY": self._api_secret,
        }

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def test_connection(self) -> BrokerTestResponse:
        """Check Alpaca REST reachability and account authentication."""
        start = time.perf_counter()
        if not self._api_key or not self._api_secret:
            try:
                resp = await self._client.get(f"{self.base_url}/v2/clock")
                latency = (time.perf_counter() - start) * 1000.0
                reachable = resp.status_code in (200, 401, 403)
                return BrokerTestResponse(
                    provider="alpaca",
                    mode=self._mode,
                    reachable=reachable,
                    authenticated=False,
                    latency_ms=round(latency, 2),
                    balance_summary={},
                    geo_restricted=False,
                    message="Alpaca acessível, mas credenciais não configuradas.",
                )
            except httpx.HTTPError as exc:
                latency = (time.perf_counter() - start) * 1000.0
                return BrokerTestResponse(
                    provider="alpaca",
                    mode=self._mode,
                    reachable=False,
                    authenticated=False,
                    latency_ms=round(latency, 2),
                    balance_summary={},
                    geo_restricted=False,
                    message=f"Falha ao conectar em {self.base_url}: {exc}",
                )

        try:
            resp = await self._client.get(
                f"{self.base_url}/v2/account",
                headers=self._headers(),
            )
            latency = (time.perf_counter() - start) * 1000.0
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="alpaca",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Falha ao conectar na Alpaca: {exc}",
            )

        if resp.status_code in (401, 403):
            return BrokerTestResponse(
                provider="alpaca",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Credenciais Alpaca inválidas ou sem permissão (HTTP {resp.status_code}).",
            )
        if resp.status_code >= 400:
            return BrokerTestResponse(
                provider="alpaca",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Alpaca respondeu HTTP {resp.status_code}.",
            )

        data = resp.json()
        cash = float(data.get("cash") or 0.0)
        equity = float(data.get("equity") or cash)
        buying_power = float(data.get("buying_power") or cash)
        return BrokerTestResponse(
            provider="alpaca",
            mode=self._mode,
            reachable=True,
            authenticated=True,
            latency_ms=round(latency, 2),
            balance_summary={
                "USD": round(cash, 2),
                "EQUITY": round(equity, 2),
                "BUYING_POWER": round(buying_power, 2),
            },
            geo_restricted=False,
            message="Alpaca conectada e autenticada com sucesso.",
        )

    async def execute_order(
        self,
        symbol: str,
        market: MarketType,
        side: OrderSide,
        quantity: Optional[float] = None,
        notional_usd: Optional[float] = None,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None,
        trailing_stop_pct: Optional[float] = None,
        signal_id: Optional[str] = None,
        is_manual: bool = False,
        reasoning: str = "",
    ) -> tuple[TradeRecord, Optional[Position]]:
        self._assert_live_allowed()
        mkt = market if isinstance(market, MarketType) else MarketType(market)
        if mkt not in self.supported_markets:
            raise ValueError("AlpacaBroker only supports US stock and crypto market orders.")
        order_side = side if isinstance(side, OrderSide) else OrderSide(side)
        norm_symbol = normalize_symbol(symbol, mkt)
        order_symbol = (
            _to_alpaca_crypto_symbol(norm_symbol)
            if mkt == MarketType.CRYPTO
            else norm_symbol
        )
        time_in_force = "gtc" if mkt == MarketType.CRYPTO else "day"

        if quantity is None and notional_usd is None:
            raise ValueError("Either 'quantity' or 'notional_usd' must be provided.")

        payload: dict[str, Any] = {
            "symbol": order_symbol,
            "side": order_side.value,
            "type": "market",
            "time_in_force": time_in_force,
        }
        if quantity is not None:
            payload["qty"] = str(quantity)
        else:
            payload["notional"] = f"{float(notional_usd):.2f}"

        resp = await self._client.post(
            f"{self.base_url}/v2/orders",
            headers=self._headers(),
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()

        filled_qty = float(data.get("filled_qty") or quantity or 0.0)
        filled_price_raw = data.get("filled_avg_price")
        if filled_price_raw:
            exec_price = float(filled_price_raw)
        elif self.price_fetcher is not None:
            exec_price = (await self.price_fetcher.get_quote(norm_symbol, mkt)).price
        else:
            exec_price = 1.0

        if filled_qty <= 0 and notional_usd is not None and exec_price > 0:
            filled_qty = float(notional_usd) / exec_price

        notional = filled_qty * exec_price
        now = utc_now()
        trade, position = build_trade_and_position(
            trade_id=f"trd_{uuid4().hex[:16]}",
            symbol=norm_symbol,
            market=mkt,
            side=order_side,
            quantity=filled_qty,
            price=exec_price,
            notional=notional,
            fee=0.0,
            broker=self._mode,
            order_id=str(data.get("id") or ""),
            signal_id=signal_id,
            is_manual=is_manual,
            reasoning=reasoning,
            now=now,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )
        persisted_pos = persist_exchange_fill(
            self.db,
            trade,
            position,
            stop_loss=stop_loss,
            take_profit=take_profit,
            trailing_stop_pct=trailing_stop_pct,
        )
        return trade, persisted_pos if persisted_pos is not None else position

    async def close_position(
        self,
        symbol: str,
        market: Optional[MarketType] = None,
        reason: str = "Close position",
    ) -> Optional[TradeRecord]:
        self._assert_live_allowed()
        inferred_mkt = market or (
            MarketType.CRYPTO if "/" in symbol or "-" in symbol else MarketType.US_STOCK
        )
        norm_symbol = normalize_symbol(symbol, inferred_mkt)
        api_symbol = (
            _to_alpaca_crypto_symbol(norm_symbol).replace("/", "")
            if inferred_mkt == MarketType.CRYPTO
            else norm_symbol
        )
        resp = await self._client.delete(
            f"{self.base_url}/v2/positions/{api_symbol}",
            headers=self._headers(),
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        data = resp.json()
        qty = abs(float(data.get("filled_qty") or data.get("qty") or 1.0))
        price = float(data.get("filled_avg_price") or 1.0)
        trade = TradeRecord(
            id=f"trd_{uuid4().hex[:16]}",
            symbol=norm_symbol,
            market=inferred_mkt,
            side=OrderSide.SELL,
            quantity=qty,
            price=price,
            notional=qty * price,
            fee=0.0,
            slippage=0.0,
            realized_pnl=None,
            broker=self._mode,
            order_id=str(data.get("id") or ""),
            is_manual=True,
            reasoning=reason,
            executed_at=utc_now(),
        )
        persist_exchange_fill(self.db, trade, None)
        return trade

    async def get_positions(
        self, market: Optional[MarketType] = None
    ) -> list[Position]:
        self._assert_live_allowed()
        resp = await self._client.get(
            f"{self.base_url}/v2/positions",
            headers=self._headers(),
        )
        resp.raise_for_status()
        now = utc_now()
        positions: list[Position] = []
        for row in resp.json():
            raw_sym = str(row["symbol"]).upper()
            asset_class = str(row.get("asset_class") or "").lower()
            is_crypto = asset_class == "crypto" or "/" in raw_sym or (
                raw_sym.endswith(("USD", "USDT")) and len(raw_sym) > 5
            )
            pos_mkt = MarketType.CRYPTO if is_crypto else MarketType.US_STOCK
            if market is not None and pos_mkt != market:
                continue

            qty = abs(float(row["qty"]))
            avg_entry = float(row["avg_entry_price"])
            cur_price = float(row["current_price"])
            mv = abs(float(row["market_value"]))
            cb = abs(float(row.get("cost_basis") or qty * avg_entry))
            upnl = float(row.get("unrealized_pl") or (mv - cb))
            upnl_pct = float(row.get("unrealized_plpc") or 0.0) * 100.0
            pos = Position(
                symbol=normalize_symbol(raw_sym, pos_mkt),
                market=pos_mkt,
                side=OrderSide.BUY,
                quantity=qty,
                avg_entry_price=avg_entry,
                current_price=cur_price,
                market_value=mv,
                cost_basis=cb,
                unrealized_pnl=upnl,
                unrealized_pnl_pct=upnl_pct,
                broker=self._mode,
                opened_at=now,
                updated_at=now,
            )
            positions.append(enrich_position_from_db(self.db, pos))
        return positions

    async def get_account_summary(self) -> dict[str, Any]:
        self._assert_live_allowed()
        resp = await self._client.get(
            f"{self.base_url}/v2/account",
            headers=self._headers(),
        )
        resp.raise_for_status()
        data = resp.json()
        cash = float(data.get("cash") or 0.0)
        equity = float(data.get("equity") or cash)
        last_equity = float(data.get("last_equity") or equity)
        long_mv = float(data.get("long_market_value") or 0.0)
        daily_pnl = equity - last_equity
        daily_pnl_pct = (daily_pnl / last_equity) * 100.0 if last_equity > 0 else 0.0
        return {
            "broker": self._mode.value,
            "initial_capital": last_equity,
            "cash_balance": cash,
            "positions_value": long_mv,
            "total_equity": equity,
            "realized_pnl": 0.0,
            "unrealized_pnl": 0.0,
            "total_pnl": daily_pnl,
            "total_pnl_pct": daily_pnl_pct,
            "daily_pnl": daily_pnl,
            "daily_pnl_pct": daily_pnl_pct,
            "peak_equity": equity,
            "max_drawdown_pct": 0.0,
            "open_positions_count": 0,
            "updated_at": utc_now().isoformat(),
        }
