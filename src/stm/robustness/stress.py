"""Cost sensitivity, scenario matrix, noise injection and risk sweep."""

from __future__ import annotations

import time

import numpy as np

from stm.analytics.metrics import SHORT_DAYS
from stm.robustness.common import FAIL, NA, PASS, WATCH, TestResult, first_error, not_run
from stm.robustness.context import SuiteInput
from stm.robustness.montecarlo import MC_MIN_TRADES, market_drawdowns, single_dd95
from stm.robustness.multiverse import market_runs, sample_rule


def cost_sensitivity(si: SuiteInput, *, bps=(0, 5, 10, 15, 20, 30)) -> TestResult:
    from stm.generator.scenarios import is_fx

    t0 = time.perf_counter()
    # forex fills read profile.fx.slippage_bps, not the profile rule, and cost about a tenth: scale the grid with it
    fx = si.config.get("instrument") == "fx" or is_fx(si.spec.get("preset", "realistic"), si.store)
    # forex: 0-3 bps, pass floor 1 bps. IBKR publishes no slippage figure; 1 bps a fill is ~3x its full round trip
    scale = 0.1 if fx else 1.0
    jobs = []
    for b in (x * scale for x in bps):
        prof = si.profile.copy()
        prof.set("slippage", "on", True)
        prof.set("slippage", "bps", float(b))
        prof.set("fx", "slippage_bps", float(b))
        # an FX slippage override of the tested run would win over the profile and flatten the curve
        jobs.append(si.job(profile=prof.to_dict(), config={"slippage_bps": None}, tag=b))
    res = si.run(jobs, "cost sensitivity")
    curve = [(r.tag, r.metrics.get("return_pct")) for r in res if r.ok]
    if not curve:
        return not_run("costs", "Cost sensitivity", first_error(res))
    xs = np.array([c[0] for c in curve], float)
    ys = np.array([c[1] for c in curve], float)
    if fx:                                                            # the tested run's own override counts
        current = si.config.get("slippage_bps")
        current = si.profile.fx["slippage_bps"] if current is None else current
    else:
        current = si.profile.get("slippage", "bps") if si.profile.on("slippage") else 0.0
    if ys[0] <= 0:
        be = 0.0
    elif (ys > 0).all():
        be = None
    else:
        i = int(np.argmax(ys <= 0))
        be = float(xs[i - 1] + (xs[i] - xs[i - 1]) * ys[i - 1] / (ys[i - 1] - ys[i]))
    if be is None:
        status, line = PASS, f"Still profitable at {xs[-1]:g} bps slippage"
    else:
        status = PASS if be >= max(2 * current, 10 * scale) else WATCH if be > current else FAIL
        line = f"Break-even at {be:.{1 if fx else 0}f} bps slippage (profile: {current:g} bps)"
    return TestResult("costs", "Cost sensitivity", status, line,
                      {"curve": [{"bps": float(x), "return_pct": float(y)} for x, y in zip(xs, ys)], "break_even": be},
                      time.perf_counter() - t0)


def scenario_matrix(si: SuiteInput, *, presets=None, seeds: int = 2) -> TestResult:
    from stm.generator.scenarios import PRESETS, is_fx

    t0 = time.perf_counter()
    fx = is_fx(si.spec.get("preset", "realistic"), si.store)     # a stock strategy never runs the forex preset, nor the null test
    presets = presets or [p for p, sc in PRESETS.items() if (sc.process.session == "fx") == fx and p != "random_walk"]
    jobs = [si.job(market={**si.market_spec(preset=p, options={}), "seed": si.seed_base + k}, tag=(p, k))
            for p in presets for k in range(seeds)]
    res = si.run(jobs, "scenario matrix")
    rows = []
    for p in presets:
        rr = [r for r in res if r.ok and r.tag[0] == p]
        if rr:
            short = min(r.metrics.get("days") or SHORT_DAYS for r in rr) < SHORT_DAYS   # no yearly figure
            what = "return_pct" if short else "cagr_pct"
            rows.append({"preset": p, "cagr_pct": float(np.mean([r.metrics[what] or 0 for r in rr])), "short": short,
                         "max_dd_pct": float(np.mean([r.metrics["max_dd_pct"] for r in rr]))})
    if not rows:
        return not_run("scenarios", "Scenario matrix", first_error(res))
    worst = min(rows, key=lambda r: r["cagr_pct"])
    status = PASS if worst["cagr_pct"] > -5 else WATCH if worst["cagr_pct"] > -15 else FAIL
    line = f"Worst scenario {worst['preset']}: {'return' if worst['short'] else 'CAGR'} {worst['cagr_pct']:+.1f} %, max DD {worst['max_dd_pct']:.1f} %"
    return TestResult("scenarios", "Scenario matrix", status, line + si.note, {"rows": rows}, time.perf_counter() - t0)


