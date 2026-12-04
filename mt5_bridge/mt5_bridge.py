"""Lightweight FastAPI bridge wrapping MetaTrader 5 for B3 brokers (Toro, Clear, Rico, XP, Genial)."""

from __future__ import annotations

import hmac
import inspect
import os
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field

try:
    import MetaTrader5 as _mt5_pkg  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - Windows-only package
    _mt5_pkg = None


class BridgeOrderRequest(BaseModel):
    """Order payload sent from AI Trader Bot backend to MT5 Bridge."""

    symbol: str = Field(..., min_length=1)
    side: Literal["buy", "sell"]
    quantity: float = Field(..., gt=0)
    stop_loss: float | None = Field(default=None, gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    comment: str = "AI Trader Bot"


def _get_mt5() -> Any:
    if _mt5_pkg is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MetaTrader5 Python package is not installed on this host (Windows required).",
        )
    if not _mt5_pkg.initialize():
        err = _mt5_pkg.last_error()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Failed to initialize MetaTrader 5 terminal: {err}",
        )
    return _mt5_pkg


def verify_bridge_auth(
    authorization: str | None = Header(default=None),
    x_mt5_secret: str | None = Header(default=None),
) -> None:
    """Enforce constant-time verification of MT5_BRIDGE_TOKEN and MT5_BRIDGE_SECRET."""
    expected_token = os.getenv("MT5_BRIDGE_TOKEN", "").strip()
    expected_secret = os.getenv("MT5_BRIDGE_SECRET", "").strip()
    if not expected_token or not expected_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MT5_BRIDGE_TOKEN and MT5_BRIDGE_SECRET must be configured on the bridge host.",
        )

    bearer = ""
    if authorization:
        parts = authorization.strip().split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            bearer = parts[1].strip()

    secret_hdr = (x_mt5_secret or "").strip()
    if not bearer or not hmac.compare_digest(bearer, expected_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing Bearer token",
        )
    if not secret_hdr or not hmac.compare_digest(secret_hdr, expected_secret):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing X-MT5-Secret",
        )


