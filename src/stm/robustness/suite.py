"""Robustness suite: run selected tests, build the scorecard and the verdict,
save db/robustness/<rb_id>/ (summary.json + report.html), write the verdict to the run log."""

from __future__ import annotations

import json
import re
import shutil
import time
from datetime import datetime

from stm import __version__
from stm.robustness import adversarial, benchmark, montecarlo, multiverse, overfit, stress, sweep, walkforward
from stm.robustness.common import FAIL, NA, PASS, WATCH, TestResult, data_trials, not_run, record_trials
from stm.robustness.context import SuiteInput
from stm.workspace.fileio import read_text, write_atomic
from stm.workspace.runlog import FORMULAS

RB_ID_RE = re.compile(r"rb-([0-9]+)")          # part of a path

TESTS = {
    # key: (label, function) — the first eleven are the Robustness screen's tests
    "multiverse": ("Multiverse", lambda si, o: multiverse.multiverse(si)),
    "null": ("Null test", lambda si, o: multiverse.null_test(si, n=o.get("null_markets", 10))),
    "lookahead": ("Lookahead probe", None),
    "sweep": ("Parameter sweep", lambda si, o: sweep.parameter_sweep(si, max_combos=o.get("max_combos", 60))),
    "pbo": ("Overfitting probability", lambda si, o: overfit.overfitting(si, max_combos=o.get("max_combos", 60))),
    "walkforward": ("Walk-forward", lambda si, o: walkforward.walk_forward(si)),
    "montecarlo": ("Trade Monte Carlo", lambda si, o: montecarlo.trade_mc(si)),
    "costs": ("Cost sensitivity", lambda si, o: stress.cost_sensitivity(si)),
    "benchmark": ("Beats the index", lambda si, o: benchmark.benchmark_test(si)),
    "stats": ("Deflated Sharpe", None),
    "risk_sweep": ("Risk sweep", lambda si, o: stress.risk_sweep(si)),
    "adversarial": ("Adversarial search", lambda si, o: adversarial.search(
        si, iterations=o.get("adv_iterations", 4), population=o.get("adv_population", 12))),
    "period_split": ("Period split", lambda si, o: walkforward.period_split(si)),
    "scenarios": ("Scenario matrix", lambda si, o: stress.scenario_matrix(si)),
    "noise": ("Noise injection", lambda si, o: stress.noise_injection(si)),
}
DEFAULT = ("multiverse", "null", "lookahead", "sweep", "pbo", "walkforward", "montecarlo", "costs", "benchmark",
           "stats", "risk_sweep")
CRITICAL = ("null", "lookahead", "multiverse")      # one of these failing rejects on its own; "Robust" needs all to run


def parse_tests(spec: str | None) -> list[str]:
    if not spec or spec == "default":
        return list(DEFAULT)
    if spec == "all":
        return list(TESTS)
    keys = [k.strip() for k in spec.split(",") if k.strip()]
    bad = [k for k in keys if k not in TESTS]
    if bad:
        raise ValueError(f"unknown test(s) {', '.join(bad)}; tests: {', '.join(TESTS)}, all, default")
    return keys


def verdict(results: list[TestResult]) -> dict:
    counts = {PASS: 0, WATCH: 0, FAIL: 0, NA: 0}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    fails = [r for r in results if r.status == FAIL]
    watches = [r for r in results if r.status == WATCH]
    crit = [r for r in fails if r.key in CRITICAL]
    ran = len(results) - counts[NA]
    done = {r.key for r in results if r.status != NA}
    missing = [TESTS[k][0].lower() for k in CRITICAL if k not in done]
    if results and not ran:
        v, reason = "Inconclusive", "No test could run on this setup."
    elif crit:
        v = "Rejected"
        reason = f"Fails the {crit[0].name.lower()}: {crit[0].result}"
    elif len(fails) >= 2:
        v = "Rejected"
        reason = "Fails " + ", ".join(r.name.lower() for r in fails[:3]) + "."
    elif fails or len(watches) > 2:
        v = "Promising"
        bits = []
        if fails:
            bits.append("fails " + fails[0].name.lower())
        if watches:
            bits.append("watch " + ", ".join(r.name.lower() for r in watches[:3]))
        reason = "Mostly holds up, but " + "; ".join(bits) + "."
    elif missing:
        v, reason = "Inconclusive", f"Robust also needs: {', '.join(missing)} (not run)."
    else:
        v = "Robust"
        reason = f"Passes {counts[PASS]} of {ran} tests" + (
            f"; watch {watches[0].name.lower()}." if watches else ".")
    return {"verdict": v, "reason": reason, "pass": counts[PASS], "watch": counts[WATCH], "fail": counts[FAIL],
            "na": counts[NA]}


