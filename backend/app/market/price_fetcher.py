"""Async market data fetcher inspired by HKUDS/AI-Trader price_fetcher.py.

Supports:
- Crypto quotes & OHLCV candles via Binance public REST with Hyperliquid fallback
- US stock quotes & OHLCV candles via yfinance (threadpool) with Alpha Vantage fallback
- Exponential backoff retries, provider cooldowns on HTTP 429 / 5xx, and short TTL cache
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

import httpx
import yfinance as yf

from app.core.config import Settings, get_settings
from app.db.database import normalize_symbol
from app.models import Candle, MarketType, Quote, utc_now

logger = logging.getLogger(__name__)

_BINANCE_BASE_URL = "https://api.binance.com"
_BINANCE_VISION_URL = "https://data-api.binance.vision"
_HYPERLIQUID_INFO_URL = "https://api.hyperliquid.xyz/info"
_ALPHA_VANTAGE_URL = "https://www.alphavantage.co/query"

_TIMEFRAME_SECONDS: dict[str, int] = {
    "1m": 60,
    "3m": 180,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "2h": 7200,
    "4h": 14400,
    "1d": 86400,
}

_ALPHA_VANTAGE_INTERVALS: dict[str, str] = {
    "1m": "1min",
    "5m": "5min",
    "15m": "15min",
    "30m": "30min",
    "1h": "60min",
}


class PriceFetchError(RuntimeError):
    """Raised when all configured market-data providers fail for a symbol."""


class _ProviderHTTPError(RuntimeError):
    """Internal HTTP error carrying status code for retry/cooldown decisions."""

    def __init__(self, provider: str, status_code: Optional[int], message: str) -> None:
        super().__init__(message)
        self.provider = provider
        self.status_code = status_code


def _to_binance_symbol(symbol: str) -> str:
    norm = normalize_symbol(symbol, MarketType.CRYPTO)
    return norm.replace("/", "")


def _to_hyperliquid_coin(symbol: str) -> str:
    norm = normalize_symbol(symbol, MarketType.CRYPTO)
    if "/" in norm:
        return norm.split("/", 1)[0]
    return norm


class PriceFetcher:
    """Async multi-provider market quote and candle fetcher."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        client: Optional[httpx.AsyncClient] = None,
        max_retries: int = 2,
        backoff_base: float = 0.25,
        cooldown_seconds: float = 60.0,
        quote_ttl_seconds: float = 5.0,
        candle_ttl_seconds: float = 15.0,
        timeout_seconds: float = 10.0,
        yf_quote_fn: Optional[Callable[[str], Quote]] = None,
        yf_candles_fn: Optional[Callable[[str, str, int], list[Candle]]] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.cooldown_seconds = cooldown_seconds
        self.quote_ttl_seconds = quote_ttl_seconds
        self.candle_ttl_seconds = candle_ttl_seconds

        self._yf_quote_fn = yf_quote_fn
        self._yf_candles_fn = yf_candles_fn

        self._cooldowns: dict[str, float] = {}
        self._quote_cache: dict[tuple[str, str], tuple[float, Quote]] = {}
        self._candle_cache: dict[tuple[str, str, str, int], tuple[float, list[Candle]]] = {}

    async def aclose(self) -> None:
        """Close the owned httpx.AsyncClient if created internally."""
        if self._owns_client:
            await self._client.aclose()

    def clear_cache(self) -> None:
        """Clear in-memory quote and candle TTL caches."""
        self._quote_cache.clear()
        self._candle_cache.clear()

    def is_in_cooldown(self, provider: str) -> bool:
        """Return True if `provider` is currently in rate-limit/error cooldown."""
        until = self._cooldowns.get(provider)
        if until is None:
            return False
        if time.monotonic() >= until:
            self._cooldowns.pop(provider, None)
            return False
        return True

    def _trigger_cooldown(self, provider: str) -> None:
        self._cooldowns[provider] = time.monotonic() + self.cooldown_seconds

    async def _request_json(
        self,
        provider: str,
        method: str,
        url: str,
        *,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
    ) -> Any:
        """Execute an HTTP request with retries, exponential backoff, and 429/5xx cooldown."""
        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                response = await self._client.request(
                    method, url, params=params, json=json_body
                )
                if response.status_code in (403, 451):
                    self._trigger_cooldown(provider)
                    raise _ProviderHTTPError(
                        provider,
                        response.status_code,
                        f"{provider} HTTP {response.status_code}",
                    )
                if response.status_code == 429 or response.status_code >= 500:
                    raise _ProviderHTTPError(
                        provider,
                        response.status_code,
                        f"{provider} HTTP {response.status_code}",
                    )
                response.raise_for_status()
                return response.json()
            except _ProviderHTTPError as exc:
                last_exc = exc
                if exc.status_code in (403, 451):
                    raise
                if attempt < self.max_retries:
                    delay = self.backoff_base * (2**attempt)
                    if delay > 0:
                        await asyncio.sleep(delay)
                    continue
                self._trigger_cooldown(provider)
                raise
            except (httpx.HTTPError, ValueError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    delay = self.backoff_base * (2**attempt)
                    if delay > 0:
                        await asyncio.sleep(delay)
                    continue
                raise _ProviderHTTPError(provider, None, str(exc)) from exc

        assert last_exc is not None
        raise last_exc

    async def get_quote(self, symbol: str, market: MarketType | str) -> Quote:
        """Fetch the latest Quote for `symbol` in `market`, using cache and fallback."""
        mkt = market if isinstance(market, MarketType) else MarketType(market)
        norm = normalize_symbol(symbol, mkt)
        cache_key = (norm, mkt.value)

        cached = self._quote_cache.get(cache_key)
        if cached is not None:
            expires_at, quote = cached
            if time.monotonic() < expires_at:
                return quote

        errors: list[str] = []
        if mkt == MarketType.CRYPTO:
            quote = await self._get_crypto_quote(norm, errors)
        else:
            quote = await self._get_stock_quote(norm, mkt, errors)

        if quote is None:
            raise PriceFetchError(
                f"Failed to fetch quote for {norm} ({mkt.value}): {'; '.join(errors)}"
            )

        self._quote_cache[cache_key] = (
            time.monotonic() + self.quote_ttl_seconds,
            quote,
        )
        return quote

    async def get_quotes(
        self, items: list[tuple[str, MarketType | str]]
    ) -> list[Quote]:
        """Concurrently fetch quotes for a list of `(symbol, market)` pairs."""
        if not items:
            return []
        tasks = [self.get_quote(sym, mkt) for sym, mkt in items]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        quotes: list[Quote] = []
        for (sym, _), res in zip(items, results):
            if isinstance(res, Exception):
                logger.warning("Failed to fetch quote for %s: %s", sym, res)
            else:
                quotes.append(res)
        return quotes

    async def get_candles(
        self,
        symbol: str,
        market: MarketType | str,
        timeframe: str = "15m",
        limit: int = 120,
    ) -> list[Candle]:
        """Fetch OHLCV candles ordered oldest-first."""
        mkt = market if isinstance(market, MarketType) else MarketType(market)
        norm = normalize_symbol(symbol, mkt)
        cache_key = (norm, mkt.value, timeframe, int(limit))

        cached = self._candle_cache.get(cache_key)
        if cached is not None:
            expires_at, candles = cached
            if time.monotonic() < expires_at:
                return list(candles)

        errors: list[str] = []
        if mkt == MarketType.CRYPTO:
            candles = await self._get_crypto_candles(norm, timeframe, limit, errors)
        else:
            candles = await self._get_stock_candles(norm, mkt, timeframe, limit, errors)

        if candles is None:
            raise PriceFetchError(
                f"Failed to fetch candles for {norm} ({mkt.value}, {timeframe}): {'; '.join(errors)}"
            )

        self._candle_cache[cache_key] = (
            time.monotonic() + self.candle_ttl_seconds,
            list(candles),
        )
        return candles

    async def _get_crypto_quote(
        self, norm_symbol: str, errors: list[str]
    ) -> Optional[Quote]:
        if not self.is_in_cooldown("binance_public"):
            try:
                return await self._fetch_binance_quote(
                    norm_symbol, base_url=_BINANCE_BASE_URL, provider="binance_public"
                )
            except Exception as exc:
                errors.append(f"binance_public: {exc}")
        else:
            errors.append("binance_public: in cooldown")

        if not self.is_in_cooldown("binance_vision"):
            try:
                return await self._fetch_binance_quote(
                    norm_symbol, base_url=_BINANCE_VISION_URL, provider="binance_vision"
                )
            except Exception as exc:
                errors.append(f"binance_vision: {exc}")
        else:
            errors.append("binance_vision: in cooldown")

        if not self.is_in_cooldown("hyperliquid"):
            try:
                return await self._fetch_hyperliquid_quote(norm_symbol)
            except Exception as exc:
                errors.append(f"hyperliquid: {exc}")
        else:
            errors.append("hyperliquid: in cooldown")

        return None

    async def _get_crypto_candles(
        self, norm_symbol: str, timeframe: str, limit: int, errors: list[str]
    ) -> Optional[list[Candle]]:
        if not self.is_in_cooldown("binance_public"):
            try:
                return await self._fetch_binance_candles(
                    norm_symbol,
                    timeframe,
                    limit,
                    base_url=_BINANCE_BASE_URL,
                    provider="binance_public",
                )
            except Exception as exc:
                errors.append(f"binance_public: {exc}")
        else:
            errors.append("binance_public: in cooldown")

        if not self.is_in_cooldown("binance_vision"):
            try:
                return await self._fetch_binance_candles(
                    norm_symbol,
                    timeframe,
                    limit,
                    base_url=_BINANCE_VISION_URL,
                    provider="binance_vision",
                )
            except Exception as exc:
                errors.append(f"binance_vision: {exc}")
        else:
            errors.append("binance_vision: in cooldown")

        if not self.is_in_cooldown("hyperliquid"):
            try:
                return await self._fetch_hyperliquid_candles(
                    norm_symbol, timeframe, limit
                )
            except Exception as exc:
                errors.append(f"hyperliquid: {exc}")
        else:
            errors.append("hyperliquid: in cooldown")

        return None

    async def _get_stock_quote(
        self, norm_symbol: str, market: MarketType, errors: list[str]
    ) -> Optional[Quote]:
        yf_symbol = (
            f"{norm_symbol}.SA"
            if market == MarketType.B3_STOCK and not norm_symbol.endswith(".SA")
            else norm_symbol
        )
        if not self.is_in_cooldown("yfinance"):
            try:
                if self._yf_quote_fn is not None:
                    q = await asyncio.to_thread(self._yf_quote_fn, yf_symbol)
                    return q.model_copy(update={"symbol": norm_symbol, "market": market})
                return await asyncio.to_thread(
                    self._fetch_yfinance_quote_sync,
                    yf_symbol,
                    market=market,
                    norm_symbol=norm_symbol,
                )
            except Exception as exc:
                msg = str(exc).lower()
                if "429" in msg or "rate" in msg or "50" in msg:
                    self._trigger_cooldown("yfinance")
                errors.append(f"yfinance: {exc}")
        else:
            errors.append("yfinance: in cooldown")

        if market == MarketType.US_STOCK:
            if self.settings.alpha_vantage_api_key and not self.is_in_cooldown(
                "alpha_vantage"
            ):
                try:
                    return await self._fetch_alpha_vantage_quote(norm_symbol)
                except Exception as exc:
                    errors.append(f"alpha_vantage: {exc}")
            elif not self.settings.alpha_vantage_api_key:
                errors.append("alpha_vantage: api key not configured")
            else:
                errors.append("alpha_vantage: in cooldown")

        return None

    async def _get_stock_candles(
        self, norm_symbol: str, market: MarketType, timeframe: str, limit: int, errors: list[str]
    ) -> Optional[list[Candle]]:
        yf_symbol = (
            f"{norm_symbol}.SA"
            if market == MarketType.B3_STOCK and not norm_symbol.endswith(".SA")
            else norm_symbol
        )
        if not self.is_in_cooldown("yfinance"):
            try:
                if self._yf_candles_fn is not None:
                    raw_candles = await asyncio.to_thread(
                        self._yf_candles_fn, yf_symbol, timeframe, limit
                    )
                    return [
                        c.model_copy(update={"symbol": norm_symbol, "market": market})
                        for c in raw_candles
                    ]
                return await asyncio.to_thread(
                    self._fetch_yfinance_candles_sync,
                    yf_symbol,
                    timeframe,
                    limit,
                    market=market,
                    norm_symbol=norm_symbol,
                )
            except Exception as exc:
                msg = str(exc).lower()
                if "429" in msg or "rate" in msg or "50" in msg:
                    self._trigger_cooldown("yfinance")
                errors.append(f"yfinance: {exc}")
        else:
            errors.append("yfinance: in cooldown")

        if market == MarketType.US_STOCK:
            if self.settings.alpha_vantage_api_key and not self.is_in_cooldown(
                "alpha_vantage"
            ):
                try:
                    return await self._fetch_alpha_vantage_candles(
                        norm_symbol, timeframe, limit
                    )
                except Exception as exc:
                    errors.append(f"alpha_vantage: {exc}")
            elif not self.settings.alpha_vantage_api_key:
                errors.append("alpha_vantage: api key not configured")
            else:
                errors.append("alpha_vantage: in cooldown")

        return None

    async def _fetch_binance_quote(
        self,
        norm_symbol: str,
        *,
        base_url: str = _BINANCE_BASE_URL,
        provider: str = "binance_public",
    ) -> Quote:
        binance_sym = _to_binance_symbol(norm_symbol)
        data = await self._request_json(
            provider,
            "GET",
            f"{base_url}/api/v3/ticker/24hr",
            params={"symbol": binance_sym},
        )
        price = float(data["lastPrice"])
        bid = float(data["bidPrice"]) if float(data.get("bidPrice") or 0) > 0 else None
        ask = float(data["askPrice"]) if float(data.get("askPrice") or 0) > 0 else None
        change_pct = float(data.get("priceChangePercent") or 0.0)
        volume = float(data.get("volume") or 0.0)
        close_time = data.get("closeTime")
        ts = (
            datetime.fromtimestamp(close_time / 1000.0, tz=timezone.utc)
            if close_time
            else utc_now()
        )
        return Quote(
            symbol=norm_symbol,
            market=MarketType.CRYPTO,
            price=price,
            bid=bid,
            ask=ask,
            change_24h_pct=change_pct,
            volume_24h=volume,
            timestamp=ts,
            source=provider,
        )

    async def _fetch_binance_candles(
        self,
        norm_symbol: str,
        timeframe: str,
        limit: int,
        *,
        base_url: str = _BINANCE_BASE_URL,
        provider: str = "binance_public",
    ) -> list[Candle]:
        binance_sym = _to_binance_symbol(norm_symbol)
        rows = await self._request_json(
            provider,
            "GET",
            f"{base_url}/api/v3/klines",
            params={"symbol": binance_sym, "interval": timeframe, "limit": int(limit)},
        )
        candles: list[Candle] = []
        for row in rows:
            candles.append(
                Candle(
                    symbol=norm_symbol,
                    market=MarketType.CRYPTO,
                    timeframe=timeframe,
                    timestamp=datetime.fromtimestamp(row[0] / 1000.0, tz=timezone.utc),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[5]),
                )
            )
        candles.sort(key=lambda c: c.timestamp)
        return candles[-limit:]

    async def _fetch_hyperliquid_quote(self, norm_symbol: str) -> Quote:
        coin = _to_hyperliquid_coin(norm_symbol)
        payload = await self._request_json(
            "hyperliquid",
            "POST",
            _HYPERLIQUID_INFO_URL,
            json_body={"type": "metaAndAssetCtxs"},
        )
        if not isinstance(payload, list) or len(payload) < 2:
            raise ValueError("Unexpected Hyperliquid metaAndAssetCtxs response")

        universe = payload[0].get("universe", [])
        ctxs = payload[1]
        for meta, ctx in zip(universe, ctxs):
            if str(meta.get("name", "")).upper() == coin:
                raw_px = ctx.get("midPx") or ctx.get("markPx")
                if raw_px is None:
                    raise ValueError(f"Hyperliquid missing price for {coin}")
                price = float(raw_px)
                prev_px = float(ctx.get("prevDayPx") or 0.0)
                change_pct = (
                    ((price - prev_px) / prev_px) * 100.0 if prev_px > 0 else 0.0
                )
                volume = float(ctx.get("dayBaseVlm") or ctx.get("dayNtlVlm") or 0.0)
                return Quote(
                    symbol=norm_symbol,
                    market=MarketType.CRYPTO,
                    price=price,
                    change_24h_pct=change_pct,
                    volume_24h=volume,
                    timestamp=utc_now(),
                    source="hyperliquid",
                )
        raise ValueError(f"Coin {coin} not found in Hyperliquid universe")

    async def _fetch_hyperliquid_candles(
        self, norm_symbol: str, timeframe: str, limit: int
    ) -> list[Candle]:
        coin = _to_hyperliquid_coin(norm_symbol)
        tf_secs = _TIMEFRAME_SECONDS.get(timeframe, 900)
        end_ms = int(time.time() * 1000)
        start_ms = end_ms - tf_secs * (int(limit) + 5) * 1000
        rows = await self._request_json(
            "hyperliquid",
            "POST",
            _HYPERLIQUID_INFO_URL,
            json_body={
                "type": "candleSnapshot",
                "req": {
                    "coin": coin,
                    "interval": timeframe,
                    "startTime": start_ms,
                    "endTime": end_ms,
                },
            },
        )
        candles: list[Candle] = []
        for row in rows:
            candles.append(
                Candle(
                    symbol=norm_symbol,
                    market=MarketType.CRYPTO,
                    timeframe=timeframe,
                    timestamp=datetime.fromtimestamp(row["t"] / 1000.0, tz=timezone.utc),
                    open=float(row["o"]),
                    high=float(row["h"]),
                    low=float(row["l"]),
                    close=float(row["c"]),
                    volume=float(row["v"]),
                )
            )
        candles.sort(key=lambda c: c.timestamp)
        return candles[-limit:]

    @staticmethod
    def _fetch_yfinance_quote_sync(
        yf_symbol: str,
        *,
        market: MarketType = MarketType.US_STOCK,
        norm_symbol: Optional[str] = None,
    ) -> Quote:
        ticker = yf.Ticker(yf_symbol)
        hist = ticker.history(period="5d", interval="1d", auto_adjust=False)
        if hist is None or hist.empty:
            raise ValueError(f"yfinance returned empty data for {yf_symbol}")

        last_row = hist.iloc[-1]
        price = float(last_row["Close"])
        volume = float(last_row.get("Volume", 0.0) or 0.0)
        change_pct = 0.0
        if len(hist) >= 2:
            prev_close = float(hist.iloc[-2]["Close"])
            if prev_close > 0:
                change_pct = ((price - prev_close) / prev_close) * 100.0

        ts = hist.index[-1].to_pydatetime()
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        else:
            ts = ts.astimezone(timezone.utc)

        return Quote(
            symbol=norm_symbol or yf_symbol,
            market=market,
            price=price,
            change_24h_pct=change_pct,
            volume_24h=volume,
            timestamp=ts,
            source="yfinance",
        )

    @staticmethod
    def _fetch_yfinance_candles_sync(
        yf_symbol: str,
        timeframe: str,
        limit: int,
        *,
        market: MarketType = MarketType.US_STOCK,
        norm_symbol: Optional[str] = None,
    ) -> list[Candle]:
        yf_interval = "1h" if timeframe == "4h" else timeframe
        period_map = {
            "1m": "5d",
            "5m": "30d",
            "15m": "60d",
            "30m": "60d",
            "1h": "730d",
            "4h": "730d",
            "1d": "5y",
        }
        period = period_map.get(timeframe, "60d")
        ticker = yf.Ticker(yf_symbol)
        hist = ticker.history(period=period, interval=yf_interval, auto_adjust=False)
        if hist is None or hist.empty:
            raise ValueError(f"yfinance returned empty candles for {yf_symbol}")

        if timeframe == "4h":
            hist = (
                hist.resample("4h")
                .agg(
                    {
                        "Open": "first",
                        "High": "max",
                        "Low": "min",
                        "Close": "last",
                        "Volume": "sum",
                    }
                )
                .dropna()
            )

        out_symbol = norm_symbol or yf_symbol
        candles: list[Candle] = []
        for idx, row in hist.iterrows():
            ts = idx.to_pydatetime()
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            else:
                ts = ts.astimezone(timezone.utc)
            candles.append(
                Candle(
                    symbol=out_symbol,
                    market=market,
                    timeframe=timeframe,
                    timestamp=ts,
                    open=float(row["Open"]),
                    high=float(row["High"]),
                    low=float(row["Low"]),
                    close=float(row["Close"]),
                    volume=max(0.0, float(row.get("Volume", 0.0) or 0.0)),
                )
            )
        candles.sort(key=lambda c: c.timestamp)
        return candles[-limit:]

    async def _fetch_alpha_vantage_quote(self, norm_symbol: str) -> Quote:
        data = await self._request_json(
            "alpha_vantage",
            "GET",
            _ALPHA_VANTAGE_URL,
            params={
                "function": "GLOBAL_QUOTE",
                "symbol": norm_symbol,
                "apikey": self.settings.alpha_vantage_api_key,
            },
        )
        if "Note" in data or "Information" in data:
            self._trigger_cooldown("alpha_vantage")
            raise _ProviderHTTPError(
                "alpha_vantage", 429, data.get("Note") or data.get("Information")
            )
        gq = data.get("Global Quote") or {}
        if "05. price" not in gq:
            raise ValueError(f"Alpha Vantage missing quote for {norm_symbol}")

        price = float(gq["05. price"])
        volume = float(gq.get("06. volume") or 0.0)
        change_str = str(gq.get("10. change percent") or "0").rstrip("%")
        change_pct = float(change_str) if change_str else 0.0

        return Quote(
            symbol=norm_symbol,
            market=MarketType.US_STOCK,
            price=price,
            change_24h_pct=change_pct,
            volume_24h=volume,
            timestamp=utc_now(),
            source="alpha_vantage",
        )

    async def _fetch_alpha_vantage_candles(
        self, norm_symbol: str, timeframe: str, limit: int
    ) -> list[Candle]:
        if timeframe == "1d":
            params = {
                "function": "TIME_SERIES_DAILY",
                "symbol": norm_symbol,
                "outputsize": "compact" if limit <= 100 else "full",
                "apikey": self.settings.alpha_vantage_api_key,
            }
            series_key = "Time Series (Daily)"
        else:
            av_interval = _ALPHA_VANTAGE_INTERVALS.get(timeframe, "15min")
            params = {
                "function": "TIME_SERIES_INTRADAY",
                "symbol": norm_symbol,
                "interval": av_interval,
                "outputsize": "compact" if limit <= 100 else "full",
                "apikey": self.settings.alpha_vantage_api_key,
            }
            series_key = f"Time Series ({av_interval})"

        data = await self._request_json(
            "alpha_vantage", "GET", _ALPHA_VANTAGE_URL, params=params
        )
        if "Note" in data or "Information" in data:
            self._trigger_cooldown("alpha_vantage")
            raise _ProviderHTTPError(
                "alpha_vantage", 429, data.get("Note") or data.get("Information")
            )

        series = data.get(series_key)
        if not series:
            raise ValueError(f"Alpha Vantage missing {series_key} for {norm_symbol}")

        candles: list[Candle] = []
        for ts_str, bar in series.items():
            dt = datetime.fromisoformat(ts_str).replace(tzinfo=timezone.utc)
            candles.append(
                Candle(
                    symbol=norm_symbol,
                    market=MarketType.US_STOCK,
                    timeframe=timeframe,
                    timestamp=dt,
                    open=float(bar["1. open"]),
                    high=float(bar["2. high"]),
                    low=float(bar["3. low"]),
                    close=float(bar["4. close"]),
                    volume=float(bar["5. volume"]),
                )
            )
        candles.sort(key=lambda c: c.timestamp)
        return candles[-limit:]
