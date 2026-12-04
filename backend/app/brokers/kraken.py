"""Kraken Spot broker adapter supporting opt-in Live trading."""

from __future__ import annotations

import base64
import binascii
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

_KRAKEN_BASE_URL = "https://api.kraken.com"
_TO_KRAKEN_ASSET = {"BTC": "XBT", "DOGE": "XDG"}
_FROM_KRAKEN_ASSET = {
    "XXBT": "BTC",
    "XBT": "BTC",
    "XETH": "ETH",
    "XXDG": "DOGE",
    "XDG": "DOGE",
    "ZUSD": "USD",
    "ZEUR": "EUR",
}
_QUOTE_ASSETS = {"USD", "USDT", "USDC", "EUR"}


def to_kraken_pair(norm_symbol: str) -> str:
    """Map normalized `BTC/USDT` -> `XBTUSDT`, `DOGE/USDT` -> `XDGUSDT`."""
    if "/" not in norm_symbol:
        return norm_symbol
    base, quote = norm_symbol.split("/", 1)
    k_base = _TO_KRAKEN_ASSET.get(base.upper(), base.upper())
    k_quote = _TO_KRAKEN_ASSET.get(quote.upper(), quote.upper())
    return f"{k_base}{k_quote}"


def from_kraken_asset(asset: str) -> str:
    """Map Kraken asset codes like `XXBT` / `ZUSD` back to standard ticker names."""
    upper = asset.strip().upper()
    if upper in _FROM_KRAKEN_ASSET:
        return _FROM_KRAKEN_ASSET[upper]
    if len(upper) == 4 and upper[0] in ("X", "Z"):
        return upper[1:]
    return upper


