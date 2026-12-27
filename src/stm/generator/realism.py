"""Real data vs seeds for plan 3: the data split, comparable samples, the measures and checks 9 and 10.

Used by scripts/others/fit_realism.py and scripts/others/fit_fx.py (the FIT part) and scripts/others/realism_check.py (the CHECK part).
Split (never tune on the check part):
  stocks daily     every other name of each size class of the calibration universe; fit 2016-12..2021, check 2022..2026
  stocks intraday  every other of the large caps with 1Min history; check 2017, 2019, 2021, fit the other years 2016..2026
  forex            all seven pairs; check 2012, 2014, 2016, fit 2013, 2015, 2017..2025 (ECB rates 1999..2025 without the
                   check years for levels and correlations); tick volume of 2024 and 2025: check every third month from
                   March, fit the other months
  The intraday and forex check years alternate with fit years, so a slow drift of the market falls on both sides.
Checks 9 and 11 and the candle / volume fits use ordinary markets only (`ordinary`, `ordinary_scenario`).
Forex is compared as BID prices on both sides (`to_bid`): the older HistData years are bid only, and the spread is 3 to 10
times its usual size around the day change, which pushes the bid close down and lengthens the upper wick of the day.
Comparable sample: 10 stocks (forex: the 7 pairs) over one year of daily bars or 20 sessions of intraday bars.
"""

from __future__ import annotations

import functools
import math
import warnings
import zipfile
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from stm.generator import MarketSpec, bands, candles, generate, scenarios
from stm.generator.stylized import CANDLE_MEASURES, candle_stats

N_STOCKS, DAILY_DAYS, INTRADAY_DAYS = 10, 252, 20
SUBSETS = 4                                   # random stock subsets per real window
INDEX = "INDEX"
STOCK_TFS = ("1Day", "1Hour", "15Min", "5Min", "1Min")
FX_TFS = ("1Day", "1Hour", "15Min", "5Min", "1Min")


def _years(*years: int) -> list[tuple[str, str]]:
    return [(f"{y}-01-01", f"{y + 1}-01-01") for y in years]


_FX = {"fit": [*_years(2013, 2015), ("2017-01-01", "2026-01-01")], "check": _years(2012, 2014, 2016)}
# (asset, group) -> part -> spans [first day, day after the last)
PARTS = {("stocks", "daily"): {"fit": [("2016-12-01", "2022-01-01")], "check": [("2022-01-01", "2027-01-01")]},
         ("stocks", "intraday"): {"fit": [*_years(2016, 2018, 2020), ("2022-01-01", "2027-01-01")], "check": _years(2017, 2019, 2021)},
         ("forex", "daily"): _FX, ("forex", "intraday"): _FX}
FX_TICK_MONTHS = {"fit": [(y, m) for y in (2024, 2025) for m in (1, 2, 4, 5, 7, 8, 10, 11)],
                  "check": [(y, m) for y in (2024, 2025) for m in (3, 6, 9, 12)]}


def in_spans(ts, spans) -> np.ndarray:
    """Which dates (index or series) lie in one of the spans."""
    return np.logical_or.reduce([np.asarray((ts >= lo) & (ts < hi)) for lo, hi in spans])


def market_data() -> Path:
    from stm import config as cfgmod
    from stm.workspace.store import Store
    return Store.from_config(cfgmod.load(cfgmod.find_app_root())).market_data_dir      # STM_HOME, else dist\stm


def _group(timeframe: str) -> str:
    return "daily" if timeframe == "1Day" else "intraday"


# -- real data ----------------------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=1)
def daily_stocks() -> dict:
    """The calibration universe with SPY as INDEX (hygiene of bands.broad_bars), naive session dates."""
    out = bands.broad_bars(market_data())
    for b in out.values():
        b["timestamp"] = b["timestamp"].dt.tz_convert(None).dt.normalize()
    return out


def stock_classes() -> dict[str, str]:
    """symbol -> size class L / M / S (the 20 shipped large caps count as L)."""
    from stm.marketdata import build
    return {s: (v.get("calib") or {}).get("cap", "L") for s, v in build.datasets()["symbols"].items()
            if v.get("source") == "alpaca" and s != "SPY"}


