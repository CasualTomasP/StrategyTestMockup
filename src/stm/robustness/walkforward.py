"""Walk-forward optimisation and the period split (dev = P1+P2, hold-out = P3+P4)."""

from __future__ import annotations

import time

import numpy as np

from stm.robustness.common import FAIL, NA, PASS, WATCH, TestResult, not_run
from stm.robustness.context import SuiteInput
from stm.robustness.sweep import build_grid, run_grid


MIN_TRADES = 10                  # out-of-sample trades below this say nothing
MIN_IS = 1.0                     # in-sample %/y below this: no efficiency ratio


WARM_YEARS = 1.5                 # bars before a tested window that only warm the indicators up


def _window(lo: int, a: int, b: int, bpy: int, warm: int = 0) -> dict:
    """RunConfig fields to trade bars a..b, warmed up on the bars before them (as far as `lo` allows)."""
    return {"start_bar": max(lo, a - max(int(WARM_YEARS * bpy), warm)), "trade_from": a, "end_bar": b}


def _warm_up(si: SuiteInput, combos: list[dict], lo: int, end: int, bpy: int, label: str) -> int:
    """Longest warm-up of these settings, in bars: a run over the first window reports it."""
    res = run_grid(si, combos, config=_window(lo, lo, end, bpy), label=label)
    return max((r.get("warmup") or 0 for r in res if r["ok"]), default=0)


def _first_bar(si: SuiteInput) -> int:
    return getattr(si, "dev_config", {}).get("start_bar", 0)


def _n_bars(si: SuiteInput) -> tuple[int, int]:
    """Bars and bars per year of the development market (of its date range, if the setup has one)."""
    n, bpy = _market_bars(si)
    end = getattr(si, "dev_config", {}).get("end_bar")
    return (end or n) - _first_bar(si), bpy


def _market_bars(si: SuiteInput) -> tuple[int, int]:
    from stm.generator import MarketSpec, storage
    from stm.generator.candles import TRADING_DAYS, session_layout

    if "market_id" in si.dev_market:
        meta = storage.load_meta(si.store, si.dev_market["market_id"])
        return int(meta["n_bars"]), int(meta["bars_per_year"])
    spec = MarketSpec(**si.dev_market)
    session = spec.scenario(si.store).process.with_options(spec.options).session
    return spec.n_bars(session), TRADING_DAYS * session_layout(spec.timeframe, session).bars_per_day


def _ann(ret_pct: float, years: float) -> float:
    if years <= 0:
        return 0.0
    g = 1.0 + ret_pct / 100.0
    return (g ** (1.0 / years) - 1.0) * 100.0 if g > 0 else -100.0