def run_suite(si: SuiteInput, tests: list[str], options: dict | None = None, log=None) -> dict:
    from stm.strategies import validate as val

    options = options or {}
    si.fit_intraday()
    t0 = time.perf_counter()
    results: list[TestResult] = []
    backtests = 0
    sweep_sharpes = None
    mark = si.ran[0]                      # backtests already counted in `backtests`
    dev_mark = si.dev_ran[0]
    si.variants = None
    multi_counted = False
    todo = list(tests)
    if "pbo" in todo and "sweep" in todo:  # the sweep first: PBO reuses its variants
        todo.remove("pbo")
        todo.insert(todo.index("sweep") + 1, "pbo")
    try:
        for key in todo:
            if key == "stats":
                continue                      # last: it needs the final attempt count
            label, fn = TESTS[key]
            if log:
                log(f"running {label} ...")
            t1 = time.perf_counter()
            if key == "lookahead":
                rep = val.lookahead_probe(si.strategy, si.store, si.params or None, check=si.check)
                text = rep.lines[-1][1] if rep.lines else "no result"
                if rep.inconclusive or text.startswith("cannot run"):
                    r = not_run("lookahead", label, text, {"warmup": rep.warmup})
                else:
                    r = TestResult("lookahead", label, PASS if rep.ok else FAIL,
                                   text.replace("Lookahead probe passed ", "Passed ")
                                   .replace("Lookahead probe failed: ", ""), {"warmup": rep.warmup})
                r.seconds = time.perf_counter() - t1
                backtests += 5
            else:
                r = fn(si, options)
                backtests += _backtests(key, r, si)
                if key == "sweep" and r.details.get("rows"):
                    sweep_sharpes = [x.get("sharpe") for x in r.details["rows"] if x.get("ok") and x.get("sharpe") is not None]
            mark = si.ran[0]
            if si.multi is not None and not multi_counted:   # shared by several tests: counted once, on cancel too
                backtests += len(si.multi)
                multi_counted = True
            results.append(r)
            if log:
                log(f"  {r.status:<5} {label}: {r.result}  ({r.seconds:.1f} s)")
        base = si.base_run()              # before the count: it is a backtest on this data too
    except Exception:                     # cancelled or broken: the finished backtests were still attempts
        n = backtests + si.ran[0] - mark
        if n:
            record_trials(si.store, si.strategy, n, "robustness", "suite not finished",
                          market=si.dev_market, data_n=si.dev_ran[0] - dev_mark)
        raise
    total = record_trials(si.store, si.strategy, backtests, "robustness", f"{len(tests)} tests",
                          market=si.dev_market, data_n=si.dev_ran[0] - dev_mark)
    if "stats" in tests:
        if log:
            log("running Deflated Sharpe ...")
        r = montecarlo.statistical(si, n_trials=total, trial_sharpes=sweep_sharpes)
        results.insert(list(tests).index("stats"), r)
        if log:
            log(f"  {r.status:<5} Deflated Sharpe: {r.result}")
    order = {k: i for i, k in enumerate(tests)}
    from stm.strategies import registry
    names = "+".join(p.split("@", 1)[0].strip() for p in si.strategy.split("+"))
    try:
        version = str(registry.create(si.strategy, si.params or None, si.store).version)
    except Exception:
        version = ""
    results.sort(key=lambda r: order.get(r.key, 99))
    v = verdict(results)
    return {
        "format_version": int(FORMULAS),
        "meta": {"created": datetime.now().replace(microsecond=0).isoformat(sep=" "), "app": f"stm {__version__}",
                 "strategy": names, "version": version, "run_id": si.run_id, "setup": si.setup_name,
                 "params": si.params, "profile": si.profile.label if si.profile else "Normal@1.0",
                 "dev_market": si.dev_market, "spec": si.spec, "n_markets": si.n_markets, "tests": tests,
                 "seconds": time.perf_counter() - t0, "backtests": backtests, "attempts_total": total,
                 "attempts_data": data_trials(si.store, si.dev_market)},
        "base": base.metrics if base.ok else {"error": base.error},
        "verdict": v,
        "results": [r.to_dict() for r in results],
    }


def _backtests(key: str, r: TestResult, si: SuiteInput) -> int:
    """Approximate number of backtests per test (for trial counting when a test doesn't report it)."""
    d = r.details or {}
    if key in ("multiverse", "benchmark"):
        return 0                          # the shared market runs are counted in run_suite
    if key == "null":
        return int(d.get("n", 10))
    if key == "sweep":
        return int(d.get("variants", 0))
    if key == "walkforward":
        return int(d.get("trials", 0))
    if key == "costs":
        return len(d.get("curve", []))
    if key == "risk_sweep":
        return len(d.get("rows", []))
    if key == "adversarial":
        return int(d.get("evaluated", 0)) + int(d.get("rejected", 0))
    if key == "scenarios":
        return 2 * len(d.get("rows", []))
    if key == "pbo":
        return int(d.get("backtests", 0))
    if key == "noise":
        return 4
    if key == "period_split":
        return 4
    return 1


