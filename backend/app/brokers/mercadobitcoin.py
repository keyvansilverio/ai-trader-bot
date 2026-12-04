"""Mercado Bitcoin API v4 Spot broker adapter supporting opt-in Live trading."""

from __future__ import annotations

import time
from typing import Any, Optional
from uuid import uuid4

import httpx

from app.brokers.base import BrokerAdapter
from app.brokers.helpers import (
    build_trade_and_position,
    enrich_position_from_db,
    format_quantity,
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

_MB_BASE_URL = "https://api.mercadobitcoin.net/api/v4"
_QUOTE_ASSETS = {"BRL", "USDT", "USDC", "USD"}
_GEO_BLOCK_MSG = (
    "Mercado Bitcoin retornou HTTP 403/451 (WAF / restrição regional). "
    "Verifique se o IP de origem é aceito ou configure um backend local no Brasil."
)


def to_mb_symbol(norm_symbol: str) -> str:
    """Convert `BTC/USDT` or `BTC/BRL` -> `BTC-BRL` for Mercado Bitcoin API v4."""
    if "/" not in norm_symbol:
        return f"{norm_symbol.upper()}-BRL"
    base, quote = norm_symbol.split("/", 1)
    target_quote = "BRL" if quote.upper() in ("USDT", "USDC", "USD", "BRL") else quote.upper()
    return f"{base.upper()}-{target_quote}"


class MercadoBitcoinBroker(BrokerAdapter):
    """Mercado Bitcoin API v4 adapter with Bearer token auth and live safety lock."""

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
        resolved_mode = mode or BrokerMode.MERCADOBITCOIN_LIVE
        if resolved_mode != BrokerMode.MERCADOBITCOIN_LIVE:
            raise ValueError(f"Invalid mode for MercadoBitcoinBroker: {resolved_mode}")

        self._mode = resolved_mode
        if not _allow_live_read_only_test:
            self._assert_live_allowed()

        self.db = db
        res_login, res_password, _, res_url = resolve_broker_credentials(
            "mercadobitcoin", False, db, self.settings
        )
        self._api_login = (api_key if api_key is not None else res_login).strip()
        self._api_password = (api_secret if api_secret is not None else res_password).strip()

        chosen_url = (base_url if base_url is not None else res_url) or _MB_BASE_URL
        self.base_url = chosen_url.rstrip("/")

        self.price_fetcher = price_fetcher
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0)
        self._access_token: Optional[str] = None
        self._token_expires_at: float = 0.0
        self._account_id: Optional[str] = None

    @property
    def mode(self) -> BrokerMode:
        return self._mode

    @property
    def supported_markets(self) -> frozenset[MarketType]:
        return frozenset({MarketType.CRYPTO})

    def _assert_live_allowed(self) -> None:
        if not self.settings.live_trading_enabled:
            raise PermissionError(
                "Mercado Bitcoin live trading is disabled. Set LIVE_TRADING_ENABLED=true to enable."
            )

    def _assert_credentials(self) -> None:
        if not self._api_login or not self._api_password:
            raise RuntimeError(
                "Mercado Bitcoin API credentials (MERCADOBITCOIN_API_LOGIN / PASSWORD) are not configured."
            )

    async def _authorize(self) -> str:
        """Obtain or reuse a Bearer access token via `POST /authorize`."""
        now = time.monotonic()
        if self._access_token and now < self._token_expires_at:
            return self._access_token

        resp = await self._client.post(
            f"{self.base_url}/authorize",
            json={"login": self._api_login, "password": self._api_password},
        )
        if resp.status_code in (403, 451):
            raise RuntimeError(_GEO_BLOCK_MSG)
        resp.raise_for_status()
        data = resp.json()
        token = str(data.get("access_token") or "")
        if not token:
            raise RuntimeError("Mercado Bitcoin /authorize did not return access_token.")
        self._access_token = token
        exp_raw = data.get("expiration")
        ttl = 300.0
        if exp_raw:
            exp_val = float(exp_raw)
            if exp_val > time.time():
                ttl = max(30.0, exp_val - time.time() - 30.0)
        self._token_expires_at = now + ttl
        return token

    async def _get_account_id(self, token: str) -> str:
        if self._account_id:
            return self._account_id
        resp = await self._client.get(
            f"{self.base_url}/accounts",
            headers={"Authorization": f"Bearer {token}"},
        )
        if resp.status_code in (403, 451):
            raise RuntimeError(_GEO_BLOCK_MSG)
        resp.raise_for_status()
        accounts = resp.json()
        if not isinstance(accounts, list) or not accounts:
            raise RuntimeError("Mercado Bitcoin /accounts returned no accounts.")
        self._account_id = str(accounts[0]["id"])
        return self._account_id

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def test_connection(self) -> BrokerTestResponse:
        """Check Mercado Bitcoin API v4 reachability, WAF/geo status, and balance auth."""
        start = time.perf_counter()
        try:
            pub_resp = await self._client.get(f"{self.base_url}/symbols")
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="mercadobitcoin",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Falha ao conectar no Mercado Bitcoin: {exc}",
            )

        if pub_resp.status_code in (403, 451):
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="mercadobitcoin",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=True,
                message=_GEO_BLOCK_MSG,
            )

        if pub_resp.status_code >= 400:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="mercadobitcoin",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Mercado Bitcoin respondeu HTTP {pub_resp.status_code}.",
            )

        if not self._api_login or not self._api_password:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="mercadobitcoin",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message="Mercado Bitcoin acessível, mas Login/Password API v4 não configurados.",
            )

        try:
            token = await self._authorize()
            account_id = await self._get_account_id(token)
            bal_resp = await self._client.get(
                f"{self.base_url}/accounts/{account_id}/balances",
                headers={"Authorization": f"Bearer {token}"},
            )
            latency = (time.perf_counter() - start) * 1000.0
        except httpx.HTTPStatusError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            code = exc.response.status_code
            geo = code in (403, 451)
            return BrokerTestResponse(
                provider="mercadobitcoin",
                mode=self._mode,
                reachable=not geo,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=geo,
                message=_GEO_BLOCK_MSG if geo else f"Falha de autenticação Mercado Bitcoin (HTTP {code}).",
            )
        except Exception as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="mercadobitcoin",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Erro ao autenticar no Mercado Bitcoin: {exc}",
            )

        if bal_resp.status_code in (403, 451):
            return BrokerTestResponse(
                provider="mercadobitcoin",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=True,
                message=_GEO_BLOCK_MSG,
            )

        bal_resp.raise_for_status()
        balance_summary: dict[str, float] = {}
        for item in bal_resp.json():
            sym = str(item.get("symbol", "")).upper()
            total = float(item.get("total") or item.get("available") or 0.0)
            if sym and total > 0:
                balance_summary[sym] = round(total, 8)

        return BrokerTestResponse(
            provider="mercadobitcoin",
            mode=self._mode,
            reachable=True,
            authenticated=True,
            latency_ms=round(latency, 2),
            balance_summary=balance_summary,
            geo_restricted=False,
            message="Mercado Bitcoin API v4 conectado e autenticado com sucesso.",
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
        self._assert_credentials()
        mkt = market if isinstance(market, MarketType) else MarketType(market)
        if mkt != MarketType.CRYPTO:
            raise ValueError("MercadoBitcoinBroker only supports crypto market orders.")
        order_side = side if isinstance(side, OrderSide) else OrderSide(side)
        norm_symbol = normalize_symbol(symbol, mkt)
        mb_symbol = to_mb_symbol(norm_symbol)

        if quantity is None and notional_usd is None:
            raise ValueError("Either 'quantity' or 'notional_usd' must be provided.")

        exec_price = 1.0
        if self.price_fetcher is not None:
            try:
                exec_price = (await self.price_fetcher.get_quote(norm_symbol, mkt)).price
            except Exception:
                exec_price = 1.0

        body: dict[str, Any] = {
            "type": "market",
            "side": order_side.value,
        }
        if quantity is not None:
            body["qty"] = format_quantity(float(quantity))
            resolved_qty = float(quantity)
        elif order_side == OrderSide.BUY:
            assert notional_usd is not None
            body["cost"] = f"{float(notional_usd):.2f}"
            resolved_qty = float(notional_usd) / exec_price if exec_price > 0 else 0.0
        else:
            assert notional_usd is not None
            if self.price_fetcher is None:
                raise ValueError("quantity is required for Mercado Bitcoin SELL without price_fetcher")
            resolved_qty = float(notional_usd) / exec_price
            body["qty"] = format_quantity(resolved_qty)

        token = await self._authorize()
        account_id = await self._get_account_id(token)
        resp = await self._client.post(
            f"{self.base_url}/accounts/{account_id}/{mb_symbol}/orders",
            headers={"Authorization": f"Bearer {token}"},
            json=body,
        )
        if resp.status_code in (403, 451):
            raise RuntimeError(_GEO_BLOCK_MSG)
        resp.raise_for_status()
        data = resp.json()

        filled_qty = float(data.get("filled_qty") or resolved_qty or 0.0)
        avg_price = float(data.get("avg_price") or exec_price or 1.0)
        notional = filled_qty * avg_price if filled_qty > 0 else float(notional_usd or 0.0)

        trade, position = build_trade_and_position(
            trade_id=f"trd_{uuid4().hex[:16]}",
            symbol=norm_symbol,
            market=MarketType.CRYPTO,
            side=order_side,
            quantity=filled_qty,
            price=avg_price,
            notional=notional,
            fee=0.0,
            broker=self._mode,
            order_id=str(data.get("orderId") or data.get("id") or ""),
            signal_id=signal_id,
            is_manual=is_manual,
            reasoning=reasoning,
            now=utc_now(),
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
        return trade, persisted_pos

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
        self._assert_live_allowed()
        self._assert_credentials()
        token = await self._authorize()
        account_id = await self._get_account_id(token)
        resp = await self._client.get(
            f"{self.base_url}/accounts/{account_id}/balances",
            headers={"Authorization": f"Bearer {token}"},
        )
        if resp.status_code in (403, 451):
            raise RuntimeError(_GEO_BLOCK_MSG)
        resp.raise_for_status()

        now = utc_now()
        positions: list[Position] = []
        for item in resp.json():
            asset = str(item.get("symbol", "")).upper()
            qty = float(item.get("total") or item.get("available") or 0.0)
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
            pos = Position(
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
            positions.append(enrich_position_from_db(self.db, pos))
        return positions

    async def get_account_summary(self) -> dict[str, Any]:
        self._assert_live_allowed()
        self._assert_credentials()
        token = await self._authorize()
        account_id = await self._get_account_id(token)
        resp = await self._client.get(
            f"{self.base_url}/accounts/{account_id}/balances",
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        cash_balance = 0.0
        for item in resp.json():
            if str(item.get("symbol", "")).upper() in _QUOTE_ASSETS:
                cash_balance += float(item.get("total") or item.get("available") or 0.0)
        positions = await self.get_positions(MarketType.CRYPTO)
        positions_value = sum(p.market_value for p in positions)
        unrealized_pnl = sum(p.unrealized_pnl for p in positions)
        total_equity = cash_balance + positions_value
        return {
            "broker": self._mode.value,
            "initial_capital": total_equity,
            "cash_balance": cash_balance,
            "positions_value": positions_value,
            "total_equity": total_equity,
            "realized_pnl": 0.0,
            "unrealized_pnl": unrealized_pnl,
            "total_pnl": unrealized_pnl,
            "total_pnl_pct": 0.0,
            "daily_pnl": unrealized_pnl,
            "daily_pnl_pct": 0.0,
            "peak_equity": total_equity,
            "max_drawdown_pct": 0.0,
            "open_positions_count": len(positions),
            "updated_at": utc_now().isoformat(),
        }