def split_stocks(part: str) -> list[str]:
    cls, have = stock_classes(), daily_stocks()
    out = []
    for c in "LMS":
        names = sorted(s for s in have if s != INDEX and cls.get(s) == c)
        out += names[0 if part == "fit" else 1::2]
    return out


def intraday_names(part: str) -> list[str]:
    root = market_data()
    names = sorted(s for s in stock_classes() if (root / s / "1Min" / "2023.parquet").is_file())
    return names[0 if part == "fit" else 1::2]


@functools.lru_cache(maxsize=1)
def half_spreads() -> dict[str, np.ndarray]:
    """pair -> usual half spread per minute of the market day, as a share of the price: median over the days with ticks of
    the fit months. Kept next to the raw files (reading the ticks takes a minute)."""
    path = market_data().parent / "market_data_raw" / "fx" / "_half_spread_by_minute.npz"
    if not path.is_file():
        from stm.marketdata import sessions
        out = {}
        for pair in candles.FX_MAJORS:
            days = []
            for f in sorted((market_data() / pair / "ticks").glob("*.parquet")):
                if (int(f.stem[:4]), int(f.stem[5:7])) not in FX_TICK_MONTHS["fit"]:
                    continue
                t = pd.read_parquet(f)
                local = sessions.to_local(t["ts"], sessions.get("fx"))
                half = (t["ask"] - t["bid"]).to_numpy() / (t["ask"] + t["bid"]).to_numpy()
                days.append(pd.Series(half).groupby((local.dt.hour * 60 + local.dt.minute).to_numpy()).last().reindex(range(candles.FX_MINUTES)))
            out[pair] = pd.concat(days, axis=1).median(axis=1).interpolate(limit_direction="both").to_numpy()
        np.savez(path, **out)
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


def to_bid(bars: pd.DataFrame, pair: str, minutes: int) -> pd.DataFrame:
    """Mid-price bars of `minutes` as the bid would show them, with the usual spread of the time of day, on the pipette grid."""
    tick = 2 * candles.fx_tick(pair)
    snap = lambda x: np.round(np.round(x / tick) * tick, 6)
    half = half_spreads()[pair]
    a = (bars["timestamp"].dt.hour * 60 + bars["timestamp"].dt.minute).to_numpy()
    usual = np.array([np.median(half[k:k + minutes]) for k in range(len(half))])
    o = snap(bars["open"].to_numpy(float) * (1 - (half[a - 1] + half[a]) / 2))      # `half` = at the end of a minute
    c = snap(bars["close"].to_numpy(float) * (1 - half[np.minimum(a + minutes, len(half)) - 1]))
    return bars.assign(open=o, close=c, high=np.maximum.reduce([snap(bars["high"].to_numpy(float) * (1 - usual[a])), o, c]),
                       low=np.minimum.reduce([snap(bars["low"].to_numpy(float) * (1 - usual[a])), o, c]))


@functools.lru_cache(maxsize=None)
def minute_bars(symbol: str, mid: bool = False) -> pd.DataFrame:
    """Stored 1Min bars in market time, inside the session; `timestamp` column. Forex: bid prices (rows built from ticks
    are mid prices and are turned into bid); `mid` = only those tick rows, as mid prices."""
    from stm.marketdata import build, sessions
    ds = build.datasets()["symbols"]
    info = ds["SPY" if symbol == INDEX else symbol]
    name = "SPY" if symbol == INDEX else symbol
    df = build._load_local(market_data(), info, name, "1Min", sessions.get(info["session"]), bid=True)
    df = df.reset_index().rename(columns={"index": "timestamp"})
    if info["session"] != "fx":
        return df
    ticked = df["volume"].notna()
    if mid:
        return df[ticked].reset_index(drop=True)
    return pd.concat([to_bid(df[ticked], name, 1), df[~ticked]]).sort_values("timestamp", ignore_index=True)


