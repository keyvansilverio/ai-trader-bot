"""REST and WebSocket routes for AI Trader Bot API."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Optional

import anyio
from fastapi import APIRouter, Body, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.responses import JSONResponse

from app.api.deps import ServiceContainer, get_container, verify_api_token, verify_ws_token
from app.brokers.factory import create_broker
from app.core.crypto_vault import CredentialsVault, mask_api_key
from app.db.database import normalize_symbol as _db_normalize_symbol
from app.models import (
    LIVE_BROKER_MODES,
    BacktestRequest,
    BacktestResult,
    BotConfig,
    BotEvent,
    BotStatusResponse,
    BrokerCredentialsInput,
    BrokerInfo,
    BrokerMode,
    BrokerTestRequest,
    BrokerTestResponse,
    Candle,
    ClosePositionRequest,
    ClosePositionResponse,
    ConsensusSignal,
    DashboardSummary,
    HealthResponse,
    KillSwitchRequest,
    KillSwitchResponse,
    ManualOrderRequest,
    ManualOrderResponse,
    MarketType,
    Position,
    ProfitPoint,
    Quote,
    ResetPaperRequest,
    ResetPaperResponse,
    SignalAction,
    TickResponse,
    TradeRecord,
    utc_now,
)

WS_HEARTBEAT_INTERVAL_SECONDS: float = 25.0

public_router = APIRouter(tags=["health", "websocket"])
router = APIRouter(
    prefix="/api",
    dependencies=[Depends(verify_api_token)],
    tags=["api"],
)


def normalize_symbol(symbol: str, market: Optional[MarketType] = None) -> str:
    """Normalize URL/dash-encoded symbols (e.g., BTC-USDT or BTC%2FUSDT -> BTC/USDT)."""
    if not symbol or not symbol.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Symbol cannot be empty",
        )
    normalized = _db_normalize_symbol(symbol, market=market)
    if not normalized:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Symbol cannot be empty",
        )
    return normalized


_B3_TICKER_RE = re.compile(r"^[A-Z]{4}(?:3|4|5|6|11)$")


def _infer_market(symbol: str, config: BotConfig, explicit_market: Optional[MarketType]) -> MarketType:
    """Resolve MarketType from explicit filter, active watchlist, or symbol format."""
    if explicit_market is not None:
        return explicit_market
    cleaned = symbol.strip().upper()
    for item in config.watchlist:
        if item.symbol.upper() == cleaned.removesuffix(".SA"):
            return item.market
    if "/" in cleaned:
        return MarketType.CRYPTO
    if cleaned.endswith(".SA") or _B3_TICKER_RE.match(cleaned):
        return MarketType.B3_STOCK
    return MarketType.US_STOCK


def _check_database_ok(container: ServiceContainer) -> bool:
    """Perform a lightweight database health check."""
    try:
        return bool(container.db.ping())
    except Exception:
        return False


@public_router.get("/health/live")
async def get_health_live() -> dict[str, str]:
    """Unauthenticated liveness probe."""
    return {"status": "alive"}


@public_router.get("/health/ready")
async def get_health_ready(container: ServiceContainer = Depends(get_container)) -> JSONResponse:
    """Unauthenticated readiness probe verifying SQLite connectivity."""
    database_ok = _check_database_ok(container)
    if not database_ok:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "database_ok": False},
        )
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={"status": "ready", "database_ok": True},
    )


@public_router.get("/api/health", response_model=HealthResponse)
async def get_health(container: ServiceContainer = Depends(get_container)) -> HealthResponse:
    """Unauthenticated service health and readiness check."""
    bot_status = container.engine.get_status()
    return HealthResponse(
        status="ok",
        version="0.1.0",
        broker=bot_status.broker,
        bot_running=bot_status.running,
        kill_switch_active=bot_status.kill_switch_active,
        database_ok=_check_database_ok(container),
        timestamp=utc_now(),
    )


@router.get("/dashboard", response_model=DashboardSummary)
async def get_dashboard(
    signals_limit: int = Query(default=10, ge=1, le=100),
    trades_limit: int = Query(default=10, ge=1, le=100),
    container: ServiceContainer = Depends(get_container),
) -> DashboardSummary:
    """Return portfolio, PnL, open positions, recent signals/trades, and quotes."""
    return await container.engine.get_dashboard(
        signals_limit=signals_limit,
        trades_limit=trades_limit,
    )


@router.get("/positions", response_model=list[Position])
async def list_positions(
    market: Optional[MarketType] = Query(default=None),
    container: ServiceContainer = Depends(get_container),
) -> list[Position]:
    """List all currently open positions, optionally filtered by market."""
    return container.db.list_positions(market=market)


@router.post("/positions/{symbol:path}/close", response_model=ClosePositionResponse)
async def close_position(
    symbol: str,
    body: Optional[ClosePositionRequest] = Body(default=None),
    container: ServiceContainer = Depends(get_container),
) -> ClosePositionResponse:
    """Immediately close an open position at market price."""
    req = body or ClosePositionRequest()
    normalized = normalize_symbol(symbol, market=req.market)
    result = await container.engine.close_position(
        symbol=normalized,
        market=req.market,
        reason=req.reason,
    )
    if not result.closed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Position not found for symbol {normalized}",
        )
    return result


@router.get("/trades", response_model=list[TradeRecord])
async def list_trades(
    symbol: Optional[str] = Query(default=None),
    market: Optional[MarketType] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    container: ServiceContainer = Depends(get_container),
) -> list[TradeRecord]:
    """Return historical executed trades ordered newest-first."""
    normalized = normalize_symbol(symbol, market=market) if symbol else None
    return container.db.list_trades(
        symbol=normalized,
        market=market,
        limit=limit,
        offset=offset,
    )


@router.get("/profit/history", response_model=list[ProfitPoint])
async def get_profit_history(
    limit: int = Query(default=200, ge=1, le=2000),
    container: ServiceContainer = Depends(get_container),
) -> list[ProfitPoint]:
    """Return time-series equity and PnL curve ordered oldest-first."""
    return container.db.list_profit_history(limit=limit)


@router.get("/signals", response_model=list[ConsensusSignal])
async def list_signals(
    symbol: Optional[str] = Query(default=None),
    market: Optional[MarketType] = Query(default=None),
    action: Optional[SignalAction] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    container: ServiceContainer = Depends(get_container),
) -> list[ConsensusSignal]:
    """Return recent multi-agent consensus signals ordered newest-first."""
    normalized = normalize_symbol(symbol, market=market) if symbol else None
    return container.db.list_signals(
        symbol=normalized,
        market=market,
        action=action,
        limit=limit,
    )


@router.get("/market/quotes", response_model=list[Quote])
async def get_market_quotes(
    symbols: Optional[str] = Query(default=None),
    market: Optional[MarketType] = Query(default=None),
    container: ServiceContainer = Depends(get_container),
) -> list[Quote]:
    """Return latest market quotes for requested symbols or enabled watchlist."""
    config = container.engine.get_config()
    items: list[tuple[str, MarketType]] = []

    if symbols:
        for raw_sym in symbols.split(","):
            raw_sym = raw_sym.strip()
            if not raw_sym:
                continue
            norm = normalize_symbol(raw_sym, market=market)
            resolved_market = _infer_market(norm, config, market)
            items.append((norm, resolved_market))
    else:
        for wl in config.watchlist:
            if not wl.enabled:
                continue
            if market is not None and wl.market != market:
                continue
            items.append((wl.symbol, wl.market))

    if not items:
        return []
    return await container.price_fetcher.get_quotes(items)


@router.get("/market/candles", response_model=list[Candle])
async def get_market_candles(
    symbol: str = Query(..., min_length=1),
    market: MarketType = Query(...),
    timeframe: str = Query(default="15m", min_length=1),
    limit: int = Query(default=100, ge=10, le=1000),
    container: ServiceContainer = Depends(get_container),
) -> list[Candle]:
    """Return OHLCV candles ordered oldest-first."""
    normalized = normalize_symbol(symbol, market=market)
    return await container.price_fetcher.get_candles(
        symbol=normalized,
        market=market,
        timeframe=timeframe,
        limit=limit,
    )


@router.post("/orders/manual", response_model=ManualOrderResponse)
async def place_manual_order(
    request: ManualOrderRequest,
    container: ServiceContainer = Depends(get_container),
) -> ManualOrderResponse:
    """Place an immediate manual market order through the active broker."""
    bot_status = container.engine.get_status()
    if bot_status.kill_switch_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Kill switch is active; manual orders are blocked",
        )

    normalized_req = request.model_copy(
        update={"symbol": normalize_symbol(request.symbol, market=request.market)}
    )
    try:
        result = await container.engine.execute_manual_order(normalized_req)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except (PermissionError, RuntimeError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if not result.accepted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=result.message or "Order rejected",
        )
    return result


@router.post("/bot/start", response_model=BotStatusResponse)
async def start_bot(container: ServiceContainer = Depends(get_container)) -> BotStatusResponse:
    """Start the autonomous background trading loop."""
    if container.engine.get_status().kill_switch_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot start bot while kill switch is active",
        )
    try:
        return await container.engine.start()
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/bot/stop", response_model=BotStatusResponse)
async def stop_bot(container: ServiceContainer = Depends(get_container)) -> BotStatusResponse:
    """Gracefully stop the autonomous trading loop."""
    return await container.engine.stop()


@router.post("/bot/tick", response_model=TickResponse)
async def trigger_bot_tick(container: ServiceContainer = Depends(get_container)) -> TickResponse:
    """Execute one deterministic market-fetch + evaluation + order cycle."""
    return await container.engine.run_tick()


@router.post("/bot/kill-switch", response_model=KillSwitchResponse)
async def trigger_kill_switch(
    body: Optional[KillSwitchRequest] = Body(default=None),
    container: ServiceContainer = Depends(get_container),
) -> KillSwitchResponse:
    """Activate or clear the emergency kill switch circuit breaker."""
    req = body or KillSwitchRequest()
    return await container.engine.activate_kill_switch(req)


@router.post("/bot/reset-paper", response_model=ResetPaperResponse)
async def reset_paper_portfolio(
    body: Optional[ResetPaperRequest] = Body(default=None),
    container: ServiceContainer = Depends(get_container),
) -> ResetPaperResponse:
    """Reset simulated paper trading portfolio when bot is stopped."""
    if container.engine.get_status().running:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot reset paper portfolio while bot is running",
        )
    req = body or ResetPaperRequest()
    try:
        return await container.engine.reset_paper(req)
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


_BROKER_PROVIDERS: tuple[str, ...] = (
    "toro",
    "b3_mt5",
    "mercadobitcoin",
    "foxbit",
    "binance",
    "okx",
    "bybit",
    "kraken",
)

_LIVE_ONLY_PROVIDERS: frozenset[str] = frozenset({"mercadobitcoin", "foxbit", "kraken"})

_PROVIDER_SPECS: dict[str, dict[str, object]] = {
    "toro": {
        "display_name": "Toro Investimentos (MT5)",
        "modes": [BrokerMode.TORO_DEMO, BrokerMode.TORO_LIVE],
        "supported_markets": [MarketType.B3_STOCK],
        "requires_passphrase": False,
        "has_testnet": True,
        "notes": (
            "Corretagem zero na B3 via MetaTrader 5 Bridge (Windows/VPS). "
            "Informe Bridge Token, Bridge Secret e URL do servidor mt5_bridge.py."
        ),
    },
    "b3_mt5": {
        "display_name": "B3 MT5 (Clear / Rico / XP / Genial)",
        "modes": [BrokerMode.B3_MT5_DEMO, BrokerMode.B3_MT5_LIVE],
        "supported_markets": [MarketType.B3_STOCK],
        "requires_passphrase": False,
        "has_testnet": True,
        "notes": (
            "Corretoras brasileiras gratuitas na B3 via MetaTrader 5 Bridge. "
            "Compatível com Clear, Rico, XP e Genial."
        ),
    },
    "mercadobitcoin": {
        "display_name": "Mercado Bitcoin (API v4)",
        "modes": [BrokerMode.MERCADOBITCOIN_LIVE],
        "supported_markets": [MarketType.CRYPTO],
        "requires_passphrase": False,
        "has_testnet": False,
        "notes": "Exchange brasileira (BRL). Apenas modo Live usando Login e Password da API v4.",
    },
    "foxbit": {
        "display_name": "Foxbit (API v3)",
        "modes": [BrokerMode.FOXBIT_LIVE],
        "supported_markets": [MarketType.CRYPTO],
        "requires_passphrase": False,
        "has_testnet": False,
        "notes": "Exchange brasileira (BRL). Apenas modo Live usando API Key e Secret v3.",
    },
    "binance": {
        "display_name": "Binance Spot",
        "modes": [BrokerMode.BINANCE_TESTNET, BrokerMode.BINANCE_LIVE],
        "supported_markets": [MarketType.CRYPTO],
        "requires_passphrase": False,
        "has_testnet": True,
        "notes": (
            "Suporta Spot Testnet e Live. IPs dos EUA (ex.: OCI US-East) podem receber "
            "HTTP 451 em api.binance.com; configure https://api.binance.us na URL base "
            "ou use backend local no Brasil."
        ),
    },
    "okx": {
        "display_name": "OKX V5",
        "modes": [BrokerMode.OKX_DEMO, BrokerMode.OKX_LIVE],
        "supported_markets": [MarketType.CRYPTO],
        "requires_passphrase": True,
        "has_testnet": True,
        "notes": "Suporta Conta Demo (x-simulated-trading) e Live. Requer API Key, Secret e Passphrase.",
    },
    "bybit": {
        "display_name": "Bybit V5 Unified",
        "modes": [BrokerMode.BYBIT_TESTNET, BrokerMode.BYBIT_LIVE],
        "supported_markets": [MarketType.CRYPTO],
        "requires_passphrase": False,
        "has_testnet": True,
        "notes": "Suporta Bybit V5 Unified Spot Testnet e Live (IPs dos EUA podem receber HTTP 403).",
    },
    "kraken": {
        "display_name": "Kraken Spot",
        "modes": [BrokerMode.KRAKEN_LIVE],
        "supported_markets": [MarketType.CRYPTO],
        "requires_passphrase": False,
        "has_testnet": False,
        "notes": "Apenas modo Live (Kraken Spot). Requer API Secret em Base64.",
    },
}

_TESTNET_MODES: frozenset[BrokerMode] = frozenset(
    {
        BrokerMode.TORO_DEMO,
        BrokerMode.B3_MT5_DEMO,
        BrokerMode.BINANCE_TESTNET,
        BrokerMode.BYBIT_TESTNET,
        BrokerMode.OKX_DEMO,
    }
)


def _validate_provider(provider: str) -> str:
    prov = provider.strip().lower()
    if prov not in _PROVIDER_SPECS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unsupported broker provider: {provider}",
        )
    return prov


def _env_slot_status(
    provider: str, is_testnet: bool, container: ServiceContainer
) -> tuple[bool, Optional[str], Optional[str]]:
    """Return `(configured, masked_key, base_url)` from `.env` fallback when vault has no entry."""
    s = container.settings
    if provider == "toro":
        url_val = s.toro_bridge_url.strip().rstrip("/") or None
        if s.toro_bridge_token and s.toro_bridge_secret:
            return True, mask_api_key(s.toro_bridge_token), url_val
        return False, None, url_val
    if provider == "b3_mt5":
        url_val = s.b3_mt5_bridge_url.strip().rstrip("/") or None
        if s.b3_mt5_bridge_token and s.b3_mt5_bridge_secret:
            return True, mask_api_key(s.b3_mt5_bridge_token), url_val
        return False, None, url_val
    if provider == "mercadobitcoin":
        if not is_testnet and s.mercadobitcoin_api_login and s.mercadobitcoin_api_password:
            return True, mask_api_key(s.mercadobitcoin_api_login), None
        return False, None, None
    if provider == "foxbit":
        if not is_testnet and s.foxbit_api_key and s.foxbit_api_secret:
            return True, mask_api_key(s.foxbit_api_key), None
        return False, None, None
    if provider == "binance":
        base_url_val = (
            s.binance_base_url.strip().rstrip("/") or None
            if bool(s.binance_testnet) == is_testnet
            else None
        )
        if bool(s.binance_testnet) == is_testnet and s.binance_api_key and s.binance_api_secret:
            return True, mask_api_key(s.binance_api_key), base_url_val
        return False, None, base_url_val
    if provider == "bybit":
        if bool(s.bybit_testnet) == is_testnet and s.bybit_api_key and s.bybit_api_secret:
            return True, mask_api_key(s.bybit_api_key), None
        return False, None, None
    if provider == "okx":
        if bool(s.okx_demo) == is_testnet and s.okx_api_key and s.okx_api_secret and s.okx_passphrase:
            return True, mask_api_key(s.okx_api_key), None
        return False, None, None
    if provider == "kraken":
        if not is_testnet and s.kraken_api_key and s.kraken_api_secret:
            return True, mask_api_key(s.kraken_api_key), None
        return False, None, None
    return False, None, None


def _vault_slot_status(
    provider: str, is_testnet: bool, container: ServiceContainer
) -> tuple[bool, Optional[str], Optional[str]]:
    row = container.db.get_broker_credentials(provider, is_testnet)
    if row is not None:
        try:
            vault = CredentialsVault(settings=container.settings)
            payload = vault.decrypt_payload(row["encrypted_payload"])
            key = str(payload.get("api_key") or "").strip()
            secret = str(payload.get("api_secret") or "").strip()
            if key and secret:
                return True, mask_api_key(key), row.get("base_url")
        except Exception:
            pass
    return _env_slot_status(provider, is_testnet, container)


def _build_broker_info(provider: str, container: ServiceContainer) -> BrokerInfo:
    spec = _PROVIDER_SPECS[provider]
    has_testnet = bool(spec["has_testnet"])
    if has_testnet:
        cfg_test, mask_test, url_test = _vault_slot_status(provider, True, container)
    else:
        cfg_test, mask_test, url_test = False, None, None
    cfg_live, mask_live, url_live = _vault_slot_status(provider, False, container)
    return BrokerInfo(
        provider=provider,
        display_name=str(spec["display_name"]),
        modes=list(spec["modes"]),  # type: ignore[arg-type]
        supported_markets=list(spec["supported_markets"]),  # type: ignore[arg-type]
        configured_testnet=cfg_test,
        configured_live=cfg_live,
        masked_api_key_testnet=mask_test,
        masked_api_key_live=mask_live,
        base_url_testnet=url_test,
        base_url_live=url_live,
        requires_passphrase=bool(spec["requires_passphrase"]),
        notes=str(spec["notes"]),
    )


@router.get("/brokers", response_model=list[BrokerInfo])
async def list_brokers(
    container: ServiceContainer = Depends(get_container),
) -> list[BrokerInfo]:
    """List supported broker providers, modes, and masked credential status."""
    return [_build_broker_info(prov, container) for prov in _BROKER_PROVIDERS]


@router.put("/brokers/{provider}/credentials", response_model=BrokerInfo)
async def save_broker_credentials(
    provider: str,
    body: BrokerCredentialsInput,
    container: ServiceContainer = Depends(get_container),
) -> BrokerInfo:
    """Encrypt and persist broker credentials in SQLite using AES-256-GCM."""
    prov = _validate_provider(provider)
    if prov == "okx" and not (body.passphrase and body.passphrase.strip()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OKX credentials require a non-empty passphrase.",
        )

    clean_url: Optional[str] = None
    if body.base_url and body.base_url.strip():
        candidate = body.base_url.strip().rstrip("/")
        if not (candidate.startswith("https://") or candidate.startswith("http://")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="base_url must start with https:// or http://",
            )
        clean_url = candidate

    effective_is_testnet = False if prov in _LIVE_ONLY_PROVIDERS else bool(body.is_testnet)
    vault = CredentialsVault(settings=container.settings)
    encrypted = vault.encrypt_payload(
        {
            "api_key": body.api_key.strip(),
            "api_secret": body.api_secret.strip(),
            "passphrase": body.passphrase.strip() if body.passphrase else None,
        }
    )
    container.db.upsert_broker_credentials(
        prov,
        effective_is_testnet,
        encrypted,
        base_url=clean_url,
    )
    try:
        await container.engine.reload_broker()
    except PermissionError:
        pass
    return _build_broker_info(prov, container)


@router.delete("/brokers/{provider}/credentials", response_model=BrokerInfo)
async def delete_broker_credentials(
    provider: str,
    is_testnet: bool = Query(default=True),
    container: ServiceContainer = Depends(get_container),
) -> BrokerInfo:
    """Remove stored encrypted credentials for a broker provider/environment."""
    prov = _validate_provider(provider)
    effective_is_testnet = False if prov in _LIVE_ONLY_PROVIDERS else bool(is_testnet)
    container.db.delete_broker_credentials(prov, effective_is_testnet)
    try:
        await container.engine.reload_broker()
    except PermissionError:
        pass
    return _build_broker_info(prov, container)


@router.post("/brokers/{provider}/test", response_model=BrokerTestResponse)
async def test_broker_connection(
    provider: str,
    body: BrokerTestRequest,
    container: ServiceContainer = Depends(get_container),
) -> BrokerTestResponse:
    """Test reachability, authentication, and geo-restrictions for a broker mode."""
    prov = _validate_provider(provider)
    allowed_modes = _PROVIDER_SPECS[prov]["modes"]
    if body.mode not in allowed_modes:  # type: ignore[operator]
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Mode {body.mode.value} is not valid for provider {prov}",
        )

    adapter = create_broker(
        body.mode,
        container.db,
        container.price_fetcher,
        container.settings,
        _allow_live_read_only_test=True,
    )
    try:
        return await adapter.test_connection()
    finally:
        if hasattr(adapter, "aclose"):
            await adapter.aclose()


@router.get("/config", response_model=BotConfig)
async def get_config(container: ServiceContainer = Depends(get_container)) -> BotConfig:
    """Return the active BotConfig."""
    return container.engine.get_config()


@router.put("/config", response_model=BotConfig)
async def update_config(
    config: BotConfig,
    container: ServiceContainer = Depends(get_container),
) -> BotConfig:
    """Validate, persist, and apply a new BotConfig."""
    if config.broker in LIVE_BROKER_MODES:
        if not (config.live_trading_enabled and container.settings.live_trading_enabled):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Live trading requires live_trading_enabled=true in both "
                    "the request payload and server environment (LIVE_TRADING_ENABLED=true)."
                ),
            )
    try:
        return await container.engine.update_config(config)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/backtest", response_model=BacktestResult)
async def run_backtest(
    request: BacktestRequest,
    container: ServiceContainer = Depends(get_container),
) -> BacktestResult:
    """Run deterministic historical simulation over OHLCV candles."""
    normalized_req = request.model_copy(
        update={"symbol": normalize_symbol(request.symbol, market=request.market)}
    )
    try:
        return await container.backtester.run(normalized_req)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@public_router.websocket("/ws/live")
async def websocket_live(websocket: WebSocket) -> None:
    """Stream real-time BotEvent JSON frames and handle ping/heartbeat keepalives."""
    container: ServiceContainer | None = getattr(websocket.app.state, "container", None)
    if container is None:
        await websocket.close(
            code=status.WS_1011_INTERNAL_ERROR,
            reason="Service container is not initialized",
        )
        return

    if not verify_ws_token(websocket, container.settings):
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Invalid or missing API token",
        )
        return

    await websocket.accept()
    queue = container.engine.subscribe_events()
    send_lock = asyncio.Lock()

    async def _send_event(event: BotEvent) -> None:
        async with send_lock:
            await websocket.send_json(event.model_dump(mode="json"))

    bot_status = container.engine.get_status()
    await _send_event(
        BotEvent(
            event_type="connected",
            timestamp=utc_now(),
            message="Connected to AI Trader Bot live stream",
            data={
                "bot_running": bot_status.running,
                "kill_switch_active": bot_status.kill_switch_active,
                "broker": bot_status.broker.value,
            },
        )
    )

    async def _receive_loop(cancel_scope: anyio.CancelScope) -> None:
        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    payload = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(payload, dict) and payload.get("type") == "ping":
                    st = container.engine.get_status()
                    now = utc_now()
                    await _send_event(
                        BotEvent(
                            event_type="heartbeat",
                            timestamp=now,
                            message="pong",
                            data={
                                "bot_running": st.running,
                                "timestamp": now.isoformat(),
                            },
                        )
                    )
        except WebSocketDisconnect:
            cancel_scope.cancel()

    async def _send_loop(cancel_scope: anyio.CancelScope) -> None:
        try:
            while True:
                try:
                    event = await asyncio.wait_for(
                        queue.get(),
                        timeout=WS_HEARTBEAT_INTERVAL_SECONDS,
                    )
                except asyncio.TimeoutError:
                    st = container.engine.get_status()
                    now = utc_now()
                    event = BotEvent(
                        event_type="heartbeat",
                        timestamp=now,
                        message="heartbeat",
                        data={
                            "bot_running": st.running,
                            "timestamp": now.isoformat(),
                        },
                    )
                await _send_event(event)
        except WebSocketDisconnect:
            cancel_scope.cancel()

    try:
        async with anyio.create_task_group() as tg:
            tg.start_soon(_receive_loop, tg.cancel_scope)
            tg.start_soon(_send_loop, tg.cancel_scope)
    except WebSocketDisconnect:
        pass
    finally:
        container.engine.unsubscribe_events(queue)
