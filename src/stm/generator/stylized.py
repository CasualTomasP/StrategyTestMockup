"""Realism checks (stylized facts) for a generated series.

Targets follow the Market screen design:
  Return kurtosis > 3 · Return autocorr. ~ 0 · |r| autocorr. lag 1 > 0 ·
  Hurst exponent 0.42-0.58 · Annual vol 10-60 % (single US large caps: median 29 %)
Autocorrelation and Hurst are measured on volatility-standardised returns (a crash is not a built-in reversal).
Each check gets Pass / Watch / Fail. Bands: src/stm/calibration/realism_bands.md.
"""

from __future__ import annotations

import math

import numpy as np

PASS, WATCH, FAIL, NA = "Pass", "Watch", "Fail", "N/A"
MIN_REALISM_DAYS = 60     # fewer daily returns: the statistics are noise
CONFIDENT_DAYS = 250      # fewer: shown, but with a low-confidence note
HINTS = {
    "kurtosis": "Fat tails: real returns have more big moves than a bell curve (normal = 3). Below 3 the market is too calm and backtests understate tail risk.",
    "autocorr": "Does one day's return predict the next? In real markets barely (≈ 0). A large value is a built-in trend or reversal that strategies could exploit unrealistically.",
    "abs_autocorr": "Volatility clustering: big moves follow big moves. Should be positive; near 0 means calm and wild days are mixed at random, unlike real markets.",
    "hurst": "Memory of the price path: 0.5 = random walk, above 0.55 trending, below 0.45 mean-reverting. Outside the band, trend or mean-reversion strategies get an unrealistic edge.",
    "annual_vol": "Yearly size of price swings. Real large caps: 10–60 % (median 29 %); distressed small caps reach 100 % and only warn (Watch up to 150 %). Outside that, stops, sizing and costs behave unrealistically.",
}


def log_returns(close: np.ndarray) -> np.ndarray:
    close = np.asarray(close, dtype=float)
    return np.diff(np.log(close))


def kurtosis(r: np.ndarray) -> float:
    """Pearson kurtosis (normal = 3)."""
    r = r - r.mean()
    var = np.mean(r**2)
    return float(np.mean(r**4) / var**2) if var > 0 else float("nan")


def skew(r: np.ndarray) -> float:
    r = r - r.mean()
    var = np.mean(r**2)
    return float(np.mean(r**3) / var**1.5) if var > 0 else float("nan")


def autocorr(x: np.ndarray, lag: int = 1) -> float:
    x = np.asarray(x, dtype=float)
    if len(x) <= lag + 1:
        return float("nan")
    x = x - x.mean()
    den = np.dot(x, x)
    return float(np.dot(x[:-lag], x[lag:]) / den) if den > 0 else float("nan")