@functools.lru_cache(maxsize=None)
def real_series(symbol: str, asset: str, timeframe: str, mid: bool = False) -> pd.DataFrame:
    """One symbol at one bar size. Intraday: every slot of every session (a missing minute is flat, volume 0)."""
    if asset == "stocks" and timeframe == "1Day":
        return daily_stocks()[symbol]
    m = minute_bars(symbol, True) if mid else minute_bars(symbol)
    day = m["timestamp"].dt.normalize()
    mins = m["timestamp"].dt.hour * 60 + m["timestamp"].dt.minute - (570 if asset == "stocks" else 0)
    size = 10 ** 6 if timeframe == "1Day" else candles.TIMEFRAMES[timeframe][0]
    slot = mins // size
    g = m.groupby([day, slot], sort=True)
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(), "close": g["close"].last(),
                        "volume": g["volume"].sum()})
    unknown = m["volume"].isna().groupby([day, slot], sort=True).mean()
    out.loc[unknown > 0.05, "volume"] = np.nan                  # forex volume is known only where ticks were downloaded
    session = candles.FX_MINUTES if asset == "forex" else candles.SESSION_MINUTES
    n_slots = 1 if timeframe == "1Day" else math.ceil(session / size)
    days = out.index.get_level_values(0).unique()
    count = out.groupby(level=0).size()
    # holidays and half-empty sessions; stocks also the 13:00 closes, whose empty afternoon would count as flat bars
    days = days[(count.reindex(days) >= (0.9 if asset == "stocks" else 0.5) * n_slots).to_numpy()]
    out = out.reindex(pd.MultiIndex.from_product([days, range(n_slots)]))
    gap = out["close"].isna()
    out["close"] = out["close"].ffill().bfill()
    for k in ("open", "high", "low"):
        out[k] = out[k].where(~gap, out["close"])
    out.loc[gap, "volume"] = 0.0
    ts = out.index.get_level_values(0) + pd.to_timedelta(
        out.index.get_level_values(1) * (0 if timeframe == "1Day" else size) + (570 if asset == "stocks" and timeframe != "1Day" else 0),
        unit="min")
    out = out.reset_index(drop=True)
    out.insert(0, "timestamp", ts)
    return out


def real_samples(asset: str, timeframe: str, part: str | None, full: bool = False, dense: bool = False) -> list[dict]:
    """Comparable real samples of the `fit` or `check` part (None = the whole history, for the period-to-period spread).
    `dense`: intraday windows back to back, for a usable spread inside one part."""
    from stm.marketdata import build
    group = _group(timeframe)
    parts = PARTS[(asset, group)]
    every = [*parts["fit"], *parts["check"]]
    spans = parts[part] if part else [(min(a for a, _ in every), max(z for _, z in every))]
    length = DAILY_DAYS if group == "daily" else INTRADAY_DAYS
    if asset == "forex":
        names = build.datasets()["presets"]["real-fx-majors"]["symbols"]
        n = len(names)
    else:
        names = sorted(s for p in ([part] if part else ["fit", "check"]) for s in (split_stocks(p) if group == "daily" else intraday_names(p)))
        n = N_STOCKS
    load = (lambda s: real_series(s, asset, timeframe)) if full else (lambda s: ordinary(real_series(s, asset, timeframe), s, asset))
    series = {s: load(s) for s in names}
    index = load(INDEX) if asset == "stocks" else None
    ref = index if index is not None else series[names[0]]
    days = pd.DatetimeIndex(ref["timestamp"]).normalize()
    windows = [days[in_spans(days, [span])].unique() for span in spans]      # no window reaches over a gap between spans
    step = length // 2 if group == "daily" else length * (1 if dense else 6)       # intraday: a window about every half year
    rng = np.random.default_rng(3)
    cut = lambda b, a, z: b[(b["timestamp"] >= a) & (b["timestamp"] < z)].reset_index(drop=True)
    out = []
    for a, z in ((w[k], w[k + length - 1] + pd.Timedelta(days=1)) for w in windows for k in range(0, len(w) - length + 1, step)):
        full = {s: w for s, b in series.items() if len(w := cut(b, a, z)) >= 0.98 * len(cut(ref, a, z))}
        if len(full) < n:
            continue
        for _ in range(1 if asset == "forex" else SUBSETS):
            picked = sorted(rng.choice(sorted(full), n, replace=False))
            bars = {s: full[s] for s in picked}
            if index is not None:
                bars[INDEX] = cut(index, a, z)
            out.append(bars)
    return out


