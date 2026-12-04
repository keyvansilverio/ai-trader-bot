"""Foxbit API v3 Spot broker adapter supporting opt-in Live trading."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any, Optional
from urllib.parse import urlencode, urlsplit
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

_FOXBIT_BASE_URL = "https://api.foxbit.com.br/rest/v3"
_QUOTE_ASSETS = {"BRL", "USDT", "USDC", "USD"}
_GEO_BLOCK_MSG = (
    "Foxbit retornou HTTP 403/451 (restrição geográfica/WAF). "
    "Verifique o IP de origem ou utilize o backend local no Brasil."
)


def to_foxbit_market(norm_symbol: str) -> str:
    """Convert `BTC/USDT` or `BTC/BRL` -> `btcbrl`, `USDT/BRL` -> `usdtbrl`."""
    if "/" not in norm_symbol:
        return f"{norm_symbol.lower()}brl"
    base, quote = norm_symbol.split("/", 1)
    b_low = base.strip().lower()
    q_low = quote.strip().lower()
    if q_low in ("usdt", "usdc", "usd", "brl"):
        return f"{b_low}brl"
    return f"{b_low}{q_low}"


class FoxbitBroker(BrokerAdapter):
    """Foxbit REST v3 adapter with HMAC-SHA256 signing and live safety lock."""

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
        resolved_mode = mode or BrokerMode.FOXBIT_LIVE
        if resolved_mode != BrokerMode.FOXBIT_LIVE:
            raise ValueError(f"Invalid mode for FoxbitBroker: {resolved_mode}")

        self._mode = resolved_mode
        if not _allow_live_read_only_test:
            self._assert_live_allowed()

        self.db = db
        res_key, res_secret, _, res_url = resolve_broker_credentials(
            "foxbit", False, db, self.settings
        )
        self._api_key = (api_key if api_key is not None else res_key).strip()
        self._api_secret = (api_secret if api_secret is not None else res_secret).strip()

        chosen_url = (base_url if base_url is not None else res_url) or _FOXBIT_BASE_URL
        self.base_url = chosen_url.rstrip("/")

        self.price_fetcher = price_fetcher
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0)
        self._time_offset_ms: int = 0

    @property
    def mode(self) -> BrokerMode:
        return self._mode

    @property
    def supported_markets(self) -> frozenset[MarketType]:
        return frozenset({MarketType.CRYPTO})

    def _assert_live_allowed(self) -> None:
        if not self.settings.live_trading_enabled:
            raise PermissionError(
                "Foxbit live trading is disabled. Set LIVE_TRADING_ENABLED=true to enable."
            )

    def _assert_credentials(self) -> None:
        if not self._api_key or not self._api_secret:
            raise RuntimeError(
                "Foxbit API credentials (FOXBIT_API_KEY / FOXBIT_API_SECRET) are not configured."
            )

    def _signed_headers(
        self, method: str, path: str, query_str: str = "", body_str: str = ""
    ) -> dict[str, str]:
        ts = str(int(time.time() * 1000) + self._time_offset_ms)
        base_path = urlsplit(self.base_url).path.rstrip("/")
        full_path = f"{base_path}{path}"
        if query_str:
            full_path = f"{full_path}?{query_str}"
        prehash = f"{ts}{method.upper()}{full_path}{body_str}"
        signature = hmac.new(
            self._api_secret.encode("utf-8"),
            prehash.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return {
            "X-FB-ACCESS-KEY": self._api_key,
            "X-FB-ACCESS-TIMESTAMP": ts,
            "X-FB-ACCESS-SIGNATURE": signature,
            "Content-Type": "application/json",
        }

    async def _signed_request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        self._assert_live_allowed()
        self._assert_credentials()
        method_upper = method.upper()
        if method_upper == "GET":
            qs = urlencode(params) if params else ""
            headers = self._signed_headers("GET", path, qs, "")
            url = f"{self.base_url}{path}?{qs}" if qs else f"{self.base_url}{path}"
            resp = await self._client.get(url, headers=headers)
        else:
            body_str = json.dumps(json_body or {}, separators=(",", ":"))
            headers = self._signed_headers(method_upper, path, "", body_str)
            resp = await self._client.post(
                f"{self.base_url}{path}",
                headers=headers,
                content=body_str,
            )

        if resp.status_code in (403, 451):
            raise RuntimeError(_GEO_BLOCK_MSG)
        resp.raise_for_status()
        return resp.json()

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def test_connection(self) -> BrokerTestResponse:
        """Ping Foxbit `/system/time` and verify `/me/accounts` balances if configured."""
        start = time.perf_counter()
        try:
            resp = await self._client.get(f"{self.base_url}/system/time")
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="foxbit",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Falha ao conectar na Foxbit: {exc}",
            )

        if resp.status_code in (403, 451):
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="foxbit",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=True,
                message=_GEO_BLOCK_MSG,
            )

        if resp.status_code >= 400:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="foxbit",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Foxbit respondeu HTTP {resp.status_code}.",
            )

        if not self._api_key or not self._api_secret:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="foxbit",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message="Foxbit acessível, mas credenciais (API Key / Secret) não configuradas.",
            )

        headers = self._signed_headers("GET", "/me/accounts", "", "")
        try:
            acc_resp = await self._client.get(
                f"{self.base_url}/me/accounts",
                headers=headers,
            )
            latency = (time.perf_counter() - start) * 1000.0
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="foxbit",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Erro ao autenticar na Foxbit: {exc}",
            )

        if acc_resp.status_code in (403, 451):
            return BrokerTestResponse(
                provider="foxbit",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=True,
                message=_GEO_BLOCK_MSG,
            )

        if acc_resp.status_code >= 400:
            return BrokerTestResponse(
                provider="foxbit",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Falha de autenticação Foxbit (HTTP {acc_resp.status_code}).",
            )

        data = acc_resp.json()
        rows = data.get("data") if isinstance(data, dict) else data
        balance_summary: dict[str, float] = {}
        for item in rows or []:
            ccy = str(item.get("currency_symbol", "")).upper()
            bal = float(item.get("balance") or item.get("balance_available") or 0.0)
            if ccy and bal > 0:
                balance_summary[ccy] = round(bal, 8)

        return BrokerTestResponse(
            provider="foxbit",
            mode=self._mode,
            reachable=True,
            authenticated=True,
            latency_ms=round(latency, 2),
            balance_summary=balance_summary,
            geo_restricted=False,
            message="Foxbit API v3 conectada e autenticada com sucesso.",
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
        if mkt != MarketType.CRYPTO:
            raise ValueError("FoxbitBroker only supports crypto market orders.")
        order_side = side if isinstance(side, OrderSide) else OrderSide(side)
        norm_symbol = normalize_symbol(symbol, mkt)
        fb_market = to_foxbit_market(norm_symbol)

        if quantity is None and notional_usd is None:
            raise ValueError("Either 'quantity' or 'notional_usd' must be provided.")

        exec_price = 1.0
        if self.price_fetcher is not None:
            try:
                exec_price = (await self.price_fetcher.get_quote(norm_symbol, mkt)).price
            except Exception:
                exec_price = 1.0

        if quantity is not None:
            resolved_qty = float(quantity)
        else:
            assert notional_usd is not None
            if self.price_fetcher is None or exec_price <= 0:
                raise ValueError("quantity is required for Foxbit orders without price_fetcher")
            resolved_qty = float(notional_usd) / exec_price

        body = {
            "side": order_side.value.upper(),
            "type": "MARKET",
            "market_symbol": fb_market,
            "quantity": format_quantity(resolved_qty),
        }
        data = await self._signed_request("POST", "/orders", json_body=body)
        order_id = str(data.get("id") or data.get("sn") or "")
        notional = resolved_qty * exec_price

        trade, position = build_trade_and_position(
            trade_id=f"trd_{uuid4().hex[:16]}",
            symbol=norm_symbol,
            market=MarketType.CRYPTO,
            side=order_side,
            quantity=resolved_qty,
            price=exec_price,
            notional=notional,
            fee=0.0,
            broker=self._mode,
            order_id=order_id,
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
        data = await self._signed_request("GET", "/me/accounts")
        rows = data.get("data") if isinstance(data, dict) else data
        now = utc_now()
        positions: list[Position] = []
        for item in rows or []:
            asset = str(item.get("currency_symbol", "")).upper()
            qty = float(item.get("balance") or item.get("balance_available") or 0.0)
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
        data = await self._signed_request("GET", "/me/accounts")
        rows = data.get("data") if isinstance(data, dict) else data
        cash_balance = 0.0
        for item in rows or []:
            if str(item.get("currency_symbol", "")).upper() in _QUOTE_ASSETS:
                cash_balance += float(item.get("balance") or item.get("balance_available") or 0.0)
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
