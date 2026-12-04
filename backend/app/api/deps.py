"""FastAPI dependency injection and token authentication helpers."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import Depends, HTTPException, Request, WebSocket, status

if TYPE_CHECKING:
    from app.core.config import Settings
    from app.db.database import Database
    from app.engine.backtester import BacktestRunner
    from app.engine.trading_engine import TradingEngine
    from app.market.price_fetcher import PriceFetcher


@dataclass
class ServiceContainer:
    """Shared application services attached to FastAPI app state."""

    settings: "Settings"
    db: "Database"
    price_fetcher: "PriceFetcher"
    engine: "TradingEngine"
    backtester: "BacktestRunner"


def get_container(request: Request) -> ServiceContainer:
    """Retrieve the active ServiceContainer from FastAPI app state."""
    container: ServiceContainer | None = getattr(request.app.state, "container", None)
    if container is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service container is not initialized",
        )
    return container


def _extract_bearer_token(auth_header: str | None) -> str | None:
    """Parse a Bearer token from an Authorization header value."""
    if not auth_header:
        return None
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def verify_api_token(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> None:
    """Enforce Bearer token auth when APP_API_TOKEN is configured."""
    expected = (container.settings.app_api_token or "").strip()
    if not expected:
        return

    token = _extract_bearer_token(request.headers.get("Authorization"))
    if token is None or not hmac.compare_digest(token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def verify_ws_token(websocket: WebSocket, settings: "Settings") -> bool:
    """Validate optional API token on WebSocket /ws/live via query param or header."""
    expected = (settings.app_api_token or "").strip()
    if not expected:
        return True

    query_token = websocket.query_params.get("token")
    header_token = _extract_bearer_token(websocket.headers.get("Authorization"))
    candidate = (query_token or header_token or "").strip()
    if not candidate:
        return False
    return hmac.compare_digest(candidate, expected)
