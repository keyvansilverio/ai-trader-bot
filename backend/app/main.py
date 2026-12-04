"""FastAPI application entrypoint for AI Trader Bot API."""

from __future__ import annotations

import inspect
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.deps import ServiceContainer
from app.api.routes import public_router, router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import (
    BodySizeLimitMiddleware,
    CorrelationIdMiddleware,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
)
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
    settings_override: Settings | None = getattr(application.state, "settings_override", None)
    active_settings: Settings | None = getattr(application.state, "settings", None)
    owns_container = getattr(application.state, "container", None) is None

    if owns_container:
        settings = settings_override or active_settings or get_settings()
        application.state.container = _build_container(settings)

    try:
        yield
    finally:
        container: ServiceContainer | None = getattr(application.state, "container", None)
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


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    effective_settings = settings or get_settings()
    configure_logging()

    app_kwargs: dict[str, Any] = {
        "title": "AI Trader Bot API",
        "version": "0.1.0",
        "lifespan": lifespan,
        "docs_url": "/docs" if effective_settings.docs_enabled else None,
        "redoc_url": "/redoc" if effective_settings.docs_enabled else None,
        "openapi_url": "/openapi.json" if effective_settings.docs_enabled else None,
    }
    # Disable FastAPI's native OTEL auto-instrumentation when opentelemetry-api
    # is present with an incompatible _logs.get_logger signature.
    if "telemetry" in inspect.signature(FastAPI.__init__).parameters:
        app_kwargs["telemetry"] = {"tracing": False, "metrics": False, "logs": False}

    application = FastAPI(**app_kwargs)
    application.state.settings = effective_settings
    if settings is not None:
        application.state.settings_override = settings

    register_exception_handlers(application)

    # Middleware execution order (outermost added last):
    # CorrelationId -> SecurityHeaders -> TrustedHost -> CORS -> RateLimit -> BodySizeLimit
    application.add_middleware(BodySizeLimitMiddleware)
    application.add_middleware(RateLimitMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=effective_settings.cors_origins_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "X-Correlation-ID",
            "X-Request-ID",
        ],
        expose_headers=[
            "X-Correlation-ID",
            "X-Request-ID",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "Retry-After",
        ],
    )
    application.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=effective_settings.trusted_hosts_list,
    )
    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(CorrelationIdMiddleware)

    application.include_router(public_router)
    application.include_router(router)
    return application


app = create_app()