class KrakenBroker(BrokerAdapter):
    """Kraken Spot REST API adapter with HMAC-SHA512 signing and live safety lock."""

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
        resolved_mode = mode or BrokerMode.KRAKEN_LIVE
        if resolved_mode != BrokerMode.KRAKEN_LIVE:
            raise ValueError(f"Invalid mode for KrakenBroker: {resolved_mode}")

        self._mode = resolved_mode
        if not _allow_live_read_only_test:
            self._assert_live_allowed()

        self.db = db
        res_key, res_secret, _, res_url = resolve_broker_credentials(
            "kraken", False, db, self.settings
        )
        self._api_key = (api_key if api_key is not None else res_key).strip()
        self._api_secret = (api_secret if api_secret is not None else res_secret).strip()

        chosen_url = (base_url if base_url is not None else res_url) or _KRAKEN_BASE_URL
        self.base_url = chosen_url.rstrip("/")

        self.price_fetcher = price_fetcher
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0)
        self._last_nonce = 0

    @property
    def mode(self) -> BrokerMode:
        return self._mode

    @property
    def supported_markets(self) -> frozenset[MarketType]:
        return frozenset({MarketType.CRYPTO})

    def _assert_live_allowed(self) -> None:
        if not self.settings.live_trading_enabled:
            raise PermissionError(
                "Kraken live trading is disabled. Set LIVE_TRADING_ENABLED=true to enable."
            )

    def _assert_credentials(self) -> None:
        if not self._api_key or not self._api_secret:
            raise RuntimeError(
                "Kraken API credentials (KRAKEN_API_KEY / KRAKEN_API_SECRET) are not configured."
            )

    def _next_nonce(self) -> str:
        now_ms = int(time.time() * 1000)
        if now_ms <= self._last_nonce:
            now_ms = self._last_nonce + 1
        self._last_nonce = now_ms
        return str(now_ms)

    def _sign_request(self, uri_path: str, data: dict[str, Any]) -> tuple[dict[str, str], str]:
        nonce = str(data["nonce"])
        postdata = urlencode(data)
        encoded = (nonce + postdata).encode("utf-8")
        message = uri_path.encode("utf-8") + hashlib.sha256(encoded).digest()
        try:
            secret_bytes = base64.b64decode(self._api_secret, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Kraken API secret must be valid Base64.") from exc
        signature = hmac.new(secret_bytes, message, hashlib.sha512).digest()
        headers = {
            "API-Key": self._api_key,
            "API-Sign": base64.b64encode(signature).decode("ascii"),
            "Content-Type": "application/x-www-form-urlencoded",
        }
        return headers, postdata

    async def _private_post(
        self, uri_path: str, payload: Optional[dict[str, Any]] = None
    ) -> dict[str, Any]:
        self._assert_live_allowed()
        self._assert_credentials()
        data = dict(payload or {})
        data["nonce"] = self._next_nonce()
        headers, postdata = self._sign_request(uri_path, data)
        resp = await self._client.post(
            f"{self.base_url}{uri_path}",
            headers=headers,
            content=postdata,
        )
        resp.raise_for_status()
        body = resp.json()
        errors = body.get("error") or []
        if errors:
            raise RuntimeError(f"Kraken API error: {', '.join(str(e) for e in errors)}")
        return body

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def test_connection(self) -> BrokerTestResponse:
        """Ping Kraken `/0/public/Time` and verify private `/0/private/Balance` if configured."""
        start = time.perf_counter()
        try:
            resp = await self._client.get(f"{self.base_url}/0/public/Time")
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="kraken",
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
                provider="kraken",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=True,
                message=f"Kraken retornou HTTP {resp.status_code} (restrição regional/WAF).",
            )

        if resp.status_code >= 400:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="kraken",
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Kraken respondeu HTTP {resp.status_code}.",
            )

        if not self._api_key or not self._api_secret:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="kraken",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message="Kraken acessível, mas credenciais não configuradas.",
            )

        try:
            data = {"nonce": self._next_nonce()}
            headers, postdata = self._sign_request("/0/private/Balance", data)
            bal_resp = await self._client.post(
                f"{self.base_url}/0/private/Balance",
                headers=headers,
                content=postdata,
            )
            latency = (time.perf_counter() - start) * 1000.0
        except (ValueError, httpx.HTTPError) as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider="kraken",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Erro ao autenticar na Kraken: {exc}",
            )

        if bal_resp.status_code >= 400:
            return BrokerTestResponse(
                provider="kraken",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Falha de autenticação Kraken (HTTP {bal_resp.status_code}).",
            )

        body = bal_resp.json()
        errors = body.get("error") or []
        if errors:
            return BrokerTestResponse(
                provider="kraken",
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Kraken recusou autenticação: {', '.join(str(e) for e in errors)}",
            )

        balance_summary: dict[str, float] = {}
        for raw_asset, raw_val in (body.get("result") or {}).items():
            val = float(raw_val or 0.0)
            if val > 0:
                ticker = from_kraken_asset(raw_asset)
                balance_summary[ticker] = round(balance_summary.get(ticker, 0.0) + val, 8)

        return BrokerTestResponse(
            provider="kraken",
            mode=self._mode,
            reachable=True,
            authenticated=True,
            latency_ms=round(latency, 2),
            balance_summary=balance_summary,
            geo_restricted=False,
            message="Kraken Spot conectada e autenticada com sucesso.",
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
            raise ValueError("KrakenBroker only supports crypto market orders.")
        order_side = side if isinstance(side, OrderSide) else OrderSide(side)
        norm_symbol = normalize_symbol(symbol, mkt)
        kraken_pair = to_kraken_pair(norm_symbol)

        if quantity is None and notional_usd is None:
            raise ValueError("Either 'quantity' or 'notional_usd' must be provided.")

        exec_price = 1.0
        if self.price_fetcher is not None:
            try:
                exec_price = (await self.price_fetcher.get_quote(norm_symbol, mkt)).price
            except Exception:
                exec_price = 1.0

        if quantity is not None:
            volume = float(quantity)
        else:
            assert notional_usd is not None
            if self.price_fetcher is None or exec_price <= 0:
                raise ValueError("quantity is required for Kraken orders without price_fetcher")
            volume = float(notional_usd) / exec_price

        payload = {
            "pair": kraken_pair,
            "type": order_side.value,
            "ordertype": "market",
            "volume": format_quantity(volume),
        }
        body = await self._private_post("/0/private/AddOrder", payload)
        result = body.get("result") or {}
        txids = result.get("txid") or []
        order_id = str(txids[0]) if txids else ""

        notional = volume * exec_price
        trade, position = build_trade_and_position(
            trade_id=f"trd_{uuid4().hex[:16]}",
            symbol=norm_symbol,
            market=MarketType.CRYPTO,
            side=order_side,
            quantity=volume,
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
        body = await self._private_post("/0/private/Balance")
        balances = body.get("result") or {}
        now = utc_now()
        positions: list[Position] = []
        for raw_asset, raw_qty in balances.items():
            asset = from_kraken_asset(raw_asset)
            qty = float(raw_qty or 0.0)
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
        body = await self._private_post("/0/private/Balance")
        balances = body.get("result") or {}
        cash_balance = 0.0
        for raw_asset, raw_qty in balances.items():
            if from_kraken_asset(raw_asset) in ("USD", "USDT", "USDC"):
                cash_balance += float(raw_qty or 0.0)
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
