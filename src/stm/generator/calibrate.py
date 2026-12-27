"""Calibrate a preset from any daily OHLCV CSV (used for statistics only, never replayed).

Fits:
- regimes: bars labelled by trailing 60-day return / volatility (crash = large
  drawdown in a high-vol window), then per-regime drift, volatility, mean
  run length and transition frequencies;
- GARCH(1,1) alpha / beta by Gaussian quasi-maximum likelihood (grid search);
- Student-t degrees of freedom from the kurtosis of GARCH-standardised returns;
- jump intensity / size from |standardised return| > 4;
- overnight gap share of variance (needs an `open` column);
- mean-reversion strength in Range from the lag-1 autocorrelation of log
  price deviations from a 60-day moving average.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from stm.generator.regimes import REGIMES, RegimeSpec
from stm.generator.scenarios import ProcessSpec, Scenario

TD = 252
ABS_AC_WINDOWS = (10 * TD, 5 * TD, TD)    # trailing windows (days) over which the stock |r| autocorrelation is matched


def read_ohlcv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    cols = {c.lower().strip(): c for c in df.columns}
    if "close" not in cols:
        for alt in ("adj close", "adj_close", "price"):
            if alt in cols:
                cols["close"] = cols[alt]
                break
    if "close" not in cols:
        raise ValueError("CSV needs a 'close' column")
    out = pd.DataFrame({"close": pd.to_numeric(df[cols["close"]], errors="coerce")})
    for c in ("open", "high", "low", "volume"):
        if c in cols:
            out[c] = pd.to_numeric(df[cols[c]], errors="coerce")
    for tcol in ("timestamp", "date", "time", "datetime"):
        if tcol in cols:
            out["timestamp"] = pd.to_datetime(df[cols[tcol]], errors="coerce")
            out = out.sort_values("timestamp")
            break
    out = out.dropna(subset=["close"])
    out = out[out["close"] > 0].reset_index(drop=True)
    if len(out) < 300:
        raise ValueError(f"need at least 300 bars to calibrate, got {len(out)}")
    return out


def _garch_fit_fast(r: np.ndarray) -> tuple[float, float, np.ndarray]:
    """Coarse grid then a fine grid around the best point (keeps calibration ~1 s)."""
    r = r - r.mean()
    var0 = r.var()

    def ll(a, b):
        w = var0 * (1 - a - b)
        h = np.empty(len(r))
        h[0] = var0
        rr = r ** 2
        for t in range(1, len(r)):
            h[t] = w + a * rr[t - 1] + b * h[t - 1]
        return -0.5 * np.sum(np.log(h) + rr / h), h

    best = (-math.inf, 0.05, 0.9)
    for a in (0.02, 0.05, 0.08, 0.12, 0.18, 0.25):
        for b in (0.6, 0.7, 0.8, 0.85, 0.9, 0.93, 0.96):
            if a + b < 0.995:
                v, _ = ll(a, b)
                if v > best[0]:
                    best = (v, a, b)
    _, a0, b0 = best
    for a in np.clip(a0 + np.arange(-0.03, 0.031, 0.01), 0.005, 0.4):
        for b in np.clip(b0 + np.arange(-0.04, 0.041, 0.01), 0.3, 0.985):
            if a + b < 0.995:
                v, _ = ll(a, b)
                if v > best[0]:
                    best = (v, a, b)
    _, a, b = best
    _, h = ll(a, b)
    return float(a), float(b), r / np.sqrt(h)


def label_regimes(close: np.ndarray, window: int = 60, *, centered: bool = True) -> np.ndarray:
    """Regime labels for calibration. Centred windows (offline: the data is only
    used for statistics) avoid the lag of trailing windows; crashes are marked as
    whole episodes (sharp 20-day fall into a deep drawdown)."""
    lp = pd.Series(np.log(close))
    r = lp.diff()
    half = window // 2
    if centered:
        ret_w = (lp.shift(-half) - lp.shift(half)).to_numpy()
        vol_w = r.rolling(window, center=True, min_periods=window // 2).std().to_numpy() * math.sqrt(TD)
        fall = (lp.shift(-10) - lp.shift(10)).to_numpy()
    else:
        ret_w = lp.diff(window).to_numpy()
        vol_w = r.rolling(window).std().to_numpy() * math.sqrt(TD)
        fall = lp.diff(20).to_numpy()
    peak = np.maximum.accumulate(close)
    dd = close / peak - 1.0
    med_vol = np.nanmedian(vol_w)
    ann = ret_w * TD / window
    lab = np.full(len(close), "range", dtype=object)
    lab[ann > 0.08] = "bull"
    lab[ann < -0.08] = "bear"
    lab[np.isnan(ret_w)] = "range"
    lab = _merge_short_runs(lab, min_len=20)
    crash_core = (fall < -0.15) & (vol_w > 1.5 * med_vol)
    crash = np.zeros(len(close), dtype=bool)
    for i in np.flatnonzero(crash_core):
        lo, hi = max(0, i - 10), min(len(close), i + 10)
        crash[lo:hi] = True
    crash &= (dd < -0.05) | (np.arange(len(close)) < 0)
    lab[crash] = "crash"
    return lab


def _merge_short_runs(lab: np.ndarray, min_len: int) -> np.ndarray:
    out = lab.copy()
    for _ in range(3):
        starts = np.concatenate(([0], np.flatnonzero(out[1:] != out[:-1]) + 1))
        ends = np.concatenate((starts[1:], [len(out)]))
        changed = False
        for s, e in zip(starts, ends):
            if e - s < min_len and s > 0:
                out[s:e] = out[s - 1]
                changed = True
        if not changed:
            break
    return out


def calibrate(df: pd.DataFrame, name: str) -> tuple[Scenario, dict]:
    close = df["close"].to_numpy(float)
    lp = np.log(close)
    r = np.diff(lp)
    labels = label_regimes(close)[1:]

    a, b, z = _garch_fit_fast(r)
    zc = z[np.isfinite(z)]
    kurt = float(np.mean((zc - zc.mean()) ** 4) / np.var(zc) ** 2)
    dof = float(np.clip(4.0 + 6.0 / max(kurt - 3.0, 0.2), 3.0, 30.0))
    big = np.abs(zc) > 4.0
    years = len(r) / TD
    jump_int = float(big.sum() / years)
    jump_sizes = r[np.isfinite(z)][big]

    gap_share = 0.2
    if "open" in df and df["open"].notna().all():
        o = df["open"].to_numpy(float)
        gap = np.log(o[1:] / close[:-1])
        tot = r.var()
        if tot > 0:
            gap_share = float(np.clip(gap.var() / tot, 0.0, 0.8))

    # mean reversion: AR(1) of deviation from 60-day MA in range bars
    ma = pd.Series(lp).rolling(60).mean().to_numpy()
    dev = lp - ma
    in_range = np.concatenate(([False], labels == "range"))
    ok = np.isfinite(dev) & in_range
    idx = np.flatnonzero(ok[1:] & ok[:-1]) + 1
    mr = 0.0
    if len(idx) > 50:
        x, y = dev[idx - 1], dev[idx]
        phi = float(np.dot(x - x.mean(), y - y.mean()) / np.dot(x - x.mean(), x - x.mean()))
        if 0 < phi < 1:
            mr = float(np.clip(-math.log(phi) * TD, 0.0, 30.0))

    from stm.generator.scenarios import PRESETS

    prior = PRESETS["regime_mix"]
    runs: dict[str, list[int]] = {k: [] for k in REGIMES}
    trans: dict[str, dict[str, int]] = {k: {} for k in REGIMES}
    cur, length = labels[0], 0
    for lab in labels:
        if lab == cur:
            length += 1
        else:
            runs[cur].append(length)
            trans[cur][lab] = trans[cur].get(lab, 0) + 1
            cur, length = lab, 1
    runs[cur].append(length)
    jm = float(np.mean(jump_sizes)) if len(jump_sizes) else -0.01
    js = float(np.std(jump_sizes)) if len(jump_sizes) > 1 else 0.03
    specs: dict[str, RegimeSpec] = {}
    stats = {}
    k_prior = 3.0        # pseudo-visits of the prior regime
    for k in REGIMES:
        m = labels == k
        pr = prior.regimes[k]
        visits = len([x for x in runs[k] if x > 0]) if m.any() else 0
        w = visits / (visits + k_prior)
        if m.sum() >= 5:
            rk = r[m]
            d_drift = float(np.expm1(rk.mean() + 0.5 * rk.var()) * TD)
            d_vol = float(rk.std() * math.sqrt(TD))
            d_len = float(np.mean(runs[k]))
        else:
            d_drift, d_vol, d_len, w = pr.drift, pr.vol, pr.mean_len, 0.0
        drift = w * d_drift + (1 - w) * pr.drift if k != "range" else pr.drift   # range = no trend by definition
        vol = w * d_vol + (1 - w) * pr.vol
        mean_len = w * d_len + (1 - w) * pr.mean_len
        min_len = int(max(1, min(pr.min_len, mean_len)))
        jint = w * jump_int * (3.0 if k == "crash" else 1.0) + (1 - w) * pr.jump_intensity
        specs[k] = RegimeSpec(drift=round(drift, 4), vol=round(max(vol, 0.01), 4),
                              mean_len=round(max(mean_len, min_len), 1), min_len=min_len,
                              jump_intensity=round(jint, 3),
                              jump_mean=round(w * jm + (1 - w) * pr.jump_mean, 4),
                              jump_sd=round(w * js + (1 - w) * pr.jump_sd, 4),
                              mr_strength=round(w * mr + (1 - w) * pr.mr_strength, 3) if k == "range" else 0.0)
        stats[k] = {"share": float(m.mean()), "bars": int(m.sum()), "visits": visits, "data_weight": round(w, 3),
                    "data_drift": round(d_drift, 4), "data_vol": round(d_vol, 4), "data_mean_len": round(d_len, 1)}
    transitions = {}
    for src in REGIMES:
        prow = prior.transitions.get(src, {})
        row = {}
        for dst in REGIMES:
            if dst == src:
                continue
            c = trans[src].get(dst, 0) + 2.0 * prow.get(dst, 0.0)
            if c > 0:
                row[dst] = round(c, 3)
        if row:
            transitions[src] = row
    process = ProcessSpec(vol_model="garch", garch_alpha=round(a, 3), garch_beta=round(b, 3), dof=round(dof, 2),
                          gap_share=round(gap_share, 3)).validate()
    scen = Scenario(name=name, description=f"Calibrated from {len(close)} bars", regimes=specs,
                    transitions=transitions, process=process)
    report = {"index_drift": float(np.expm1(r.mean() + 0.5 * r.var()) * TD), "bars": int(len(close)), "years": years, "garch_alpha": a, "garch_beta": b,
              "kurtosis_std_resid": kurt, "dof": dof, "jumps_per_year": jump_int, "gap_share": gap_share,
              "range_mr_strength": mr, "regimes": stats}
    return scen, report


# --- universe calibration ------------------------------------------------------------

SECTORS = {
    "tech": ["AAPL", "AMAT", "AMD", "AVGO", "CRWD", "CSCO", "IBM", "INTC", "LRCX", "MSFT", "MU", "NVDA",
             "ORCL", "PANW", "PLTR", "TXN"],
    "communication": ["GOOGL", "META", "NFLX", "DIS"],
    "consumer": ["AMZN", "TSLA", "HD", "COST", "WMT", "KO", "PG", "PM"],
    "health": ["ABBV", "AMGN", "GILD", "JNJ", "LLY", "MRK", "TMO", "UNH"],
    "financials": ["BAC", "BRK.B", "GS", "JPM", "MA", "MS", "V", "WFC"],
    "energy_industrial": ["CAT", "CVX", "GE", "LIN", "RTX", "XOM"],
}


def _pct(x, lo=10, hi=90):
    x = np.asarray([v for v in x if v is not None and np.isfinite(v)], dtype=float)
    return (float(np.percentile(x, lo)), float(np.percentile(x, hi))) if len(x) else (math.nan, math.nan)


def calibrate_universe(index_df: pd.DataFrame, stocks: dict[str, pd.DataFrame], name: str,
                       sectors: dict[str, list[str]] | None = None, *, earnings: bool = True,
                       min_members: int = 5, knobs: dict | None = None, anchor: Scenario | None = None) -> tuple[Scenario, dict]:
    """Preset from an index series (regimes, GARCH, tails, jumps, MR) plus a set
    of stocks (volatility vs index, market / sector correlation, earnings gaps,
    regime agreement, price and volume ranges). `earnings=False` (indexes) skips the earnings layer;
    `min_members` is the fewest members with 250+ overlapping bars; `knobs` = process values that override the fitted ones,
    set before the moment matching, so the matching sees them. `anchor`: the preset being refitted (with `own_garch_alpha`
    on): its regime lengths and transitions are used for the matching, `own_garch_alpha` (stock |r| autocorrelation) and
    `own_gap_share` (stock overnight variance share) are fitted, and the market loading and `vol_mult_range` are rescaled so
    that the median stock correlation with the index and the median stock volatility stay what the anchor generates (a new
    earnings sd or own alpha must not move them: the broad-set fit of both is carried; a refit of a fitted preset reproduces it)."""
    from dataclasses import replace

    scen, rep = calibrate(index_df, name)
    sectors = SECTORS if sectors is None else sectors
    sector_of = {s: k for k, v in sectors.items() for s in v}

    def dated(df):
        if "timestamp" not in df:
            raise ValueError("universe calibration needs a timestamp column in every CSV")
        d = df.copy()
        d["date"] = pd.to_datetime(d["timestamp"], utc=True).dt.tz_convert(None).dt.normalize()
        return d.drop_duplicates("date").set_index("date")

    idx = dated(index_df)
    idx_r = np.log(idx["close"]).diff()
    idx_vol = float(idx_r.std() * math.sqrt(TD))
    idx_lab = pd.Series(label_regimes(idx["close"].to_numpy(float)), index=idx.index)
    idx_gap = np.log(idx["open"] / idx["close"].shift()) if earnings and "open" in idx and idx["open"].notna().all() else None

    per = {}
    resid = {}
    for sym, df in stocks.items():
        d = dated(df)
        r = np.log(d["close"]).diff()
        j = pd.concat([r.rename("s"), idx_r.rename("m")], axis=1).dropna()
        if len(j) < 250:
            continue
        rho = float(j["s"].corr(j["m"]))
        rho_total = rho
        beta = float(j["s"].cov(j["m"]) / j["m"].var())
        absr = np.abs(j["s"].to_numpy(float) - j["s"].mean())
        abs_ac = float(np.corrcoef(absr[:-1], absr[1:])[0, 1])
        abs_ac_win = [float(np.corrcoef(absr[-n:-1], absr[-n + 1:])[0, 1]) if len(absr) > n else math.nan for n in ABS_AC_WINDOWS]
        vol = float(j["s"].std() * math.sqrt(TD))
        resid[sym] = (j["s"] - beta * j["m"]) / (j["s"] - beta * j["m"]).std()
        gaps = gaps_all = None
        vol_ex = vol
        if earnings and "open" in d and d["open"].notna().all():
            gs = np.log(d["open"] / d["close"].shift())
            g = gs.dropna().to_numpy(float)
            gaps_all = g
            gaps = g
            if idx_gap is not None:      # earnings = the stock's own gap: market-wide gap days (2020) are not earnings
                jg = pd.concat([gs, idx_gap], axis=1).dropna()
                if len(jg) > 250 and jg.iloc[:, 1].var() > 0:
                    gaps = (jg.iloc[:, 0] - jg.iloc[:, 0].cov(jg.iloc[:, 1]) / jg.iloc[:, 1].var() * jg.iloc[:, 1]).to_numpy(float)
            # volatility without the earnings days (the generator adds earnings gaps separately)
            k_e = max(1, len(g) // 63)
            earn_days = gs.abs().nlargest(k_e).index
            keep = ~j.index.isin(earn_days)
            ex = j["s"][keep]
            vol_ex = float(ex.std() * math.sqrt(TD))
            rho = float(ex.corr(j["m"][keep]))                     # diffusive correlation (no earnings days)
            beta = float(ex.cov(j["m"][keep]) / j["m"][keep].var())
        lab = pd.Series(label_regimes(d["close"].to_numpy(float)), index=d.index)
        common = lab.index.intersection(idx_lab.index)
        agree = float((lab.loc[common] == idx_lab.loc[common]).mean())
        rr = j["s"].to_numpy(float)
        sd0 = np.std(rr)
        a, b, z = _garch_fit_fast(np.clip(rr, -4 * sd0, 4 * sd0))   # GARCH of the diffusion, not the earnings jumps
        zc = z[np.isfinite(z)]
        kurt = float(np.mean((zc - zc.mean()) ** 4) / np.var(zc) ** 2)
        ann_drift = float(np.expm1(rr.mean() + 0.5 * rr.var()) * TD)
        per[sym] = {"rho": rho, "rho_total": rho_total, "abs_autocorr": abs_ac, "abs_ac_win": abs_ac_win, "beta": beta, "vol": vol,
                    "vol_ex_earnings": vol_ex,
                    "vol_ratio": vol_ex / idx_vol, "agree": agree,
                    "garch_alpha": a, "garch_beta": b, "dof": float(np.clip(4 + 6 / max(kurt - 3, 0.2), 3, 30)),
                    "drift": ann_drift, "first_close": float(d["close"].iloc[0]), "last_close": float(d["close"].iloc[-1]),
                    "volume": _median_volume(d.iloc[-TD:]),         # last year: split-adjusted history inflates old volumes
                    "gap_var_share": float(np.var(gaps_all) / np.var(rr)) if gaps_all is not None and np.var(rr) > 0 else math.nan,
                    "gaps": gaps, "sector": sector_of.get(sym, "other")}
    if len(per) < min_members:
        raise ValueError(f"need at least {min_members} symbol(s) with 250+ overlapping bars")

    # sector loading: corr(i,j | same sector) = rho_i rho_j + s_i s_j  ->  s_i from residual correlation
    sec_load = {}
    for sym, p in per.items():
        peers = [o for o, q in per.items() if o != sym and q["sector"] == p["sector"]]
        vals = []
        for o in peers:
            c = pd.concat([resid[sym], resid[o]], axis=1).dropna()
            if len(c) > 250:
                vals.append(float(c.iloc[:, 0].corr(c.iloc[:, 1])) * math.sqrt(1 - p["rho"] ** 2)
                            * math.sqrt(1 - per[o]["rho"] ** 2))
        sec_load[sym] = math.sqrt(max(np.mean(vals), 0.0)) if vals else 0.0

    # earnings gaps: the largest ~1/63 of absolute overnight gaps per stock
    earn = []
    normal_gap = []
    for p in per.values():
        g = p["gaps"]
        if g is None or len(g) < 250:
            continue
        k = max(1, len(g) // 63)
        order = np.argsort(np.abs(g))
        earn.extend(g[order[-k:]].tolist())
        normal_gap.extend(g[order[:-k]].tolist())
    # the top 1/63 of the gaps are the earnings events: their mean square, less the ordinary gap variance
    earn_sd = float(np.sqrt(max(np.mean(np.square(earn)) - np.mean(np.square(normal_gap)), 1e-6))) if earn else 0.035

    p_same = sum(v["share"] ** 2 for v in rep["regimes"].values())
    agree = float(np.median([p["agree"] for p in per.values()]))
    deviation_raw = float((1 - agree) / max(1 - p_same, 1e-6))
    deviation = float(np.clip(deviation_raw, 0.0, 0.6))   # label noise inflates the raw value

    rho_lo, rho_hi = _pct([p["rho"] for p in per.values()])
    s_lo, s_hi = _pct(list(sec_load.values()))
    s_hi = min(s_hi, math.sqrt(max(1 - rho_hi ** 2 - 1e-3, 0.0)) - 1e-3)
    s_lo = min(s_lo, s_hi)
    vr_lo, vr_hi = _pct([p["vol_ratio"] for p in per.values()], 20, 80)
    idx_drift = rep.get("index_drift") or float(np.expm1(idx_r.mean() + 0.5 * idx_r.var()) * TD)
    dm = np.array([p["drift"] / idx_drift for p in per.values()]) if idx_drift > 0 else np.array([1.0])
    # survivorship: today's large caps beat the index in hindsight; keep the spread, centre it on 1
    dm_median = float(np.median(dm))
    dm = dm / dm_median if dm_median > 0 else dm
    dm_lo, dm_hi = _pct(dm, 20, 80)
    # today's price level (the tick grid needs it at 1Min); 25-95 %: a log-uniform draw over 10-90 % puts too many names on low
    # prices (tick = many zero bars; the 1Min zero-return share of the real week is matched at this lower bound)
    pr_lo, pr_hi = _pct([p["last_close"] for p in per.values()], 25, 95)
    v_lo, v_hi = _pct([p["volume"] for p in per.values()])
    if not (v_lo > 0 and v_hi >= v_lo):                  # no volume in the data (no volume column)
        v_lo, v_hi = 3e5, 5e6
    ga = float(np.median([p["garch_alpha"] for p in per.values()] + [rep["garch_alpha"]]))
    gb = float(np.median([p["garch_beta"] for p in per.values()] + [rep["garch_beta"]]))
    if ga + gb >= 0.995:
        gb = 0.994 - ga
    own_ga = float(np.median([p["garch_alpha"] for p in per.values()]))     # stocks only: starts the own-state alpha
    dof = float(np.median([p["dof"] for p in per.values()] + [rep["dof"]]))

    fitted = dict(
        garch_alpha=round(ga, 3), garch_beta=round(gb, 3), dof=round(dof, 2),
        earnings=earnings, earnings_every=63, earnings_sd=round(earn_sd, 4),
        factor_model=True, market_corr=(round(rho_lo, 3), round(rho_hi, 3)),
        sector_corr=(round(max(s_lo, 0.0), 3), round(max(s_hi, 0.0), 3)), sectors=max(1, len(sectors)),
        regime_deviation=round(deviation, 3), index_vol_mult=1.0,
        vol_mult_range=(round(vr_lo, 3), round(vr_hi, 3)),
        drift_mult_range=(round(max(dm_lo, 0.05), 3), round(max(dm_hi, dm_lo, 0.05), 3)),
        price_range=(round(pr_lo, 2), round(pr_hi, 2)),
        volume_range=(float(round(v_lo, -3)), float(round(v_hi, -3))),
    )
    target_gap = float(np.nanmedian([p["gap_var_share"] for p in per.values()])) if earnings else math.nan
    fit_own = anchor is not None
    if fit_own:
        fitted["own_garch_alpha"] = round(min(max(own_ga, 0.01), 0.9 * (ga + gb)), 3)
        fitted["own_gap_share"] = round(min(max(target_gap, 0.05), 0.9), 3) if np.isfinite(target_gap) else 0.0
    process = replace(scen.process, **{**fitted, **(knobs or {})}).validate()
    scen = replace(scen, process=process,
                   description=f"Calibrated from an index + {len(per)} stocks ({rep['years']:.1f} years of daily bars)")
    target_corr = float(np.median([p["rho_total"] for p in per.values()]))
    target_vol = math.nan
    if fit_own:
        regs = {k: replace(v, mean_len=anchor.regimes[k].mean_len, min_len=anchor.regimes[k].min_len) if k in anchor.regimes else v
                for k, v in scen.regimes.items()}
        scen = replace(scen, regimes=regs, transitions=anchor.transitions or scen.transitions)
        pool = _sim_pool(anchor, min(rep["years"], 10.0), 20, 16)
        target_corr, target_vol = float(np.nanmedian(pool["corr"])), float(np.nanmedian(pool["vol"]))
    target_absac = float(np.median([p["abs_autocorr"] for p in per.values()]))
    target_wins = tuple(float(np.nanmedian([p["abs_ac_win"][i] for p in per.values()])) for i in range(len(ABS_AC_WINDOWS)))
    scen, matching = _moment_match(scen, target_corr, target_absac, years=min(rep["years"], 10.0), target_wins=target_wins,
                                   target_gap=target_gap if fit_own else math.nan, target_vol=target_vol)
    universe = {
        "stocks": len(per), "median_vol_pct": float(np.median([p["vol"] for p in per.values()]) * 100),
        "index_vol_pct": idx_vol * 100, "median_corr": float(np.median([p["rho"] for p in per.values()])),
        "median_beta": float(np.median([p["beta"] for p in per.values()])),
        "median_sector_loading": float(np.median(list(sec_load.values()))),
        "stock_overnight_share": target_gap, "stock_abs_autocorr": target_absac, "stock_abs_autocorr_windows": list(target_wins),
        "regime_agreement": agree, "regime_deviation": deviation, "regime_deviation_raw": deviation_raw, "earnings_sd": earn_sd,
        "raw_median_drift_vs_index": dm_median,
        "garch_alpha": ga, "garch_beta": gb, "dof": dof,
        "per_stock": {s: {k: (round(v, 4) if isinstance(v, float) else v) for k, v in p.items() if k != "gaps"}
                      | {"sector_loading": round(sec_load[s], 4)} for s, p in per.items()},
    }
    universe["moment_matching"] = matching
    rep = {**rep, "universe": universe}
    return scen, rep


def _median_volume(d: pd.DataFrame) -> float:
    v = d["volume"].to_numpy(float) if "volume" in d else np.zeros(0)
    v = v[v > 0]
    return float(np.median(v)) if len(v) else math.nan


# --- asset-class presets from downloaded real data (stm data calibrate) -----------------------

def _preset_old(name: str, store=None) -> Scenario | None:
    from stm.generator import scenarios

    try:
        return scenarios.get(name, store)
    except ValueError:
        return None


# Process values refitted on every calibration of a benchmark + members preset (the rest are knobs or fitted by `--check`:
# GARCH of the index, dof, drift_mult_range, vol_mult_range with vol_log, regime lengths and transitions). _BROAD: the
# cross-section of a preset with `own_garch_alpha` was fitted to the broad set (161 stocks), which the 20 members of the
# real-data preset cannot give (mega caps: corr 0.65 vs 0.46, beta 1.0 vs 1.17); it is carried, not moment matched.
_REFIT = ("gap_share", "earnings_sd", "regime_deviation", "price_range", "volume_range", "own_garch_alpha", "own_gap_share")
_BROAD = ("market_corr", "sector_corr", "sectors")


def calibrate_real(root, preset: str, store=None) -> tuple[Scenario, dict, str]:
    """Calibrate the synthetic preset paired with a real-data preset (datasets.yaml `synthetic`) from the stored
    daily bars. Returns (scenario, report, name). stocks: index + members; one symbol: the symbol alone
    with members pinned to it. The current preset's process settings, regime lengths and transitions carry over (they
    are fitted by `--check` loops, not closed form). Stocks keep every fitted value (`_REFIT`: gap shares, earnings sd,
    sector / market correlation, price and volume level, own GARCH alpha when the knob is on); carried: the index GARCH, dof,
    `drift_mult_range`, `vol_mult_range` with `vol_log`. Closed form: `index_drift`, `alpha_sd` when the knob is on."""
    from dataclasses import asdict, replace

    from stm.marketdata import build, sessions

    ds = build.datasets()
    if preset not in ds["presets"]:
        raise ValueError(f"unknown real-data preset {preset!r}; use one of {', '.join(ds['presets'])}")
    p = ds["presets"][preset]
    name, klass, bench = p.get("synthetic"), p["class"], p.get("benchmark")
    if not name:
        raise ValueError(f"preset {preset!r} has no synthetic preset to calibrate")
    sess = sessions.get(p["session"])
    old = _preset_old(name, store)
    knobs = asdict(old.process) if old else {}
    if old:
        if not (bench and old.process.own_garch_alpha > 0):
            del knobs["market_corr"]             # moment matched below
        if not old.process.vol_log:
            del knobs["vol_mult_range"]
        if bench:                                # the fitted values stay fitted; only knobs the data cannot give are carried
            for k in _REFIT + (() if old.process.own_garch_alpha > 0 else _BROAD):
                knobs.pop(k, None)

    def load(sym: str) -> pd.DataFrame:
        try:
            df = build._load_local(root, ds["symbols"][sym], sym, "1Day", sess)
        except build.DataMissing as exc:
            raise ValueError(str(exc)) from None
        return df.reset_index()

    syms = list(p["symbols"])
    if bench:                                    # a benchmark plus members (stocks: all symbols; indexes: the others)
        members = [s for s in syms if s != bench]
        idx_df = load(bench)
        scen, rep = calibrate_universe(idx_df, {s: load(s) for s in members}, name,
                                       None if klass == "stocks" else {"index": members},
                                       earnings=klass == "stocks", min_members=5 if klass == "stocks" else 1,
                                       knobs=knobs, anchor=old if old and old.process.own_garch_alpha > 0 else None)
    else:                                          # a single index: members are the index itself
        df = idx_df = load(syms[0])
        scen, rep = calibrate(df, name)
        vol = _median_volume(df)
        pinned = dict(earnings=False, factor_model=True, market_corr=(0.95, 0.95), sector_corr=(0.0, 0.0),
                      sectors=1, regime_deviation=0.0, index_vol_mult=1.0, vol_mult_range=(1.0, 1.0),
                      drift_mult_range=(1.0, 1.0), price_range=(float(df["close"].iloc[0]),) * 2,
                      volume_range=(vol, vol) if vol > 0 else (3e5, 5e6))
        pr = replace(scen.process, **{**knobs, **pinned}).validate()      # the single-symbol pins win over the preset
        scen = replace(scen, process=pr, description=f"{syms[0]} calibrated from {rep['years']:.1f} years of daily bars")
    if old is not None:                            # durations are fitted by indirect inference (src/stm/calibration), keep them
        regs = {k: replace(v, mean_len=old.regimes[k].mean_len, min_len=old.regimes[k].min_len) if k in old.regimes else v
                for k, v in scen.regimes.items()}
        scen = replace(scen, regimes=regs, transitions=old.transitions or scen.transitions)
    if old is not None and not bench:            # a single index: moment matching moved GARCH; keep the preset's
        scen = replace(scen, process=replace(scen.process, garch_alpha=old.process.garch_alpha,
                                             garch_beta=old.process.garch_beta))
    scen = _closed_form(scen, old, rep, idx_df)
    if old is not None and bench:                  # the shipped description is hand-written (what the preset is for)
        scen = replace(scen, description=old.description)
    rep["real_preset"] = preset
    return scen, rep, name


def _closed_form(scen: Scenario, old: Scenario | None, rep: dict, idx_df: pd.DataFrame) -> Scenario:
    """index_drift = real INDEX arithmetic drift +- 2 sd of its estimate (not for a preset with `own_garch_alpha`: its range spans lost
    decades to booms, the diversity rule of the battery; the data's +-2 sd range made 26 of 30 seed decades up); alpha_sd = cross-section variance of the
    stock drifts minus the sampling variance of each (vol^2 / years). Only for knobs that are on in the old preset."""
    from dataclasses import replace

    if old is None:
        return scen
    pr, years = scen.process, rep["years"]
    upd = {}
    if old.process.index_drift and not old.process.own_garch_alpha:      # a fitted-preset keeps its range: lost decade .. boom
        r = np.diff(np.log(idx_df["close"].to_numpy(float)))
        d, se = rep["index_drift"], float(r.std() * math.sqrt(TD)) / math.sqrt(years)
        upd["index_drift"] = (round(d - 2 * se, 3), round(d + 2 * se, 3))
    per = (rep.get("universe") or {}).get("per_stock") or {}
    if old.process.alpha_sd > 0 and len(per) > 2:
        drift = np.array([v["drift"] for v in per.values()])
        samp = np.mean([(v["vol"] ** 2) / years for v in per.values()])
        upd["alpha_sd"] = round(math.sqrt(max(0.0, float(drift.var(ddof=1)) - samp)), 3)
    return replace(scen, process=replace(pr, **upd).validate()) if upd else scen


def _sim_pool(scen: Scenario, years: float, symbols: int, seeds: int) -> dict:
    """Stocks of `seeds` generated markets (seeds 9000..: common random numbers across calls): per stock the correlation with
    the INDEX, |r| lag-1 autocorrelation (full length and the trailing ABS_AC_WINDOWS), overnight variance share, volatility."""
    from stm.generator.universe import MarketSpec, generate

    out: dict = {"corr": [], "acs": [], "wins": [], "gaps": [], "vol": []}
    with np.errstate(invalid="ignore", divide="ignore"):      # a halted stock has no variance in a short window
        for k in range(seeds):
            m = generate(MarketSpec(preset=scen.name, symbols=symbols, years=years, seed=9000 + k), scenario=scen)
            ir = np.diff(np.log(m.bars["INDEX"]["close"].to_numpy(float)))
            for s in m.symbols[1:]:
                b = m.bars[s]
                r = np.diff(np.log(b["close"].to_numpy(float)))
                a = np.abs(r - r.mean())
                out["corr"].append(np.corrcoef(r, ir)[0, 1])
                out["acs"].append(np.corrcoef(a[:-1], a[1:])[0, 1])
                out["wins"].append([np.corrcoef(a[-min(n, len(a) - 1):-1], a[-min(n, len(a) - 1) + 1:])[0, 1] for n in ABS_AC_WINDOWS])
                out["gaps"].append(np.var(np.log(b["open"].to_numpy(float)[1:] / b["close"].to_numpy(float)[:-1])) / np.var(r))
                out["vol"].append(r.std() * math.sqrt(TD))
    return out


def _moment_match(scen: Scenario, target_corr: float, target_absac: float, *, years: float,
                  iterations: int = 6, symbols: int = 20, seeds: int = 16, target_gap: float = math.nan,
                  target_vol: float = math.nan, target_wins: tuple = ()) -> tuple[Scenario, list[dict]]:
    """Indirect inference: generate (`_sim_pool`), measure the median stock-index correlation, |r| autocorrelation (and,
    when `target_gap` / `target_vol` are given, the overnight variance share and the volatility), rescale the market loading,
    the GARCH alpha (`own_garch_alpha` when on, else the shared one), `own_gap_share` and `vol_mult_range`, repeat. The same
    seeds every round (the personality draws would otherwise swamp the changes). `target_wins`: real stock |r| autocorrelation
    over the trailing windows of ABS_AC_WINDOWS; the clustering of the real decade sits in a few weeks (2020), a stationary
    generator cannot match 10 y, 5 y and 1 y at once: the 10 y target becomes the least-squares fit k x seed over the three
    windows (shape of the first round), so each window can stay in the seeds' 10-90 % band."""
    from dataclasses import replace

    log, prev = [], None
    for it in range(iterations):
        pool = _sim_pool(scen, years, symbols, seeds)
        gc, ga, gg, gv = (float(np.nanmedian(pool[k])) for k in ("corr", "acs", "gaps", "vol"))
        sim_wins = np.nanmedian(np.array(pool["wins"], float), axis=0)
        if len(target_wins) == len(sim_wins) and np.isfinite(sim_wins).all() and (np.array(target_wins) > 0).all():
            if it == 0:       # least-squares scale k of target = k x seed over the windows, fixed at the first round's shape
                tw = np.array(target_wins)
                target_absac = float(np.dot(sim_wins, tw) / np.dot(sim_wins, sim_wins) * sim_wins[0])
            ga = float(sim_wins[0])
        pr = scen.process
        own = pr.own_garch_alpha > 0
        log.append({"iteration": it, "corr": gc, "abs_autocorr": ga, "overnight_share": gg, "vol": gv, "market_corr": list(pr.market_corr),
                    "garch_alpha": pr.garch_alpha, "garch_beta": pr.garch_beta, "own_garch_alpha": pr.own_garch_alpha,
                    "own_gap_share": pr.own_gap_share, "vol_mult_range": list(pr.vol_mult_range)})
        fit_gap = own and pr.own_gap_share > 0 and np.isfinite(target_gap)
        fit_vol = own and np.isfinite(target_vol)
        if (abs(gc - target_corr) < 0.01 and abs(ga - target_absac) < 0.01 and (not fit_gap or abs(gg - target_gap) < 0.01)
                and (not fit_vol or abs(gv / target_vol - 1.0) < 0.01)):
            break
        k = target_corr / gc if gc > 0 else 1.0
        lo, hi = pr.market_corr
        s_hi = pr.sector_corr[1]
        hi_new = min(hi * k, math.sqrt(max(1 - s_hi ** 2, 0.0)) - 0.01)
        lo_new = min(lo * k, hi_new)
        upd = {"market_corr": (round(lo_new, 3), round(hi_new, 3))}
        kr = target_absac / ga if ga > 0 else 1.0
        persist = pr.garch_alpha + pr.garch_beta
        if own:                                        # the index keeps its GARCH; the own state takes the stock clustering
            upd["own_garch_alpha"] = round(float(np.clip(pr.own_garch_alpha * kr, 0.01, 0.9 * persist)), 4)
            if fit_gap:      # secant on the overnight share (the earnings gaps keep a part of it fixed)
                slope = (gg - prev[1]) / (pr.own_gap_share - prev[0]) if prev and abs(pr.own_gap_share - prev[0]) > 1e-4 else 0.0
                slope = slope if slope > 0.05 else 0.28
                upd["own_gap_share"] = round(float(np.clip(pr.own_gap_share + (target_gap - gg) / slope, 0.02, 0.9)), 4)
                prev = (pr.own_gap_share, gg)
            if fit_vol:
                kv = float(np.clip(target_vol / gv, 0.7, 1.4))
                upd["vol_mult_range"] = (round(pr.vol_mult_range[0] * kv, 3), round(pr.vol_mult_range[1] * kv, 3))
        else:
            a_new = float(np.clip(pr.garch_alpha * kr, 0.02, 0.3))
            upd.update(garch_alpha=round(a_new, 3), garch_beta=round(max(min(persist, 0.99) - a_new, 0.3), 3))
        scen = replace(scen, process=replace(pr, **upd).validate())
    log.append({"target_corr": target_corr, "target_abs_autocorr": target_absac, "target_overnight_share": target_gap,
                "target_vol": target_vol})
    return scen, log
