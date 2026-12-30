"""Volume indicators: OBV, VWAP (session / rolling), A/D line, Chaikin money flow."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from stm.indicators._core import as_f, ema, rolling_sum, safe_div, shift, sma
from stm.indicators.momentum import PPO, ppo


def obv(close, volume) -> np.ndarray:
    c, v = as_f(close), as_f(volume)
    sign = np.sign(c - shift(c))
    sign[0] = 0.0
    return np.cumsum(np.nan_to_num(sign) * np.nan_to_num(v))      # an unknown volume counts as 0


def vwap(high, low, close, volume, session=None) -> np.ndarray:
    """VWAP of typical price, reset at each new session id (e.g. trading date).

    session=None: anchored at the first bar (no reset)."""
    tp = (as_f(high) + as_f(low) + as_f(close)) / 3.0
    v = as_f(volume)
    pv = tp * v
    s = np.zeros(len(tp)) if session is None else np.asarray(session)
    if s.ndim != 1 or len(s) != len(tp):
        raise ValueError("session must be aligned with the bars")
    new = np.ones(len(s), dtype=bool)
    new[1:] = s[1:] != s[:-1]
    grp = np.cumsum(new) - 1
    starts = np.flatnonzero(new)

    def per_session(x):
        total = np.cumsum(x)
        return total - np.concatenate(([0.0], total[starts[1:] - 1]))[grp]

    bad = np.isnan(pv)                      # an unknown bar spoils its own session only
    out = safe_div(per_session(np.where(bad, 0.0, pv)), per_session(np.where(bad, 0.0, v)))
    return np.where(per_session(bad.astype(float)) > 0, np.nan, out)


def rolling_vwap(high, low, close, volume, n: int = 20) -> np.ndarray:
    tp = (as_f(high) + as_f(low) + as_f(close)) / 3.0
    v = as_f(volume)
    return safe_div(rolling_sum(tp * v, n), rolling_sum(v, n))


def _money_flow_multiplier(high, low, close) -> np.ndarray:
    h, lo, c = as_f(high), as_f(low), as_f(close)
    mfm = safe_div((c - lo) - (h - c), h - lo)
    return np.where((h - lo) == 0, 0.0, mfm)


def ad_line(high, low, close, volume) -> np.ndarray:
    """Accumulation / distribution line."""
    return np.cumsum(_money_flow_multiplier(high, low, close) * np.nan_to_num(as_f(volume)))


def cmf(high, low, close, volume, n: int = 20) -> np.ndarray:
    """Chaikin money flow."""
    v = as_f(volume)
    return safe_div(rolling_sum(_money_flow_multiplier(high, low, close) * v, n), rolling_sum(v, n))


def vwma(close, volume, n: int = 20) -> np.ndarray:
    c, v = as_f(close), as_f(volume)
    return safe_div(rolling_sum(c * v, n), rolling_sum(v, n))


class VolumeBars(NamedTuple):
    volume: np.ndarray
    average: np.ndarray


def volume_sma(volume, n: int = 20) -> VolumeBars:
    v = as_f(volume)
    return VolumeBars(v, sma(v, n))


def chaikin_osc(high, low, close, volume, fast: int = 3, slow: int = 10) -> np.ndarray:
    line = ad_line(high, low, close, volume)
    return ema(line, fast) - ema(line, slow)


def pvt(close, volume) -> np.ndarray:
    """Price volume trend."""
    c = as_f(close)
    return np.cumsum(np.nan_to_num(safe_div(c - shift(c), shift(c)) * as_f(volume)))


def force_index(close, volume, n: int = 13) -> np.ndarray:
    c = as_f(close)
    return ema((c - shift(c)) * as_f(volume), n)


def eom(high, low, volume, n: int = 14, div: float = 10000.0) -> np.ndarray:
    """Ease of movement."""
    h, lo = as_f(high), as_f(low)
    m = (h + lo) / 2.0
    return sma(safe_div(div * (m - shift(m)) * (h - lo), as_f(volume)), n)


class Klinger(NamedTuple):
    kvo: np.ndarray
    signal: np.ndarray


def klinger(high, low, close, volume, fast: int = 34, slow: int = 55, signal: int = 13) -> Klinger:
    tp = (as_f(high) + as_f(low) + as_f(close)) / 3.0
    v = as_f(volume)
    d = tp - shift(tp)
    sv = np.where(np.isnan(d), np.nan, np.where(d >= 0, v, -v))
    line = ema(sv, fast) - ema(sv, slow)
    return Klinger(line, ema(line, signal))


def pvo(volume, fast: int = 12, slow: int = 26, signal: int = 9) -> PPO:
    """Percentage volume oscillator."""
    return ppo(volume, fast, slow, signal)


class VolumeIndex(NamedTuple):
    line: np.ndarray
    average: np.ndarray


def _volume_index(close, volume, n: int, sign: float) -> VolumeIndex:
    c, v = as_f(close), as_f(volume)
    step = np.where(sign * (v - shift(v)) > 0, 100.0 * safe_div(c - shift(c), shift(c)), 0.0)
    line = 1000.0 + np.cumsum(np.nan_to_num(step))
    return VolumeIndex(line, ema(line, n))


def nvi(close, volume, n: int = 255) -> VolumeIndex:
    """Negative volume index: moves on bars with less volume than the one before."""
    return _volume_index(close, volume, n, -1.0)


def pvi(close, volume, n: int = 255) -> VolumeIndex:
    """Positive volume index: moves on bars with more volume than the one before."""
    return _volume_index(close, volume, n, 1.0)
