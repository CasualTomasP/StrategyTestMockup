"""Probability of backtest overfitting by CSCV (Bailey, Borwein, Lopez de Prado, Zhu 2017)."""

from __future__ import annotations

import itertools
import time

import numpy as np

from stm.robustness.common import FAIL, PASS, WATCH, TestResult, not_run
from stm.robustness.context import SuiteInput
from stm.robustness.sweep import parameter_sweep

BLOCKS = 10
MIN_DAYS = 240
NAME = "Overfitting probability"


def cscv(returns: np.ndarray) -> tuple[float, float, int]:
    """(days, variants) daily returns -> (PBO, share of splits where the in-sample best has an
    out-of-sample Sharpe <= 0, number of splits). Days that don't fill a block are dropped from the start."""
    size, n = returns.shape[0] // BLOCKS, returns.shape[1]
    r = returns[returns.shape[0] - size * BLOCKS:].reshape(BLOCKS, size, n)
    total, squares = r.sum(axis=1), (r ** 2).sum(axis=1)
    inside = np.array([[b in c for b in range(BLOCKS)] for c in itertools.combinations(range(BLOCKS), BLOCKS // 2)],
                      dtype=float)
    k = size * BLOCKS // 2

    def sharpe(mask):
        mean = mask @ total / k
        var = (mask @ squares - k * mean ** 2) / (k - 1)
        return np.divide(mean, np.sqrt(np.maximum(var, 0.0)), out=np.zeros_like(mean), where=var > 1e-18)

    ins, out = sharpe(inside), sharpe(1.0 - inside)
    best = out[np.arange(len(out)), ins.argmax(axis=1)][:, None]
    rank = (out < best).sum(axis=1) + ((out == best).sum(axis=1) + 1) / 2.0      # 1 = worst, ties averaged
    return float(np.mean(rank / (n + 1) <= 0.5)), float(np.mean(best <= 0)), len(inside)


def overfitting(si: SuiteInput, *, max_combos: int = 60) -> TestResult:
    """Uses the sweep's variants; without them it runs the same grid itself."""
    t0 = time.perf_counter()
    ran = 0
    if si.variants is None:
        sweep = parameter_sweep(si, max_combos=max_combos)
        ran = int(sweep.details.get("variants", 0))
        if si.variants is None:
            return not_run("pbo", NAME, sweep.result.removeprefix("Not run: "), {"backtests": ran})
    days = max((len(v) for v in si.variants), default=0)
    # a variant that never trades says nothing; identical ones would tie at the median rank and read as PBO 100 %
    usable = list({a.tobytes(): a for a in (np.asarray(v, dtype=float) for v in si.variants)
                   if len(a) == days and np.isfinite(a).all() and np.ptp(a) > 0}.values())
    if len(usable) < 2:
        return not_run("pbo", NAME, f"Needs 2+ parameter variants with trades and different returns (has {len(usable)})",
                       {"backtests": ran})
    if days < MIN_DAYS:
        return not_run("pbo", NAME, f"Needs {MIN_DAYS}+ trading days (has {days})", {"backtests": ran})
    pbo, loss, splits = cscv(np.column_stack(usable))
    status = FAIL if loss >= 0.5 else PASS if pbo <= 0.2 else WATCH
    line = (f"PBO {pbo * 100:.0f} % · the in-sample best loses out of sample in {loss * 100:.0f} % of {splits} splits "
            f"({len(usable)} variants)")
    return TestResult("pbo", NAME, status, line,
                      {"pbo": pbo, "loss_share": loss, "splits": splits, "variants": len(usable), "backtests": ran},
                      time.perf_counter() - t0)