def hurst(r: np.ndarray, max_lag: int = 64) -> float:
    """Hurst exponent from the scaling of k-bar return dispersion: sd(k) ~ k^H.

    Returns are demeaned first so drift does not read as persistence.
    iid returns give ~0.5; trending > 0.5; mean-reverting < 0.5.
    """
    r = np.asarray(r, dtype=float)
    r = r - r.mean()
    n = len(r)
    if n < 32:
        return float("nan")
    walk = np.concatenate(([0.0], np.cumsum(r)))
    max_lag = min(max_lag, n // 8)
    lags = np.unique(np.round(np.geomspace(1, max_lag, 12)).astype(int))
    sds = np.array([np.std(walk[k:] - walk[:-k]) for k in lags])
    ok = sds > 0
    if ok.sum() < 3:
        return float("nan")
    slope = np.polyfit(np.log(lags[ok]), np.log(sds[ok]), 1)[0]
    return float(slope)


def standardise(r: np.ndarray, lam: float = 0.94, seed_n: int = 20) -> np.ndarray:
    """r_t / s_{t-1}: returns divided by the EWMA volatility known the day before (seeded with the first returns' variance)."""
    r = np.asarray(r, dtype=float)
    v = float(np.var(r[:seed_n])) if len(r) else 0.0
    out = np.empty(len(r))
    for i, x in enumerate(r.tolist()):
        out[i] = x / math.sqrt(v) if v > 0 else 0.0
        v = lam * v + (1.0 - lam) * x * x
    return out


def max_drawdown(close: np.ndarray) -> float:
    close = np.asarray(close, dtype=float)
    peak = np.maximum.accumulate(close)
    return float((close / peak - 1.0).min())


def _status(value: float, pass_ok: bool, watch_ok: bool) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return FAIL
    return PASS if pass_ok else WATCH if watch_ok else FAIL


def realism_checks(close: np.ndarray, bars_per_year: float) -> dict:
    """Stats + the five Market-screen checks for one series of DAILY closes."""
    r = log_returns(close)
    kurt = kurtosis(r)
    ac_raw, h_raw = autocorr(r, 1), hurst(r)
    z = standardise(r)
    ac, h = autocorr(z, 1), hurst(z)
    abs_ac = autocorr(np.abs(r), 1)
    ann_vol = float(np.std(r) * math.sqrt(bars_per_year))
    years = len(r) / bars_per_year
    total = float(close[-1] / close[0])
    ann_ret = total ** (1.0 / years) - 1.0 if years > 0 and total > 0 else float("nan")

    checks = [
        {"name": "Return kurtosis", "key": "kurtosis", "value": kurt, "target": "> 3",
         "status": _status(kurt, kurt > 3, kurt > 2.5)},
        {"name": "Return autocorr.", "key": "autocorr", "value": ac, "target": "≈ 0",
         "status": _status(ac, abs(ac) < max(0.06, 2 / math.sqrt(max(len(r), 1))),
                           abs(ac) < max(0.12, 3 / math.sqrt(max(len(r), 1))))},   # wider while the sample is short
        {"name": "|r| autocorr. lag 1", "key": "abs_autocorr", "value": abs_ac, "target": "> 0",
         "status": _status(abs_ac, abs_ac > 0.05, abs_ac > 0)},
        {"name": "Hurst exponent", "key": "hurst", "value": h, "target": "0.42–0.58",
         "status": _status(h, 0.42 <= h <= 0.58, 0.38 <= h <= 0.62)},
        {"name": "Annual vol", "key": "annual_vol", "value": ann_vol, "target": "10–60 %",
         "status": _status(ann_vol, 0.10 <= ann_vol <= 0.60, 0.06 <= ann_vol <= 1.50)},
    ]
    n = len(r)
    for c in checks:
        c["hint"] = HINTS[c["key"]]
        if n < MIN_REALISM_DAYS:
            c.update(status=NA, value=None, note=f"Needs {MIN_REALISM_DAYS}+ trading days of data (has {n}).")
        elif n < CONFIDENT_DAYS:
            c["note"] = "Low confidence: less than a year of data."
    return {
        "stats": {
            "kurtosis": kurt,
            "skew": skew(r),
            "autocorr": ac_raw,            # raw; the check uses the standardised value
            "autocorr_std": ac,
            "abs_autocorr": abs_ac,
            "hurst": h_raw,
            "hurst_std": h,
            "annual_vol": ann_vol,
            "annual_return": ann_ret,
            "max_drawdown": max_drawdown(close),
            "bars": int(len(close)),
        },
        "checks": checks,
    }


# -- candle and volume measures (plan 3 behaviour 6), used by generator/realism.py --------------------------------

CANDLE_MEASURES = ("range %", "range / ATR", "body / range", "upper wick", "lower wick", "close position",
                   "close near an end", "inside", "outside", "wide range", "narrow range", "gap (ATR)", "gap fill",
                   "zero-return", "volume spread", "volume persistence", "volume ~ range", "volume ~ return",
                   "volume first 30 min", "volume midday", "volume last 30 min")


def _atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, n: int = 14) -> np.ndarray:
    """ATR known before each bar (Wilder smoothing of the true range, shifted by one bar)."""
    prev = np.concatenate(([close[0]], close[:-1]))
    tr = (np.maximum(high, prev) - np.minimum(low, prev)).tolist()
    out = np.empty(len(tr))
    a = tr[0]
    for i, x in enumerate(tr):
        out[i] = a
        a += (x - a) / n
    return out


def _corr(a: np.ndarray, b: np.ndarray) -> float:
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 10 or a[ok].std() == 0 or b[ok].std() == 0:
        return float("nan")
    return float(np.corrcoef(a[ok], b[ok])[0, 1])


