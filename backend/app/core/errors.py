"""Sanitized global exception handlers returning structured JSON with correlation_id."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.logging import get_correlation_id, redact_secrets

logger = logging.getLogger(__name__)


def _sanitize_validation_errors(errors: list[Any]) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    for err in errors:
        if not isinstance(err, dict):
            continue
        sanitized.append(
            {
                "loc": list(err.get("loc", [])),
                "msg": redact_secrets(str(err.get("msg", "Invalid input value."))),
                "type": str(err.get("type", "value_error")),
            }
        )
    return sanitized


def register_exception_handlers(app: FastAPI) -> None:
    """Register sanitized FastAPI exception handlers without leaking secrets or stack traces."""

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        cid = getattr(request.state, "correlation_id", None) or get_correlation_id()
        if isinstance(exc.detail, str):
            safe_detail: Any = redact_secrets(exc.detail)
            message = safe_detail
        else:
            safe_detail = "Request error."
            message = "Request error."

        # Preserve exact legacy 401 token error payload expected by existing API tests.
        if exc.status_code == 401 and safe_detail == "Invalid or missing API token":
            return JSONResponse(
                status_code=exc.status_code,
                headers=exc.headers,
                content={"detail": safe_detail},
            )

        return JSONResponse(
            status_code=exc.status_code,
            headers=exc.headers,
            content={
                "detail": safe_detail,
                "error": {
                    "code": f"HTTP_{exc.status_code}",
                    "message": message,
                    "correlation_id": cid,
                },
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        cid = getattr(request.state, "correlation_id", None) or get_correlation_id()
        sanitized = _sanitize_validation_errors(list(exc.errors()))
        return JSONResponse(
            status_code=422,
            content={
                "detail": sanitized,
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Invalid request payload.",
                    "correlation_id": cid,
                },
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        cid = getattr(request.state, "correlation_id", None) or get_correlation_id()
        logger.exception("Unhandled error on path %s", request.url.path, exc_info=exc)
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Internal server error.",
                "error": {
                    "code": "INTERNAL_SERVER_ERROR",
                    "message": "Internal server error.",
                    "correlation_id": cid,
                },
            },
        )