def fx_volume_samples(timeframe: str, part: str = "fit", full: bool = False) -> list[dict]:
    """Forex tick volume exists only for the months whose ticks were downloaded: one sample per month (FX_TICK_MONTHS)."""
    from stm.marketdata import build
    names = build.datasets()["presets"]["real-fx-majors"]["symbols"]
    out = []
    for year, month in FX_TICK_MONTHS[part]:
        sample = {}
        for n in names:
            b = real_series(n, "forex", timeframe)
            if not full:
                b = ordinary(b, n, "forex")
            sample[n] = b[(b["timestamp"].dt.year == year) & (b["timestamp"].dt.month == month)].reset_index(drop=True)
        out.append(sample)
    return out


# -- ordinary markets only (user, 2026-12-26: fit and check without shocks and crashes) ----------------------------

CRASH_WINDOW, SHOCK_WINDOW, SHOCK_SIGMAS = 21, 63, 5.0


def ordinary_scenario(scen):
    """The preset without its random shocks and its crash regime."""
    keep = lambda d: {k: v for k, v in d.items() if k != "crash"}
    return replace(scen, regimes=keep(scen.regimes), transitions={s: keep(row) for s, row in keep(scen.transitions).items()},
                   process=replace(scen.process, shocks=False), start=None if scen.start == "crash" else scen.start)


def _daily(symbol: str, asset: str) -> pd.DataFrame:
    if asset == "forex":
        return real_series(symbol, asset, "1Day")
    have = daily_stocks()
    return have[symbol] if symbol in have else daily_from_intraday(minute_bars(symbol))


@functools.lru_cache(maxsize=None)
def shock_days(symbol: str, asset: str) -> pd.DatetimeIndex:
    """Sessions whose overnight gap is beyond SHOCK_SIGMAS of the daily returns before them."""
    d = _daily(symbol, asset)
    prev = d["close"].shift(1)
    sd = np.log(d["close"] / prev).rolling(SHOCK_WINDOW, min_periods=20).std().shift(1)
    hit = np.log(d["open"] / prev).abs() > SHOCK_SIGMAS * sd
    return pd.DatetimeIndex(d["timestamp"][hit]).normalize()


@functools.lru_cache(maxsize=1)
def crash_days() -> pd.DatetimeIndex:
    """Stock market crash stretches: the index's volatility nearer the preset's crash regime than its bear one."""
    regs = scenarios.get("realistic").regimes
    d = daily_stocks()[INDEX]
    vol = np.log(d["close"]).diff().rolling(CRASH_WINDOW, center=True, min_periods=10).std() * math.sqrt(candles.TRADING_DAYS)
    return pd.DatetimeIndex(d["timestamp"][vol > math.sqrt(regs["bear"].vol * regs["crash"].vol)]).normalize()


def ordinary(bars: pd.DataFrame, symbol: str, asset: str) -> pd.DataFrame:
    """Real bars without crash stretches and shock gaps, spliced: no price move appears where something was taken out."""
    day = bars["timestamp"].dt.normalize()
    shocked = shock_days(symbol, asset)
    if asset == "stocks":
        shocked = shocked.union(shock_days(INDEX, asset))
    g = bars.groupby(day, sort=True)
    first_open, close = g["open"].first(), g["close"].last()
    prev = close.shift(1)
    out_days = close.index.isin(crash_days()) if asset == "stocks" else np.zeros(len(close), bool)
    step = np.where(out_days, np.log(close / prev), np.where(close.index.isin(shocked), np.log(first_open / prev), 0.0))
    factor = np.exp(-pd.Series(np.nan_to_num(step), index=close.index).cumsum()).reindex(day).to_numpy()
    out = bars.assign(**{k: bars[k].to_numpy(float) * factor for k in ("open", "high", "low", "close")})
    return out[~day.isin(close.index[out_days]).to_numpy()].reset_index(drop=True)


# -- synthetic ----------------------------------------------------------------------------------------------------

def daily_from_intraday(b: pd.DataFrame) -> pd.DataFrame:
    g = b.groupby(b["timestamp"].dt.normalize(), sort=True)
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(), "close": g["close"].last(),
                        "volume": g["volume"].sum()})
    return out.reset_index().rename(columns={"index": "timestamp"})


