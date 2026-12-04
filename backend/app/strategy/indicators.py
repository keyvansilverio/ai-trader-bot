"""Pure NumPy technical indicators over Candle sequences (no TA-Lib dependency)."""

from __future__ import annotations

from typing import Sequence

import numpy as np
from numpy.typing import NDArray

from app.models import Candle


def _to_float_array(values: Sequence[float] | NDArray[np.float64]) -> NDArray[np.float64]:
    """Convert a sequence of numeric values into a 1D float64 NumPy array."""
    arr = np.asarray(values, dtype=np.float64)
    if arr.ndim != 1:
        arr = arr.reshape(-1)
    return arr


def ema(values: Sequence[float] | NDArray[np.float64], period: int) -> NDArray[np.float64]:
    """Compute Exponential Moving Average (EMA) using standard alpha = 2 / (period + 1)."""
    if period <= 0:
        raise ValueError("EMA period must be positive.")
    arr = _to_float_array(values)
    n = arr.size
    out = np.full(n, np.nan, dtype=np.float64)
    if n == 0:
        return out
    if n < period:
        # Seed progressively with available mean so short histories degrade gracefully.
        alpha = 2.0 / (period + 1.0)
        out[0] = arr[0]
        for i in range(1, n):
            out[i] = alpha * arr[i] + (1.0 - alpha) * out[i - 1]
        return out

    alpha = 2.0 / (period + 1.0)
    out[period - 1] = float(np.mean(arr[:period]))
    for i in range(period, n):
        out[i] = alpha * arr[i] + (1.0 - alpha) * out[i - 1]
    return out


def rsi(values: Sequence[float] | NDArray[np.float64], period: int = 14) -> NDArray[np.float64]:
    """Compute Wilder's Relative Strength Index (RSI) in [0, 100]."""
    if period <= 0:
        raise ValueError("RSI period must be positive.")
    arr = _to_float_array(values)
    n = arr.size
    out = np.full(n, np.nan, dtype=np.float64)
    if n <= period:
        return out

    deltas = np.diff(arr)
    gains = np.where(deltas > 0.0, deltas, 0.0)
    losses = np.where(deltas < 0.0, -deltas, 0.0)

    avg_gain = float(np.mean(gains[:period]))
    avg_loss = float(np.mean(losses[:period]))

    def _calc_rsi(g: float, l: float) -> float:
        if l == 0.0 and g == 0.0:
            return 50.0
        if l == 0.0:
            return 100.0
        rs = g / l
        return 100.0 - (100.0 / (1.0 + rs))

    out[period] = _calc_rsi(avg_gain, avg_loss)
    for i in range(period, deltas.size):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i + 1] = _calc_rsi(avg_gain, avg_loss)
    return out


