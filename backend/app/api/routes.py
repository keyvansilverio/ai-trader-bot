"""REST and WebSocket routes for AI Trader Bot API."""

from __future__ import annotations

import asyncio
import json
from typing import Optional

import anyio
from fastapi import APIRouter, Body, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.responses import JSONResponse

from app.api.deps import ServiceContainer, get_container, verify_api_token, verify_ws_token
from app.db.database import normalize_symbol as _db_normalize_symbol
from app.models import (
    BacktestRequest,
    BacktestResult,
    BotConfig,
    BotEvent,
    BotStatusResponse,
    BrokerMode,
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


def _infer_market(symbol: str, config: BotConfig, explicit_market: Optional[MarketType]) -> MarketType:
    """Resolve MarketType from explicit filter, active watchlist, or symbol format."""
    if explicit_market is not None:
        return explicit_market
    for item in config.watchlist:
        if item.symbol.upper() == symbol.upper():
            return item.market
    if "/" in symbol:
        return MarketType.CRYPTO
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
    if config.broker in (BrokerMode.BINANCE_LIVE, BrokerMode.ALPACA_LIVE):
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
