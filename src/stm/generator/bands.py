"""Real value vs the 10 / 50 / 90 % band of N synthetic seeds, for the daily realism statistics.

The real dataset is a saved market folder (bars_*.parquet) or the broad calibration set read from the stored 1Day
bars (`broad_bars`). Every seed is generated for the same number of symbols and years. `idx` rows are the INDEX,
`stk` rows the mean over the single stocks, `xs` rows the cross-section (p10 / p50 / p90 over the stocks).
In-band = the real value lies inside the seed 10-90 % band. Used by scripts/others/realism_bands.py and
`stm data calibrate --check`.

Intraday real markets (15Min / 1Min folders, timeframe from meta.json) get the bar statistics of `intraday_stats` instead
(`table` dispatches): intraday shape (open / last 30 min vs midday), bar volatility clustering, zero-return bars.
"""

from __future__ import annotations

import json
import math
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from stm.generator import MarketSpec, generate, labels as mlabels
from stm.generator.candles import TIMEFRAMES
from stm.generator.scenarios import Scenario
from stm.generator.stylized import autocorr, kurtosis, skew

TD = 252
CORR_WINDOW, CORR_STRIDE, DOWN_RETURN = 60, 5, -0.10
# History anchors (S&P 500 1928-2023, Hartford Funds): average bear ~289 calendar days (~200 trading days), average bull
# 988 calendar days (~680 trading days), 27 bears in ~96 years (2.8 per 10 y). Row name -> (seed statistic, anchor value).
ANCHORS = {"anchor bear episodes per 10 y": ("idx bear+crash episodes per 10 y", 2.8),
           "anchor bear length (days)": ("idx len bear (days)", 200.0),
           "anchor bull length (days)": ("idx len bull (days)", 680.0)}


def _regime_stats(df: pd.DataFrame) -> dict:
    """INDEX statistics of the true labels (labels.py) and of the drawdown path."""
    c = df["close"].to_numpy(float)
    years = (len(c) - 1) / TD
    lab = mlabels.label_bars(df)
    summ = mlabels.summary(df["timestamp"], lab)
    out = {f"share {g}": summ[g]["share"] for g in mlabels.TRUE_REGIMES}
    out["len bull (days)"], out["len bear (days)"] = summ["bull"]["mean_len_days"], summ["bear"]["mean_len_days"]
    union = np.asarray(lab == "bear") | np.asarray(lab == "crash")
    out["bear+crash episodes per 10 y"] = len(mlabels._runs(union)) * 10.0 / years
    dd = c / np.maximum.accumulate(c) - 1.0
    t = int(dd.argmin())
    p = int(c[:t + 1].argmax())
    rec = np.flatnonzero(c[t:] >= c[p])
    out["max drawdown"] = float(dd[t])
    out["worst 20d return"] = float((c[20:] / c[:-20]).min() - 1.0) if len(c) > 20 else math.nan
    out["days peak to trough"] = float(t - p)
    out["days trough to recovery"] = float(rec[0] if len(rec) else len(c) - 1 - t)   # unrecovered: to the end
    return out


def _stats(df: pd.DataFrame, single_stock: bool) -> dict:
    c = df["close"].to_numpy(float)
    r = np.diff(np.log(c))
    rng = np.log(df["high"].to_numpy(float) / df["low"].to_numpy(float))
    out = {
        "drift (CAGR)": (c[-1] / c[0]) ** (TD / len(r)) - 1.0,
        "vol": r.std() * math.sqrt(TD),
        "kurtosis": kurtosis(r),
        "skew": skew(r),
        "ac r lag1": autocorr(r, 1),
        "ac r lag2": autocorr(r, 2),
        "ac r lag5": autocorr(r, 5),
        "ac abs(r) lag1": autocorr(np.abs(r), 1),
        "ac abs(r) lag5": autocorr(np.abs(r), 5),
        "ac abs(r) lag20": autocorr(np.abs(r), 20),
        "ac abs(r) lag60": autocorr(np.abs(r), 60),
        "leverage corr(r_t, r2_t+1)": float(np.corrcoef(r[:-1], r[1:] ** 2)[0, 1]),
        "range autocorr lag1": autocorr(rng, 1),
        "corr(range_t, abs(r_t+1))": float(np.corrcoef(rng[1:-1], np.abs(r[1:]))[0, 1]),
        "overnight var share": float(np.var(np.log(df["open"].to_numpy(float)[1:] / c[:-1])) / np.var(r)),
    }
    if single_stock:
        w = np.diff(np.log(c[::5]))
        out["weekly ac lag1"] = autocorr(w, 1)
    else:
        out.update(_regime_stats(df))
    return out