def macd(
    values: Sequence[float] | NDArray[np.float64],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """Compute MACD line, signal line, and histogram."""
    if fast <= 0 or slow <= 0 or signal <= 0:
        raise ValueError("MACD periods must be positive.")
    arr = _to_float_array(values)
    n = arr.size
    ema_fast = ema(arr, fast)
    ema_slow = ema(arr, slow)
    macd_line = ema_fast - ema_slow

    signal_line = np.full(n, np.nan, dtype=np.float64)
    valid_idx = np.flatnonzero(~np.isnan(macd_line))
    if valid_idx.size > 0:
        start = int(valid_idx[0])
        sig_valid = ema(macd_line[start:], signal)
        signal_line[start:] = sig_valid

    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def bollinger_bands(
    values: Sequence[float] | NDArray[np.float64],
    period: int = 20,
    num_std: float = 2.0,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """Compute Bollinger Bands (upper, middle, lower)."""
    if period <= 0:
        raise ValueError("Bollinger Band period must be positive.")
    arr = _to_float_array(values)
    n = arr.size
    upper = np.full(n, np.nan, dtype=np.float64)
    middle = np.full(n, np.nan, dtype=np.float64)
    lower = np.full(n, np.nan, dtype=np.float64)
    if n < period:
        return upper, middle, lower

    windows = np.lib.stride_tricks.sliding_window_view(arr, period)
    means = np.mean(windows, axis=1)
    stds = np.std(windows, axis=1, ddof=0)

    middle[period - 1 :] = means
    upper[period - 1 :] = means + num_std * stds
    lower[period - 1 :] = means - num_std * stds
    return upper, middle, lower


def atr(
    highs: Sequence[float] | NDArray[np.float64],
    lows: Sequence[float] | NDArray[np.float64],
    closes: Sequence[float] | NDArray[np.float64],
    period: int = 14,
) -> NDArray[np.float64]:
    """Compute Wilder's Average True Range (ATR)."""
    if period <= 0:
        raise ValueError("ATR period must be positive.")
    h = _to_float_array(highs)
    l = _to_float_array(lows)
    c = _to_float_array(closes)
    n = c.size
    out = np.full(n, np.nan, dtype=np.float64)
    if n == 0 or h.size != n or l.size != n:
        return out

    tr = np.empty(n, dtype=np.float64)
    tr[0] = h[0] - l[0]
    if n > 1:
        prev_c = c[:-1]
        tr[1:] = np.maximum.reduce(
            [
                h[1:] - l[1:],
                np.abs(h[1:] - prev_c),
                np.abs(l[1:] - prev_c),
            ]
        )

    if n < period:
        out[-1] = float(np.mean(tr))
        return out

    val = float(np.mean(tr[:period]))
    out[period - 1] = val
    for i in range(period, n):
        val = (val * (period - 1) + tr[i]) / period
        out[i] = val
    return out


def adx(
    highs: Sequence[float] | NDArray[np.float64],
    lows: Sequence[float] | NDArray[np.float64],
    closes: Sequence[float] | NDArray[np.float64],
    period: int = 14,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """Compute Average Directional Index (ADX), +DI, and -DI."""
    if period <= 0:
        raise ValueError("ADX period must be positive.")
    h = _to_float_array(highs)
    l = _to_float_array(lows)
    c = _to_float_array(closes)
    n = c.size
    adx_arr = np.full(n, np.nan, dtype=np.float64)
    plus_di = np.full(n, np.nan, dtype=np.float64)
    minus_di = np.full(n, np.nan, dtype=np.float64)

    if n <= period * 2 or h.size != n or l.size != n:
        return adx_arr, plus_di, minus_di

    up_move = np.diff(h)
    down_move = -np.diff(l)
    plus_dm = np.where((up_move > down_move) & (up_move > 0.0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0.0), down_move, 0.0)

    tr = np.maximum.reduce(
        [
            h[1:] - l[1:],
            np.abs(h[1:] - c[:-1]),
            np.abs(l[1:] - c[:-1]),
        ]
    )

    sm_tr = float(np.sum(tr[:period]))
    sm_plus = float(np.sum(plus_dm[:period]))
    sm_minus = float(np.sum(minus_dm[:period]))

    dx_series = np.full(n, np.nan, dtype=np.float64)
    for idx in range(period, n):
        if idx > period:
            i = idx - 1
            sm_tr = sm_tr - (sm_tr / period) + tr[i]
            sm_plus = sm_plus - (sm_plus / period) + plus_dm[i]
            sm_minus = sm_minus - (sm_minus / period) + minus_dm[i]

        p_di = 100.0 * (sm_plus / sm_tr) if sm_tr > 0.0 else 0.0
        m_di = 100.0 * (sm_minus / sm_tr) if sm_tr > 0.0 else 0.0
        plus_di[idx] = p_di
        minus_di[idx] = m_di
        di_sum = p_di + m_di
        dx_series[idx] = 100.0 * abs(p_di - m_di) / di_sum if di_sum > 0.0 else 0.0

    first_adx_idx = period * 2 - 1
    if first_adx_idx < n:
        adx_val = float(np.nanmean(dx_series[period : first_adx_idx + 1]))
        adx_arr[first_adx_idx] = adx_val
        for idx in range(first_adx_idx + 1, n):
            adx_val = (adx_val * (period - 1) + dx_series[idx]) / period
            adx_arr[idx] = adx_val

    return adx_arr, plus_di, minus_di


def volume_zscore(
    volumes: Sequence[float] | NDArray[np.float64],
    period: int = 20,
) -> NDArray[np.float64]:
    """Compute rolling volume Z-score over a lookback window."""
    if period <= 1:
        raise ValueError("Volume Z-score period must be > 1.")
    v = _to_float_array(volumes)
    n = v.size
    out = np.full(n, np.nan, dtype=np.float64)
    if n < period:
        return out

    windows = np.lib.stride_tricks.sliding_window_view(v, period)
    means = np.mean(windows, axis=1)
    stds = np.std(windows, axis=1, ddof=0)
    z = np.zeros_like(means, dtype=np.float64)
    np.divide(v[period - 1 :] - means, stds, out=z, where=stds > 1e-12)
    out[period - 1 :] = z
    return out


def _safe_last(arr: NDArray[np.float64], default: float = 0.0) -> float:
    """Return the last finite float from an array, or default if none."""
    if arr.size == 0:
        return default
    val = float(arr[-1])
    if np.isfinite(val):
        return val
    finite = arr[np.isfinite(arr)]
    return float(finite[-1]) if finite.size > 0 else default


def _safe_prev(arr: NDArray[np.float64], offset: int = 1, default: float = 0.0) -> float:
    """Return the value at -1 - offset if finite, else fallback."""
    idx = arr.size - 1 - offset
    if idx >= 0 and np.isfinite(arr[idx]):
        return float(arr[idx])
    return _safe_last(arr, default)


def compute_feature_snapshot(candles: Sequence[Candle]) -> dict[str, float]:
    """Compute a complete dictionary of current indicator features from Candle bars."""
    if not candles:
        return {}

    opens = np.array([c.open for c in candles], dtype=np.float64)
    highs = np.array([c.high for c in candles], dtype=np.float64)
    lows = np.array([c.low for c in candles], dtype=np.float64)
    closes = np.array([c.close for c in candles], dtype=np.float64)
    volumes = np.array([c.volume for c in candles], dtype=np.float64)

    close = float(closes[-1])
    prev_close = float(closes[-2]) if closes.size >= 2 else close

    ema_9 = ema(closes, 9)
    ema_21 = ema(closes, 21)
    ema_50 = ema(closes, 50)
    rsi_14 = rsi(closes, 14)
    macd_line, macd_signal, macd_hist = macd(closes, 12, 26, 9)
    bb_upper, bb_middle, bb_lower = bollinger_bands(closes, 20, 2.0)
    atr_14 = atr(highs, lows, closes, 14)
    adx_14, plus_di, minus_di = adx(highs, lows, closes, 14)
    vol_z = volume_zscore(volumes, 20)

    # Prior 20-bar range excluding the current candle for genuine breakout detection.
    lookback = min(20, max(0, highs.size - 1))
    if lookback > 0:
        range_high_20 = float(np.max(highs[-1 - lookback : -1]))
        range_low_20 = float(np.min(lows[-1 - lookback : -1]))
    else:
        range_high_20 = float(highs[-1])
        range_low_20 = float(lows[-1])

    bb_u = _safe_last(bb_upper, close)
    bb_m = _safe_last(bb_middle, close)
    bb_l = _safe_last(bb_lower, close)
    bb_width = (bb_u - bb_l) / bb_m if bb_m > 0.0 else 0.0
    bb_pos = (close - bb_l) / (bb_u - bb_l) if (bb_u - bb_l) > 1e-12 else 0.5

    atr_val = _safe_last(atr_14, close * 0.02)
    atr_pct = atr_val / close if close > 0.0 else 0.0

    return_1 = (close - prev_close) / prev_close if prev_close > 0.0 else 0.0
    ref_5 = float(closes[-6]) if closes.size >= 6 else float(closes[0])
    return_5 = (close - ref_5) / ref_5 if ref_5 > 0.0 else 0.0

    return {
        "close": close,
        "open": float(opens[-1]),
        "high": float(highs[-1]),
        "low": float(lows[-1]),
        "volume": float(volumes[-1]),
        "ema_9": _safe_last(ema_9, close),
        "ema_21": _safe_last(ema_21, close),
        "ema_50": _safe_last(ema_50, close),
        "ema_9_prev": _safe_prev(ema_9, 1, close),
        "ema_21_prev": _safe_prev(ema_21, 1, close),
        "rsi_14": _safe_last(rsi_14, 50.0),
        "rsi_14_prev": _safe_prev(rsi_14, 1, 50.0),
        "macd_line": _safe_last(macd_line, 0.0),
        "macd_signal": _safe_last(macd_signal, 0.0),
        "macd_hist": _safe_last(macd_hist, 0.0),
        "macd_hist_prev": _safe_prev(macd_hist, 1, 0.0),
        "bb_upper": bb_u,
        "bb_middle": bb_m,
        "bb_lower": bb_l,
        "bb_width": float(bb_width),
        "bb_pos": float(bb_pos),
        "atr_14": atr_val,
        "atr_pct": float(atr_pct),
        "adx_14": _safe_last(adx_14, 20.0),
        "plus_di": _safe_last(plus_di, 20.0),
        "minus_di": _safe_last(minus_di, 20.0),
        "volume_zscore": _safe_last(vol_z, 0.0),
        "range_high_20": range_high_20,
        "range_low_20": range_low_20,
        "return_1": float(return_1),
        "return_5": float(return_5),
        "candle_count": float(len(candles)),
    }
