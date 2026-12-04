"""OKX V5 Spot broker adapter supporting Demo (x-simulated-trading) and opt-in Live trading."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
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

_OKX_BASE_URL = "https://www.okx.com"
_QUOTE_ASSETS = {"USDT", "USDC", "USD"}
_GEO_BLOCK_MSG = (
    "OKX retornou HTTP 403/451 (restrição geográfica). Verifique a região ou credenciais."
)


class OkxBroker(BrokerAdapter):
    """OKX V5 REST API adapter with Base64 HMAC-SHA256 signing and Demo header."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        mode: Optional[BrokerMode] = None,
        price_fetcher: Optional[PriceFetcher] = None,
        client: Optional[httpx.AsyncClient] = None,
        db: Optional[Database] = None,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        passphrase: Optional[str] = None,
        base_url: Optional[str] = None,
        _allow_live_read_only_test: bool = False,
    ) -> None:
        self.settings = settings or get_settings()
        if mode is None:
            mode = BrokerMode.OKX_DEMO if self.settings.okx_demo else BrokerMode.OKX_LIVE
        if mode not in (BrokerMode.OKX_DEMO, BrokerMode.OKX_LIVE):
            raise ValueError(f"Invalid mode for OkxBroker: {mode}")

        self._mode = mode
        if not _allow_live_read_only_test:
            self._assert_live_allowed()

        self.db = db
        is_demo = mode == BrokerMode.OKX_DEMO
        res_key, res_secret, res_passphrase, res_url = resolve_broker_credentials(
            "okx", is_demo, db, self.settings
        )
        self._api_key = (api_key if api_key is not None else res_key).strip()
        self._api_secret = (api_secret if api_secret is not None else res_secret).strip()
        self._passphrase = (
            passphrase if passphrase is not None else (res_passphrase or "")
        ).strip()

        chosen_url = (base_url if base_url is not None else res_url) or _OKX_BASE_URL
        self.base_url = chosen_url.rstrip("/")

        self.price_fetcher = price_fetcher
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0)

    @property
    def mode(self) -> BrokerMode:
        return self._mode

    @property
    def supported_markets(self) -> frozenset[MarketType]:
        return frozenset({MarketType.CRYPTO})

    def _assert_live_allowed(self) -> None:
        if (
            self._mode == BrokerMode.OKX_LIVE
            and not self.settings.live_trading_enabled
        ):
            raise PermissionError(
                "OKX live trading is disabled. Set LIVE_TRADING_ENABLED=true to enable."
            )

    def _assert_credentials(self) -> None:
        if not self._api_key or not self._api_secret or not self._passphrase:
            raise RuntimeError(
                "OKX API credentials (OKX_API_KEY / OKX_API_SECRET / OKX_PASSPHRASE) are not configured."
            )

    def _signed_headers(
        self, method: str, request_path: str, body_str: str = ""
    ) -> dict[str, str]:
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        prehash = f"{ts}{method.upper()}{request_path}{body_str}"
        digest = hmac.new(
            self._api_secret.encode("utf-8"),
            prehash.encode("utf-8"),
            hashlib.sha256,
        ).digest()
        sign = base64.b64encode(digest).decode("ascii")
        headers = {
            "OK-ACCESS-KEY": self._api_key,
            "OK-ACCESS-SIGN": sign,
            "OK-ACCESS-TIMESTAMP": ts,
            "OK-ACCESS-PASSPHRASE": self._passphrase,
            "Content-Type": "application/json",
        }
        if self._mode == BrokerMode.OKX_DEMO:
            headers["x-simulated-trading"] = "1"
        return headers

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
            req_path = f"{path}?{qs}" if qs else path
            headers = self._signed_headers("GET", req_path, "")
            resp = await self._client.get(f"{self.base_url}{req_path}", headers=headers)
        else:
            body_str = json.dumps(json_body or {}, separators=(",", ":"))
            headers = self._signed_headers(method_upper, path, body_str)
            resp = await self._client.post(
                f"{self.base_url}{path}",
                headers=headers,
                content=body_str,
            )

        if resp.status_code in (403, 451):
            raise RuntimeError(_GEO_BLOCK_MSG)
        resp.raise_for_status()
        data = resp.json()
        if str(data.get("code", "")) != "0":
            raise RuntimeError(
                f"OKX API error {data.get('code')}: {data.get('msg', 'Unknown error')}"
            )
        return data

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def test_connection(self) -> BrokerTestResponse:
        """Ping OKX `/api/v5/public/time` and verify account balance if credentials exist."""
        start = time.perf_counter()
        try:
            resp = await self._client.get(f"{self.base_url}/api/v5/public/time")
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="okx",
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
                provider="okx",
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
                provider="okx",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"OKX respondeu HTTP {resp.status_code}.",
            )

        if not self._api_key or not self._api_secret or not self._passphrase:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="okx",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message="OKX acessível, mas credenciais (Key/Secret/Passphrase) não configuradas.",
            )

        path = "/api/v5/account/balance"
        try:
            bal_resp = await self._client.get(
                f"{self.base_url}{path}",
                headers=self._signed_headers("GET", path, ""),
            )
            latency = (time.perf_counter() - start) * 1000.0
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="okx",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Erro ao autenticar na OKX: {exc}",
            )

        if bal_resp.status_code in (403, 451):
            return BrokerTestResponse(
                provider="okx",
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
                provider="okx",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Falha de autenticação OKX (HTTP {bal_resp.status_code}).",
            )

        bal_data = bal_resp.json()
        if str(bal_data.get("code", "")) != "0":
            return BrokerTestResponse(
                provider="okx",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"OKX recusou autenticação: {bal_data.get('msg', 'erro')}",
            )

        balance_summary: dict[str, float] = {}
        acct_rows = bal_data.get("data") or []
        if acct_rows:
            for det in acct_rows[0].get("details") or []:
                ccy = str(det.get("ccy", "")).upper()
                val = float(det.get("eq") or det.get("cashBal") or det.get("availBal") or 0.0)
                if ccy and val > 0:
                    balance_summary[ccy] = round(val, 8)

        mode_label = "Demo" if self._mode == BrokerMode.OKX_DEMO else "Live"
        return BrokerTestResponse(
            provider="okx",
            mode=self._mode,
            reachable=True,
            authenticated=True,
            latency_ms=round(latency, 2),
            balance_summary=balance_summary,
            geo_restricted=False,
            message=f"OKX V5 ({mode_label}) conectada e autenticada com sucesso.",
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
            raise ValueError("OkxBroker only supports crypto market orders.")
        order_side = side if isinstance(side, OrderSide) else OrderSide(side)
        norm_symbol = normalize_symbol(symbol, mkt)
        inst_id = norm_symbol.replace("/", "-")

        if quantity is None and notional_usd is None:
            raise ValueError("Either 'quantity' or 'notional_usd' must be provided.")

        exec_price = 1.0
        if self.price_fetcher is not None:
            try:
                exec_price = (await self.price_fetcher.get_quote(norm_symbol, mkt)).price
            except Exception:
                exec_price = 1.0

        body: dict[str, Any] = {
            "instId": inst_id,
            "tdMode": "cash",
            "side": order_side.value,
            "ordType": "market",
        }
        if quantity is not None:
            body["sz"] = format_quantity(float(quantity))
            body["tgtCcy"] = "base_ccy"
            resolved_qty = float(quantity)
        elif order_side == OrderSide.BUY:
            assert notional_usd is not None
            body["sz"] = f"{float(notional_usd):.2f}"
            body["tgtCcy"] = "quote_ccy"
            resolved_qty = float(notional_usd) / exec_price if exec_price > 0 else 0.0
        else:
            assert notional_usd is not None
            if self.price_fetcher is None:
                raise ValueError("quantity is required for OKX SELL without price_fetcher")
            calc_qty = float(notional_usd) / exec_price
            body["sz"] = format_quantity(calc_qty)
            body["tgtCcy"] = "base_ccy"
            resolved_qty = calc_qty

        data = await self._signed_request("POST", "/api/v5/trade/order", json_body=body)
        rows = data.get("data") or [{}]
        first = rows[0] if rows else {}
        if first.get("sCode") and str(first["sCode"]) != "0":
            raise RuntimeError(
                f"OKX order rejected ({first.get('sCode')}): {first.get('sMsg', '')}"
            )

        filled_qty = float(first.get("fillSz") or resolved_qty or 0.0)
        avg_price = float(first.get("fillPx") or exec_price or 1.0)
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
            order_id=str(first.get("ordId") or ""),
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
        data = await self._signed_request("GET", "/api/v5/account/balance")
        acct_rows = data.get("data") or []
        details = acct_rows[0].get("details") or [] if acct_rows else []
        now = utc_now()
        positions: list[Position] = []
        for det in details:
            asset = str(det.get("ccy", "")).upper()
            qty = float(det.get("cashBal") or det.get("eq") or 0.0)
            if qty <= 0 or asset in _QUOTE_ASSETS:
                continue
            pair = f"{asset}/USDT"
            price = 1.0
            if self.price_fetcher is not None:
                try:
                    price = (await self.price_fetcher.get_quote(pair, MarketType.CRYPTO)).price
                except Exception:
                    eq_usd = float(det.get("eqUsd") or 0.0)
                    price = eq_usd / qty if eq_usd > 0 else 1.0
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
        data = await self._signed_request("GET", "/api/v5/account/balance")
        acct_rows = data.get("data") or []
        details = acct_rows[0].get("details") or [] if acct_rows else []
        cash_balance = 0.0
        for det in details:
            if str(det.get("ccy", "")).upper() in _QUOTE_ASSETS:
                cash_balance += float(det.get("cashBal") or det.get("eq") or 0.0)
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
