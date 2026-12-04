"""Bybit V5 Unified Spot broker adapter supporting Testnet and opt-in Live trading."""

from __future__ import annotations

import hashlib
import hmac
import json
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

_BYBIT_TESTNET_URL = "https://api-testnet.bybit.com"
_BYBIT_LIVE_URL = "https://api.bybit.com"
_QUOTE_ASSETS = {"USDT", "USDC", "USD"}
_GEO_BLOCK_MSG = (
    "Bybit retornou HTTP 403/451 (restrição geográfica): IPs dos EUA são bloqueados pela Bybit. "
    "Use o backend local no Brasil ou utilize OKX/Kraken/Mercado Bitcoin/Foxbit."
)


class BybitBroker(BrokerAdapter):
    """Bybit V5 REST API adapter with HMAC-SHA256 signing and live safety lock."""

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
                BrokerMode.BYBIT_TESTNET
                if self.settings.bybit_testnet
                else BrokerMode.BYBIT_LIVE
            )
        if mode not in (BrokerMode.BYBIT_TESTNET, BrokerMode.BYBIT_LIVE):
            raise ValueError(f"Invalid mode for BybitBroker: {mode}")

        self._mode = mode
        if not _allow_live_read_only_test:
            self._assert_live_allowed()

        self.db = db
        is_testnet = mode == BrokerMode.BYBIT_TESTNET
        res_key, res_secret, _, res_url = resolve_broker_credentials(
            "bybit", is_testnet, db, self.settings
        )
        self._api_key = (api_key if api_key is not None else res_key).strip()
        self._api_secret = (api_secret if api_secret is not None else res_secret).strip()

        default_url = _BYBIT_TESTNET_URL if is_testnet else _BYBIT_LIVE_URL
        chosen_url = (base_url if base_url is not None else res_url) or default_url
        self.base_url = chosen_url.rstrip("/")

        self.price_fetcher = price_fetcher
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0)
        self._time_offset_ms: int = 0
        self._time_synced: bool = False
        self._instrument_cache: dict[str, dict[str, float]] = {}

    @property
    def mode(self) -> BrokerMode:
        return self._mode

    @property
    def supported_markets(self) -> frozenset[MarketType]:
        return frozenset({MarketType.CRYPTO})

    def _assert_live_allowed(self) -> None:
        if (
            self._mode == BrokerMode.BYBIT_LIVE
            and not self.settings.live_trading_enabled
        ):
            raise PermissionError(
                "Bybit live trading is disabled. Set LIVE_TRADING_ENABLED=true to enable."
            )

    def _assert_credentials(self) -> None:
        if not self._api_key or not self._api_secret:
            raise RuntimeError(
                "Bybit API credentials (BYBIT_API_KEY / BYBIT_API_SECRET) are not configured."
            )

    async def sync_time(self) -> int:
        """Synchronize local clock offset against Bybit `/v5/market/time`."""
        resp = await self._client.get(f"{self.base_url}/v5/market/time")
        if resp.status_code in (403, 451):
            raise RuntimeError(_GEO_BLOCK_MSG)
        resp.raise_for_status()
        data = resp.json()
        result = data.get("result") or {}
        if "timeNano" in result:
            server_ms = int(result["timeNano"]) // 1_000_000
        elif "timeSecond" in result:
            server_ms = int(result["timeSecond"]) * 1000
        else:
            server_ms = int(time.time() * 1000)
        self._time_offset_ms = server_ms - int(time.time() * 1000)
        self._time_synced = True
        return self._time_offset_ms

    async def _get_instrument_filters(self, exchange_symbol: str) -> dict[str, float]:
        cached = self._instrument_cache.get(exchange_symbol)
        if cached is not None:
            return cached
        resp = await self._client.get(
            f"{self.base_url}/v5/market/instruments-info",
            params={"category": "spot", "symbol": exchange_symbol},
        )
        if resp.status_code in (403, 451):
            raise RuntimeError(_GEO_BLOCK_MSG)
        if resp.status_code == 404:
            return {}
        resp.raise_for_status()
        data = resp.json()
        items = (data.get("result") or {}).get("list") or []
        filters: dict[str, float] = {}
        for item in items:
            if str(item.get("symbol", "")).upper() != exchange_symbol:
                continue
            lot = item.get("lotSizeFilter") or {}
            filters["step_size"] = float(lot.get("basePrecision") or 0.0)
            filters["min_qty"] = float(lot.get("minOrderQty") or 0.0)
            filters["min_notional"] = float(lot.get("minOrderAmt") or 0.0)
        if filters:
            self._instrument_cache[exchange_symbol] = filters
        return filters

    def _signed_headers(self, payload_str: str) -> dict[str, str]:
        ts_ms = str(int(time.time() * 1000) + self._time_offset_ms)
        recv_window = "10000"
        prehash = f"{ts_ms}{self._api_key}{recv_window}{payload_str}"
        signature = hmac.new(
            self._api_secret.encode("utf-8"),
            prehash.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return {
            "X-BAPI-API-KEY": self._api_key,
            "X-BAPI-TIMESTAMP": ts_ms,
            "X-BAPI-RECV-WINDOW": recv_window,
            "X-BAPI-SIGN": signature,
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
        if not self._time_synced:
            try:
                await self.sync_time()
            except httpx.HTTPError:
                pass

        method_upper = method.upper()
        if method_upper == "GET":
            query_str = urlencode(params or {})
            headers = self._signed_headers(query_str)
            url = f"{self.base_url}{path}?{query_str}" if query_str else f"{self.base_url}{path}"
            resp = await self._client.get(url, headers=headers)
        else:
            body_str = json.dumps(json_body or {}, separators=(",", ":"))
            headers = self._signed_headers(body_str)
            resp = await self._client.post(
                f"{self.base_url}{path}",
                headers=headers,
                content=body_str,
            )

        if resp.status_code in (403, 451):
            raise RuntimeError(_GEO_BLOCK_MSG)
        resp.raise_for_status()
        data = resp.json()
        if int(data.get("retCode", -1)) != 0:
            raise RuntimeError(
                f"Bybit API error {data.get('retCode')}: {data.get('retMsg', 'Unknown error')}"
            )
        return data

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def test_connection(self) -> BrokerTestResponse:
        """Ping Bybit `/v5/market/time`, detect HTTP 403 geo-blocks, and verify wallet balance."""
        start = time.perf_counter()
        try:
            resp = await self._client.get(f"{self.base_url}/v5/market/time")
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="bybit",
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
                provider="bybit",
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
                provider="bybit",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Bybit respondeu HTTP {resp.status_code}.",
            )

        try:
            result = resp.json().get("result") or {}
            if "timeSecond" in result:
                self._time_offset_ms = int(result["timeSecond"]) * 1000 - int(time.time() * 1000)
                self._time_synced = True
        except Exception:
            pass

        if not self._api_key or not self._api_secret:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="bybit",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message="Bybit acessível, mas credenciais não configuradas.",
            )

        params = {"accountType": "UNIFIED"}
        query_str = urlencode(params)
        try:
            bal_resp = await self._client.get(
                f"{self.base_url}/v5/account/wallet-balance?{query_str}",
                headers=self._signed_headers(query_str),
            )
            latency = (time.perf_counter() - start) * 1000.0
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="bybit",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Erro ao autenticar na Bybit: {exc}",
            )

        if bal_resp.status_code in (403, 451):
            return BrokerTestResponse(
                provider="bybit",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=True,
                message=_GEO_BLOCK_MSG,
            )

        if bal_resp.status_code >= 400:
            return BrokerTestResponse(
                provider="bybit",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Falha de autenticação Bybit (HTTP {bal_resp.status_code}).",
            )

        bal_data = bal_resp.json()
        if int(bal_data.get("retCode", -1)) != 0:
            return BrokerTestResponse(
                provider="bybit",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Bybit recusou autenticação: {bal_data.get('retMsg', 'erro')}",
            )

        balance_summary: dict[str, float] = {}
        acct_list = (bal_data.get("result") or {}).get("list") or []
        if acct_list:
            for coin_row in acct_list[0].get("coin") or []:
                coin = str(coin_row.get("coin", "")).upper()
                bal_val = float(coin_row.get("walletBalance") or coin_row.get("equity") or 0.0)
                if coin and bal_val > 0:
                    balance_summary[coin] = round(bal_val, 8)

        return BrokerTestResponse(
            provider="bybit",
            mode=self._mode,
            reachable=True,
            authenticated=True,
            latency_ms=round(latency, 2),
            balance_summary=balance_summary,
            geo_restricted=False,
            message="Bybit V5 conectada e autenticada com sucesso.",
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
            raise ValueError("BybitBroker only supports crypto market orders.")
        order_side = side if isinstance(side, OrderSide) else OrderSide(side)
        norm_symbol = normalize_symbol(symbol, mkt)
        exchange_symbol = norm_symbol.replace("/", "")

        if quantity is None and notional_usd is None:
            raise ValueError("Either 'quantity' or 'notional_usd' must be provided.")

        filters = await self._get_instrument_filters(exchange_symbol)
        step_size = float(filters.get("step_size") or 0.0)
        min_qty = float(filters.get("min_qty") or 0.0)
        min_notional = float(filters.get("min_notional") or 0.0)

        body: dict[str, Any] = {
            "category": "spot",
            "symbol": exchange_symbol,
            "side": "Buy" if order_side == OrderSide.BUY else "Sell",
            "orderType": "Market",
        }
        exec_price = 1.0
        if self.price_fetcher is not None:
            try:
                exec_price = (await self.price_fetcher.get_quote(norm_symbol, mkt)).price
            except Exception:
                exec_price = 1.0

        resolved_qty = 0.0
        if quantity is not None:
            rounded_qty, qty_str = (
                round_step_down(float(quantity), step_size)
                if step_size > 0
                else (float(quantity), format_quantity(float(quantity)))
            )
            if rounded_qty <= 0 or (min_qty > 0 and rounded_qty < min_qty):
                raise ValueError(
                    f"Order quantity {rounded_qty} is below Bybit minOrderQty {min_qty} for {norm_symbol}"
                )
            body["qty"] = qty_str
            body["marketUnit"] = "baseCoin"
            resolved_qty = rounded_qty
        elif order_side == OrderSide.BUY:
            assert notional_usd is not None
            if min_notional > 0 and float(notional_usd) < min_notional:
                raise ValueError(
                    f"Order notional {float(notional_usd):.2f} is below Bybit minOrderAmt {min_notional}"
                )
            body["qty"] = f"{float(notional_usd):.2f}"
            body["marketUnit"] = "quoteCoin"
            resolved_qty = float(notional_usd) / exec_price if exec_price > 0 else 0.0
        else:
            assert notional_usd is not None
            if self.price_fetcher is None:
                raise ValueError("quantity is required for Bybit SELL without price_fetcher")
            calc_qty = float(notional_usd) / exec_price
            rounded_qty, qty_str = (
                round_step_down(calc_qty, step_size)
                if step_size > 0
                else (calc_qty, format_quantity(calc_qty))
            )
            if rounded_qty <= 0 or (min_qty > 0 and rounded_qty < min_qty):
                raise ValueError(
                    f"Order quantity {rounded_qty} is below Bybit minOrderQty {min_qty} for {norm_symbol}"
                )
            body["qty"] = qty_str
            body["marketUnit"] = "baseCoin"
            resolved_qty = rounded_qty

        data = await self._signed_request("POST", "/v5/order/create", json_body=body)
        result = data.get("result") or {}
        filled_qty = float(result.get("cumExecQty") or resolved_qty or 0.0)
        avg_price = float(result.get("avgPrice") or exec_price or 1.0)
        notional = (
            float(result["cumExecValue"])
            if result.get("cumExecValue")
            else (filled_qty * avg_price if filled_qty > 0 else float(notional_usd or 0.0))
        )
        if filled_qty <= 0 and avg_price > 0 and notional > 0:
            filled_qty = notional / avg_price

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
            order_id=str(result.get("orderId") or ""),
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
        data = await self._signed_request(
            "GET",
            "/v5/account/wallet-balance",
            params={"accountType": "UNIFIED"},
        )
        acct_list = (data.get("result") or {}).get("list") or []
        coins = acct_list[0].get("coin") or [] if acct_list else []
        now = utc_now()
        positions: list[Position] = []
        for coin_row in coins:
            asset = str(coin_row.get("coin", "")).upper()
            qty = float(coin_row.get("walletBalance") or coin_row.get("equity") or 0.0)
            if qty <= 0 or asset in _QUOTE_ASSETS:
                continue
            pair = f"{asset}/USDT"
            price = 1.0
            if self.price_fetcher is not None:
                try:
                    price = (await self.price_fetcher.get_quote(pair, MarketType.CRYPTO)).price
                except Exception:
                    usd_val = float(coin_row.get("usdValue") or 0.0)
                    price = usd_val / qty if usd_val > 0 else 1.0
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
        data = await self._signed_request(
            "GET",
            "/v5/account/wallet-balance",
            params={"accountType": "UNIFIED"},
        )
        acct_list = (data.get("result") or {}).get("list") or []
        coins = acct_list[0].get("coin") or [] if acct_list else []
        cash_balance = 0.0
        for coin_row in coins:
            if str(coin_row.get("coin", "")).upper() in _QUOTE_ASSETS:
                cash_balance += float(
                    coin_row.get("walletBalance") or coin_row.get("equity") or 0.0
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
