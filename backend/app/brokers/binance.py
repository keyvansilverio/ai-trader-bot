"""Binance Spot broker adapter supporting Testnet and opt-in Live trading."""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any, Optional
from urllib.parse import urlencode
from uuid import uuid4

import httpx

from app.brokers.base import BrokerAdapter
from app.core.config import Settings, get_settings
from app.db.database import normalize_symbol
from app.market.price_fetcher import PriceFetcher
from app.models import (
    BrokerMode,
    MarketType,
    OrderSide,
    Position,
    TradeRecord,
    utc_now,
)

_BINANCE_TESTNET_URL = "https://testnet.binance.vision"
_BINANCE_LIVE_URL = "https://api.binance.com"
_QUOTE_ASSETS = {"USDT", "USDC", "BUSD", "FDUSD", "USD"}


class BinanceBroker(BrokerAdapter):
    """Binance REST API adapter with HMAC-SHA256 signing and live safety lock."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        mode: Optional[BrokerMode] = None,
        price_fetcher: Optional[PriceFetcher] = None,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.settings = settings or get_settings()
        if mode is None:
            mode = (
                BrokerMode.BINANCE_TESTNET
                if self.settings.binance_testnet
                else BrokerMode.BINANCE_LIVE
            )
        if mode not in (BrokerMode.BINANCE_TESTNET, BrokerMode.BINANCE_LIVE):
            raise ValueError(f"Invalid mode for BinanceBroker: {mode}")

        self._mode = mode
        self._assert_live_allowed()
        self.base_url = (
            _BINANCE_TESTNET_URL
            if mode == BrokerMode.BINANCE_TESTNET
            else _BINANCE_LIVE_URL
        )
        self.price_fetcher = price_fetcher
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0)

    @property
    def mode(self) -> BrokerMode:
        return self._mode

    def _assert_live_allowed(self) -> None:
        if (
            self._mode == BrokerMode.BINANCE_LIVE
            and not self.settings.live_trading_enabled
        ):
            raise PermissionError(
                "Binance live trading is disabled. Set LIVE_TRADING_ENABLED=true to enable."
            )

    def _assert_credentials(self) -> None:
        if not self.settings.binance_api_key or not self.settings.binance_api_secret:
            raise RuntimeError(
                "Binance API credentials (BINANCE_API_KEY / BINANCE_API_SECRET) are not configured."
            )

    def _sign_params(self, params: dict[str, Any]) -> str:
        signed = dict(params)
        signed.setdefault("timestamp", int(time.time() * 1000))
        query = urlencode(signed)
        signature = hmac.new(
            self.settings.binance_api_secret.encode("utf-8"),
            query.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return f"{query}&signature={signature}"

    async def _signed_request(
        self,
        method: str,
        path: str,
        params: Optional[dict[str, Any]] = None,
    ) -> Any:
        self._assert_live_allowed()
        self._assert_credentials()
        query = self._sign_params(params or {})
        url = f"{self.base_url}{path}?{query}"
        resp = await self._client.request(
            method,
            url,
            headers={"X-MBX-APIKEY": self.settings.binance_api_key},
        )
        resp.raise_for_status()
        return resp.json()

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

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
        if mkt != MarketType.CRYPTO:
            raise ValueError("BinanceBroker only supports crypto market orders.")
        order_side = side if isinstance(side, OrderSide) else OrderSide(side)
        norm_symbol = normalize_symbol(symbol, mkt)
        exchange_symbol = norm_symbol.replace("/", "")

        if quantity is None and notional_usd is None:
            raise ValueError("Either 'quantity' or 'notional_usd' must be provided.")

        params: dict[str, Any] = {
            "symbol": exchange_symbol,
            "side": order_side.value.upper(),
            "type": "MARKET",
        }
        if quantity is not None:
            params["quantity"] = f"{float(quantity):.8f}".rstrip("0").rstrip(".")
        elif order_side == OrderSide.BUY:
            assert notional_usd is not None
            params["quoteOrderQty"] = f"{float(notional_usd):.2f}"
        else:
            assert notional_usd is not None
            if self.price_fetcher is None:
                raise ValueError("quantity is required for Binance SELL without price_fetcher")
            quote = await self.price_fetcher.get_quote(norm_symbol, mkt)
            calc_qty = float(notional_usd) / quote.price
            params["quantity"] = f"{calc_qty:.8f}".rstrip("0").rstrip(".")

        data = await self._signed_request("POST", "/api/v3/order", params)
        executed_qty = float(data.get("executedQty") or quantity or 0.0)
        cum_quote = float(data.get("cummulativeQuoteQty") or notional_usd or 0.0)
        fills = data.get("fills") or []
        fee = sum(float(f.get("commission") or 0.0) for f in fills)
        if executed_qty > 0 and cum_quote > 0:
            avg_price = cum_quote / executed_qty
        elif fills:
            avg_price = float(fills[0].get("price") or 0.0)
        elif self.price_fetcher is not None:
            avg_price = (await self.price_fetcher.get_quote(norm_symbol, mkt)).price
        else:
            avg_price = 1.0

        now = utc_now()
        trade = TradeRecord(
            id=f"trd_{uuid4().hex[:16]}",
            symbol=norm_symbol,
            market=MarketType.CRYPTO,
            side=order_side,
            quantity=max(executed_qty, 1e-8),
            price=avg_price,
            notional=cum_quote if cum_quote > 0 else executed_qty * avg_price,
            fee=fee,
            slippage=0.0,
            realized_pnl=None,
            broker=self._mode,
            order_id=str(data.get("orderId") or ""),
            signal_id=signal_id,
            is_manual=is_manual,
            reasoning=reasoning,
            executed_at=now,
        )

        position: Optional[Position] = None
        if order_side == OrderSide.BUY and executed_qty > 0:
            position = Position(
                symbol=norm_symbol,
                market=MarketType.CRYPTO,
                side=OrderSide.BUY,
                quantity=executed_qty,
                avg_entry_price=avg_price,
                current_price=avg_price,
                market_value=executed_qty * avg_price,
                cost_basis=executed_qty * avg_price + fee,
                unrealized_pnl=-fee,
                unrealized_pnl_pct=0.0,
                stop_loss=stop_loss,
                take_profit=take_profit,
                broker=self._mode,
                opened_at=now,
                updated_at=now,
            )
        return trade, position

    async def close_position(
        self,
        symbol: str,
        market: Optional[MarketType] = None,
        reason: str = "Close position",
    ) -> Optional[TradeRecord]:
        self._assert_live_allowed()
        norm_symbol = normalize_symbol(symbol, MarketType.CRYPTO)
        positions = await self.get_positions(MarketType.CRYPTO)
        target = next((p for p in positions if p.symbol == norm_symbol), None)
        if target is None:
            return None

        trade, _ = await self.execute_order(
            symbol=target.symbol,
            market=MarketType.CRYPTO,
            side=OrderSide.SELL,
            quantity=target.quantity,
            is_manual=True,
            reasoning=reason,
        )
        return trade

    async def get_positions(
        self, market: Optional[MarketType] = None
    ) -> list[Position]:
        if market is not None and market != MarketType.CRYPTO:
            return []
        account = await self._signed_request("GET", "/api/v3/account")
        balances = account.get("balances") or []
        now = utc_now()
        positions: list[Position] = []
        for bal in balances:
            asset = str(bal.get("asset", "")).upper()
            qty = float(bal.get("free") or 0.0) + float(bal.get("locked") or 0.0)
            if qty <= 0 or asset in _QUOTE_ASSETS:
                continue
            pair = f"{asset}/USDT"
            price = 1.0
            if self.price_fetcher is not None:
                try:
                    price = (await self.price_fetcher.get_quote(pair, MarketType.CRYPTO)).price
                except Exception:
                    continue
            mv = qty * price
            positions.append(
                Position(
                    symbol=pair,
                    market=MarketType.CRYPTO,
                    side=OrderSide.BUY,
                    quantity=qty,
                    avg_entry_price=price,
                    current_price=price,
                    market_value=mv,
                    cost_basis=mv,
                    unrealized_pnl=0.0,
                    unrealized_pnl_pct=0.0,
                    broker=self._mode,
                    opened_at=now,
                    updated_at=now,
                )
            )
        return positions

    async def get_account_summary(self) -> dict[str, Any]:
        account = await self._signed_request("GET", "/api/v3/account")
        balances = account.get("balances") or []
        cash_balance = 0.0
        for bal in balances:
            if str(bal.get("asset", "")).upper() in ("USDT", "USDC"):
                cash_balance += float(bal.get("free") or 0.0) + float(
                    bal.get("locked") or 0.0
                )
        positions = await self.get_positions(MarketType.CRYPTO)
        positions_value = sum(p.market_value for p in positions)
        total_equity = cash_balance + positions_value
        return {
            "broker": self._mode.value,
            "initial_capital": total_equity,
            "cash_balance": cash_balance,
            "positions_value": positions_value,
            "total_equity": total_equity,
            "realized_pnl": 0.0,
            "unrealized_pnl": 0.0,
            "total_pnl": 0.0,
            "total_pnl_pct": 0.0,
            "daily_pnl": 0.0,
            "daily_pnl_pct": 0.0,
            "peak_equity": total_equity,
            "max_drawdown_pct": 0.0,
            "open_positions_count": len(positions),
            "updated_at": utc_now().isoformat(),
        }
