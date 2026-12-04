"""Simulated paper trading broker backed by SQLite, PriceFetcher, and fee/slippage models."""

from __future__ import annotations

from typing import Any, Optional
from uuid import uuid4

from app.brokers.base import BrokerAdapter
from app.core.config import Settings, get_settings
from app.core.fees import apply_slippage, calculate_fee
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


class PaperBroker(BrokerAdapter):
    """Deterministic paper broker simulating fills with slippage, fees, and PnL tracking."""

    def __init__(
        self,
        db: Database,
        price_fetcher: PriceFetcher,
        settings: Optional[Settings] = None,
    ) -> None:
        self.db = db
        self.price_fetcher = price_fetcher
        self.settings = settings or get_settings()

    @property
    def mode(self) -> BrokerMode:
        return BrokerMode.PAPER

    @property
    def supported_markets(self) -> frozenset[MarketType]:
        return frozenset({MarketType.CRYPTO, MarketType.B3_STOCK, MarketType.US_STOCK})

    async def test_connection(self) -> BrokerTestResponse:
        account = self.db.get_account(BrokerMode.PAPER)
        cash_balance = float(account.get("cash_balance", 0.0))
        return BrokerTestResponse(
            provider="paper",
            mode=BrokerMode.PAPER,
            reachable=True,
            authenticated=True,
            latency_ms=0.0,
            balance_summary={"USD": round(cash_balance, 2)},
            geo_restricted=False,
            message="Paper broker ativo (simulação local).",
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
        mkt = market if isinstance(market, MarketType) else MarketType(market)
        order_side = side if isinstance(side, OrderSide) else OrderSide(side)
        norm_symbol = normalize_symbol(symbol, mkt)

        if quantity is None and notional_usd is None:
            raise ValueError("Either 'quantity' or 'notional_usd' must be provided.")
        if quantity is not None and quantity <= 0:
            raise ValueError("quantity must be strictly positive")
        if notional_usd is not None and notional_usd <= 0:
            raise ValueError("notional_usd must be strictly positive")

        quote = await self.price_fetcher.get_quote(norm_symbol, mkt)
        exec_price = apply_slippage(
            quote.price, order_side, self.settings.slippage_rate
        )

        if quantity is not None:
            qty = float(quantity)
        else:
            assert notional_usd is not None
            qty = float(notional_usd) / exec_price

        existing = self.db.get_position(norm_symbol, mkt)
        existing_meta = self.db.get_position_meta(norm_symbol, mkt)

        if order_side == OrderSide.SELL:
            if existing is None:
                raise ValueError(f"No open position to sell for {norm_symbol}")
            if qty > existing.quantity:
                tolerance = 1e-9 * max(1.0, existing.quantity)
                if qty - existing.quantity <= tolerance:
                    qty = existing.quantity
                else:
                    raise ValueError(
                        f"Insufficient position quantity for {norm_symbol}: "
                        f"requested {qty}, open {existing.quantity}"
                    )

        notional = qty * exec_price
        fee = calculate_fee(notional, self.settings.trade_fee_rate)
        slippage_cost = abs(exec_price - quote.price) * qty

        account = self.db.get_account(BrokerMode.PAPER)
        cash_balance = float(account["cash_balance"])
        realized_pnl_total = float(account["realized_pnl"])
        now = utc_now()

        resulting_position: Optional[Position] = None
        realized_pnl_trade: Optional[float] = None

        if order_side == OrderSide.BUY:
            total_cost = notional + fee
            if cash_balance < total_cost - 1e-9:
                raise ValueError(
                    f"Insufficient cash balance: need {total_cost:.2f}, have {cash_balance:.2f}"
                )
            cash_balance = max(0.0, cash_balance - total_cost)

            if existing is not None:
                new_qty = existing.quantity + qty
                new_avg = (
                    existing.quantity * existing.avg_entry_price + qty * exec_price
                ) / new_qty
                new_cost_basis = existing.cost_basis + notional + fee
                prev_hwm = (
                    existing_meta.get("high_water_mark")
                    if existing_meta and existing_meta.get("high_water_mark") is not None
                    else existing.current_price
                )
                new_hwm = max(float(prev_hwm), quote.price, exec_price)
                resolved_sl = stop_loss if stop_loss is not None else existing.stop_loss
                resolved_tp = (
                    take_profit if take_profit is not None else existing.take_profit
                )
                resolved_trailing = (
                    trailing_stop_pct
                    if trailing_stop_pct is not None
                    else (existing_meta.get("trailing_stop_pct") if existing_meta else None)
                )
                opened_at = existing.opened_at
            else:
                new_qty = qty
                new_avg = exec_price
                new_cost_basis = notional + fee
                new_hwm = max(quote.price, exec_price)
                resolved_sl = stop_loss
                resolved_tp = take_profit
                resolved_trailing = trailing_stop_pct
                opened_at = now

            market_value = new_qty * quote.price
            unrealized_pnl = market_value - new_cost_basis
            unrealized_pnl_pct = (
                (unrealized_pnl / new_cost_basis) * 100.0 if new_cost_basis > 0 else 0.0
            )
            resulting_position = Position(
                symbol=norm_symbol,
                market=mkt,
                side=OrderSide.BUY,
                quantity=new_qty,
                avg_entry_price=new_avg,
                current_price=quote.price,
                market_value=market_value,
                cost_basis=new_cost_basis,
                unrealized_pnl=unrealized_pnl,
                unrealized_pnl_pct=unrealized_pnl_pct,
                stop_loss=resolved_sl,
                take_profit=resolved_tp,
                broker=BrokerMode.PAPER,
                opened_at=opened_at,
                updated_at=now,
            )
            self.db.upsert_position(
                resulting_position,
                trailing_stop_pct=resolved_trailing,
                high_water_mark=new_hwm,
            )
        else:
            assert existing is not None
            proceeds = notional - fee
            sell_fraction = min(1.0, qty / existing.quantity)
            cost_basis_sold = existing.cost_basis * sell_fraction
            realized_pnl_trade = proceeds - cost_basis_sold
            cash_balance += proceeds
            realized_pnl_total += realized_pnl_trade

            rem_qty = existing.quantity - qty
            if rem_qty <= 1e-10:
                self.db.delete_position(norm_symbol, mkt)
                resulting_position = None
            else:
                rem_cost_basis = max(0.0, existing.cost_basis - cost_basis_sold)
                market_value = rem_qty * quote.price
                unrealized_pnl = market_value - rem_cost_basis
                unrealized_pnl_pct = (
                    (unrealized_pnl / rem_cost_basis) * 100.0
                    if rem_cost_basis > 0
                    else 0.0
                )
                resulting_position = existing.model_copy(
                    update={
                        "quantity": rem_qty,
                        "current_price": quote.price,
                        "market_value": market_value,
                        "cost_basis": rem_cost_basis,
                        "unrealized_pnl": unrealized_pnl,
                        "unrealized_pnl_pct": unrealized_pnl_pct,
                        "updated_at": now,
                    }
                )
                self.db.upsert_position(resulting_position)

        all_positions = [
            p for p in self.db.list_positions() if p.broker == BrokerMode.PAPER
        ]
        positions_value = sum(p.market_value for p in all_positions)
        total_equity = cash_balance + positions_value

        peak_equity = max(float(account["peak_equity"]), total_equity)
        drawdown_pct = (
            ((peak_equity - total_equity) / peak_equity) * 100.0
            if peak_equity > 0
            else 0.0
        )
        max_drawdown_pct = max(float(account["max_drawdown_pct"]), drawdown_pct)

        today_str = now.date().isoformat()
        anchor_date = account["daily_anchor_date"]
        anchor_equity = float(account["daily_anchor_equity"])
        if anchor_date != today_str:
            anchor_date = today_str
            anchor_equity = total_equity - (realized_pnl_trade or 0.0)
        daily_pnl = total_equity - anchor_equity

        self.db.update_account(
            broker=BrokerMode.PAPER,
            cash_balance=cash_balance,
            realized_pnl=realized_pnl_total,
            peak_equity=peak_equity,
            max_drawdown_pct=max_drawdown_pct,
            daily_pnl=daily_pnl,
            daily_anchor_equity=anchor_equity,
            daily_anchor_date=anchor_date,
        )

        trade = TradeRecord(
            id=f"trd_{uuid4().hex[:16]}",
            symbol=norm_symbol,
            market=mkt,
            side=order_side,
            quantity=qty,
            price=exec_price,
            notional=notional,
            fee=fee,
            slippage=slippage_cost,
            realized_pnl=realized_pnl_trade,
            broker=BrokerMode.PAPER,
            order_id=f"ord_paper_{uuid4().hex[:12]}",
            signal_id=signal_id,
            is_manual=is_manual,
            reasoning=reasoning,
            executed_at=now,
        )
        self.db.insert_trade(trade)
        return trade, resulting_position

    async def close_position(
        self,
        symbol: str,
        market: Optional[MarketType] = None,
        reason: str = "Close position",
    ) -> Optional[TradeRecord]:
        norm_symbol = normalize_symbol(symbol, market)
        pos = self.db.get_position(norm_symbol, market)
        if pos is None:
            return None

        trade, _ = await self.execute_order(
            symbol=pos.symbol,
            market=pos.market,
            side=OrderSide.SELL,
            quantity=pos.quantity,
            is_manual=True,
            reasoning=reason,
        )
        return trade

    async def get_positions(
        self, market: Optional[MarketType] = None
    ) -> list[Position]:
        positions = self.db.list_positions(market=market)
        return [p for p in positions if p.broker == BrokerMode.PAPER]

    async def get_account_summary(self) -> dict[str, Any]:
        account = self.db.get_account(BrokerMode.PAPER)
        positions = await self.get_positions()
        initial_capital = float(account["initial_capital"])
        cash_balance = float(account["cash_balance"])
        positions_value = sum(p.market_value for p in positions)
        unrealized_pnl = sum(p.unrealized_pnl for p in positions)
        realized_pnl = float(account["realized_pnl"])
        total_equity = cash_balance + positions_value
        total_pnl = total_equity - initial_capital
        total_pnl_pct = (
            (total_pnl / initial_capital) * 100.0 if initial_capital > 0 else 0.0
        )
        daily_anchor = float(account["daily_anchor_equity"])
        daily_pnl = total_equity - daily_anchor
        daily_pnl_pct = (
            (daily_pnl / daily_anchor) * 100.0 if daily_anchor > 0 else 0.0
        )
        peak_equity = max(float(account["peak_equity"]), total_equity)
        current_dd = (
            ((peak_equity - total_equity) / peak_equity) * 100.0
            if peak_equity > 0
            else 0.0
        )
        max_drawdown_pct = max(float(account["max_drawdown_pct"]), current_dd)

        return {
            "broker": BrokerMode.PAPER.value,
            "initial_capital": initial_capital,
            "cash_balance": cash_balance,
            "positions_value": positions_value,
            "total_equity": total_equity,
            "realized_pnl": realized_pnl,
            "unrealized_pnl": unrealized_pnl,
            "total_pnl": total_pnl,
            "total_pnl_pct": total_pnl_pct,
            "daily_pnl": daily_pnl,
            "daily_pnl_pct": daily_pnl_pct,
            "peak_equity": peak_equity,
            "max_drawdown_pct": max_drawdown_pct,
            "open_positions_count": len(positions),
            "updated_at": account["updated_at"],
        }