def corr60(bars: dict[str, pd.DataFrame]) -> dict:
    """Average pairwise correlation of the stocks over rolling 60-day windows (equal-weight trick: fast, handles ragged
    spans since a window uses only the symbols with full data). Median over all windows, mean over the down windows
    (INDEX 60-day return < -10 %), their ratio."""
    rets = pd.DataFrame({s: pd.Series(np.diff(np.log(b["close"].to_numpy(float))), index=pd.DatetimeIndex(b["timestamp"][1:]))
                         for s, b in bars.items() if s != "INDEX"})
    ib = bars["INDEX"]
    ir = pd.Series(np.diff(np.log(ib["close"].to_numpy(float))), index=pd.DatetimeIndex(ib["timestamp"][1:])).reindex(rets.index).fillna(0.0).to_numpy()
    R = rets.to_numpy()
    allw, down = [], []
    for e in range(CORR_WINDOW, len(R) + 1, CORR_STRIDE):
        win = R[e - CORR_WINDOW:e]
        x = win[:, ~np.isnan(win).any(axis=0)]
        m = x.shape[1]
        if m < 5:
            continue
        w2sd2 = (x.var(axis=0, ddof=1)).sum() / m ** 2
        den = (x.std(axis=0, ddof=1).sum() / m) ** 2 - w2sd2
        rho = (x.mean(axis=1).var(ddof=1) - w2sd2) / den
        allw.append(rho)
        if math.expm1(ir[e - CORR_WINDOW:e].sum()) < DOWN_RETURN:
            down.append(rho)
    med = float(np.median(allw)) if allw else math.nan
    dm = float(np.mean(down)) if down else math.nan
    return {"xs corr60 median": med, "xs corr60 down mean": dm, "xs corr60 down/all": dm / med if down and med else math.nan,
            "_down_windows": float(len(down))}


def market_stats(bars: dict[str, pd.DataFrame]) -> tuple[dict, dict]:
    idx = {f"idx {k}": v for k, v in _stats(bars["INDEX"], False).items()}
    per = [_stats(b, True) for s, b in bars.items() if s != "INDEX"]
    stk = {f"stk {k}": float(np.nanmean([p[k] for p in per])) for k in per[0]}
    return idx, stk


def real_bars(folder: Path) -> dict[str, pd.DataFrame]:
    return {f.stem[5:]: pd.read_parquet(f) for f in sorted(folder.glob("bars_*.parquet"))}


def _rows(real: dict, runs: list[dict]) -> list[tuple]:
    rows = []
    for k, v in real.items():
        if k.startswith("_"):
            continue
        col = np.array([r[k] for r in runs], float)
        p10, p50, p90 = np.nanpercentile(col, [10, 50, 90]) if not np.isnan(col).all() else (math.nan,) * 3
        rows.append((k, v, p10, p50, p90, bool(p10 <= v <= p90)))
    for name, (stat, v) in ANCHORS.items():
        if stat not in runs[0]:
            continue
        p10, p50, p90 = np.nanpercentile(np.array([r[stat] for r in runs], float), [10, 50, 90])
        rows.append((name, v, p10, p50, p90, bool(p10 <= v <= p90)))
    return rows


def _generate(preset: str | Scenario, n_sym: int, years: float, seed: int, timeframe: str = "1Day", start: str | None = None):
    scen = preset if isinstance(preset, Scenario) else None
    spec = MarketSpec(preset=scen.name if scen else preset, symbols=n_sym, years=years, seed=seed, timeframe=timeframe,
                      **({"start": start} if start else {}))
    return generate(spec, scenario=scen)


def _seed_stats(preset, n_sym: int, years: float, seed: int) -> dict:
    m = _generate(preset, n_sym, years, seed)
    idx, stk = market_stats(m.bars)
    return {**idx, **stk, **corr60(m.bars)}


# -- intraday bars (15Min / 1Min) ---------------------------------------------------------------------------------

OPEN_MIN, LAST_MIN, MID_MIN = 30, 360, (150, 270)     # minutes after the open: first 30, last 30, midday window


