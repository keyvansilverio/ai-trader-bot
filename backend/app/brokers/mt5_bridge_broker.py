"""MetaTrader 5 HTTP Bridge broker adapters for Toro Investimentos and Clear/Rico/XP/Genial (B3)."""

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
    LIVE_BROKER_MODES,
    BrokerMode,
    BrokerTestResponse,
    MarketType,
    OrderSide,
    Position,
    TradeRecord,
    utc_now,
)


class Mt5BridgeBroker(BrokerAdapter):
    """Generic HTTP client talking to `mt5_bridge.py` on Windows/VPS for B3 equities."""

    provider_name: str = "b3_mt5"
    display_label: str = "B3 MT5 Bridge"
    allowed_modes: tuple[BrokerMode, ...] = (BrokerMode.B3_MT5_DEMO, BrokerMode.B3_MT5_LIVE)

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
        resolved_mode = mode or self.allowed_modes[0]
        if resolved_mode not in self.allowed_modes:
            raise ValueError(f"Invalid mode for {self.__class__.__name__}: {resolved_mode}")

        self._mode = resolved_mode
        if not _allow_live_read_only_test:
            self._assert_live_allowed()

        self.db = db
        is_demo = resolved_mode in (BrokerMode.TORO_DEMO, BrokerMode.B3_MT5_DEMO)
        res_key, res_secret, _, res_url = resolve_broker_credentials(
            self.provider_name, is_demo, db, self.settings
        )
        self._api_key = (api_key if api_key is not None else res_key).strip()
        self._api_secret = (api_secret if api_secret is not None else res_secret).strip()
        chosen_url = (base_url if base_url is not None else res_url) or ""
        self.base_url = chosen_url.strip().rstrip("/")

        self.price_fetcher = price_fetcher
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0)

    @property
    def mode(self) -> BrokerMode:
        return self._mode

    @property
    def supported_markets(self) -> frozenset[MarketType]:
        return frozenset({MarketType.B3_STOCK})

    def _assert_live_allowed(self) -> None:
        if self._mode in LIVE_BROKER_MODES and not self.settings.live_trading_enabled:
            raise PermissionError(
                f"{self.display_label} live trading is disabled. Set LIVE_TRADING_ENABLED=true to enable."
            )

    def _assert_configured(self) -> None:
        if not self.base_url:
            raise RuntimeError(
                f"URL do Bridge MT5 ({self.display_label}) não configurada. "
                "Informe a URL do servidor mt5_bridge.py na configuração da corretora."
            )
        if not self._api_key or not self._api_secret:
            raise RuntimeError(
                f"Credenciais do Bridge MT5 ({self.display_label}) não configuradas."
            )

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "X-MT5-Secret": self._api_secret,
        }

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def test_connection(self) -> BrokerTestResponse:
        """Test reachability of the MT5 Bridge `/health` and authentication on `/account`."""
        if not self.base_url:
            return BrokerTestResponse(
                provider=self.provider_name,
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=0.0,
                balance_summary={},
                geo_restricted=False,
                message=(
                    f"URL do Bridge MT5 ({self.display_label}) não configurada. "
                    "Execute mt5_bridge.py no Windows/VPS com MetaTrader 5 aberto e informe a URL Base."
                ),
            )

        start = time.perf_counter()
        try:
            health_resp = await self._client.get(
                f"{self.base_url}/health",
                headers=self._headers() if self._api_key else None,
            )
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider=self.provider_name,
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Falha ao conectar no Bridge MT5 ({self.base_url}): {exc}",
            )

        if health_resp.status_code >= 400:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider=self.provider_name,
                mode=self._mode,
                reachable=False,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Bridge MT5 respondeu HTTP {health_resp.status_code} em /health.",
            )

        if not self._api_key or not self._api_secret:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider=self.provider_name,
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message="Bridge MT5 acessível, mas Bridge Token / Secret não configurados.",
            )

        try:
            acct_resp = await self._client.get(
                f"{self.base_url}/account",
                headers=self._headers(),
            )
            latency = (time.perf_counter() - start) * 1000.0
        except httpx.HTTPError as exc:
            latency = (time.perf_counter() - start) * 1000.0
            return BrokerTestResponse(
                provider=self.provider_name,
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Erro ao consultar /account no Bridge MT5: {exc}",
            )

        if acct_resp.status_code in (401, 403):
            return BrokerTestResponse(
                provider=self.provider_name,
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message="Token ou Secret do Bridge MT5 inválido (HTTP 401/403).",
            )

        if acct_resp.status_code >= 400:
            return BrokerTestResponse(
                provider=self.provider_name,
                mode=self._mode,
                reachable=True,
                authenticated=False,
                latency_ms=round(latency, 2),
                balance_summary={},
                geo_restricted=False,
                message=f"Erro no terminal MT5 (HTTP {acct_resp.status_code}): {acct_resp.text[:160]}",
            )

        data = acct_resp.json()
        currency = str(data.get("currency") or "BRL").upper()
        balance = float(data.get("balance") or 0.0)
        equity = float(data.get("equity") or balance)
        return BrokerTestResponse(
            provider=self.provider_name,
            mode=self._mode,
            reachable=True,
            authenticated=True,
            latency_ms=round(latency, 2),
            balance_summary={currency: round(balance, 2), "EQUITY": round(equity, 2)},
            geo_restricted=False,
            message=f"{self.display_label} conectado e autenticado via MT5 Bridge.",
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
        self._assert_configured()
        mkt = market if isinstance(market, MarketType) else MarketType(market)
        if mkt != MarketType.B3_STOCK:
            raise ValueError(f"{self.display_label} only supports B3 stock orders (b3_stock).")
        order_side = side if isinstance(side, OrderSide) else OrderSide(side)
        norm_symbol = normalize_symbol(symbol, mkt)

        if quantity is None and notional_usd is None:
            raise ValueError("Either 'quantity' or 'notional_usd' must be provided.")

        ref_price = 1.0
        if self.price_fetcher is not None:
            try:
                ref_price = (await self.price_fetcher.get_quote(norm_symbol, mkt)).price
            except Exception:
                ref_price = 1.0

        if quantity is not None:
            qty = float(quantity)
        else:
            assert notional_usd is not None
            if ref_price <= 0:
                raise ValueError("Cannot derive share quantity without valid price.")
            qty = max(1.0, float(int(float(notional_usd) / ref_price)))

        payload: dict[str, Any] = {
            "symbol": norm_symbol,
            "side": order_side.value,
            "quantity": qty,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "comment": reasoning[:64] if reasoning else "AI Trader Bot",
        }
        resp = await self._client.post(
            f"{self.base_url}/order",
            headers=self._headers(),
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()

        filled_qty = float(data.get("filled_qty") or data.get("quantity") or qty)
        exec_price = float(data.get("price") or ref_price or 1.0)
        notional = filled_qty * exec_price

        trade, position = build_trade_and_position(
            trade_id=f"trd_{uuid4().hex[:16]}",
            symbol=norm_symbol,
            market=MarketType.B3_STOCK,
            side=order_side,
            quantity=filled_qty,
            price=exec_price,
            notional=notional,
            fee=0.0,
            broker=self._mode,
            order_id=str(data.get("order_id") or ""),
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
        self._assert_configured()
        norm_symbol = normalize_symbol(symbol, MarketType.B3_STOCK)
        resp = await self._client.delete(
            f"{self.base_url}/positions/{norm_symbol}",
            headers=self._headers(),
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        data = resp.json()
        qty = float(data.get("filled_qty") or data.get("quantity") or 1.0)
        price = float(data.get("price") or 1.0)
        trade = TradeRecord(
            id=f"trd_{uuid4().hex[:16]}",
            symbol=norm_symbol,
            market=MarketType.B3_STOCK,
            side=OrderSide.SELL,
            quantity=qty,
            price=price,
            notional=qty * price,
            fee=0.0,
            slippage=0.0,
            realized_pnl=None,
            broker=self._mode,
            order_id=str(data.get("order_id") or ""),
            is_manual=True,
            reasoning=reason,
            executed_at=utc_now(),
        )
        persist_exchange_fill(self.db, trade, None)
        return trade

    async def get_positions(
        self, market: Optional[MarketType] = None
    ) -> list[Position]:
        if market is not None and market != MarketType.B3_STOCK:
            return []
        self._assert_live_allowed()
        self._assert_configured()
        resp = await self._client.get(
            f"{self.base_url}/positions",
            headers=self._headers(),
        )
        resp.raise_for_status()
        now = utc_now()
        positions: list[Position] = []
        for row in resp.json():
            qty = abs(float(row.get("quantity") or 0.0))
            if qty <= 0:
                continue
            avg_entry = float(row.get("avg_entry_price") or row.get("price_open") or 1.0)
            cur_price = float(row.get("current_price") or row.get("price_current") or avg_entry)
            mv = qty * cur_price
            cb = qty * avg_entry
            upnl = float(row.get("unrealized_pnl") if row.get("unrealized_pnl") is not None else (mv - cb))
            upnl_pct = (upnl / cb) * 100.0 if cb > 0 else 0.0
            pos = Position(
                symbol=normalize_symbol(str(row["symbol"]), MarketType.B3_STOCK),
                market=MarketType.B3_STOCK,
                side=OrderSide.BUY,
                quantity=qty,
                avg_entry_price=avg_entry,
                current_price=cur_price,
                market_value=mv,
                cost_basis=cb,
                unrealized_pnl=upnl,
                unrealized_pnl_pct=upnl_pct,
                stop_loss=row.get("stop_loss"),
                take_profit=row.get("take_profit"),
                broker=self._mode,
                opened_at=now,
                updated_at=now,
            )
            positions.append(enrich_position_from_db(self.db, pos))
        return positions

    async def get_account_summary(self) -> dict[str, Any]:
        self._assert_live_allowed()
        self._assert_configured()
        resp = await self._client.get(
            f"{self.base_url}/account",
            headers=self._headers(),
        )
        resp.raise_for_status()
        data = resp.json()
        balance = float(data.get("balance") or 0.0)
        equity = float(data.get("equity") or balance)
        positions = await self.get_positions(MarketType.B3_STOCK)
        positions_value = sum(p.market_value for p in positions)
        unrealized_pnl = sum(p.unrealized_pnl for p in positions)
        return {
            "broker": self._mode.value,
            "initial_capital": balance,
            "cash_balance": float(data.get("free_margin") or balance),
            "positions_value": positions_value,
            "total_equity": equity,
            "realized_pnl": 0.0,
            "unrealized_pnl": unrealized_pnl,
            "total_pnl": unrealized_pnl,
            "total_pnl_pct": 0.0,
            "daily_pnl": unrealized_pnl,
            "daily_pnl_pct": 0.0,
            "peak_equity": equity,
            "max_drawdown_pct": 0.0,
            "open_positions_count": len(positions),
            "updated_at": utc_now().isoformat(),
        }


class ToroMt5Broker(Mt5BridgeBroker):
    """Toro Investimentos B3 broker via MetaTrader 5 HTTP Bridge."""

    provider_name: str = "toro"
    display_label: str = "Toro Investimentos (MT5)"
    allowed_modes: tuple[BrokerMode, ...] = (BrokerMode.TORO_DEMO, BrokerMode.TORO_LIVE)


class B3Mt5Broker(Mt5BridgeBroker):
    """Clear / Rico / XP / Genial B3 broker via MetaTrader 5 HTTP Bridge."""

    provider_name: str = "b3_mt5"
    display_label: str = "B3 MT5 (Clear/Rico/XP)"
    allowed_modes: tuple[BrokerMode, ...] = (BrokerMode.B3_MT5_DEMO, BrokerMode.B3_MT5_LIVE)
