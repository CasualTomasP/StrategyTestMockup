"""Holdout vault: market seeds locked away until a strategy's final verdict.

db/vault/vault.json holds, per preset, seeds drawn from the OS random source at
creation time. They are never listed in the UI / CLI and never used by other tests
(multiverse and friends skip them). Every opening is recorded (strategy, version,
params hash, time) and counted as an attempt for the Deflated Sharpe test.
Opening the vault more than once for the same strategy family downgrades the result.
"""

from __future__ import annotations

import hashlib
import json
import math
import secrets
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from stm.robustness.common import FAIL, NA, PASS, WATCH, TestResult, record_trials, family_of, first_error, not_run
from stm.robustness.context import SuiteInput
from stm.robustness.multiverse import summarize
from stm.workspace.fileio import locked, write_atomic


def _path(store) -> Path:
    return store.db_dir / "vault" / "vault.json"


def _read(store) -> dict:
    p = _path(store)
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:   # an empty dict here would unlock the seeds and reset the openings
        raise ValueError(f"{p} is damaged ({exc}); restore it from a backup") from None


def _write(store, data: dict) -> None:
    write_atomic(_path(store), json.dumps(data, indent=1))


FX_TIMEFRAME, FX_YEARS = "1Hour", 1          # forex markets are intraday only and at most a year long


def limits(preset: str, store) -> dict:
    """What a vault of this preset can hold: bar size, most symbols and years."""
    from stm.generator.candles import FX_MAJORS
    from stm.generator.scenarios import is_fx
    from stm.generator.universe import MAX_SYMBOLS, MAX_YEARS

    if is_fx(preset, store):
        return {"forex": True, "timeframe": FX_TIMEFRAME, "symbols": len(FX_MAJORS), "years": FX_YEARS}
    return {"forex": False, "timeframe": "1Day", "symbols": MAX_SYMBOLS, "years": MAX_YEARS}


def _shape(store, preset: str, seeds, symbols, years) -> dict:
    """Checked size of a vault (seed count, symbols, years, timeframe); the errors name the field and its limit."""
    from stm.generator import MarketSpec, scenarios

    scenarios.get(preset, store)                              # unknown preset: its own message
    lim = limits(preset, store)
    whole = lambda v: isinstance(v, (int, float)) and math.isfinite(v) and v == int(v)   # noqa: E731
    if not whole(seeds) or seeds < 1:
        raise ValueError("Markets: a whole number, 1 or more")
    if not whole(symbols) or not 1 <= symbols <= lim["symbols"]:
        raise ValueError(f"Symbols: 1 to {lim['symbols']}")
    if not isinstance(years, (int, float)) or not math.isfinite(years) or not 0 < years <= lim["years"]:
        raise ValueError(f"Years: at most {lim['years']:g} for forex" if lim["forex"] and years > 0
                         else f"Years: above 0, at most {lim['years']:g}")
    shape = {"symbols": int(symbols), "years": float(years), "timeframe": lim["timeframe"]}
    MarketSpec(preset=preset, seed=1, **shape).validate(store)
    return {"seeds": int(seeds), **shape}


def _draw(n: int, taken: set[int]) -> list[int]:
    out: dict[int, None] = {}
    while len(out) < n:
        s = secrets.randbelow(2 ** 31 - 2) + 1
        if s not in taken:
            out[s] = None
    return list(out)


def init(store, *, preset: str = "realistic", seeds: int = 20, symbols: int | None = None,
         years: float | None = None) -> dict:
    """symbols / years None: today's size, 10 and 10 (forex: the most it can hold, 7 and 1)."""
    lim = limits(preset, store)
    shape = _shape(store, preset, seeds, min(10, lim["symbols"]) if symbols is None else symbols,
                   min(10, lim["years"]) if years is None else years)
    with locked(_path(store)):
        data = _read(store)
        vaults = data.setdefault("vaults", {})
        if preset in vaults:
            raise ValueError(f"a vault for preset {preset!r} already exists (edit it to draw new seeds)")
        vaults[preset] = {"created": _now(), **shape, "seeds": _draw(shape["seeds"], set())}
        data.setdefault("log", [])
        _write(store, data)
    return status(store)


def edit(store, preset: str, seeds: int | None = None, symbols: int | None = None, years: float | None = None) -> dict:
    """New size and freshly drawn secret seeds, none of them used by this vault before. The openings stay.
    None keeps the current value."""
    with locked(_path(store)):
        data = _read(store)
        v = data.get("vaults", {}).get(preset)
        if v is None:
            raise ValueError(f"no vault for preset {preset!r} (stm vault init)")
        shape = _shape(store, preset, len(v["seeds"]) if seeds is None else seeds,
                       v["symbols"] if symbols is None else symbols, v["years"] if years is None else years)
        retired = v.get("retired", []) + v["seeds"]
        v.update({**shape, "seeds": _draw(shape["seeds"], set(retired)), "retired": retired})
        _write(store, data)
    return status(store)


def locked_seeds(store) -> set[int]:
    if store is None:
        return set()
    out = set()
    for v in _read(store).get("vaults", {}).values():
        out.update(int(s) for s in v.get("seeds", []) + v.get("retired", []))
    return out


def status(store) -> dict:
    """Vault sizes and openings. Never the seeds."""
    data = _read(store)
    out = {"vaults": {}, "openings": {}}
    for preset, v in data.get("vaults", {}).items():
        lim = limits(preset, store)
        out["vaults"][preset] = {"seeds": len(v["seeds"]), "symbols": v["symbols"], "years": v["years"],
                                 "timeframe": v["timeframe"], "created": v["created"], "forex": lim["forex"],
                                 "limits": {"symbols": lim["symbols"], "years": lim["years"]}}
    for e in data.get("log", []):
        out["openings"][e["family"]] = out["openings"].get(e["family"], 0) + 1
    out["log"] = data.get("log", [])[-50:]
    return out


