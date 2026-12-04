"""Shared pytest fixtures for AI Trader Bot backend tests."""

from __future__ import annotations

import sys
from collections.abc import Generator
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.rate_limit import rate_limiter  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> Generator[None, None, None]:
    """Ensure rate-limiter buckets start clean before and after every test."""
    rate_limiter.reset()
    yield
    rate_limiter.reset()