def noise_injection(si: SuiteInput, *, noise: float = 0.15, runs: int = 3) -> TestResult:
    t0 = time.perf_counter()
    base = si.base_run()
    jobs = [si.job(altered={"noise": noise, "seed": k}, tag=("noise", k)) for k in range(runs)]
    jobs.append(si.job(altered={"delay": 1}, tag=("delay", 0)))
    res = si.run(jobs, "noise injection")
    broken = base.error if not base.ok else None
    b = base.metrics.get("return_pct", 0.0)
    noisy = [r.metrics["return_pct"] for r in res if r.ok and r.tag[0] == "noise"]
    delayed = next((r.metrics["return_pct"] for r in res if r.ok and r.tag[0] == "delay"), None)
    if broken or not noisy or delayed is None:
        return not_run("noise", "Noise injection", broken or first_error(res))
    worst = min(noisy + [delayed])
    drop = (b - worst) / abs(b) if b else 0.0
    status = PASS if drop < 0.3 else WATCH if drop < 0.6 else FAIL
    line = (f"Return {b:+.1f} % → {np.mean(noisy):+.1f} % with OHLC noise, "
            f"{delayed:+.1f} % with entries 1 bar late")
    return TestResult("noise", "Noise injection", status, line,
                      {"base": b, "noisy": noisy, "delayed": delayed, "drop": drop}, time.perf_counter() - t0)


def risk_sweep(si: SuiteInput, *, paths: int = 2000) -> TestResult:
    """The tested profile decides (on the multiverse markets); the other profiles only show what would pass."""
    from stm.engine.risk import store as rstore

    t0 = time.perf_counter()
    profiles = [rstore.load(si.store, n) for n in rstore.names(si.store)]
    tested = next((p for p in profiles if p.to_dict() == si.profile.to_dict()), None)
    if tested is None:                                        # a saved run's older or overridden profile
        tested = si.profile
        profiles.append(tested)
    for p in profiles:                                        # same leverage for all: only the rules differ
        for kind in ("cfd", "fx"):
            p.set(kind, "leverage", getattr(tested, kind)["leverage"])
    res = si.run([si.job(profile=p.to_dict(), keep=("daily",), tag=p.label) for p in profiles], "risk sweep")
    stored = {p.label for p in profiles if p is not tested}
    names = [p.label + (" (this run)" if p is tested and p.label in stored else "") for p in profiles]
    rows = []
    rng = np.random.default_rng(0)
    for p, name, r in zip(profiles, names, res):
        if not r.ok:
            rows.append({"profile": name, "tested": p is tested, "error": r.error})
            continue
        short = (r.metrics.get("days") or SHORT_DAYS) < SHORT_DAYS    # no yearly figure: plain return, no Calmar
        rows.append({"profile": name, "tested": p is tested, "short": short,
                     "cagr_pct": r.metrics.get("return_pct" if short else "cagr_pct"),
                     "max_dd_pct": r.metrics["max_dd_pct"], "mc95_dd_pct": single_dd95(r, paths, rng),
                     "calmar": None if short else r.metrics.get("calmar"), "trades": r.metrics["trades"]})
    if not any(r.ok for r in res):
        return not_run("risk_sweep", "Risk sweep", first_error(res), {"rows": rows})
    lim = si.mc_dd_limit
    mine = next(x for x in rows if x["tested"])
    dd = market_drawdowns(si)
    own = float(np.percentile(dd, 95)) if dd is not None else mine.get("mc95_dd_pct")
    if own is None:
        most = max(x.get("trades") or 0 for x in rows)
        return TestResult("risk_sweep", "Risk sweep", NA, f"Not enough trades: {most}, needs {MC_MIN_TRADES}", {"rows": rows})
    ok = [x for x in rows if x.get("mc95_dd_pct") is not None and x["mc95_dd_pct"] <= lim
          and x.get("cagr_pct") is not None]
    others = [x for x in ok if not x["tested"]]
    # the tested profile is judged by its deciding drawdown, not by this market's
    fit = others + ([mine] if own <= lim and mine.get("cagr_pct") is not None else [])
    best = max(fit, key=lambda x: x["cagr_pct"]) if fit else None
    where = f"across {len(dd)} markets" if dd is not None else "on this market"
    if own <= lim:
        status, line = PASS, f"Tested profile {mine['profile']}: 95th-pct DD {own:.1f} % {where}, within {lim:g} %"
    else:
        status = WATCH if others else FAIL
        line = f"Tested profile {mine['profile']}: 95th-pct DD {own:.1f} % {where}, over {lim:g} %"
        if others:
            line += f" · {max(others, key=lambda x: x['cagr_pct'])['profile']} stays within it on this market"
    return sample_rule(market_runs(si), TestResult(
        "risk_sweep", "Risk sweep", status, line,
        {"rows": rows, "best": best and best["profile"], "tested_dd95": own}, time.perf_counter() - t0))
