"""Momentum / oscillators: RSI, Stochastic, Stoch RSI, Williams %R, CCI, ROC,
momentum, TSI, MFI, Connors RSI, IBS."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from stm.indicators._core import (
    as_f, check_len, ema, highest, lowest, nans, rma, rolling, rolling_sum, safe_div,
    shift, sma, windows, wma,
)


def rsi(x, n: int = 14) -> np.ndarray:
    """Wilder RSI. 100 when there are no losses in the window (also when flat), as TradingView."""
    x = as_f(x)
    d = x - shift(x)
    gain = rma(np.where(d > 0, d, np.where(np.isnan(d), np.nan, 0.0)), n)
    loss = rma(np.where(d < 0, -d, np.where(np.isnan(d), np.nan, 0.0)), n)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = 100.0 - 100.0 / (1.0 + gain / loss)
    out = np.where(loss == 0, 100.0, out)
    return np.where(np.isnan(gain) | np.isnan(loss), np.nan, out)


class Stoch(NamedTuple):
    k: np.ndarray
    d: np.ndarray


def _stoch_raw(c, h, lo, n):
    hh, ll = highest(h, n), lowest(lo, n)
    return 100.0 * safe_div(as_f(c) - ll, hh - ll)


def stochastic(high, low, close, k: int = 14, smooth_k: int = 3, d: int = 3) -> Stoch:
    """Slow stochastic: %K = SMA(raw, smooth_k), %D = SMA(%K, d)."""
    kk = sma(_stoch_raw(close, high, low, k), smooth_k)
    return Stoch(kk, sma(kk, d))


def stoch_rsi(close, rsi_n: int = 14, stoch_n: int = 14, k: int = 3, d: int = 3) -> Stoch:
    r = rsi(close, rsi_n)
    kk = sma(_stoch_raw(r, r, r, stoch_n), k)
    return Stoch(kk, sma(kk, d))


def williams_r(high, low, close, n: int = 14) -> np.ndarray:
    hh, ll = highest(high, n), lowest(low, n)
    return -100.0 * safe_div(hh - as_f(close), hh - ll)


def cci(high, low, close, n: int = 20) -> np.ndarray:
    tp = (as_f(high) + as_f(low) + as_f(close)) / 3.0
    mean = sma(tp, n)
    md = rolling(tp, n, lambda w, axis: np.mean(np.abs(w - w.mean(axis=axis, keepdims=True)), axis=axis))
    return safe_div(tp - mean, 0.015 * md)


def roc(x, n: int = 10) -> np.ndarray:
    """Rate of change in percent."""
    x = as_f(x)
    return 100.0 * (safe_div(x, shift(x, check_len(n))) - 1.0)


def momentum(x, n: int = 10) -> np.ndarray:
    x = as_f(x)
    return x - shift(x, check_len(n))


class TSI(NamedTuple):
    tsi: np.ndarray
    signal: np.ndarray


def tsi(close, long: int = 25, short: int = 13, signal: int = 13) -> TSI:
    c = as_f(close)
    m = c - shift(c)
    num = ema(ema(m, long), short)
    den = ema(ema(np.abs(m), long), short)
    t = 100.0 * safe_div(num, den)
    return TSI(t, ema(t, signal))


def mfi(high, low, close, volume, n: int = 14) -> np.ndarray:
    tp = (as_f(high) + as_f(low) + as_f(close)) / 3.0
    flow = tp * as_f(volume)
    d = tp - shift(tp)
    pos = np.where(d > 0, flow, 0.0)
    neg = np.where(d < 0, flow, 0.0)
    pos[0] = neg[0] = np.nan
    ps, ns = rolling_sum(pos, n), rolling_sum(neg, n)
    out = 100.0 - 100.0 / (1.0 + safe_div(ps, ns))
    out = np.where((ns == 0) & (ps > 0), 100.0, out)
    out = np.where((ns == 0) & (ps == 0), 50.0, out)
    return np.where(np.isnan(ps) | np.isnan(ns), np.nan, out)


def streak(x) -> np.ndarray:
    """Consecutive up (+) / down (-) closes; 0 on an unchanged close."""
    x = as_f(x)
    out = nans(len(x))
    s = 0.0
    for i in range(1, len(x)):
        if x[i] > x[i - 1]:
            s = s + 1 if s > 0 else 1
        elif x[i] < x[i - 1]:
            s = s - 1 if s < 0 else -1
        else:
            s = 0
        out[i] = s
    return out


def percent_rank(x, n: int) -> np.ndarray:
    """Share (0-100) of the previous n values that are <= the current value (as ta.percentrank)."""
    x = as_f(x)
    n = check_len(n)
    out = nans(len(x))
    if len(x) > n:
        w = windows(x, n + 1)
        cur = w[:, -1:]
        below = np.sum(w[:, :-1] <= cur, axis=1).astype(float)
        bad = np.isnan(w).any(axis=1)
        res = 100.0 * below / n
        res[bad] = np.nan
        out[n:] = res
    return out


def connors_rsi(close, rsi_n: int = 3, streak_n: int = 2, rank_n: int = 100) -> np.ndarray:
    c = as_f(close)
    return (rsi(c, rsi_n) + rsi(streak(c), streak_n) + percent_rank(roc(c, 1), rank_n)) / 3.0


def ibs(high, low, close) -> np.ndarray:
    """Internal bar strength (C - L) / (H - L); 0.5 on a zero-range bar."""
    h, lo, c = as_f(high), as_f(low), as_f(close)
    out = safe_div(c - lo, h - lo)
    return np.where((h - lo) == 0, 0.5, out)


def awesome(high, low, fast: int = 5, slow: int = 34) -> np.ndarray:
    m = (as_f(high) + as_f(low)) / 2.0
    return sma(m, fast) - sma(m, slow)


def accelerator(high, low, fast: int = 5, slow: int = 34, signal: int = 5) -> np.ndarray:
    ao = awesome(high, low, fast, slow)
    return ao - sma(ao, signal)


def cmo(x, n: int = 9) -> np.ndarray:
    """Chande momentum oscillator."""
    x = as_f(x)
    d = x - shift(x)
    up = rolling_sum(np.where(np.isnan(d), np.nan, np.maximum(d, 0.0)), n)
    down = rolling_sum(np.where(np.isnan(d), np.nan, np.maximum(-d, 0.0)), n)
    return 100.0 * safe_div(up - down, up + down)


def ultimate(high, low, close, fast: int = 7, mid: int = 14, slow: int = 28) -> np.ndarray:
    c = as_f(close)
    floor, top = np.minimum(as_f(low), shift(c)), np.maximum(as_f(high), shift(c))
    bp, rng = c - floor, top - floor
    a, b, d = (safe_div(rolling_sum(bp, n), rolling_sum(rng, n)) for n in (fast, mid, slow))
    return 100.0 * (4.0 * a + 2.0 * b + d) / 7.0


class PPO(NamedTuple):
    ppo: np.ndarray
    signal: np.ndarray
    hist: np.ndarray


def ppo(x, fast: int = 12, slow: int = 26, signal: int = 9) -> PPO:
    """Percentage price oscillator (MACD in % of the slow EMA)."""
    if fast >= slow:
        raise ValueError("fast must be < slow")
    s = ema(x, slow)
    line = 100.0 * safe_div(ema(x, fast) - s, s)
    sig = ema(line, signal)
    return PPO(line, sig, line - sig)


def coppock(close, long: int = 14, short: int = 11, n: int = 10) -> np.ndarray:
    return wma(roc(close, long) + roc(close, short), n)


class KST(NamedTuple):
    kst: np.ndarray
    signal: np.ndarray


def kst(close, r1: int = 10, r2: int = 15, r3: int = 20, r4: int = 30, s1: int = 10, s2: int = 10,
        s3: int = 10, s4: int = 15, signal: int = 9) -> KST:
    """Pring's Know Sure Thing."""
    line = sum(k * sma(roc(close, r), s) for k, r, s in ((1, r1, s1), (2, r2, s2), (3, r3, s3), (4, r4, s4)))
    return KST(line, sma(line, signal))