def candle_stats(o: np.ndarray, h: np.ndarray, lo: np.ndarray, c: np.ndarray, v: np.ndarray, day: np.ndarray,
                 slot: np.ndarray) -> dict:
    """Candle and volume measures of one symbol. `day` = session number of each bar, `slot` = minutes after the session
    open (all 0 for daily bars). Gaps are measured between sessions against the daily ATR; volume is compared inside its
    own time of day, so the U shape does not show up as spread or correlation."""
    pc = np.concatenate(([c[0]], c[:-1]))
    atr = _atr(h, lo, c)
    rng = h - lo
    has = rng > 0
    warm = slice(14, None)
    pos = np.divide(c - lo, rng, out=np.full(len(c), np.nan), where=has)[warm]
    share = lambda x: float(np.mean(x[warm]))
    over = lambda x: float(np.nanmean(np.divide(x, rng, out=np.full(len(c), np.nan), where=has)[warm]))
    out = {
        "range %": float(np.median((rng / pc)[warm]) * 100.0),
        "range / ATR": float(np.median((rng / np.where(atr > 0, atr, np.nan))[warm])),
        "body / range": over(np.abs(c - o)),
        "upper wick": over(h - np.maximum(o, c)),
        "lower wick": over(np.minimum(o, c) - lo),
        "close position": float(np.nanmean(pos)),
        "close near an end": float(np.mean((pos[~np.isnan(pos)] > 0.8) | (pos[~np.isnan(pos)] < 0.2))),
        "inside": share((h <= np.concatenate(([h[0]], h[:-1]))) & (lo >= np.concatenate(([lo[0]], lo[:-1])))),
        "outside": share((h > np.concatenate(([h[0]], h[:-1]))) & (lo < np.concatenate(([lo[0]], lo[:-1])))),
        "wide range": share(rng > 1.5 * atr),
        "narrow range": share(rng < 0.6 * atr),
        "zero-return": share(c == pc),
    }
    first = np.flatnonzero(np.concatenate(([True], day[1:] != day[:-1])))
    d_o, d_h = o[first], np.maximum.reduceat(h, first)
    d_l, d_c = np.minimum.reduceat(lo, first), c[np.concatenate((first[1:], [len(c)])) - 1]
    if len(first) > 5:
        d_atr = _atr(d_h, d_l, d_c)[1:]
        prev = d_c[:-1]
        gap = d_o[1:] - prev
        size = np.abs(gap) / np.where(d_atr > 0, d_atr, np.nan)
        out["gap (ATR)"] = float(np.nanmedian(size))
        big = size > 0.1
        filled = np.where(gap > 0, d_l[1:] <= prev, d_h[1:] >= prev)
        out["gap fill"] = float(filled[big].mean()) if big.sum() >= 3 else float("nan")
    else:
        out["gap (ATR)"] = out["gap fill"] = float("nan")

    ok = np.isfinite(v) & (v > 0)
    if ok.mean() < 0.9 or ok.sum() < 30:
        return out
    lv = np.log(np.where(ok, v, np.nan))
    lr = np.log(np.where(has, rng, np.nan) / pc)
    ar = np.abs(np.log(c / pc))
    ar[first] = np.abs(np.log(c[first] / o[first])) if len(first) < len(c) else ar[first]
    slots, inv = np.unique(slot, return_inverse=True)

    def within(x):              # minus the mean of the same time of day
        good = np.isfinite(x)
        mean = np.bincount(inv[good], x[good], len(slots)) / np.maximum(np.bincount(inv[good], minlength=len(slots)), 1)
        return x - mean[inv]

    z = within(lv)
    out["volume spread"] = float(np.nanstd(z))
    out["volume persistence"] = _corr(z[1:], z[:-1])
    out["volume ~ range"] = _corr(z, within(lr))
    out["volume ~ return"] = _corr(z, within(ar))
    if len(slots) > 1:
        end = slot.max() + 1
        total = float(np.nansum(v))
        for name, m in (("volume first 30 min", slot < 30), ("volume midday", (slot >= end * 0.4) & (slot < end * 0.7)),
                        ("volume last 30 min", slot >= end - 30)):
            out[name] = float(np.nansum(v[m]) / total) if m.any() else float("nan")
    return out
