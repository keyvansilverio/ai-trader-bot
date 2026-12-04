"""Autonomous async trading engine, manual order handler, and WS event broadcaster."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any, Optional

from app.agents.consensus import SignalAggregator
from app.agents.llm_agent import LLMAgent
from app.core.config import Settings, default_bot_config, get_settings
from app.db.database import Database, normalize_symbol
from app.market.price_fetcher import PriceFetcher
from app.models import (
    BotConfig,
    BotEvent,
    BotStatusResponse,
    BrokerMode,
    ClosePositionResponse,
    ConsensusSignal,
    DashboardSummary,
    KillSwitchRequest,
    KillSwitchResponse,
    LIVE_BROKER_MODES,
    ManualOrderRequest,
    ManualOrderResponse,
    MarketType,
    OrderSide,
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
from app.risk.guardian import RiskGuardian

if TYPE_CHECKING:
    from app.brokers.base import BrokerAdapter

logger = logging.getLogger(__name__)

_MAX_SUBSCRIBER_QUEUE = 256


class TradingEngine:
    """Coordinates market fetching, multi-agent signals, RiskGuardian, and broker execution."""

    def __init__(
        self,
        db: Database,
        price_fetcher: PriceFetcher,
        settings: Optional[Settings] = None,
        broker: Optional["BrokerAdapter"] = None,
        aggregator: Optional[SignalAggregator] = None,
        risk_guardian: Optional[RiskGuardian] = None,
    ) -> None:
        self.settings: Settings = settings or get_settings()
        self.db: Database = db
        self.price_fetcher: PriceFetcher = price_fetcher
        self.db.init_schema()

        self._config: BotConfig = self.db.load_config(default_bot_config(self.settings))
        self._explicit_broker: Optional["BrokerAdapter"] = broker
        self._broker: Optional["BrokerAdapter"] = broker

        self.aggregator: SignalAggregator = aggregator or SignalAggregator()
        self._sync_llm_agent_config()

        self.risk_guardian: RiskGuardian = risk_guardian or RiskGuardian()

        self._running: bool = False
        self._loop_task: Optional[asyncio.Task[None]] = None
        self._tick_lock: asyncio.Lock = asyncio.Lock()
        self._subscribers: set[asyncio.Queue[BotEvent]] = set()
        self._latest_quotes: dict[str, Quote] = {}

        state = self.db.get_bot_state() or {}
        self._kill_switch_active: bool = bool(state.get("kill_switch_active", False))
        self._tick_count: int = int(state.get("tick_count", 0))
        last_tick_raw = state.get("last_tick_at")
        self._last_tick_at = None
        if isinstance(last_tick_raw, str) and last_tick_raw:
            from datetime import datetime

            iso = last_tick_raw[:-1] + "+00:00" if last_tick_raw.endswith("Z") else last_tick_raw
            try:
                self._last_tick_at = datetime.fromisoformat(iso)
            except ValueError:
                self._last_tick_at = None

    def _get_broker(self) -> "BrokerAdapter":
        if self._broker is None:
            from app.brokers.factory import create_broker

            self._broker = create_broker(
                self._config.broker,
                self.db,
                self.price_fetcher,
                self.settings,
            )
        return self._broker

    def _sync_llm_agent_config(self) -> None:
        for agent in self.aggregator.agents:
            if isinstance(agent, LLMAgent):
                agent.configure(
                    enabled=self._config.use_llm_agent,
                    api_key=self.settings.llm_api_key,
                    base_url=self.settings.llm_base_url,
                    model=self._config.llm_model or self.settings.llm_model or None,
                )

    def subscribe_events(self) -> asyncio.Queue[BotEvent]:
        """Register a WebSocket subscriber queue for real-time BotEvent frames."""
        queue: asyncio.Queue[BotEvent] = asyncio.Queue(maxsize=_MAX_SUBSCRIBER_QUEUE)
        self._subscribers.add(queue)
        return queue

    def unsubscribe_events(self, queue: asyncio.Queue[BotEvent]) -> None:
        """Remove a WebSocket subscriber queue."""
        self._subscribers.discard(queue)

    def _emit_event(
        self,
        event_type: str,
        message: str = "",
        data: Optional[dict[str, Any]] = None,
        persist: bool = True,
    ) -> BotEvent:
        event = BotEvent(
            event_type=event_type,
            timestamp=utc_now(),
            message=message,
            data=data or {},
        )
        if persist:
            try:
                self.db.insert_event(event)
            except Exception as exc:
                logger.warning("Failed to persist BotEvent %s: %s", event_type, exc)

        for queue in list(self._subscribers):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass
        return event

    def get_status(self) -> BotStatusResponse:
        """Return current bot lifecycle status."""
        return BotStatusResponse(
            running=self._running,
            kill_switch_active=self._kill_switch_active,
            broker=self._config.broker,
            tick_count=self._tick_count,
            last_tick_at=self._last_tick_at,
            message="Bot running" if self._running else "Bot stopped",
            timestamp=utc_now(),
        )

    def get_config(self) -> BotConfig:
        """Return the active BotConfig."""
        return self._config

    async def reload_broker(self) -> None:
        """Close and recreate the active broker adapter when credentials change."""
        if self._explicit_broker is not None:
            return
        old = self._broker
        self._broker = None
        if old is not None and hasattr(old, "aclose"):
            try:
                await old.aclose()
            except Exception:
                pass
        from app.brokers.factory import create_broker

        self._broker = create_broker(
            self._config.broker,
            self.db,
            self.price_fetcher,
            self.settings,
        )

    async def update_config(self, new_config: BotConfig) -> BotConfig:
        """Validate, persist, and apply a new BotConfig."""
        if new_config.broker in LIVE_BROKER_MODES:
            if not (new_config.live_trading_enabled and self.settings.live_trading_enabled):
                raise PermissionError(
                    "Switching to live broker requires live_trading_enabled=True in both "
                    "BotConfig and server environment settings."
                )

        broker_changed = new_config.broker != self._config.broker
        self._config = self.db.save_config(new_config)
        self._sync_llm_agent_config()

        if broker_changed and self._explicit_broker is None:
            await self.reload_broker()

        self._emit_event(
            "bot_status",
            message="Bot configuration updated",
            data={
                "running": self._running,
                "kill_switch_active": self._kill_switch_active,
                "broker": self._config.broker.value,
            },
        )
        return self._config

    async def start(self) -> BotStatusResponse:
        """Start the autonomous background trading loop."""
        if self._kill_switch_active:
            raise RuntimeError("Cannot start bot while kill switch is active.")

        if not self._running:
            self._running = True
            self._loop_task = asyncio.create_task(self._autonomous_loop())
            self._emit_event(
                "bot_status",
                message="Trading bot started",
                data={
                    "running": True,
                    "kill_switch_active": self._kill_switch_active,
                    "broker": self._config.broker.value,
                },
            )
        return BotStatusResponse(
            running=self._running,
            kill_switch_active=self._kill_switch_active,
            broker=self._config.broker,
            tick_count=self._tick_count,
            last_tick_at=self._last_tick_at,
            message="Trading bot started",
            timestamp=utc_now(),
        )

    async def stop(self) -> BotStatusResponse:
        """Gracefully stop the autonomous trading loop."""
        was_running = self._running
        self._running = False
        if self._loop_task is not None:
            task = self._loop_task
            self._loop_task = None
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        if was_running:
            self._emit_event(
                "bot_status",
                message="Trading bot stopped",
                data={
                    "running": False,
                    "kill_switch_active": self._kill_switch_active,
                    "broker": self._config.broker.value,
                },
            )
        return BotStatusResponse(
            running=False,
            kill_switch_active=self._kill_switch_active,
            broker=self._config.broker,
            tick_count=self._tick_count,
            last_tick_at=self._last_tick_at,
            message="Trading bot stopped",
            timestamp=utc_now(),
        )

    async def _autonomous_loop(self) -> None:
        """Background loop executing trading ticks on the configured interval."""
        while self._running:
            try:
                await self.run_tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Error during autonomous tick: %s", exc)
                self._emit_event(
                    "error",
                    message=f"Tick error: {exc}",
                    data={"source": "autonomous_loop", "detail": str(exc)},
                )
            await asyncio.sleep(max(1, int(self._config.tick_interval_seconds)))

    async def run_tick(self) -> TickResponse:
        """Execute one deterministic market-fetch, SL/TP check, multi-agent eval, and order cycle."""
        async with self._tick_lock:
            tick_at = utc_now()
            broker = self._get_broker()
            supported_markets = getattr(
                broker,
                "supported_markets",
                frozenset({MarketType.CRYPTO, MarketType.B3_STOCK, MarketType.US_STOCK}),
            )

            enabled_items = [
                w
                for w in self._config.watchlist
                if w.enabled and w.market in supported_markets
            ]
            open_positions = await broker.get_positions()

            quote_targets: dict[str, tuple[str, MarketType]] = {}
            for item in enabled_items:
                norm = normalize_symbol(item.symbol, item.market)
                quote_targets[norm] = (norm, item.market)
            for pos in open_positions:
                norm = normalize_symbol(pos.symbol, pos.market)
                quote_targets.setdefault(norm, (norm, pos.market))

            quotes = await self.price_fetcher.get_quotes(list(quote_targets.values()))
            quote_map: dict[str, Quote] = {}
            for q in quotes:
                norm = normalize_symbol(q.symbol, q.market)
                quote_map[norm] = q
                self._latest_quotes[norm] = q

            if quotes:
                self._emit_event(
                    "quote_update",
                    message=f"Updated {len(quotes)} market quotes",
                    data={"quotes": [q.model_dump(mode="json") for q in quotes]},
                    persist=False,
                )

            executed_trades: list[TradeRecord] = []
            generated_signals: list[ConsensusSignal] = []

            # 1. Mark open positions to market & enforce SL / TP / trailing-stop.
            for pos in list(open_positions):
                norm_sym = normalize_symbol(pos.symbol, pos.market)
                quote = quote_map.get(norm_sym)
                if quote is None:
                    continue

                current_price = float(quote.price)
                meta = self.db.get_position_meta(norm_sym, pos.market) or {}
                trailing_pct = meta.get("trailing_stop_pct")
                prev_hwm = meta.get("high_water_mark")
                hwm = max(
                    float(prev_hwm) if prev_hwm is not None else pos.avg_entry_price,
                    current_price,
                )

                market_value = pos.quantity * current_price
                unrealized_pnl = (current_price - pos.avg_entry_price) * pos.quantity
                unrealized_pnl_pct = (
                    ((current_price - pos.avg_entry_price) / pos.avg_entry_price) * 100.0
                    if pos.avg_entry_price > 0
                    else 0.0
                )
                updated_pos = pos.model_copy(
                    update={
                        "current_price": current_price,
                        "market_value": market_value,
                        "unrealized_pnl": unrealized_pnl,
                        "unrealized_pnl_pct": unrealized_pnl_pct,
                        "updated_at": tick_at,
                    }
                )
                self.db.upsert_position(updated_pos, high_water_mark=hwm)
                self._emit_event(
                    "position_updated",
                    message=f"Updated {norm_sym} mark price {current_price:.4f}",
                    data={"position": updated_pos.model_dump(mode="json")},
                    persist=False,
                )

                trigger_reason: Optional[str] = None
                if pos.stop_loss is not None and current_price <= pos.stop_loss:
                    trigger_reason = (
                        f"Stop-loss triggered at {current_price:.4f} <= {pos.stop_loss:.4f}"
                    )
                elif pos.take_profit is not None and current_price >= pos.take_profit:
                    trigger_reason = (
                        f"Take-profit triggered at {current_price:.4f} >= {pos.take_profit:.4f}"
                    )
                elif (
                    trailing_pct is not None
                    and trailing_pct > 0
                    and hwm > 0
                    and current_price <= hwm * (1.0 - float(trailing_pct))
                ):
                    trail_lvl = hwm * (1.0 - float(trailing_pct))
                    trigger_reason = (
                        f"Trailing stop ({float(trailing_pct) * 100:.2f}%) triggered at "
                        f"{current_price:.4f} <= {trail_lvl:.4f} (HWM={hwm:.4f})"
                    )

                if trigger_reason is not None:
                    closed_trade = await broker.close_position(
                        norm_sym, market=pos.market, reason=trigger_reason
                    )
                    if closed_trade is not None:
                        executed_trades.append(closed_trade)
                        self.risk_guardian.record_trade_time(norm_sym, closed_trade.executed_at)
                        self._emit_event(
                            "trade_executed",
                            message=trigger_reason,
                            data={
                                "trade": closed_trade.model_dump(mode="json"),
                                "position": None,
                            },
                        )
                        self._emit_event(
                            "position_updated",
                            message=f"Closed position {norm_sym}",
                            data={"closed_symbol": norm_sym},
                        )

            # Refresh state after SL/TP exits before evaluating new entries.
            open_positions = await broker.get_positions()
            pos_map = {
                normalize_symbol(p.symbol, p.market): p for p in open_positions
            }
            account = await broker.get_account_summary()

            # 2. Evaluate watchlist with SignalAggregator + RiskGuardian.
            for item in enabled_items:
                norm_sym = normalize_symbol(item.symbol, item.market)
                try:
                    candles = await self.price_fetcher.get_candles(
                        norm_sym,
                        item.market,
                        timeframe=item.timeframe,
                        limit=120,
                    )
                except Exception as exc:
                    logger.warning("Failed to fetch candles for %s: %s", norm_sym, exc)
                    self._emit_event(
                        "error",
                        message=f"Candle fetch failed for {norm_sym}: {exc}",
                        data={"source": "price_fetcher", "detail": str(exc)},
                    )
                    continue

                if not candles:
                    continue

                current_pos = pos_map.get(norm_sym)
                signal, features = await self.aggregator.evaluate_symbol(
                    symbol=norm_sym,
                    market=item.market,
                    candles=candles,
                    current_position=current_pos,
                )

                if signal.action != SignalAction.HOLD:
                    total_equity = float(
                        account.get("total_equity")
                        or account.get("equity")
                        or self._config.paper_initial_capital
                    )
                    cash_balance = float(account.get("cash_balance", 0.0))
                    initial_capital = float(
                        account.get("initial_capital", self._config.paper_initial_capital)
                    )
                    peak_equity = float(account.get("peak_equity", total_equity))
                    daily_pnl = float(account.get("daily_pnl", 0.0))

                    decision = self.risk_guardian.evaluate_signal(
                        signal,
                        self._config.risk,
                        total_equity=total_equity,
                        cash_balance=cash_balance,
                        initial_capital=initial_capital,
                        peak_equity=peak_equity,
                        daily_pnl=daily_pnl,
                        open_positions=open_positions,
                        features=features,
                        kill_switch_active=self._kill_switch_active,
                        fee_rate=self.settings.trade_fee_rate,
                        slippage_rate=self.settings.slippage_rate,
                        symbol_max_allocation_pct=item.max_allocation_pct,
                        now=tick_at,
                    )
                    signal = signal.model_copy(
                        update={
                            "risk_approved": decision.approved,
                            "risk_rejection_reason": decision.reason,
                            "target_quantity": decision.quantity if decision.approved else None,
                            "stop_loss": decision.stop_loss,
                            "take_profit": decision.take_profit,
                        }
                    )

                    if decision.approved:
                        try:
                            if signal.action == SignalAction.BUY:
                                trade, updated_pos = await broker.execute_order(
                                    symbol=norm_sym,
                                    market=item.market,
                                    side=OrderSide.BUY,
                                    quantity=decision.quantity,
                                    stop_loss=decision.stop_loss,
                                    take_profit=decision.take_profit,
                                    trailing_stop_pct=decision.trailing_stop_pct,
                                    signal_id=signal.id,
                                    is_manual=False,
                                    reasoning=signal.reasoning_summary,
                                )
                            else:
                                trade = await broker.close_position(
                                    norm_sym,
                                    market=item.market,
                                    reason=signal.reasoning_summary,
                                )
                                updated_pos = None

                            if trade is not None:
                                signal = signal.model_copy(update={"executed": True})
                                executed_trades.append(trade)
                                self.risk_guardian.record_trade_time(norm_sym, trade.executed_at)
                                open_positions = await broker.get_positions()
                                pos_map = {
                                    normalize_symbol(p.symbol, p.market): p
                                    for p in open_positions
                                }
                                account = await broker.get_account_summary()

                                self._emit_event(
                                    "trade_executed",
                                    message=(
                                        f"Executed {trade.side.value.upper()} {trade.quantity:.6f} "
                                        f"{trade.symbol} @ {trade.price:.4f}"
                                    ),
                                    data={
                                        "trade": trade.model_dump(mode="json"),
                                        "position": (
                                            updated_pos.model_dump(mode="json")
                                            if updated_pos is not None
                                            else None
                                        ),
                                    },
                                )
                                self._emit_event(
                                    "position_updated",
                                    message=f"Position updated for {norm_sym}",
                                    data=(
                                        {"position": updated_pos.model_dump(mode="json")}
                                        if updated_pos is not None
                                        else {"closed_symbol": norm_sym}
                                    ),
                                )
                        except Exception as exc:
                            logger.warning("Order execution failed for %s: %s", norm_sym, exc)
                            signal = signal.model_copy(
                                update={
                                    "risk_approved": False,
                                    "risk_rejection_reason": f"Execution error: {exc}",
                                }
                            )
                            self._emit_event(
                                "error",
                                message=f"Order execution failed for {norm_sym}: {exc}",
                                data={"source": "broker", "detail": str(exc)},
                            )

                self.db.insert_signal(signal)
                generated_signals.append(signal)
                self._emit_event(
                    "signal_generated",
                    message=signal.reasoning_summary,
                    data={"signal": signal.model_dump(mode="json")},
                )

            # 3. Record ProfitPoint equity snapshot & complete tick.
            account = await broker.get_account_summary()
            open_positions = await broker.get_positions()
            cash_balance = float(account.get("cash_balance", 0.0))
            positions_value = sum(p.market_value for p in open_positions)
            unrealized_pnl = sum(p.unrealized_pnl for p in open_positions)
            realized_pnl = float(account.get("realized_pnl", 0.0))
            initial_capital = float(
                account.get("initial_capital", self._config.paper_initial_capital)
            )
            total_equity = cash_balance + positions_value
            total_pnl = total_equity - initial_capital
            total_pnl_pct = (total_pnl / initial_capital) * 100.0 if initial_capital > 0 else 0.0
            peak_equity = max(float(account.get("peak_equity", total_equity)), total_equity)
            drawdown_pct = (
                ((peak_equity - total_equity) / peak_equity) * 100.0 if peak_equity > 0 else 0.0
            )
            max_dd_pct = max(float(account.get("max_drawdown_pct", 0.0)), drawdown_pct)
            self.db.update_account(
                broker=self._config.broker,
                peak_equity=peak_equity,
                max_drawdown_pct=max_dd_pct,
            )

            self.db.insert_profit_snapshot(
                ProfitPoint(
                    timestamp=tick_at,
                    equity=round(total_equity, 4),
                    cash=round(cash_balance, 4),
                    positions_value=round(positions_value, 4),
                    realized_pnl=round(realized_pnl, 4),
                    unrealized_pnl=round(unrealized_pnl, 4),
                    total_pnl=round(total_pnl, 4),
                    total_pnl_pct=round(total_pnl_pct, 4),
                    drawdown_pct=round(max(0.0, drawdown_pct), 4),
                )
            )

            self._tick_count += 1
            self._last_tick_at = tick_at
            self.db.set_bot_state(
                tick_count=self._tick_count,
                last_tick_at=tick_at.isoformat(),
            )

            self._emit_event(
                "tick_completed",
                message=f"Tick #{self._tick_count} completed",
                data={
                    "tick_count": self._tick_count,
                    "total_equity": round(total_equity, 4),
                    "unrealized_pnl": round(unrealized_pnl, 4),
                    "trades_executed": len(executed_trades),
                },
            )

            return TickResponse(
                tick_at=tick_at,
                quotes_updated=len(quotes),
                signals_generated=len(generated_signals),
                trades_executed=len(executed_trades),
                signals=generated_signals,
                trades=executed_trades,
                message=(
                    f"Tick completed: {len(quotes)} quotes, "
                    f"{len(generated_signals)} signals, {len(executed_trades)} trades"
                ),
            )

    async def execute_manual_order(self, request: ManualOrderRequest) -> ManualOrderResponse:
        """Place an immediate manual order subject to kill switch and RiskGuardian checks."""
        if self._kill_switch_active:
            raise PermissionError("Kill switch is active; manual orders are blocked.")

        broker = self._get_broker()
        supported_markets = getattr(
            broker,
            "supported_markets",
            frozenset({MarketType.CRYPTO, MarketType.B3_STOCK, MarketType.US_STOCK}),
        )
        if request.market not in supported_markets:
            raise ValueError(
                f"Broker {self._config.broker.value} does not support market {request.market.value}."
            )
        norm_symbol = normalize_symbol(request.symbol, request.market)
        quote = await self.price_fetcher.get_quote(norm_symbol, request.market)
        price = float(quote.price)

        notional_usd = (
            float(request.notional_usd)
            if request.notional_usd is not None
            else float(request.quantity or 0.0) * price
        )
        quantity = (
            float(request.quantity)
            if request.quantity is not None
            else (notional_usd / price if price > 0 else 0.0)
        )
        if quantity <= 0 or notional_usd <= 0:
            raise ValueError("Order quantity and notional must be positive.")

        account = await broker.get_account_summary()
        open_positions = await broker.get_positions()
        total_equity = float(
            account.get("total_equity")
            or account.get("equity")
            or self._config.paper_initial_capital
        )
        cash_balance = float(account.get("cash_balance", 0.0))

        rejection = self.risk_guardian.validate_manual_order(
            symbol=norm_symbol,
            side=request.side,
            notional_usd=notional_usd,
            risk=self._config.risk,
            total_equity=total_equity,
            cash_balance=cash_balance,
            open_positions=open_positions,
            kill_switch_active=self._kill_switch_active,
            fee_rate=self.settings.trade_fee_rate,
            slippage_rate=self.settings.slippage_rate,
        )
        if rejection is not None:
            return ManualOrderResponse(accepted=False, trade=None, position=None, message=rejection)

        stop_loss: Optional[float] = None
        take_profit: Optional[float] = None
        trailing_stop_pct: Optional[float] = None
        if request.side == OrderSide.BUY:
            sl_pct = request.stop_loss_pct or self._config.risk.stop_loss_pct
            tp_pct = request.take_profit_pct or self._config.risk.take_profit_pct
            stop_loss = round(price * (1.0 - sl_pct), 6)
            take_profit = round(price * (1.0 + tp_pct), 6)
            trailing_stop_pct = sl_pct

        trade, position = await broker.execute_order(
            symbol=norm_symbol,
            market=request.market,
            side=request.side,
            quantity=request.quantity,
            notional_usd=request.notional_usd,
            stop_loss=stop_loss,
            take_profit=take_profit,
            trailing_stop_pct=trailing_stop_pct,
            signal_id=None,
            is_manual=True,
            reasoning=request.reason,
        )
        self.risk_guardian.record_trade_time(norm_symbol, trade.executed_at)

        self._emit_event(
            "trade_executed",
            message=f"Manual {request.side.value.upper()} filled for {norm_symbol}",
            data={
                "trade": trade.model_dump(mode="json"),
                "position": position.model_dump(mode="json") if position else None,
            },
        )
        self._emit_event(
            "position_updated",
            message=f"Manual order updated position {norm_symbol}",
            data=(
                {"position": position.model_dump(mode="json")}
                if position is not None
                else {"closed_symbol": norm_symbol}
            ),
        )
        return ManualOrderResponse(
            accepted=True,
            trade=trade,
            position=position,
            message=f"Manual {request.side.value.upper()} order filled for {norm_symbol}",
        )

    async def close_position(
        self,
        symbol: str,
        market: Optional[MarketType] = None,
        reason: str = "Manual position close",
    ) -> ClosePositionResponse:
        """Immediately close an open position at market price."""
        norm_symbol = normalize_symbol(symbol, market)
        broker = self._get_broker()
        trade = await broker.close_position(norm_symbol, market=market, reason=reason)
        if trade is None:
            return ClosePositionResponse(
                symbol=norm_symbol,
                closed=False,
                trade=None,
                message=f"Position not found for {norm_symbol}",
            )

        self.risk_guardian.record_trade_time(norm_symbol, trade.executed_at)
        self._emit_event(
            "trade_executed",
            message=f"Closed position {trade.symbol}",
            data={"trade": trade.model_dump(mode="json"), "position": None},
        )
        self._emit_event(
            "position_updated",
            message=f"Closed position {trade.symbol}",
            data={"closed_symbol": trade.symbol},
        )
        return ClosePositionResponse(
            symbol=trade.symbol,
            closed=True,
            trade=trade,
            message=f"Closed position {trade.symbol}",
        )

    async def activate_kill_switch(self, request: KillSwitchRequest) -> KillSwitchResponse:
        """Activate or clear the emergency kill switch circuit breaker."""
        closed_symbols: list[str] = []
        if request.activate:
            if self._running:
                await self.stop()
            self._kill_switch_active = True
            self.db.set_bot_state(kill_switch_active=True)

            if request.close_all_positions:
                broker = self._get_broker()
                positions = await broker.get_positions()
                for pos in positions:
                    trade = await broker.close_position(
                        pos.symbol, market=pos.market, reason=request.reason
                    )
                    if trade is not None:
                        closed_symbols.append(pos.symbol)
                        self._emit_event(
                            "trade_executed",
                            message=f"Kill switch closed {pos.symbol}",
                            data={"trade": trade.model_dump(mode="json"), "position": None},
                        )
                        self._emit_event(
                            "position_updated",
                            message=f"Kill switch closed {pos.symbol}",
                            data={"closed_symbol": pos.symbol},
                        )

            msg = f"Kill switch activated; closed {len(closed_symbols)} open positions"
        else:
            self._kill_switch_active = False
            self.db.set_bot_state(kill_switch_active=False)
            msg = "Kill switch cleared (bot remains stopped)"

        self._emit_event(
            "kill_switch",
            message=msg,
            data={"activate": request.activate, "closed_symbols": closed_symbols},
        )
        return KillSwitchResponse(
            running=self._running,
            kill_switch_active=self._kill_switch_active,
            broker=self._config.broker,
            tick_count=self._tick_count,
            last_tick_at=self._last_tick_at,
            message=msg,
            timestamp=utc_now(),
            closed_symbols=closed_symbols,
        )

    async def reset_paper(self, request: ResetPaperRequest) -> ResetPaperResponse:
        """Reset simulated paper trading portfolio when bot is stopped."""
        if self._running:
            raise RuntimeError("Cannot reset paper portfolio while bot is running.")

        initial_capital = float(
            request.initial_capital or self._config.paper_initial_capital
        )
        self.db.reset_paper_state(initial_capital)
        if request.initial_capital is not None:
            self._config = self._config.model_copy(
                update={"paper_initial_capital": initial_capital}
            )
            self.db.save_config(self._config)

        self.risk_guardian.clear_cooldowns()
        self._tick_count = 0
        self._last_tick_at = None
        self.db.set_bot_state(tick_count=0, last_tick_at=None)

        return ResetPaperResponse(
            reset=True,
            initial_capital=initial_capital,
            cash_balance=initial_capital,
            message="Paper trading portfolio reset",
            timestamp=utc_now(),
        )

    async def get_dashboard(
        self, signals_limit: int = 10, trades_limit: int = 10
    ) -> DashboardSummary:
        """Aggregate current portfolio, PnL, positions, signals, trades, and quotes."""
        broker = self._get_broker()
        account = await broker.get_account_summary()
        positions = await broker.get_positions()

        initial_capital = float(
            account.get("initial_capital", self._config.paper_initial_capital)
        )
        cash_balance = float(account.get("cash_balance", initial_capital))
        positions_value = sum(p.market_value for p in positions)
        unrealized_pnl = sum(p.unrealized_pnl for p in positions)
        realized_pnl = float(account.get("realized_pnl", 0.0))
        total_equity = cash_balance + positions_value
        total_pnl = total_equity - initial_capital
        total_pnl_pct = (total_pnl / initial_capital) * 100.0 if initial_capital > 0 else 0.0
        daily_pnl = float(account.get("daily_pnl", total_pnl))
        if "daily_pnl_pct" in account:
            daily_pnl_pct = float(account["daily_pnl_pct"])
        else:
            daily_anchor = float(account.get("daily_anchor_equity", initial_capital))
            daily_pnl_pct = (daily_pnl / daily_anchor) * 100.0 if daily_anchor > 0 else 0.0
        max_drawdown_pct = float(account.get("max_drawdown_pct", 0.0))

        all_trades = self.db.list_trades(limit=500, offset=0)
        closed_trades = [t for t in all_trades if t.realized_pnl is not None]
        wins = sum(1 for t in closed_trades if (t.realized_pnl or 0.0) > 0.0)
        win_rate = round(wins / len(closed_trades), 4) if closed_trades else 0.0

        recent_signals = self.db.list_signals(limit=signals_limit)
        recent_trades = all_trades[:trades_limit]

        return DashboardSummary(
            bot_running=self._running,
            kill_switch_active=self._kill_switch_active,
            broker=self._config.broker,
            live_trading_enabled=(
                self._config.live_trading_enabled and self.settings.live_trading_enabled
            ),
            initial_capital=round(initial_capital, 4),
            cash_balance=round(cash_balance, 4),
            positions_value=round(positions_value, 4),
            total_equity=round(total_equity, 4),
            realized_pnl=round(realized_pnl, 4),
            unrealized_pnl=round(unrealized_pnl, 4),
            total_pnl=round(total_pnl, 4),
            total_pnl_pct=round(total_pnl_pct, 4),
            daily_pnl=round(daily_pnl, 4),
            daily_pnl_pct=round(daily_pnl_pct, 4),
            max_drawdown_pct=round(max_drawdown_pct, 4),
            win_rate=win_rate,
            total_trades=len(all_trades),
            open_positions_count=len(positions),
            last_tick_at=self._last_tick_at,
            positions=positions,
            recent_signals=recent_signals,
            recent_trades=recent_trades,
            quotes=list(self._latest_quotes.values()),
            updated_at=utc_now(),
        )