def create_bridge_app() -> FastAPI:
    """Create the FastAPI MT5 Bridge application."""
    app_kwargs: dict[str, Any] = {"title": "AI Trader Bot MT5 Bridge", "version": "1.0.0"}
    if "telemetry" in inspect.signature(FastAPI.__init__).parameters:
        app_kwargs["telemetry"] = {"tracing": False, "metrics": False, "logs": False}
    bridge_app = FastAPI(**app_kwargs)

    @bridge_app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "mt5_package_available": _mt5_pkg is not None}

    @bridge_app.get("/account", dependencies=[Depends(verify_bridge_auth)])
    def get_account() -> dict[str, Any]:
        mt5 = _get_mt5()
        info = mt5.account_info()
        if info is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"MT5 account_info unavailable: {mt5.last_error()}",
            )
        return {
            "login": getattr(info, "login", 0),
            "server": getattr(info, "server", ""),
            "currency": getattr(info, "currency", "BRL"),
            "balance": float(getattr(info, "balance", 0.0)),
            "equity": float(getattr(info, "equity", 0.0)),
            "free_margin": float(getattr(info, "margin_free", 0.0)),
            "trade_mode": getattr(info, "trade_mode", 0),
        }

    @bridge_app.get("/positions", dependencies=[Depends(verify_bridge_auth)])
    def get_positions() -> list[dict[str, Any]]:
        mt5 = _get_mt5()
        rows = mt5.positions_get() or []
        positions: list[dict[str, Any]] = []
        for pos in rows:
            pos_type = getattr(pos, "type", 0)
            side = "buy" if pos_type == getattr(mt5, "POSITION_TYPE_BUY", 0) else "sell"
            positions.append(
                {
                    "ticket": getattr(pos, "ticket", 0),
                    "symbol": str(getattr(pos, "symbol", "")).upper(),
                    "side": side,
                    "quantity": float(getattr(pos, "volume", 0.0)),
                    "avg_entry_price": float(getattr(pos, "price_open", 0.0)),
                    "current_price": float(getattr(pos, "price_current", 0.0)),
                    "unrealized_pnl": float(getattr(pos, "profit", 0.0)),
                    "stop_loss": float(getattr(pos, "sl", 0.0)) or None,
                    "take_profit": float(getattr(pos, "tp", 0.0)) or None,
                }
            )
        return positions

    @bridge_app.post("/order", dependencies=[Depends(verify_bridge_auth)])
    def place_order(req: BridgeOrderRequest) -> dict[str, Any]:
        mt5 = _get_mt5()
        symbol = req.symbol.strip().upper().removesuffix(".SA")
        if not mt5.symbol_select(symbol, True):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Symbol {symbol} unavailable in MetaTrader 5 terminal",
            )

        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"No market tick available for {symbol}",
            )

        is_buy = req.side == "buy"
        order_type = mt5.ORDER_TYPE_BUY if is_buy else mt5.ORDER_TYPE_SELL
        price = float(tick.ask if is_buy else tick.bid)
        request_payload: dict[str, Any] = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": float(req.quantity),
            "type": order_type,
            "price": price,
            "deviation": 20,
            "magic": 202612,
            "comment": req.comment[:31],
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": getattr(mt5, "ORDER_FILLING_RETURN", 2),
        }
        if req.stop_loss is not None:
            request_payload["sl"] = float(req.stop_loss)
        if req.take_profit is not None:
            request_payload["tp"] = float(req.take_profit)

        result = mt5.order_send(request_payload)
        if result is None or getattr(result, "retcode", -1) != getattr(mt5, "TRADE_RETCODE_DONE", 10009):
            retcode = getattr(result, "retcode", None)
            comment = getattr(result, "comment", mt5.last_error())
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"MT5 order rejected (retcode={retcode}): {comment}",
            )

        return {
            "order_id": str(getattr(result, "order", "")),
            "symbol": symbol,
            "side": req.side,
            "filled_qty": float(getattr(result, "volume", req.quantity) or req.quantity),
            "price": float(getattr(result, "price", price) or price),
        }

    @bridge_app.delete("/positions/{symbol}", dependencies=[Depends(verify_bridge_auth)])
    def close_position(symbol: str) -> dict[str, Any]:
        mt5 = _get_mt5()
        target_sym = symbol.strip().upper().removesuffix(".SA")
        rows = mt5.positions_get(symbol=target_sym) or []
        if not rows:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No open MT5 position for {target_sym}",
            )

        pos = rows[0]
        volume = float(getattr(pos, "volume", 0.0))
        is_long = getattr(pos, "type", 0) == getattr(mt5, "POSITION_TYPE_BUY", 0)
        close_type = mt5.ORDER_TYPE_SELL if is_long else mt5.ORDER_TYPE_BUY
        tick = mt5.symbol_info_tick(target_sym)
        price = (
            float(tick.bid if is_long else tick.ask)
            if tick
            else float(getattr(pos, "price_current", 0.0))
        )

        result = mt5.order_send(
            {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": target_sym,
                "position": getattr(pos, "ticket", 0),
                "volume": volume,
                "type": close_type,
                "price": price,
                "deviation": 20,
                "magic": 202612,
                "comment": "AI Trader Close",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": getattr(mt5, "ORDER_FILLING_RETURN", 2),
            }
        )
        if result is None or getattr(result, "retcode", -1) != getattr(mt5, "TRADE_RETCODE_DONE", 10009):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"MT5 close rejected: {getattr(result, 'comment', mt5.last_error())}",
            )

        return {
            "order_id": str(getattr(result, "order", "")),
            "symbol": target_sym,
            "filled_qty": float(getattr(result, "volume", volume) or volume),
            "price": float(getattr(result, "price", price) or price),
        }

    return bridge_app


app = create_bridge_app()

if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    host = os.getenv("MT5_BRIDGE_HOST", "127.0.0.1")
    port = int(os.getenv("MT5_BRIDGE_PORT", "8090"))
    uvicorn.run(app, host=host, port=port)