def _ac_rows(a: np.ndarray) -> float:
    """Lag-1 autocorrelation of a (days, bars) array, pairs inside a day only."""
    return float(np.corrcoef(a[:, :-1].ravel(), a[:, 1:].ravel())[0, 1])


def _bar_stats(df: pd.DataFrame, bpd: int, minutes: int) -> dict:
    """Bar statistics of one symbol. Bar return = close to close inside the session (the first bar of a day has none: its
    open sits behind the overnight gap); volume ratios use every bar."""
    o, c, v = (df[k].to_numpy(float) for k in ("open", "close", "volume"))
    nd = len(c) // bpd
    o, c, v = (x[:nd * bpd].reshape(nd, bpd) for x in (o, c, v))
    r = np.log(c[:, 1:] / c[:, :-1])
    a = np.abs(r)
    t = np.arange(bpd) * minutes                   # bar start, minutes after the open
    t1 = t[1:]
    head, tail, mid = t1 < OPEN_MIN, t1 >= LAST_MIN, (t1 >= MID_MIN[0]) & (t1 < MID_MIN[1])
    vh, vm = v[:, t < OPEN_MIN], v[:, (t >= MID_MIN[0]) & (t < MID_MIN[1])]
    season = a.mean(axis=0)
    gap = np.log(o[1:, 0] / c[:-1, -1])
    day = np.log(c[1:, -1] / c[:-1, -1])
    return {
        "ac abs(r) lag1 (bar)": _ac_rows(a),
        "ac abs(r) lag1 (bar, deseasonalised)": _ac_rows(a / np.where(season > 0, season, 1.0)),
        "abs(r) open30/midday": float(a[:, head].mean() / a[:, mid].mean()),
        "abs(r) last30/midday": float(a[:, tail].mean() / a[:, mid].mean()),
        "volume open30/midday": float(vh.mean() / vm.mean()),
        "zero-return share": float((r == 0).mean()),
        "ac r lag1 (bar)": _ac_rows(r),
        "overnight var share": float(np.var(gap) / np.var(day)) if nd > 2 else math.nan,
        "vol (annual)": float(r.std() * math.sqrt(TD * bpd)),
    }


def intraday_stats(bars: dict[str, pd.DataFrame], timeframe: str) -> dict:
    """`stk` rows = mean over the single stocks of the bar statistics (see `_bar_stats`); `idx` = INDEX bar volatility only."""
    minutes = TIMEFRAMES[timeframe][0]
    bpd = 390 // minutes
    per = [_bar_stats(b, bpd, minutes) for k, b in bars.items() if k != "INDEX"]
    out = {f"stk {k}": float(np.nanmean([p[k] for p in per])) for k in per[0]}
    out["idx vol (annual)"] = _bar_stats(bars["INDEX"], bpd, minutes)["vol (annual)"]
    return out


def intraday_table(real_dir: Path, preset, seeds: int) -> tuple[list[tuple], int, dict]:
    """Saved real intraday market folder vs seeds of the same timeframe, number of sessions and stocks."""
    meta = json.loads((real_dir / "meta.json").read_text(encoding="utf-8"))
    tf, nd = meta["timeframe"], int(meta["n_days"])
    bars = real_bars(real_dir)
    n_sym = len(bars) - 1
    real = intraday_stats(bars, tf)
    start = str(meta["first_timestamp"])[:10]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        runs = [intraday_stats(_generate(preset, n_sym, nd / TD, s, tf, start).bars, tf) for s in range(1, seeds + 1)]
    return _rows(real, runs), len(runs), {"stocks": n_sym, "down_windows_real": 0.0, "timeframe": tf, "sessions": nd}


def table(real_dir: Path, preset, seeds: int, years: float | None) -> tuple[list[tuple], int, dict]:
    """Saved real market folder vs seeds. Returns (rows, seeds, info)."""
    if json.loads((real_dir / "meta.json").read_text(encoding="utf-8")).get("timeframe", "1Day") != "1Day":
        return intraday_table(real_dir, preset, seeds)
    bars = real_bars(real_dir)
    n_sym = len(bars) - 1
    years = years or (len(bars["INDEX"]) - 1) / TD
    idx, stk = market_stats(bars)
    real = {**idx, **stk, **corr60(bars)}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        runs = [_seed_stats(preset, n_sym, years, s) for s in range(1, seeds + 1)]
    return _rows(real, runs), len(runs), {"stocks": n_sym, "down_windows_real": real["_down_windows"]}


