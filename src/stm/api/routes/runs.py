"""Backtest screen and Runs screen: run a backtest, run log, run details, report, exports."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from stm.api.deps import clean, guard, job_ref, state
from stm.api.state import AppState

router = APIRouter(prefix="/api", tags=["runs"])


class BacktestIn(BaseModel):
    strategy: str
    market_id: str
    params: dict = Field(default_factory=dict)
    profile: str = "Normal"
    overrides: dict = Field(default_factory=dict)     # keys: engine/risk/profile.py OVERRIDE_KEYS
    shorts: bool = True
    on_close: bool = False
    symbols: list[str] | None = None
    intrabar: bool = False                             # decide on the forming bar (sub-bar replay)
    decision_mode: str = "per_second"                  # per_second | fast (only differs on days with tick data)
    instrument: str | None = None                      # shares | cfd, None: the risk profile's (forex markets always use fx)
    start: str | None = None                           # first day to trade (YYYY-MM-DD, inclusive)
    end: str | None = None                             # last day to trade (inclusive)
    save: bool = True
    baseline: bool = True
    notes: str = ""
    source: str = "user"                               # user | claude (activity log)


class TwinIn(BaseModel):
    seeds: int = Field(20, ge=1, le=100)


class LogFilter(BaseModel):
    filter: str = ""


class CompareIn(BaseModel):
    run_ids: list[str]


@router.post("/backtest")
@guard
def backtest(body: BacktestIn, s: AppState = Depends(state)):
    from stm.workspace.runs import run_backtest_job

    preview = not body.save
    work = run_backtest_job(s.store, s.cfg, preview=preview, strategy=body.strategy, market_id=body.market_id, params=body.params,
                            profile=body.profile, overrides=body.overrides, shorts=body.shorts,
                            on_close=body.on_close, symbols=body.symbols,
                            intrabar=body.intrabar, decision_mode=body.decision_mode, instrument=body.instrument, baseline=body.baseline, start=body.start, end=body.end, save=body.save, notes=body.notes, activity_source=body.source)
    if preview:                                   # a new live preview replaces the old one
        for j in s.jobs.list():
            if j.kind == "preview" and j.status in ("queued", "running"):
                s.jobs.cancel(j.id)
    return job_ref(s.jobs.submit("preview" if preview else "backtest", f"Backtest {body.strategy}", work,
                                 body.strategy, body.market_id))


@router.get("/runs")
@guard
def run_log(filter: str = "", s: AppState = Depends(state)):
    from stm.workspace import runs as runstore
    return runstore.run_rows(s.store, filter)


class RunIdsIn(BaseModel):
    ids: list[str]


@router.post("/runs/delete")
@guard
def delete_runs(body: RunIdsIn, s: AppState = Depends(state)):
    from stm.robustness import suite
    from stm.workspace import delete as dl

    tests = [i for i in body.ids if i.startswith("rb-")]
    out = dl.delete_runs(s.store, [i for i in body.ids if i not in tests])
    if tests:
        for key, items in suite.delete_saved(s.store, tests).items():
            out[key] += items
    n = len(out["deleted"])
    if n:
        s.store.log_activity(f"You deleted {n} run{'' if n == 1 else 's'}", source="user")
    return out


@router.get("/runs/{run_id}")
@guard
def run_detail(run_id: str, trades: int = 200, s: AppState = Depends(state)):
    import pandas as pd

    from stm.workspace import runs as runstore

    d = runstore.run_dir(s.store, run_id)
    out = {"run_id": run_id, "summary": runstore.load_summary(s.store, run_id),
           "config": runstore.load_config(s.store, run_id)}
    chart = d / "chart.json"
    out["chart"] = json.loads(chart.read_text(encoding="utf-8")) if chart.is_file() else None
    if (d / "trades.csv").is_file():
        out["trades"] = pd.read_csv(d / "trades.csv").head(trades).to_dict("records")
    out["has_report"] = (d / "report.html").is_file()
    return clean(out)


class NoteIn(BaseModel):
    notes: str = Field("", max_length=2000)


@router.patch("/runs/{run_id}")
@guard
def set_note(run_id: str, body: NoteIn, s: AppState = Depends(state)):
    from stm.workspace import runlog
    runlog.update_row(s.store.run_log_path, run_id, notes=" ".join(body.notes.split()))
    return {"run_id": run_id}


@router.post("/runs/{run_id}/twin")
@guard
def twin(run_id: str, body: TwinIn | None = None, s: AppState = Depends(state)):
    """Random twin of a saved run (a job; the result is not saved)."""
    from stm.analytics.twin import twin_of_run
    from stm.workspace import runs as runstore

    runstore.run_dir(s.store, run_id)                              # 404 now, not in the job
    cfg = runstore.load_config(s.store, run_id)
    seeds = (body or TwinIn()).seeds

    def work(ctx):
        return clean(twin_of_run(s.store, run_id, seeds=seeds, check=ctx.check,
                                 progress=lambda i, n: ctx.progress((i - 1) / n, f"Seed {i} of {n}")))

    return job_ref(s.jobs.submit("twin", f"Random twin {run_id}", work, cfg.get("strategy", ""), cfg.get("market_id", "")))


@router.get("/runs/{run_id}/setup")
@guard
def run_setup(run_id: str, s: AppState = Depends(state)):
    from stm.workspace import runs as runstore
    return clean(runstore.setup(s.store, run_id))


@router.get("/runs/{run_id}/candles")
@guard
def trade_candles(run_id: str, trade: int = 0, around: int = 30, lo: int | None = Query(None, alias="from"),
                  hi: int | None = Query(None, alias="to"), s: AppState = Depends(state)):
    """Candles around one trade of a saved run (row `trade` of trades.csv), with its entry, exit, stop and `why`;
    `from` / `to`: other bars of the same symbol (zoom), candles only."""
    from stm.workspace import runs as runstore, shared

    out = runstore.trade_window(s.store, run_id, trade, max(1, min(around, 200)), lo, hi)
    if lo is None or hi is None:
        out["why"] = shared.reasons(s.store, run_id, trade)
    return clean(out)


class ShareIn(BaseModel):
    trade: int
    note: str = ""
    picture: str | None = None                         # base64 PNG of the trade view


@router.post("/runs/{run_id}/share")
@guard
def share_trade(run_id: str, body: ShareIn, s: AppState = Depends(state)):
    """Save one trade with everything needed to discuss it, for the MCP tool get_shared_trade."""
    from stm.workspace import shared

    sid = shared.save(s.store, run_id, body.trade, note=body.note, picture=body.picture)
    s.store.log_activity(f"You shared trade {sid}", source="user")
    return {"id": sid, "prompt": f"Analyse shared trade {sid} from STM (tool {shared.TOOL})."}


@router.get("/runs/{run_id}/blocked")
@guard
def blocked(run_id: str, s: AppState = Depends(state)):
    import pandas as pd

    from stm.workspace import runs as runstore

    f = runstore.run_dir(s.store, run_id) / "risk_log.csv"
    return clean(pd.read_csv(f).to_dict("records")) if f.is_file() and f.stat().st_size > 0 else []


@router.get("/runs/{run_id}/report")
@guard
def report(run_id: str, s: AppState = Depends(state)):
    from stm.workspace import runs as runstore

    f = runstore.run_dir(s.store, run_id) / "report.html"
    if not f.is_file():
        raise HTTPException(404, "this run has no report")
    return FileResponse(f, media_type="text/html")


@router.post("/runs/{run_id}/export")
@guard
def export_run(run_id: str, s: AppState = Depends(state)):
    from stm.workspace import runs as runstore
    return {"folder": str(runstore.export_run(s.store, run_id))}


@router.post("/runs/export-log")
@guard
def export_log(body: LogFilter | None = None, s: AppState = Depends(state)):
    from stm.workspace import runs as runstore
    return {"file": str(runstore.export_log(s.store, body.filter if body else ""))}


@router.post("/runs/compare")
@guard
def compare(body: CompareIn, s: AppState = Depends(state)):
    from stm.analytics import compare as cmp
    path = cmp.write(s.store, body.run_ids)
    return {"file": path.name, "url": f"/api/compare/{path.name}"}


@router.get("/compare/{name}")
@guard
def compare_report(name: str, s: AppState = Depends(state)):
    f = s.store.db_dir / "compare" / name
    if "/" in name or "\\" in name or not name.endswith(".html") or not f.is_file():
        raise HTTPException(404, "comparison report not found")
    return FileResponse(f, media_type="text/html")


@router.get("/exports")
@guard
def exports(s: AppState = Depends(state)):
    out = []
    for kind in ("strategy", "market", "runs"):
        d = s.store.export_dir(kind)
        if d.is_dir():
            for f in sorted(d.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)[:50]:
                out.append({"kind": kind, "name": f.name, "path": str(f), "size": f.stat().st_size if f.is_file() else None})
    return out


class VerifyIn(BaseModel):
    path: str


@router.post("/exports/verify")
@guard
def verify_export(body: VerifyIn, s: AppState = Depends(state)):
    from pathlib import Path as _P

    from stm.workspace import export as ex

    def work(ctx):
        ctx.progress(0.2, "re-running the reference backtest")
        return clean(ex.verify(s.store, _P(body.path), check=ctx.check))

    return job_ref(s.jobs.submit("verify", f"Verify {_P(body.path).name}", work))
