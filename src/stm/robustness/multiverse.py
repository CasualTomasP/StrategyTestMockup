"""Multiverse (many generated markets) and the null test (random-walk markets)."""

from __future__ import annotations

import math
import time
from dataclasses import replace

import numpy as np

from stm.robustness.common import FAIL, PASS, WATCH, TestResult, first_error, not_run, pct
from stm.analytics.metrics import SHORT_DAYS
from stm.robustness.context import SuiteInput


# 99 % quantile of Student's t for 1..10 degrees of freedom; more markets use the last one (slightly strict less often)
T99 = (31.821, 6.965, 4.541, 3.747, 3.365, 3.143, 2.998, 2.896, 2.821, 2.764)


def _seeds(si: SuiteInput, n: int, offset: int = 0) -> list[int]:
    from stm.robustness.vault import locked_seeds
    locked = locked_seeds(si.store)
    out, s = [], si.seed_base + offset
    while len(out) < n:
        if s not in locked:
            out.append(s)
        s += 1
    return out


def summarize(results) -> dict:
    ok = [r for r in results if r.ok]
    keys = ("cagr_pct", "max_dd_pct", "sharpe", "calmar", "return_pct", "trades")
    pcts = {k: {"p5": pct([r.metrics.get(k) for r in ok], 5), "p50": pct([r.metrics.get(k) for r in ok], 50),
                "p95": pct([r.metrics.get(k) for r in ok], 95)} for k in keys}
    rets = [r.metrics["return_pct"] for r in ok]
    short = bool(ok) and min((r.metrics.get("days") or SHORT_DAYS) for r in ok) < SHORT_DAYS
    metric = "return_pct" if short else "cagr_pct"             # a few days give no yearly figure
    values = [r.metrics[metric] for r in ok if r.metrics.get(metric) is not None]
    return {"markets": len(results), "ok": len(ok), "failed": len(results) - len(ok),
            "errors": [r.error for r in results if not r.ok][:3],
            "profitable_share": float(np.mean([x > 0 for x in rets])) if rets else 0.0,
            "metric": metric, "short": short,
            "worst": min(values) if values else None, "typical": pct(values, 50), "best": max(values) if values else None,
            "percentiles": pcts,
            "per_market": [{"n": i + 1, "seed": r.tag, **{k: r.metrics.get(k) for k in keys}}
                           for i, r in enumerate(results) if r.ok]}


def _run_markets(si: SuiteInput, n: int, spec: dict | None = None) -> list:
    spec = si.market_spec() if spec is None else dict(spec)
    return si.run([si.job(market={**spec, "seed": s}, tag=s, keep=("bench",)) for s in _seeds(si, n)], "multiverse")


def market_runs(si: SuiteInput) -> list:
    """The multiverse's backtests, run once and shared by every test that judges many markets."""
    if si.multi is None:
        si.multi = _run_markets(si, si.n_markets)
    return si.multi


def sample_rule(results: list, r: TestResult) -> TestResult:
    """A claim about many markets needs them: under half ran = not run, any failed run = at most Watch."""
    ok = sum(x.ok for x in results)
    if ok * 2 < len(results):
        return not_run(r.key, r.name, f"only {ok} of {len(results)} markets ran ({first_error(results)})", r.details)
    if ok < len(results) and r.status == PASS:
        r.status = WATCH
    return r


def multiverse(si: SuiteInput, *, spec: dict | None = None) -> TestResult:
    """`spec`: run these market fields instead of the shared market runs (the vault comparison)."""
    t0 = time.perf_counter()
    res = market_runs(si) if spec is None else _run_markets(si, si.n_markets, spec)
    s = summarize(res)
    if not s["ok"]:
        return not_run("multiverse", "Multiverse", first_error(res), s)
    if not any(r.metrics.get("trades") for r in res if r.ok):
        return not_run("multiverse", "Multiverse", "No trades in any market", s)
    med = s["typical"] or 0.0
    share = s["profitable_share"]
    status = FAIL if med <= 0 else PASS if share >= 0.70 else WATCH       # the typical market decides
    line = (f"Median {'return' if s['short'] else 'CAGR'} {med:+.1f} % · "
            f"{share * 100:.0f} % of {s['ok']} markets profitable"
            + (f" · {s['failed']} failed to run" if s["failed"] else ""))
    return sample_rule(res, TestResult("multiverse", "Multiverse", status, line + si.note, s, time.perf_counter() - t0))


def null_test(si: SuiteInput, *, n: int = 10) -> TestResult:
    """On zero-drift random walks a strategy should lose about its costs; a
    significant profit points to lookahead or a bug."""
    t0 = time.perf_counter()
    scenario = _fx_random_walk() if si.is_forex() else None
    spec = si.market_spec(preset="fx_majors" if scenario else "random_walk", options={})
    seeds = _seeds(si, n, offset=500_000)
    res = si.run([si.job(market={**spec, "seed": s}, tag=s, scenario=scenario) for s in seeds], "null test")
    ok = [r for r in res if r.ok]
    if not ok:
        return not_run("null", "Null test", first_error(res), {"errors": [r.error for r in res][:3]})
    rets = np.array([r.metrics["return_pct"] for r in ok])
    fees = np.array([r.metrics["fees_pct"] for r in ok])
    mean = float(rets.mean())
    if not any(r.metrics.get("trades") for r in ok):
        return not_run("null", "Null test", "No trades in any market")
    sd = float(rets.std(ddof=1)) if len(rets) > 1 else 0.0
    if not sd > 1e-12:                        # t = mean / (s / sqrt(n)) is undefined
        return not_run("null", "Null test", "t needs two or more markets with different returns")
    t = mean / (sd / math.sqrt(len(rets)))
    # Student t, one-sided 1 %: with 10 markets a plain t > 2 would reject 4 % of strategies by chance
    limit = T99[min(len(rets), len(T99) + 1) - 2]
    status = FAIL if t > limit else WATCH if t > 1.0 else PASS
    line = (f"Mean return {mean:+.1f} % vs costs −{fees.mean():.1f} % (t = {t:+.1f})"
            + (" → suspicious profit: lookahead or bug?" if status == FAIL else ""))
    det = {"returns": rets.tolist(), "fees_pct": fees.tolist(), "mean": mean, "t": t, "limit": limit, "n": len(rets)}
    return sample_rule(res, TestResult("null", "Null test", status, line + si.note, det, time.perf_counter() - t0))


def _fx_random_walk() -> dict:
    """The fx_majors market without drift, volatility clustering, jumps or regimes: the forex null test."""
    from stm.generator import scenarios

    base = scenarios.get("fx_majors")
    flat = replace(base.regimes["range"], drift=0.0, jump_intensity=0.0, mr_strength=0.0, mean_len=1, min_len=1)
    process = replace(base.process, vol_model="none", jumps=False, earnings=False, regime_deviation=0.0, randomize=0.0)
    return replace(base, name="fx_random_walk", regimes={"range": flat}, transitions={}, start="range",
                   process=process).to_dict()