def walk_forward(si: SuiteInput, *, train_years: float = 3.0, test_years: float = 1.0, max_combos: int = 16,
                 metric: str = "sharpe") -> TestResult:
    from stm.strategies import registry

    t0 = time.perf_counter()
    (n, bpy), lo = _n_bars(si), _first_bar(si)
    train, test = int(train_years * bpy), int(test_years * bpy)
    if n < train + test:
        return not_run("walkforward", "Walk-forward",
                       f"Needs {train_years + test_years:g}+ years of data (market has {n / bpy:.1f})")
    cls = registry.get_class(si.strategy.split("+")[0], si.store)
    names, combos = build_grid(cls, None, si.params, max_combos)
    warm = _warm_up(si, combos, lo, lo + train, bpy, "walk-forward warm-up")
    if n - warm < train + test:
        return not_run("walkforward", "Walk-forward", f"Needs {train_years + test_years:g}+ years of data after the "
                       f"strategy's {warm}-bar warm-up (market has {n / bpy:.1f})")
    folds = []
    start = lo + warm
    while start + train + test <= lo + n:
        folds.append((start, start + train, start + train + test))
        start += test
    rows = []
    oos_trades = ran = 0                  # ran: backtests done, attempts even if the test stops half way
    stopped = lambda why: not_run("walkforward", "Walk-forward", why, {"trials": ran})
    for i, (a, b, c) in enumerate(folds):
        if names:
            res = run_grid(si, combos, config=_window(lo, a, b, bpy, warm), label=f"walk-forward fold {i + 1}")
            ran += sum(r["ok"] for r in res)
            ok = [r for r in res if r["ok"] and r.get(metric) is not None]
            best = max(ok, key=lambda r: r[metric]) if ok else None
            if not any(r["ok"] for r in res):
                return stopped(res[0]["error"])
            params = best["params"] if best else si.params
            is_ret = best["return_pct"] if best else 0.0
        else:
            params = si.params
            r0 = run_grid(si, [params], config=_window(lo, a, b, bpy, warm), label="walk-forward")[0]
            if not r0["ok"]:
                return stopped(r0["error"])
            ran += 1
            is_ret = r0.get("return_pct", 0.0)
        oos = run_grid(si, [params], config=_window(lo, b, c, bpy, warm), label=f"walk-forward test {i + 1}")[0]
        if not oos["ok"]:
            return stopped(oos["error"])
        ran += 1
        oos_trades += oos.get("trades") or 0
        rows.append({"fold": i + 1, "train": [a, b], "test": [b, c], "params": params,
                     "is_ann_pct": _ann(is_ret, train / bpy), "oos_ann_pct": _ann(oos.get("return_pct", 0.0), test / bpy),
                     "oos_dd_pct": oos.get("max_dd_pct")})
    trials = len(rows) * max(1, len(combos)) + len(rows)
    if oos_trades < MIN_TRADES:
        return TestResult("walkforward", "Walk-forward", NA, f"Not enough trades: {oos_trades}, needs {MIN_TRADES}",
                          {"folds": rows, "trials": trials}, time.perf_counter() - t0)
    is_mean = float(np.mean([r["is_ann_pct"] for r in rows]))
    oos_mean = float(np.mean([r["oos_ann_pct"] for r in rows]))
    span_txt = f"{len(rows)} folds: in-sample {is_mean:+.1f} %/y, out-of-sample {oos_mean:+.1f} %/y"
    if is_mean < MIN_IS:               # a ratio to about nothing says nothing, and no in-sample edge can't pass
        eff = None
        status = WATCH if oos_mean > 0 else FAIL
        line = f"In-sample result near or below zero, no efficiency ({span_txt})"
    else:
        eff = oos_mean / is_mean
        status = PASS if eff > 0.5 and oos_mean > 0 else WATCH if eff > 0.25 or oos_mean > 0 else FAIL
        line = f"OOS / IS efficiency {eff:.2f} ({span_txt})"
    return TestResult("walkforward", "Walk-forward", status, line,
                      {"folds": rows, "efficiency": eff, "trials": trials}, time.perf_counter() - t0)


def period_split(si: SuiteInput, *, tolerance: float = 0.5) -> TestResult:
    t0 = time.perf_counter()
    (n, bpy), lo = _n_bars(si), _first_bar(si)
    q = n // 4
    if q < bpy // 2:
        return not_run("period_split", "Period split", "Needs 2+ years of data for 4 periods")
    warm = _warm_up(si, [si.params], lo, lo + q, bpy, "period warm-up")
    q = (n - warm) // 4
    if q < bpy // 2:
        return not_run("period_split", "Period split",
                       f"Needs 2+ years of data for 4 periods after the strategy's {warm}-bar warm-up")
    edges = [(lo + warm + i * q, lo + (warm + (i + 1) * q if i < 3 else n)) for i in range(4)]
    res = [run_grid(si, [si.params], config=_window(lo, a, b, bpy, warm), label=f"period {i + 1}")[0]
           for i, (a, b) in enumerate(edges)]
    broken = next((r["error"] for r in res if not r["ok"]), None)
    if broken:
        return not_run("period_split", "Period split", broken)
    ann = [_ann(r.get("return_pct", 0.0), (b - a) / bpy) for r, (a, b) in zip(res, edges)]
    dev, hold = float(np.mean(ann[:2])), float(np.mean(ann[2:]))
    if dev > 0:
        status = PASS if hold >= dev * tolerance else WATCH if hold > 0 else FAIL
    else:
        status = WATCH if hold > 0 else FAIL
    line = f"Hold-out {hold:+.1f} %/y vs development {dev:+.1f} %/y (P1..P4: " + ", ".join(f"{a:+.1f}" for a in ann) + ")"
    return TestResult("period_split", "Period split", status, line, {"periods": ann, "dev": dev, "holdout": hold},
                      time.perf_counter() - t0)
