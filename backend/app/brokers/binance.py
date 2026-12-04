"""Binance Spot broker adapter supporting Testnet, Custom Base URL (Binance.US), and Live trading."""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any, Optional
from urllib.parse import urlencode
from uuid import uuid4

import httpx

from app.brokers.base import BrokerAdapter
from app.brokers.helpers import (
    build_trade_and_position,
    enrich_position_from_db,
    format_quantity,
    persist_exchange_fill,
    resolve_broker_credentials,
    round_step_down,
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

_BINANCE_TESTNET_URL = "https://testnet.binance.vision"
_BINANCE_LIVE_URL = "https://api.binance.com"
_QUOTE_ASSETS = {"USDT", "USDC", "BUSD", "FDUSD", "USD"}
_GEO_BLOCK_MSG = (
    "Binance retornou HTTP 451/403 (restrição geográfica): IPs dos EUA (ex.: OCI US-East) "
    "são bloqueados pela Binance Global. Use o backend local no Brasil, configure "
    "https://api.binance.us na URL base ou utilize OKX/Kraken/Mercado Bitcoin/Foxbit."
)


class BinanceBroker(BrokerAdapter):
    """Binance REST API adapter with time sync, LOT_SIZE rounding, and live safety lock."""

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
                BrokerMode.BINANCE_TESTNET
                if self.settings.binance_testnet
                else BrokerMode.BINANCE_LIVE
            )
        if mode not in (BrokerMode.BINANCE_TESTNET, BrokerMode.BINANCE_LIVE):
            raise ValueError(f"Invalid mode for BinanceBroker: {mode}")

        self._mode = mode
        if not _allow_live_read_only_test:
            self._assert_live_allowed()

        self.db = db
        is_testnet = mode == BrokerMode.BINANCE_TESTNET
        res_key, res_secret, _, res_url = resolve_broker_credentials(
            "binance", is_testnet, db, self.settings
        )
        self._api_key = (api_key if api_key is not None else res_key).strip()
        self._api_secret = (api_secret if api_secret is not None else res_secret).strip()

        default_url = _BINANCE_TESTNET_URL if is_testnet else _BINANCE_LIVE_URL
        chosen_url = (base_url if base_url is not None else res_url) or default_url
        self.base_url = chosen_url.rstrip("/")

        self.price_fetcher = price_fetcher
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0)
        self._time_offset_ms: int = 0
        self._time_synced: bool = False
        self._exchange_info_cache: dict[str, dict[str, float]] = {}

    @property
    def mode(self) -> BrokerMode:
        return self._mode

    @property
    def supported_markets(self) -> frozenset[MarketType]:
        return frozenset({MarketType.CRYPTO})

    def _assert_live_allowed(self) -> None:
        if (
            self._mode == BrokerMode.BINANCE_LIVE
            and not self.settings.live_trading_enabled
        ):
            raise PermissionError(
                "Binance live trading is disabled. Set LIVE_TRADING_ENABLED=true to enable."
            )

    def _assert_credentials(self) -> None:
        if not self._api_key or not self._api_secret:
            raise RuntimeError(
                "Binance API credentials (BINANCE_API_KEY / BINANCE_API_SECRET) are not configured."
            )

    async def sync_time(self) -> int:
        """Synchronize local clock offset against Binance `/api/v3/time`."""
        resp = await self._client.get(f"{self.base_url}/api/v3/time")
        if resp.status_code in (403, 451):
            raise RuntimeError(_GEO_BLOCK_MSG)
        resp.raise_for_status()
        data = resp.json()
        server_time = int(data["serverTime"])
        local_time = int(time.time() * 1000)
        self._time_offset_ms = server_time - local_time
        self._time_synced = True
        return self._time_offset_ms

    async def _get_symbol_filters(self, exchange_symbol: str) -> dict[str, float]:
        """Fetch and cache LOT_SIZE and MIN_NOTIONAL/NOTIONAL filters from `/api/v3/exchangeInfo`."""
        cached = self._exchange_info_cache.get(exchange_symbol)
        if cached is not None:
            return cached

        resp = await self._client.get(
            f"{self.base_url}/api/v3/exchangeInfo",
            params={"symbol": exchange_symbol},
        )
        if resp.status_code in (403, 451):
            raise RuntimeError(_GEO_BLOCK_MSG)
        if resp.status_code == 404:
            return {}
        resp.raise_for_status()
        data = resp.json()
        symbols = data.get("symbols") or []
        filters_out: dict[str, float] = {}
        for sym_info in symbols:
            if str(sym_info.get("symbol", "")).upper() != exchange_symbol:
                continue
            for flt in sym_info.get("filters") or []:
                ftype = flt.get("filterType")
                if ftype == "LOT_SIZE":
                    filters_out["step_size"] = float(flt.get("stepSize") or 0.0)
                    filters_out["min_qty"] = float(flt.get("minQty") or 0.0)
                    filters_out["max_qty"] = float(flt.get("maxQty") or 0.0)
                elif ftype in ("MIN_NOTIONAL", "NOTIONAL"):
                    min_notional = float(flt.get("minNotional") or 0.0)
                    filters_out["min_notional"] = max(
                        filters_out.get("min_notional", 0.0), min_notional
                    )
        if filters_out:
            self._exchange_info_cache[exchange_symbol] = filters_out
        return filters_out

    def _sign_params(self, params: dict[str, Any]) -> str:
        signed = dict(params)
        signed.setdefault("recvWindow", 10000)
        signed.setdefault("timestamp", int(time.time() * 1000) + self._time_offset_ms)
        query = urlencode(signed)
        signature = hmac.new(
            self._api_secret.encode("utf-8"),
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
        if not self._time_synced:
            try:
                await self.sync_time()
            except httpx.HTTPError:
                pass

        for attempt in range(2):
            query = self._sign_params(params or {})
            url = f"{self.base_url}{path}?{query}"
            resp = await self._client.request(
                method,
                url,
                headers={"X-MBX-APIKEY": self._api_key},
            )
            if resp.status_code in (403, 451):
                raise RuntimeError(_GEO_BLOCK_MSG)
            if resp.status_code == 400 and attempt == 0:
                try:
                    err_body = resp.json()
                    if err_body.get("code") == -1021:
                        await self.sync_time()
                        continue
                except Exception:
                    pass
            resp.raise_for_status()
            return resp.json()
        raise RuntimeError("Binance signed request failed after timestamp resync")

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def test_connection(self) -> BrokerTestResponse:
        """Ping Binance `/api/v3/time`, detect HTTP 451/403 geo-restrictions, and check balances."""
        start = time.perf_counter()
        try:
            resp = await self._client.get(f"{self.base_url}/api/v3/time")
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="binance",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Falha ao conectar em {self.base_url}: {exc}",
            )

        if resp.status_code in (403, 451):
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="binance",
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
                provider="binance",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Binance respondeu HTTP {resp.status_code}.",
            )

        try:
            server_time = int(resp.json()["serverTime"])
            self._time_offset_ms = server_time - int(time.time() * 1000)
            self._time_synced = True
        except Exception:
            pass

        if not self._api_key or not self._api_secret:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="binance",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message="Binance acessível, mas credenciais não configuradas.",
            )

        query = self._sign_params({})
        try:
            acc_resp = await self._client.get(
                f"{self.base_url}/api/v3/account?{query}",
                headers={"X-MBX-APIKEY": self._api_key},
            )
            latency = (time.perf_counter() - start) * 1000.0
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="binance",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Erro ao autenticar na Binance: {exc}",
            )

        if acc_resp.status_code in (403, 451):
            return BrokerTestResponse(
                provider="binance",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=True,
                message=_GEO_BLOCK_MSG,
            )

        if acc_resp.status_code >= 400:
            detail = acc_resp.text[:200]
            return BrokerTestResponse(
                provider="binance",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Falha de autenticação Binance (HTTP {acc_resp.status_code}): {detail}",
            )

        account = acc_resp.json()
        balance_summary: dict[str, float] = {}
        for bal in account.get("balances") or []:
            asset = str(bal.get("asset", "")).upper()
            total = float(bal.get("free") or 0.0) + float(bal.get("locked") or 0.0)
            if total > 0 and asset:
                balance_summary[asset] = round(total, 8)

        return BrokerTestResponse(
            provider="binance",
            mode=self._mode,
            reachable=True,
            authenticated=True,
            latency_ms=round(latency, 2),
            balance_summary=balance_summary,
            geo_restricted=False,
            message="Binance conectada e autenticada com sucesso.",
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
            raise ValueError("BinanceBroker only supports crypto market orders.")
        order_side = side if isinstance(side, OrderSide) else OrderSide(side)
        norm_symbol = normalize_symbol(symbol, mkt)
        exchange_symbol = norm_symbol.replace("/", "")

        if quantity is None and notional_usd is None:
            raise ValueError("Either 'quantity' or 'notional_usd' must be provided.")

        filters = await self._get_symbol_filters(exchange_symbol)
        step_size = float(filters.get("step_size") or 0.0)
        min_qty = float(filters.get("min_qty") or 0.0)
        min_notional = float(filters.get("min_notional") or 0.0)

        params: dict[str, Any] = {
            "symbol": exchange_symbol,
            "side": order_side.value.upper(),
            "type": "MARKET",
        }
        if quantity is not None:
            rounded_qty, qty_str = (
                round_step_down(float(quantity), step_size)
                if step_size > 0
                else (float(quantity), format_quantity(float(quantity)))
            )
            if rounded_qty <= 0 or (min_qty > 0 and rounded_qty < min_qty):
                raise ValueError(
                    f"Order quantity {rounded_qty} is below Binance minQty {min_qty} for {norm_symbol}"
                )
            if min_notional > 0 and self.price_fetcher is not None:
                quote = await self.price_fetcher.get_quote(norm_symbol, mkt)
                if rounded_qty * quote.price < min_notional:
                    raise ValueError(
                        f"Order notional {rounded_qty * quote.price:.2f} is below "
                        f"Binance minNotional {min_notional} for {norm_symbol}"
                    )
            params["quantity"] = qty_str
        elif order_side == OrderSide.BUY:
            assert notional_usd is not None
            if min_notional > 0 and float(notional_usd) < min_notional:
                raise ValueError(
                    f"Order notional {float(notional_usd):.2f} is below "
                    f"Binance minNotional {min_notional} for {norm_symbol}"
                )
            params["quoteOrderQty"] = f"{float(notional_usd):.2f}"
        else:
            assert notional_usd is not None
            if min_notional > 0 and float(notional_usd) < min_notional:
                raise ValueError(
                    f"Order notional {float(notional_usd):.2f} is below "
                    f"Binance minNotional {min_notional} for {norm_symbol}"
                )
            if self.price_fetcher is None:
                raise ValueError("quantity is required for Binance SELL without price_fetcher")
            quote = await self.price_fetcher.get_quote(norm_symbol, mkt)
            calc_qty = float(notional_usd) / quote.price
            rounded_qty, qty_str = (
                round_step_down(calc_qty, step_size)
                if step_size > 0
                else (calc_qty, format_quantity(calc_qty))
            )
            if rounded_qty <= 0 or (min_qty > 0 and rounded_qty < min_qty):
                raise ValueError(
                    f"Order quantity {rounded_qty} is below Binance minQty {min_qty} for {norm_symbol}"
                )
            params["quantity"] = qty_str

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
        trade, position = build_trade_and_position(
            trade_id=f"trd_{uuid4().hex[:16]}",
            symbol=norm_symbol,
            market=MarketType.CRYPTO,
            side=order_side,
            quantity=executed_qty,
            price=avg_price,
            notional=cum_quote if cum_quote > 0 else executed_qty * avg_price,
            fee=fee,
            broker=self._mode,
            order_id=str(data.get("orderId") or ""),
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
        account = await self._signed_request("GET", "/api/v3/account")
        balances = account.get("balances") or []
        cash_balance = 0.0
        for bal in balances:
            if str(bal.get("asset", "")).upper() in ("USDT", "USDC", "USD"):
                cash_balance += float(bal.get("free") or 0.0) + float(
                    bal.get("locked") or 0.0
                )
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