def synth_sample(scen, asset: str, timeframe: str, seed: int) -> dict:
    """One seed as a comparable sample (forex daily = its 1Hour market summed up to days)."""
    daily = timeframe == "1Day"
    days = DAILY_DAYS if daily else INTRADAY_DAYS
    tf = "1Hour" if asset == "forex" and daily else timeframe
    spec = MarketSpec(preset=scen.name, symbols=7 if asset == "forex" else N_STOCKS, years=days / candles.TRADING_DAYS,
                      seed=seed, timeframe=tf)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        bars = generate(spec, scenario=scen).bars
    if asset == "forex":
        bars = {s: to_bid(b, s, candles.TIMEFRAMES[tf][0]) for s, b in bars.items()}
    return {s: daily_from_intraday(b) for s, b in bars.items()} if asset == "forex" and daily else bars


# -- measures -----------------------------------------------------------------------------------------------------

def measures(sample: dict, asset: str, timeframe: str) -> dict:
    """Candle and volume measures plus the older statistics, median over the symbols; names start with the bar size."""
    daily = timeframe == "1Day"
    open_min = 0 if asset == "forex" else 570
    per, old, rets = [], [], {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for s, b in sample.items():
            ts = b["timestamp"].to_numpy(dtype="datetime64[m]")
            day = ts.astype("datetime64[D]")
            slot = np.zeros(len(b), int) if daily else (ts - day).astype(int) - open_min
            o, h, lo, c, v = (b[k].to_numpy(float) for k in ("open", "high", "low", "close", "volume"))
            if s == INDEX:
                if daily:
                    idx = bands._stats(b, True)
                    idx.pop("weekly ac lag1")
                    idx["max drawdown"] = float((c / np.maximum.accumulate(c) - 1.0).min())
                else:
                    idx = {"vol (annual)": float(np.diff(np.log(c)).std() * math.sqrt(candles.TRADING_DAYS * (slot.max() // max(slot[1] - slot[0], 1) + 1)))}
                old_idx = {f"index {k}": x for k, x in idx.items()}
                continue
            per.append(candle_stats(o, h, lo, c, v, day, slot))
            if daily:
                old.append(bands._stats(b, True))
                rets[s] = pd.Series(np.diff(np.log(c)), index=ts[1:])
            else:
                old.append(bands._bar_stats(b, int(len(b) // len(np.unique(day))), candles.TIMEFRAMES[timeframe][0]))
        out = {k: float(np.nanmedian([p.get(k, np.nan) for p in per])) for k in CANDLE_MEASURES if any(k in p for p in per)}
        out.update({k: float(np.nanmedian([p[k] for p in old])) for k in old[0]})
        if INDEX in sample:
            out.update(old_idx)
        if rets:
            corr = pd.DataFrame(rets).corr().to_numpy()
            pairs = corr[np.triu_indices(len(corr), 1)]
            out["pair correlation"] = float(np.median(np.abs(pairs) if asset == "forex" else pairs))
    return {f"{timeframe} {k}": x for k, x in out.items()}


# -- check 9 ------------------------------------------------------------------------------------------------------

def check_timeframe(scen, asset: str, timeframe: str, seeds: int, full: bool = False, part: str = "check") -> list[dict]:
    """One row per measure: real value of `part` ("fit" = a rough score while tuning, the held-out data stays unread), the middle 95 % of the seeds, the spread of real periods and the verdict."""
    if not full:
        scen = ordinary_scenario(scen)
    real = [measures(s, asset, timeframe) for s in real_samples(asset, timeframe, part, full)]
    every = [measures(s, asset, timeframe) for s in real_samples(asset, timeframe, part, full, dense=True)] if part == "fit" else [measures(s, asset, timeframe) for s in real_samples(asset, timeframe, None, full)]
    synth = [measures(synth_sample(scen, asset, timeframe, s), asset, timeframe) for s in range(1, seeds + 1)]
    ticked = []
    if asset == "forex" and timeframe != "1Day":      # tick volume has its own months
        ticked = [measures(s, asset, timeframe) for s in fx_volume_samples(timeframe, part, full)]
        every_ticked = ticked + ([] if part == "fit" else [measures(s, asset, timeframe) for s in fx_volume_samples(timeframe, "fit", full)])
    rows = []
    col = lambda runs, k: np.array([r.get(k, np.nan) for r in runs], float)
    for k in sorted({k for r in real + ticked for k in r}):
        volume = bool(ticked) and "volume" in k
        r, a, s = col(ticked if volume else real, k), col(every_ticked if volume else every, k), col(synth, k)
        if np.isfinite(r).sum() == 0 or np.isfinite(s).sum() < 0.5 * len(s):
            continue
        value = float(np.nanmedian(r))
        lo, hi = np.nanpercentile(s, [2.5, 97.5])
        real_width = float(np.subtract(*np.nanpercentile(a, [97.5, 2.5])))
        width = float(hi - lo)
        ratio = width / real_width if real_width > 1e-12 else (1.0 if width <= 1e-12 else math.inf)
        inside = bool(lo - 1e-12 <= value <= hi + 1e-12)
        rows.append({"measure": k, "real": value, "lo": float(lo), "hi": float(hi), "ratio": float(ratio),
                     "inside": inside, "ok": inside and ratio <= 3.0})
    return rows


# -- check 10: not copied -----------------------------------------------------------------------------------------

BLOCK, REPLICATES, QUANTILE = 20, 200, 99.0


def _unit(r: np.ndarray) -> np.ndarray:
    r = r - r.mean()
    return r / max(float(np.sqrt((r * r).sum())), 1e-300)


def _shuffle_blocks(r: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    cut = [r[i:i + BLOCK] for i in range(0, len(r), BLOCK)]
    return np.concatenate([cut[i] for i in rng.permutation(len(cut))])


def _best_shift(seeds_f: np.ndarray, real: np.ndarray, size: int, n: int, m: int) -> float:
    """Largest |correlation| over all seeds and all shifts with at least half of the real series overlapping."""
    cc = np.fft.irfft(seeds_f * np.fft.rfft(_unit(real)[::-1], size), size, axis=1)[:, :n + m - 1]
    lag = np.arange(n + m - 1) - (m - 1)
    overlap = np.minimum(n, lag + m) - np.maximum(0, lag)
    keep = overlap >= min(n, m) // 2
    return float((np.abs(cc[:, keep]) * math.sqrt(n * m) / overlap[keep]).max())


def copy_check(returns: list[np.ndarray], real: np.ndarray, quantile: float = QUANTILE) -> dict:
    """`returns` = one daily return series per seed (same length). Limits = the 99th percentile of the same statistic
    when the order of 20-day blocks is shuffled, i.e. when any likeness is chance."""
    rng = np.random.default_rng(10)
    n, m = len(returns[0]), len(real)
    size = 1 << int(math.ceil(math.log2(n + m)))
    Z = np.array([_unit(r) for r in returns])
    F = np.fft.rfft(Z, size, axis=1)
    off = ~np.eye(len(Z), dtype=bool)
    pair = float(np.abs(Z @ Z.T)[off].max())
    best = _best_shift(F, real, size, n, m)
    null_real = [_best_shift(F, _shuffle_blocks(real, rng), size, n, m) for _ in range(REPLICATES)]
    null_pair = []
    for _ in range(REPLICATES):
        S = np.array([_unit(_shuffle_blocks(r, rng)) for r in returns])
        null_pair.append(float(np.abs(S @ S.T)[off].max()))
    return {"real": (best, float(np.percentile(null_real, quantile))),
            "pairs": (pair, float(np.percentile(null_pair, quantile)))}


@functools.lru_cache(maxsize=1)
def ecb_pairs() -> pd.DataFrame:
    """Daily closes of the seven majors from the ECB euro reference rates (1999 on), next to the market_data folder."""
    path = market_data().parent / "market_data_raw" / "fx" / "ecb_eurofxref-hist.zip"
    with zipfile.ZipFile(path) as z:
        df = pd.read_csv(z.open(z.namelist()[0]), na_values=["N/A"])
    df = df.assign(Date=pd.to_datetime(df["Date"])).set_index("Date").sort_index()
    usd = df["USD"]
    return pd.DataFrame({"EURUSD": usd, "GBPUSD": usd / df["GBP"], "USDJPY": df["JPY"] / usd, "USDCHF": df["CHF"] / usd,
                         "AUDUSD": usd / df["AUD"], "USDCAD": df["CAD"] / usd, "NZDUSD": usd / df["NZD"]}).dropna()