def save(store, summary: dict, html: str | None = None) -> str:
    d = store.db_dir / "robustness"
    d.mkdir(parents=True, exist_ok=True)
    rb_id = f"rb-{_last_number(d) + 1:04d}"
    out = d / rb_id
    out.mkdir()
    summary["meta"]["id"] = rb_id
    from stm.workspace.runs import dump_json
    dump_json(summary, out / "summary.json")
    if html is not None:
        (out / "report.html").write_text(html, encoding="utf-8")
    _write_verdict(store, summary)
    return rb_id


def _last_number(d) -> int:
    """The highest number ever used: last_id.txt keeps it when the newest test is deleted."""
    n = max([int(m.group(1)) for p in d.iterdir() if p.is_dir() and (m := RB_ID_RE.fullmatch(p.name))] or [0])
    try:
        return max(n, int(read_text(d / "last_id.txt")))
    except (OSError, ValueError):
        return n


def delete_saved(store, ids: list[str]) -> dict:
    """Delete saved tests. A run they were made for gets the verdict of its newest remaining test, or none.
    The attempts stay counted: the backtests did happen."""
    from stm.workspace import runlog

    d = store.db_dir / "robustness"
    deleted, failed, runs = [], [], set()
    if d.is_dir():
        write_atomic(d / "last_id.txt", str(_last_number(d)))
    for rb in ids:
        try:
            if not RB_ID_RE.fullmatch(rb):
                raise ValueError(f"invalid test id {rb!r}")
            if (d / rb).is_dir():
                try:
                    runs.add(json.loads(read_text(d / rb / "summary.json"))["meta"].get("run_id"))
                except (OSError, ValueError, KeyError):
                    pass                                      # damaged: it can still be deleted
                shutil.rmtree(d / rb)
            deleted.append(rb)
        except (OSError, ValueError) as exc:
            failed.append({"id": rb, "reason": str(exc)})
    left = {r["run_id"]: r["id"] for r in list_saved(store) if r["run_id"] in runs}      # the newest wins
    for run_id in runs - {None, ""}:
        if run_id in left:
            _write_verdict(store, json.loads(read_text(d / left[run_id] / "summary.json")))
        else:
            try:
                runlog.update_row(store.run_log_path, run_id, verdict="", verdict_version="")
            except runlog.RunLogError:                        # the run is deleted already
                pass
    return {"deleted": deleted, "failed": failed}


def _write_verdict(store, summary: dict) -> None:
    """Put the verdict on the tested run. Testing a setup that is no saved run marks no run."""
    from stm.workspace import runlog

    run_id = summary["meta"].get("run_id")
    if run_id:
        try:
            runlog.update_row(store.run_log_path, run_id, verdict=summary["verdict"]["verdict"],
                              verdict_version=f"{summary['meta'].get('version', '')}#{summary.get('format_version', 1)}")
        except runlog.RunLogError:      # the run was deleted meanwhile
            pass


def _market_label(store, meta: dict, names: dict) -> str:
    """As in the run log: the tested run's market, else "preset · seed", else the market id."""
    dev = meta.get("dev_market") or {}
    if meta.get("run_id") in names:
        return names[meta["run_id"]]
    if "market_id" in dev:
        try:
            dev = json.loads(read_text(store.market_dir(dev["market_id"]) / "meta.json")).get("spec") or dev
        except (OSError, ValueError):
            pass
    return dev.get("market_id") or f"{dev.get('preset', '?')} · {dev.get('seed', '?')}"


def list_saved(store) -> list[dict]:
    from stm.workspace import runlog

    names = {r["run_id"]: r["market"] for r in runlog.read_rows(store.run_log_path)}
    d = store.db_dir / "robustness"
    out = []
    if d.is_dir():
        for p in sorted(d.iterdir()):
            f = p / "summary.json"
            if f.is_file():
                s = json.loads(f.read_text(encoding="utf-8"))
                base = s.get("base") or {}             # the backtest of the setup itself
                out.append({"id": p.name, "strategy": s["meta"]["strategy"], "verdict": s["verdict"]["verdict"],
                            "run_id": s["meta"].get("run_id"), "setup": s["meta"].get("setup", ""), "version": s["meta"].get("version", ""),
                            "created": s["meta"]["created"], "pass": s["verdict"]["pass"],
                            "watch": s["verdict"]["watch"], "fail": s["verdict"]["fail"],
                            "outdated": s.get("format_version", 1) < int(FORMULAS),
                            "market": _market_label(store, s["meta"], names), "days": base.get("days", ""),
                            "return_pct": base.get("return_pct"), "cagr": base.get("cagr_pct"),
                            "max_dd": base.get("max_dd_pct"), "sharpe": base.get("sharpe"), "trades": base.get("trades", "")})
    return out


__all__ = ["TESTS", "DEFAULT", "run_suite", "verdict", "save", "list_saved", "delete_saved", "parse_tests"]