class Fisher(NamedTuple):
    fisher: np.ndarray
    trigger: np.ndarray


def fisher(high, low, n: int = 9) -> Fisher:
    m = (as_f(high) + as_f(low)) / 2.0
    hh, ll = highest(m, n), lowest(m, n)
    out = nans(len(m))
    v = f = 0.0
    for i in range(len(m)):
        span = hh[i] - ll[i]
        if not span > 0:                          # warmup or a flat window: start again
            v = f = 0.0
            continue
        v = 0.66 * ((m[i] - ll[i]) / span - 0.5) + 0.67 * v
        v = 0.999 if v > 0.99 else -0.999 if v < -0.99 else v
        f = 0.5 * np.log((1.0 + v) / (1.0 - v)) + 0.5 * f
        out[i] = f
    return Fisher(out, shift(out))


class RVGI(NamedTuple):
    rvgi: np.ndarray
    signal: np.ndarray


def _swma(x) -> np.ndarray:
    return (x + 2.0 * shift(x, 1) + 2.0 * shift(x, 2) + shift(x, 3)) / 6.0


def rvgi(open, high, low, close, n: int = 10) -> RVGI:
    """Relative vigor index."""
    line = safe_div(rolling_sum(_swma(as_f(close) - as_f(open)), n), rolling_sum(_swma(as_f(high) - as_f(low)), n))
    return RVGI(line, _swma(line))


class SMI(NamedTuple):
    smi: np.ndarray
    signal: np.ndarray


def smi(high, low, close, k: int = 10, d: int = 3, e: int = 3) -> SMI:
    """Stochastic momentum index."""
    hh, ll = highest(high, k), lowest(low, k)
    num = ema(ema(as_f(close) - (hh + ll) / 2.0, d), d)
    line = 200.0 * safe_div(num, ema(ema(hh - ll, d), d))
    return SMI(line, ema(line, e))


def bop(open, high, low, close) -> np.ndarray:
    """Balance of power."""
    return safe_div(as_f(close) - as_f(open), as_f(high) - as_f(low))


class ElderRay(NamedTuple):
    bull: np.ndarray
    bear: np.ndarray


def elder_ray(high, low, close, n: int = 13) -> ElderRay:
    e = ema(close, n)
    return ElderRay(as_f(high) - e, as_f(low) - e)
