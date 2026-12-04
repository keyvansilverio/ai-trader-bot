"""FastAPI application entrypoint for AI Trader Bot API."""

from __future__ import annotations

import inspect
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.deps import ServiceContainer
from app.api.routes import public_router, router
from app.core.config import Settings, get_settings
from app.db.database import Database
from app.engine.backtester import BacktestRunner
from app.engine.trading_engine import TradingEngine
from app.market.price_fetcher import PriceFetcher


def _build_container(settings: Settings) -> ServiceContainer:
    """Initialize SQLite schema and assemble the application service container."""
    db = Database(
        db_path=settings.database_path,
        initial_capital=settings.paper_initial_capital,
    )
    db.init_schema()
    price_fetcher = PriceFetcher(settings=settings)
    engine = TradingEngine(
        db=db,
        price_fetcher=price_fetcher,
        settings=settings,
    )
    backtester = BacktestRunner(
        price_fetcher=price_fetcher,
        settings=settings,
    )
    return ServiceContainer(
        settings=settings,
        db=db,
        price_fetcher=price_fetcher,
        engine=engine,
        backtester=backtester,
    )


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Initialize services on startup and stop bot / close resources on shutdown."""
    settings_override: Optional[Settings] = getattr(application.state, "settings_override", None)
    owns_container = getattr(application.state, "container", None) is None

    if owns_container:
        settings = settings_override or get_settings()
        application.state.container = _build_container(settings)

    try:
        yield
    finally:
        container: Optional[ServiceContainer] = getattr(application.state, "container", None)
        if container is not None:
            try:
                if container.engine.get_status().running:
                    await container.engine.stop()
            except Exception:
                pass
            if owns_container:
                try:
                    await container.price_fetcher.aclose()
                except Exception:
                    pass
                try:
                    container.db.close()
                except Exception:
                    pass


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app_kwargs: dict[str, Any] = {
        "title": "AI Trader Bot API",
        "version": "0.1.0",
        "lifespan": lifespan,
    }
    # Disable FastAPI's native OTEL auto-instrumentation when opentelemetry-api
    # is present with an incompatible _logs.get_logger signature.
    if "telemetry" in inspect.signature(FastAPI.__init__).parameters:
        app_kwargs["telemetry"] = {"tracing": False, "metrics": False, "logs": False}

    application = FastAPI(**app_kwargs)
    if settings is not None:
        application.state.settings_override = settings

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(public_router)
    application.include_router(router)
    return application


app = create_app()