def openings(store, strategy: str) -> int:
    fam = family_of(strategy)
    return sum(1 for e in _read(store).get("log", []) if e["family"] == fam)


def cannot_run(si: SuiteInput, preset: str) -> TestResult | None:
    """Why the vault of `preset` can't judge this setup (None: it can). Looks at and records nothing."""
    from stm.generator.scenarios import is_fx
    from stm.strategies import registry

    def no(status, text):
        return TestResult("vault", "Holdout vault", status, f"Not run: {text}" if status == NA else text, {})

    v = _read(si.store).get("vaults", {}).get(preset)
    if v is None:
        return no(WATCH, f"no vault for preset {preset!r} (stm vault init)")
    try:                                        # old vaults too: refused before the opening is logged
        _shape(si.store, preset, len(v["seeds"]), v["symbols"], v["years"])
        if v["timeframe"] != limits(preset, si.store)["timeframe"]:
            raise ValueError(f"{v['timeframe']} bars can't be built for it")
    except ValueError as exc:
        return no(NA, f"The vault for {preset!r} is invalid ({exc}); edit it")
    fx_vault, fx_setup = is_fx(preset, si.store), si.config.get("instrument") == "fx"
    # a forex vault switches an unsaved stock setup to fx by itself; a saved run must keep its own instrument
    if fx_setup != fx_vault and (fx_setup or si.run_id):
        return no(NA, f"Needs a {'forex' if fx_setup else 'stock'} vault; {preset!r} is not one")
    if v["timeframe"] == "1Day" and all(registry.get_class(p, si.store).needs_intraday
                                        for p in si.strategy.split("+")):
        return no(NA, "Needs intraday markets; this vault holds daily ones")
    return None


def comparison(si: SuiteInput, preset: str) -> TestResult:
    """The development multiverse the vault is judged against: the vault's preset, symbols, years and bars on
    development seeds, so only the seeds differ."""
    from stm.robustness import multiverse

    v = _read(si.store)["vaults"][preset]
    spec = {"preset": preset, "symbols": v["symbols"], "years": v["years"], "timeframe": v["timeframe"]}
    return multiverse.multiverse(si, spec=spec)


def evaluate(si: SuiteInput, *, preset: str = "realistic", dev_median_cagr: float | None = None) -> TestResult:
    """Final verdict on the locked seeds. Records the opening before running. `dev_median_cagr` is the
    comparison's typical figure (under 60 days: the plain return, like the vault's own)."""
    t0 = time.perf_counter()
    params_hash = hashlib.sha1(json.dumps(si.params, sort_keys=True, default=str).encode()).hexdigest()[:10]
    refused = cannot_run(si, preset)
    if refused:
        return refused
    with locked(_path(si.store)):
        data = _read(si.store)
        v = data["vaults"][preset]                # vaults are never removed
        prior = openings(si.store, si.strategy)
        data.setdefault("log", []).append({"time": _now(), "family": family_of(si.strategy), "strategy": si.strategy,
                                           "params_hash": params_hash, "params": si.params, "preset": preset})
        _write(si.store, data)
    record_trials(si.store, si.strategy, 1, "vault", f"opening {prior + 1}")
    spec = {"preset": preset, "symbols": v["symbols"], "years": v["years"], "timeframe": v["timeframe"]}
    res = si.run([si.job(market={**spec, "seed": int(s)}, tag=i) for i, s in enumerate(v["seeds"])], "holdout vault")
    ok = [r for r in res if r.ok]
    s = summarize(res)
    med, share = s["typical"] or 0.0, s["profitable_share"]
    what = "return" if s["short"] else "CAGR"
    if dev_median_cagr is not None and dev_median_cagr > 0:
        status_ = PASS if med > 0 and med >= 0.5 * dev_median_cagr else WATCH if med > 0 else FAIL
    else:
        status_ = PASS if med > 0 and share >= 0.6 else WATCH if med > 0 else FAIL
    note = ""
    failed = len(res) - len(ok)
    if len(ok) * 2 < len(res):          # under half ran: no verdict (the opening above still counts)
        return not_run("vault", "Holdout vault", f"only {len(ok)} of {len(res)} markets ran ({first_error(res)})",
                       {"openings": prior + 1, "markets": len(ok)})
    if failed:
        status_ = WATCH if status_ == PASS else status_
        note = f" · {failed} of {len(res)} runs failed"
    if prior >= 1:
        status_ = {PASS: WATCH, WATCH: FAIL, FAIL: FAIL}[status_]
        note += f" · vault opened {prior + 1}× for this strategy: result downgraded"
    dev = f" vs development {dev_median_cagr:+.1f} %" if dev_median_cagr is not None else ""
    line = f"Vault median {what} {med:+.1f} %{dev} · {share * 100:.0f} % of {len(ok)} locked markets profitable{note}"
    return TestResult("vault", "Holdout vault", status_, line,
                      {"median_cagr": med, "metric": s["metric"], "profitable_share": share, "openings": prior + 1, "markets": len(ok),
                       "per_market": [{k: r.metrics.get(k) for k in ("cagr_pct", "max_dd_pct", "sharpe")} for r in ok]},
                      time.perf_counter() - t0)


def _now() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")
