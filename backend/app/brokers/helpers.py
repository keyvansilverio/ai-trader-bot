"""Shared helpers for exchange broker credential resolution, rounding, and persistence."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any, Optional

from app.core.config import Settings
from app.core.crypto_vault import CredentialsVault
from app.db.database import Database, normalize_symbol
from app.models import MarketType, OrderSide, Position, TradeRecord

logger = logging.getLogger(__name__)


def resolve_broker_credentials(
    provider: str,
    is_testnet: bool,
    db: Optional[Database],
    settings: Settings,
) -> tuple[str, str, Optional[str], Optional[str]]:
    """Resolve `(api_key, api_secret, passphrase, base_url)` from vault first, then Settings."""
    prov = provider.strip().lower()
    if db is not None:
        row = db.get_broker_credentials(prov, is_testnet)
        if row is not None:
            try:
                vault = CredentialsVault(settings=settings)
                payload = vault.decrypt_payload(row["encrypted_payload"])
                api_key = str(payload.get("api_key") or "").strip()
                api_secret = str(payload.get("api_secret") or "").strip()
                passphrase_raw = payload.get("passphrase")
                passphrase = str(passphrase_raw).strip() if passphrase_raw else None
                base_url = row.get("base_url") or None
                if api_key and api_secret:
                    return api_key, api_secret, passphrase, base_url
            except Exception as exc:
                logger.warning("Failed to decrypt vault credentials for %s: %s", prov, exc)

    if prov == "toro":
        return (
            settings.toro_bridge_token.strip(),
            settings.toro_bridge_secret.strip(),
            None,
            settings.toro_bridge_url.strip().rstrip("/") or None,
        )
    if prov == "b3_mt5":
        return (
            settings.b3_mt5_bridge_token.strip(),
            settings.b3_mt5_bridge_secret.strip(),
            None,
            settings.b3_mt5_bridge_url.strip().rstrip("/") or None,
        )
    if prov == "mercadobitcoin":
        return (
            settings.mercadobitcoin_api_login.strip(),
            settings.mercadobitcoin_api_password.strip(),
            None,
            None,
        )
    if prov == "foxbit":
        return (
            settings.foxbit_api_key.strip(),
            settings.foxbit_api_secret.strip(),
            None,
            None,
        )
    if prov == "binance":
        return (
            settings.binance_api_key.strip(),
            settings.binance_api_secret.strip(),
            None,
            settings.binance_base_url.strip().rstrip("/") or None,
        )
    if prov == "bybit":
        return (
            settings.bybit_api_key.strip(),
            settings.bybit_api_secret.strip(),
            None,
            None,
        )
    if prov == "okx":
        return (
            settings.okx_api_key.strip(),
            settings.okx_api_secret.strip(),
            settings.okx_passphrase.strip() or None,
            None,
        )
    if prov == "kraken":
        return (
            settings.kraken_api_key.strip(),
            settings.kraken_api_secret.strip(),
            None,
            None,
        )
    return "", "", None, None


def round_step_down(quantity: float, step_size: float) -> tuple[float, str]:
    """Round `quantity` down to an exact multiple of `step_size` using Decimal."""
    qty_dec = Decimal(str(quantity))
    if step_size > 0:
        step_dec = Decimal(str(step_size))
        rounded_dec = (qty_dec // step_dec) * step_dec
    else:
        rounded_dec = qty_dec
    if rounded_dec <= 0:
        return 0.0, "0"
    formatted = format(rounded_dec.normalize(), "f")
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".") or "0"
    return float(rounded_dec), formatted


def format_quantity(quantity: float, precision: int = 8) -> str:
    """Format a float quantity without scientific notation or trailing zeros."""
    formatted = f"{float(quantity):.{precision}f}"
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted or "0"


def persist_exchange_fill(
    db: Optional[Database],
    trade: TradeRecord,
    position: Optional[Position],
    *,
    stop_loss: Optional[float] = None,
    take_profit: Optional[float] = None,
    trailing_stop_pct: Optional[float] = None,
) -> Optional[Position]:
    """Persist an exchange fill and update local SQLite position metadata so SL/TP survive."""
    if db is None:
        return position

    norm_symbol = normalize_symbol(trade.symbol, trade.market)
    existing = db.get_position(norm_symbol, trade.market)
    updated_trade = trade

    if trade.side == OrderSide.BUY and position is not None:
        if existing is not None and existing.broker == trade.broker:
            new_qty = existing.quantity + position.quantity
            new_cost = existing.cost_basis + position.cost_basis
            new_avg = (
                (existing.quantity * existing.avg_entry_price + position.quantity * position.avg_entry_price)
                / new_qty
                if new_qty > 0
                else position.avg_entry_price
            )
            market_value = new_qty * position.current_price
            unrealized_pnl = market_value - new_cost
            unrealized_pnl_pct = (unrealized_pnl / new_cost) * 100.0 if new_cost > 0 else 0.0
            merged_pos = position.model_copy(
                update={
                    "quantity": new_qty,
                    "avg_entry_price": new_avg,
                    "market_value": market_value,
                    "cost_basis": new_cost,
                    "unrealized_pnl": unrealized_pnl,
                    "unrealized_pnl_pct": unrealized_pnl_pct,
                    "stop_loss": stop_loss if stop_loss is not None else existing.stop_loss,
                    "take_profit": take_profit if take_profit is not None else existing.take_profit,
                    "opened_at": existing.opened_at,
                }
            )
        else:
            merged_pos = position.model_copy(
                update={
                    "stop_loss": stop_loss if stop_loss is not None else position.stop_loss,
                    "take_profit": take_profit if take_profit is not None else position.take_profit,
                }
            )
        db.upsert_position(merged_pos, trailing_stop_pct=trailing_stop_pct)
        db.insert_trade(updated_trade)
        return merged_pos

    if trade.side == OrderSide.SELL and existing is not None and existing.broker == trade.broker:
        sell_qty = min(trade.quantity, existing.quantity)
        sell_fraction = sell_qty / existing.quantity if existing.quantity > 0 else 1.0
        cost_sold = existing.cost_basis * sell_fraction
        realized = (trade.notional - trade.fee) - cost_sold
        updated_trade = trade.model_copy(update={"realized_pnl": realized})
        rem_qty = existing.quantity - trade.quantity
        if rem_qty <= 1e-8:
            db.delete_position(norm_symbol, trade.market)
            db.insert_trade(updated_trade)
            return None
        rem_cost = max(0.0, existing.cost_basis - cost_sold)
        market_value = rem_qty * trade.price
        unrealized_pnl = market_value - rem_cost
        unrealized_pnl_pct = (unrealized_pnl / rem_cost) * 100.0 if rem_cost > 0 else 0.0
        reduced_pos = existing.model_copy(
            update={
                "quantity": rem_qty,
                "current_price": trade.price,
                "market_value": market_value,
                "cost_basis": rem_cost,
                "unrealized_pnl": unrealized_pnl,
                "unrealized_pnl_pct": unrealized_pnl_pct,
                "updated_at": trade.executed_at,
            }
        )
        db.upsert_position(reduced_pos)
        db.insert_trade(updated_trade)
        return reduced_pos

    db.insert_trade(updated_trade)
    return position


def enrich_position_from_db(db: Optional[Database], pos: Position) -> Position:
    """Enrich an exchange-reported position with persisted entry price and SL/TP."""
    if db is None:
        return pos
    local = db.get_position(pos.symbol, pos.market)
    if local is None or local.broker != pos.broker:
        return pos
    avg_entry = local.avg_entry_price
    cost_basis = pos.quantity * avg_entry
    market_value = pos.quantity * pos.current_price
    unrealized_pnl = market_value - cost_basis
    unrealized_pnl_pct = (unrealized_pnl / cost_basis) * 100.0 if cost_basis > 0 else 0.0
    return pos.model_copy(
        update={
            "avg_entry_price": avg_entry,
            "cost_basis": cost_basis,
            "unrealized_pnl": unrealized_pnl,
            "unrealized_pnl_pct": unrealized_pnl_pct,
            "stop_loss": local.stop_loss,
            "take_profit": local.take_profit,
            "opened_at": local.opened_at,
        }
    )


def build_trade_and_position(
    *,
    trade_id: str,
    symbol: str,
    market: MarketType,
    side: OrderSide,
    quantity: float,
    price: float,
    notional: float,
    fee: float,
    broker: Any,
    order_id: str,
    signal_id: Optional[str],
    is_manual: bool,
    reasoning: str,
    now: Any,
    stop_loss: Optional[float] = None,
    take_profit: Optional[float] = None,
) -> tuple[TradeRecord, Optional[Position]]:
    """Construct standardized `TradeRecord` and optional `Position` for BUY fills."""
    trade = TradeRecord(
        id=trade_id,
        symbol=symbol,
        market=market,
        side=side,
        quantity=max(quantity, 1e-8),
        price=max(price, 1e-12),
        notional=notional,
        fee=fee,
        slippage=0.0,
        realized_pnl=None,
        broker=broker,
        order_id=order_id,
        signal_id=signal_id,
        is_manual=is_manual,
        reasoning=reasoning,
        executed_at=now,
    )
    position: Optional[Position] = None
    if side == OrderSide.BUY and quantity > 0:
        position = Position(
            symbol=symbol,
            market=market,
            side=OrderSide.BUY,
            quantity=quantity,
            avg_entry_price=price,
            current_price=price,
            market_value=quantity * price,
            cost_basis=quantity * price + fee,
            unrealized_pnl=-fee,
            unrealized_pnl_pct=0.0,
            stop_loss=stop_loss,
            take_profit=take_profit,
            broker=broker,
            opened_at=now,
            updated_at=now,
        )
    return trade, position
