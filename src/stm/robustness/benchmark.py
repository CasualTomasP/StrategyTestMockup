"""Benchmark test: did the strategy beat the same money in the index, in the typical market?"""

from __future__ import annotations

import math
import time

import numpy as np
import pandas as pd

from stm.analytics.metrics import daily_returns
from stm.robustness.common import FAIL, PASS, WATCH, TestResult, first_error, not_run
from stm.robustness.context import SuiteInput
from stm.robustness.multiverse import market_runs, sample_rule

MIN_DAYS = 252
CONFIDENCE = 0.95


def excess_returns(equity: pd.DataFrame, index_bars: pd.DataFrame, capital: float) -> np.ndarray:
    """Daily strategy return minus the index held with the same gross exposure, bar by bar (no index costs)."""
    idx = index_bars.set_index("timestamp").reindex(equity["timestamp"])
    op, cl = idx["open"].to_numpy(float), idx["close"].to_numpy(float)
    eq = equity["equity"].to_numpy(float)
    # shortcut: exposure is read at the bar's close, so a position stopped out inside a bar is matched to no index
    # move that day; use RunResult "invested" if stop-heavy strategies turn out to be misjudged
    exposure = np.divide(equity["gross"].to_numpy(float), eq, out=np.zeros_like(eq), where=eq > 0)
    net = np.divide(equity.get("net", equity["gross"]).to_numpy(float), eq, out=np.zeros_like(eq), where=eq > 0)
    # the closing exposure already contains the bar's own move: take it back out before weighting that move
    move = cl / op - 1.0
    den = 1.0 + move * (1.0 - net)
    intra = np.divide(exposure, den, out=np.zeros_like(eq), where=den > 0) * move
    gap = np.zeros_like(eq)
    gap[1:] = exposure[:-1] * (op[1:] / cl[:-1] - 1.0)               # held over from the previous close
    # compounded, not added, over both legs and the bars of a day: a held index then has exactly no excess
    matched = np.nan_to_num((1.0 + gap) * (1.0 + intra) - 1.0)
    days = pd.DatetimeIndex(equity["timestamp"]).normalize()
    bench = (pd.Series(1.0 + matched, index=days).groupby(level=0).prod() - 1.0).to_numpy(float)
    return daily_returns(equity, capital) - bench


def _excess(run) -> np.ndarray:
    x = np.asarray(run.bench["excess"], dtype=float)
    x = x[np.isfinite(x)]
    return np.where(np.abs(x) < 1e-12, 0.0, x)                        # rounding noise is no excess


def median_confidence(k: int, n: int) -> float:
    """Sign test: confidence that the median is above 0 when k of n markets beat it."""
    return sum(math.comb(n, i) for i in range(k)) / 2 ** n


def benchmark_test(si: SuiteInput) -> TestResult:
    """Judged on all multiverse markets; the tested market's own figure is shown as information."""
    t0 = time.perf_counter()
    name = "Beats the index"
    base = si.base_run()
    single = None
    if base.ok and base.bench is not None and base.metrics.get("trades") and len(_excess(base)):
        single = float(_excess(base).mean()) * base.days_per_year * 100.0
    res = market_runs(si)
    ok = [r for r in res if r.ok and r.bench is not None]
    if not ok:
        return not_run("benchmark", name, first_error(res) if not any(r.ok for r in res) else "No index in these markets")
    if not any(r.metrics.get("trades") for r in ok):
        return not_run("benchmark", name, "No trades")
    long_enough = [(r, _excess(r)) for r in ok]
    days = max(len(x) for _, x in long_enough)
    yearly = np.array([x.mean() * r.days_per_year * 100.0 for r, x in long_enough if len(x) >= MIN_DAYS])
    if not len(yearly):
        return not_run("benchmark", name, f"Needs {MIN_DAYS}+ trading days (run has {days})")
    k, n, med = int((yearly > 0).sum()), len(yearly), float(np.median(yearly))
    conf = median_confidence(k, n)
    status = PASS if med > 0 and conf >= CONFIDENCE else WATCH if med > 0 else FAIL
    index = ok[0].bench["index"]
    line = (f"Beats index on {k} of {n} markets · "
            + (f"this market {single:+.1f} pts/y · " if single is not None else "")
            + f"typical {med:+.1f} %/y at the same exposure · confidence {conf * 100:.0f} %")
    return sample_rule(res, TestResult(
        "benchmark", name, status, line,
        {"excess_annual_pct": med, "confidence": conf, "beats": k, "markets": n, "single_annual_pct": single,
         "index": index}, time.perf_counter() - t0))