# -- broad universe (calibration set from datasets.yaml, stored 1Day bars) ---------------------------------------

WINDOW = ("2016-12-01", "2026-12-12")
XS = ["drift (CAGR)", "vol", "kurtosis", "ac r lag1", "ac r lag2", "weekly ac lag1", "ac abs(r) lag1", "overnight var share"]


def broad_bars(root: Path) -> dict[str, pd.DataFrame]:
    """INDEX (SPY) + the usable calibration symbols; the hygiene rules of knowledge 23 applied."""
    from stm.marketdata import build, store
    out = {}
    for s, v in build.datasets()["symbols"].items():
        if s != "SPY" and "calib" not in v:
            continue
        b = store.read_bars(root, "alpaca", s, "1Day")
        b = b[(b["timestamp"] >= WINDOW[0]) & (b["timestamp"] < WINDOW[1])].reset_index(drop=True)
        jump = np.where(np.abs(np.diff(np.log(b["close"].to_numpy(float)))) > 1.5)[0] if len(b) else []
        if len(jump):                                    # new company under an old ticker: keep the first one
            b = b.iloc[: jump[0] + 1]
        if v.get("calib", {}).get("end") == "a":       # the price sticks to the deal price at the end
            b = b.iloc[:-60]
        if len(b) >= 250:
            out["INDEX" if s == "SPY" else s] = b
    return out


def _xs(bars: dict[str, pd.DataFrame]) -> dict:
    """INDEX statistics, cross-section percentiles of the per-stock ones, beta / corr to the INDEX."""
    idx = {f"idx {k}": v for k, v in _stats(bars["INDEX"], False).items()}
    stocks = [b for s, b in bars.items() if s != "INDEX"]
    per = [_stats(b, True) for b in stocks]
    out = dict(idx)
    for k in XS:
        col = np.array([p[k] for p in per], float)
        for q in (10, 50, 90):
            out[f"xs {k} p{q}"] = float(np.nanpercentile(col, q))
    d = np.array([p["drift (CAGR)"] for p in per])
    out["xs share CAGR < 0"], out["xs share CAGR < 2 %"] = float((d < 0).mean()), float((d < 0.02).mean())
    ir = pd.Series(np.log(bars["INDEX"]["close"].to_numpy(float)), index=pd.DatetimeIndex(bars["INDEX"]["timestamp"])).diff()
    beta, corr = [], []
    for b in stocks:
        r = pd.Series(np.log(b["close"].to_numpy(float)), index=pd.DatetimeIndex(b["timestamp"])).diff()
        j = pd.concat([ir, r], axis=1, join="inner").dropna().to_numpy()
        beta.append(np.cov(j[:, 0], j[:, 1])[0, 1] / np.var(j[:, 0], ddof=1))
        corr.append(np.corrcoef(j[:, 0], j[:, 1])[0, 1])
    for q in (10, 50, 90):
        out[f"xs beta p{q}"], out[f"xs corr p{q}"] = float(np.percentile(beta, q)), float(np.percentile(corr, q))
    return {**out, **corr60(bars)}


def broad_table(root: Path, preset, seeds: int) -> tuple[list[tuple], int, dict]:
    """The broad real set vs seeds (`preset` = a name or a Scenario). Returns (rows, seeds, info)."""
    bars = broad_bars(root)
    n_sym = len(bars) - 1
    real = _xs(bars)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        runs = [_xs(_generate(preset, n_sym, 10.0, s).bars) for s in range(1, seeds + 1)]
    n_down = int(sum(not math.isnan(r["xs corr60 down mean"]) for r in runs))
    return _rows(real, runs), len(runs), {"stocks": n_sym, "down_windows_real": real["_down_windows"],
                                           "seeds_with_down_window": n_down}


def format_table(rows: list[tuple], name: str, n: int) -> str:
    lines = [f"{'statistic':<34}{'real':>9}{'p10':>9}{'p50':>9}{'p90':>9}  in band   ({name}, {n} seeds)"]
    lines += [f"{k:<34}{v:>9.3f}{p10:>9.3f}{p50:>9.3f}{p90:>9.3f}  {'yes' if ok else 'NO'}" for k, v, p10, p50, p90, ok in rows]
    lines.append(f"in band: {sum(r[5] for r in rows)} of {len(rows)}")
    return "\n".join(lines)
