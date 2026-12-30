"""Robustness screen: tests, run the suite (job with progress), saved results, vault, trials."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from stm.api.deps import clean, guard, job_ref, state
from stm.api.state import AppState

router = APIRouter(prefix="/api", tags=["robustness"])


class RobustIn(BaseModel):
    strategy: str
    params: dict = Field(default_factory=dict)
    run_id: str | None = None              # test exactly this saved run's setup (the fields below are then ignored)
    market_id: str | None = None
    preset: str | None = None              # None: the market's own preset, else "realistic"
    symbols: int = 10
    years: float = 10
    seed: int = 42
    markets: int = 50
    tests: list[str] | None = None
    profile: str = "Normal"
    mc_limit: float = 15.0
    workers: int | None = None
    intrabar: bool = False
    decision_mode: str = "per_second"      # per_second | fast (differs only on days with tick data)
    instrument: str | None = None          # shares | cfd, None: the risk profile's (forex markets always use fx)


class VaultInit(BaseModel):
    preset: str = "realistic"
    seeds: float = 20                      # checked by the vault: its messages name the field and the limit
    symbols: float | None = None           # None: today's size for the preset
    years: float | None = None


class VaultEdit(BaseModel):
    preset: str
    seeds: float
    symbols: float
    years: float


class VaultEval(RobustIn):
    preset: str = "realistic"              # which vault
    confirm: bool = False


def _suite_input(s: AppState, body, progress):
    from stm.engine.risk import store as rstore
    from stm.engine.risk.profile import RiskProfile
    from stm.generator import storage
    from stm.robustness.context import SuiteInput, generated_spec
    from stm.strategies import registry
    from stm.workspace import runs as runstore

    run_id = body.run_id
    dev_config: dict = {}
    if run_id:
        st = runstore.setup(s.store, run_id)
        strategy, params, rc = st["strategy"], st["params"], st["run_config"]
        prof = RiskProfile.from_dict(st["profile_rules"])
        spec = generated_spec({"spec": st["market_spec"]})
        dated = bool(st["start"] or st["end"])
        if dated:                                    # test markets as long as the tested range
            eq = runstore.load_summary(s.store, run_id).get("equity") or {}
            spec["years"] = max(float(eq.get("years") or spec.get("years", 1)), 2 / 252)
        # shortcut: a forex market cropped to some hours is tested on full sessions; crop in common._market if it matters
        if st["market_exists"]:
            dev = {"market_id": st["market_id"]}
            if dated:
                dev_config = {"start_bar": rc.get("start_bar", 0), "end_bar": rc.get("end_bar")}
            if st["symbols"]:
                dev_config["symbols"] = st["symbols"]
        elif st["market_spec"].get("options", {}).get("real") or dated:
            raise ValueError(f"the market of {run_id} was deleted: build it again to test this run")
        else:
            dev = dict(st["market_spec"])                # generated markets are reproducible from their spec
        config = {"capital": rc.get("capital", s.cfg.starting_capital), "short_selling": st["shorts"],
                  "process_orders_on_close": st["on_close"], "intrabar": st["intrabar"],
                  "decision_mode": st["decision_mode"], "instrument": st["instrument"],
                  "commission_pct": rc.get("commission_pct"), "slippage_bps": rc.get("slippage_bps")}
    else:
        strategy, params = body.strategy, body.params
        prof = rstore.load(s.store, body.profile)
        if body.market_id:
            spec = generated_spec(storage.load_meta(s.store, body.market_id))
            if body.preset:
                spec["preset"] = body.preset
                spec.pop("options", None)
            dev = {"market_id": body.market_id}
        else:
            spec = {"preset": body.preset or "realistic", "symbols": getattr(body, "symbols", 10),
                    "years": getattr(body, "years", 10)}
            dev = {**spec, "seed": getattr(body, "seed", 42)}
        config = {"capital": s.cfg.starting_capital, "intrabar": body.intrabar,
                  "decision_mode": body.decision_mode, "instrument": body.instrument}
    registry.create(strategy, params or None, s.store)
    return SuiteInput(home=s.home, store=s.store, strategy=strategy, params=params, profile=prof,
                      dev_market=dev, spec=spec, n_markets=getattr(body, "markets", 50),
                      workers=getattr(body, "workers", None), config=config, dev_config=dev_config, run_id=run_id,
                      setup_name="@" + body.strategy.split("@", 1)[1] if not run_id and "@" in body.strategy else "",
                      mc_dd_limit=getattr(body, "mc_limit", 15.0), progress=progress)


def _job_target(s: AppState, body) -> tuple[str, str]:
    """(strategy, market id) a job works on; fails now (400), not inside the job."""
    from stm.workspace import runs as runstore

    if body.run_id:
        st = runstore.setup(s.store, body.run_id)
        return st["base"], st["market_id"]
    if body.intrabar:
        _require_forex(s, body)
    return body.strategy, body.market_id or ""


def _require_forex(s: AppState, body) -> None:
    """Intrabar: the chosen market and the preset of the generated test markets must both be forex."""
    from stm.generator import storage
    from stm.generator.scenarios import is_fx
    from stm.workspace.runs import FOREX_ONLY

    ok = True
    if body.market_id:
        ok = storage.market_asset(storage.load_meta(s.store, body.market_id))[0] == "forex"
    if body.preset or not body.market_id:
        ok = ok and is_fx(body.preset or "realistic", s.store)
    if not ok:
        raise ValueError(FOREX_ONLY)


@router.get("/robustness/tests")
async def tests():
    from stm.robustness import suite
    return {"tests": [{"key": k, "label": v[0], "default": k in suite.DEFAULT} for k, v in suite.TESTS.items()]}


@router.post("/robustness")
@guard
def run(body: RobustIn, s: AppState = Depends(state)):
    from stm.robustness import report, suite

    keys = suite.parse_tests(",".join(body.tests) if body.tests else "default")
    strategy, market = _job_target(s, body)

    def work(ctx):
        state_ = {"done": 0}
        total = len(keys)

        def progress(label, i, n):
            ctx.check()
            ctx.progress((state_["done"] + i / max(n, 1)) / total, f"{label} · {i} of {n} backtests")

        def log(msg):
            ctx.check()
            if msg.startswith("  "):
                state_["done"] += 1
            ctx.log(msg.strip())

        si = _suite_input(s, body, progress)
        si.check = ctx.check
        with ctx.interruptible:
            summary = suite.run_suite(si, keys, log=log)
        ctx.check()                               # cancelled: nothing saved, no verdict
        rb = suite.save(s.store, summary, report.render(summary))
        s.store.log_activity(f"Robustness {rb} for {strategy}: {summary['verdict']['verdict']}", source="user")
        return clean({"id": rb, **summary})

    return job_ref(s.jobs.submit("robustness", f"Robustness {strategy}", work, strategy, market))


@router.get("/robustness")
@guard
def saved(s: AppState = Depends(state)):
    from stm.robustness import suite
    return suite.list_saved(s.store)


_RB_ID = re.compile(r"rb-[0-9]+")          # part of a path


@router.get("/robustness/{rb_id}")
@guard
def detail(rb_id: str, s: AppState = Depends(state)):
    import json

    from stm.workspace.runlog import FORMULAS
    from stm.workspace.runs import current_version

    f = s.store.db_dir / "robustness" / rb_id / "summary.json"
    if not _RB_ID.fullmatch(rb_id) or not f.is_file():
        raise HTTPException(404, f"robustness run {rb_id} not found")
    out = json.loads(f.read_text(encoding="utf-8"))
    out["current_version"] = current_version(s.store, out["meta"]["strategy"])
    out["outdated"] = out.get("format_version", 1) < int(FORMULAS)     # older formulas
    return out


@router.get("/robustness/{rb_id}/report")
@guard
def rb_report(rb_id: str, s: AppState = Depends(state)):
    f = s.store.db_dir / "robustness" / rb_id / "report.html"
    if not _RB_ID.fullmatch(rb_id) or not f.is_file():
        raise HTTPException(404, "no report")
    return FileResponse(f, media_type="text/html")


@router.get("/vault")
@guard
def vault_status(s: AppState = Depends(state)):
    from stm.robustness import vault
    st = vault.status(s.store)
    st.pop("log", None)
    return st


@router.post("/vault")
@guard
def vault_init(body: VaultInit, s: AppState = Depends(state)):
    from stm.robustness import vault
    st = vault.init(s.store, preset=body.preset, seeds=body.seeds, symbols=body.symbols, years=body.years)
    st.pop("log", None)
    return st


@router.put("/vault")
@guard
def vault_edit(body: VaultEdit, s: AppState = Depends(state)):
    from stm.robustness import vault
    if any(j.kind == "vault" and j.active for j in s.jobs.list()):
        raise ValueError("a vault job is running; wait or cancel it")
    st = vault.edit(s.store, body.preset, body.seeds, body.symbols, body.years)
    st.pop("log", None)
    s.store.log_activity(f"Vault for {body.preset} replaced with new seeds", source="user")
    return st


@router.post("/vault/evaluate")
@guard
def vault_eval(body: VaultEval, s: AppState = Depends(state)):
    from stm.robustness import vault
    from stm.robustness.common import record_trials

    strategy, market = _job_target(s, body)
    if not body.confirm:
        raise HTTPException(400, f"opening the vault is recorded (opened {vault.openings(s.store, strategy)}× so far); "
                                 "send confirm: true")

    def work(ctx):
        def progress(label, i, n):
            ctx.check()
            ctx.progress(0.5 * i / max(n, 1) if "multi" in label else 0.5 + 0.5 * i / max(n, 1),
                         f"{label} · {i} of {n} backtests")

        si = _suite_input(s, body, progress)
        si.fit_intraday()
        refused = vault.cannot_run(si, body.preset)
        if refused:                               # before the comparison: nothing runs, nothing is counted
            return clean({"development": None, "vault": refused.to_dict()})
        try:
            dev = vault.comparison(si, body.preset)
        finally:                                  # cancelled: the finished backtests were still attempts
            if si.ran[0]:
                record_trials(s.store, strategy, si.ran[0], "robustness", "vault comparison")
        med = None if dev.status == "N/A" else dev.details.get("typical")
        ctx.check()
        # from here the opening counts even when cancelled: the UI reads this message to say so
        ctx.progress(0.5, f"holdout vault · 0 of {vault.status(s.store)['vaults'][body.preset]['seeds']}")
        r = vault.evaluate(si, preset=body.preset, dev_median_cagr=med)
        s.store.log_activity(f"Vault opened for {strategy}: {r.status}", source="user")
        return clean({"development": dev.to_dict(), "vault": r.to_dict()})

    return job_ref(s.jobs.submit("vault", f"Vault · {strategy}", work, strategy, market))


@router.get("/trials/{strategy}")
@guard
def trials(strategy: str, preset: str = "realistic", run_id: str | None = None, s: AppState = Depends(state)):
    """`data`: attempts on the data this screen's setup would test (None: that setup can't be built)."""
    from stm.robustness.common import data_trials, family_of, trials as tr
    t = tr(s.store, strategy)
    try:
        si = _suite_input(s, RobustIn(strategy=strategy, preset=preset, run_id=run_id), None)
        si.fit_intraday()
        dev = si.dev_market
    except (ValueError, LookupError):
        dev = None
    return {"family": family_of(strategy), "count": t["count"], "by_kind": t["by_kind"],
            "data": None if dev is None else data_trials(s.store, dev)}


@router.get("/batches")
@guard
def batches(s: AppState = Depends(state)):
    from stm.workspace import batch
    return batch.listing(s.store)


@router.get("/batches/{batch_id}")
@guard
def batch_detail(batch_id: str, s: AppState = Depends(state)):
    """One batch for the results view (started and opened from the command line only)."""
    from stm.workspace import batch

    b = batch.load(s.store, batch_id)
    keys = ("id", "created", "status", "done", "total", "dev_start", "dev_end", "holdout_from", "holdout_end", "rows")
    return clean({k: b.get(k) for k in keys} | {"opened": len(b.get("openings", []))})
