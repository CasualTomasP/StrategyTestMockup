"""Batch comparison: many strategies and parameter values on a development period, then a counted holdout opening.

db/batches/bt-NNNN.json holds one batch: the setup, one row per attempt (development metrics, holdout metrics once
opened) and the log of holdout openings."""

from __future__ import annotations

import contextlib
import itertools
import json
import os
import uuid
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from stm.workspace.fileio import clean, locked, read_text, write_atomic

MAX_JOBS = 10


def _folder(store) -> Path:
    return store.db_dir / "batches"


def _save(store, batch: dict) -> None:
    write_atomic(_folder(store) / f"{batch['id']}.json", json.dumps(clean(batch), indent=1))


def _try_lock(fd: int) -> bool:
    """Non-blocking OS lock: the system frees it when the file is closed or the process dies."""
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _alive(lock: Path) -> bool:
    try:
        fd = os.open(lock, os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        return not _try_lock(fd)
    finally:
        os.close(fd)


def _tally(path: Path, batch: dict) -> dict:
    """status, done and total from the overlapping runs; a killed run no longer holds its lock."""
    runs = batch.get("runs", {})
    if any(not r["over"] and _alive(path.with_suffix(f".{token}.run")) for token, r in runs.items()):
        batch["status"] = "running"
    elif runs or batch["status"] == "running":
        batch["status"] = "done" if runs and all(r["done"] == r["total"] for r in runs.values()) else "stopped"
    if runs:
        batch.update({k: sum(r[k] for r in runs.values()) for k in ("done", "total")})
    return batch


def _read(path: Path) -> dict:
    batch = json.loads(read_text(path))
    if batch.get("status") != "running":
        return batch
    with locked(path):                                # so no run ends between the read and the lock probe
        return _tally(path, json.loads(read_text(path)))


def _update(store, batch_id: str, change) -> None:
    """Read, change and save under one lock: two processes may run holdout rows of one batch at once."""
    path = _folder(store) / f"{batch_id}.json"
    with locked(path):
        batch = json.loads(read_text(path))
        change(batch)
        _save(store, _tally(path, batch))


@contextlib.contextmanager
def _running(store, batch_id: str, total: int):
    """Register one run of `total` rows; yields its counter, to be saved under batch["runs"][token]."""
    path, token = _folder(store) / f"{batch_id}.json", uuid.uuid4().hex[:8]
    lock = path.with_suffix(f".{token}.run")
    run = {"done": 0, "total": total, "over": False}
    fd = os.open(lock, os.O_CREAT | os.O_RDWR)
    try:
        _try_lock(fd)                                 # a new file: nobody else has it

        def start(b):
            if _tally(path, b)["status"] != "running":
                b["runs"] = {}                        # nothing overlaps: count from zero
            b.setdefault("runs", {})[token] = run

        _update(store, batch_id, start)
        try:
            yield token, run
        finally:
            run["over"] = True
            _update(store, batch_id, lambda b: b["runs"].update({token: run}))
    finally:
        os.close(fd)
        with contextlib.suppress(OSError):
            lock.unlink()


def load(store, batch_id: str) -> dict:
    path = _folder(store) / f"{Path(batch_id).name}.json"
    if not path.is_file():
        raise LookupError(f"no batch {batch_id}")
    return _read(path)


def listing(store) -> list[dict]:
    """Newest first, without the rows."""
    out = []
    for path in sorted(_folder(store).glob("bt-*.json"), reverse=True):
        b = _read(path)
        if "id" in b:                                 # an id just reserved has no content yet
            out.append({k: b[k] for k in ("id", "created", "status")} | {"attempts": len(b["rows"])})
    return out


def parse_spec(text: str) -> tuple[str, dict[str, list]]:
    """`id` or `id:fast=10,20;slow=50,100` -> (id, {name: values})."""
    sid, _, grid = text.partition(":")
    out: dict[str, list] = {}
    for part in filter(None, grid.split(";")):
        name, eq, values = part.partition("=")
        if not eq or not values:
            raise ValueError(f"bad grid {part!r}: use name=v1,v2;other=v3")
        out[name.strip()] = [_value(v.strip()) for v in values.split(",")]
    return sid.strip(), out


def _value(text: str):
    try:
        return json.loads(text.lower() if text.lower() in ("true", "false") else text)
    except json.JSONDecodeError:
        return text


def _attempt(home: str, strategy: str, params: dict, market_id: str, profile: dict, config: dict,
             holdout: bool) -> dict:
    """One backtest in a worker process -> the row's metrics, or {"error": reason}."""
    from stm import config as cfgmod
    from stm.analytics.edge import edge
    from stm.analytics.metrics import equity_metrics
    from stm.engine.risk.profile import RiskProfile
    from stm.engine.runner import RunConfig, run_backtest
    from stm.robustness.common import Job, _market
    from stm.strategies import registry
    from stm.workspace.store import Store

    try:
        store = Store.from_config(cfgmod.load(Path(home)))
        market = _market(Job(home=home, strategy=strategy, market={"market_id": market_id}), store)
        cfg = RunConfig(**{k: v for k, v in config.items() if k in RunConfig.__dataclass_fields__})   # old batches keep dropped keys
        res = run_backtest(market, registry.create(strategy, params, store), RiskProfile.from_dict(profile), cfg)
        eq = res.equity
        if holdout:                                   # the flat warm-up bars are not part of the period
            eq = eq[eq["timestamp"].dt.strftime("%Y-%m-%d") >= cfg.trade_from]
        if not len(res.trades):
            from stm.analytics.stats import no_trades_reason
            blocked = int((res.risk_log["action"] == "blocked").sum()) if len(res.risk_log) else 0
            return {"trades": 0, "error": no_trades_reason(res, len(res.equity), blocked)["text"]}
        m = equity_metrics(eq, cfg.capital, res.bars_per_year, res.days_per_year)
        e = edge(res, market, m["net_profit"])
        return {"trades": int(len(res.trades)), "cagr_pct": m["cagr_pct"], "max_dd_pct": m["max_drawdown_pct"],
                "return_pct": m["net_profit_pct"], "return_on_invested_pct": e["return_on_invested_pct"],
                "top2_share_pct": e["top2_share_pct"], "avg_invested": e["avg_invested"],
                "margin_calls": res.config.get("margin_calls", 0), "start": str(eq["timestamp"].iloc[0])[:10],
                "end": str(eq["timestamp"].iloc[-1])[:10]}
    except Exception as exc:                          # one broken attempt must not lose the others
        return {"error": " ".join(f"{type(exc).__name__}: {exc}".split())[:300]}


def _run(store, batch: dict, key: str, rows: list[dict], jobs: int, progress=None) -> None:
    """Fill row[key] for `rows`, saving after each so a running batch can be watched."""
    home = str(batch["home"])
    base = dict(batch["run_config"])
    cut = batch["cut_bar"]
    if key == "dev":
        base.update(end_bar=cut)
    else:
        base.update(start_bar=batch["run_config"]["start_bar"], trade_from=batch["holdout_from"])
    args = lambda r: (home, r["strategy"], r["params"], batch["market_id"], batch["profile"], base, key == "holdout")
    jobs = max(1, min(jobs, MAX_JOBS, os.cpu_count() or 1, len(rows)))
    with _running(store, batch["id"], len(rows)) as (token, run):
        def put(row, result):
            row[key] = result
            run["done"] += 1

            def change(b):
                b["rows"][row["n"] - 1][key] = result
                b["runs"][token] = run

            _update(store, batch["id"], change)
            if progress:
                progress(run["done"], len(rows), row)

        if jobs == 1:
            for r in rows:
                put(r, _attempt(*args(r)))
        else:
            with ProcessPoolExecutor(jobs) as ex:
                futures = {ex.submit(_attempt, *args(r)): r for r in rows}
                try:
                    for f in as_completed(futures):
                        put(futures[f], f.result())
                except BaseException:             # stopped: don't run the rest just to throw it away
                    ex.shutdown(cancel_futures=True)
                    raise


def create(store, home: Path, *, market_id: str, specs: list[str], holdout_from: str, dev_from: str | None = None,
           profile: str = "Normal", instrument: str | None = None, capital: float = 10_000.0,
           symbols: list[str] | None = None, shorts: bool = True, jobs: int = 8, progress=None) -> dict:
    """Run every strategy x grid value on the development period (dates before `holdout_from`)."""
    from stm.engine.risk import store as rstore
    from stm.engine.risk.profile import with_overrides
    from stm.engine.runner import RunConfig
    from stm.generator import storage
    from stm.robustness.common import ensure_data_trials, record_trials
    from stm.strategies import registry

    meta = storage.load_meta(store, market_id)
    prof = rstore.load(store, profile)
    instrument = "fx" if meta.get("asset") == "forex" else instrument or prof.instrument
    prof, _ = with_overrides(prof, None, instrument)
    market = storage.load(store, market_id)
    ref = market.bars[(symbols or [s for s in market.bars if s != "INDEX"])[0]]["timestamp"]
    day = ref.dt.strftime("%Y-%m-%d")
    cut = pd.Timestamp(holdout_from).strftime("%Y-%m-%d")
    lo = int((day < pd.Timestamp(dev_from).strftime("%Y-%m-%d")).sum()) if dev_from else 0
    hi = int((day < cut).sum())
    if not lo < hi < len(day):
        raise ValueError(f"holdout date {cut} must be inside the market ({day.iloc[0]} .. {day.iloc[-1]}) "
                         "and after the development start")

    rows = []
    for text in specs:
        sid, grid = parse_spec(text)
        names = list(grid)
        for values in itertools.product(*grid.values()):
            strat = registry.create(sid, dict(zip(names, values)) or None, store)
            params = dict(strat.param_values)
            defaults = {p.name: p.default for p in type(strat).param_specs()}
            rows.append({"n": len(rows) + 1, "strategy": sid, "params": params,
                         "changed": {k: v for k, v in params.items() if defaults.get(k) != v},
                         "dev": None, "holdout": None})
    if not rows:
        raise ValueError("give at least one strategy")

    folder = _folder(store)
    folder.mkdir(parents=True, exist_ok=True)
    with locked(folder / "ids"):
        n = max((int(p.stem[3:]) for p in folder.glob("bt-*.json")), default=0) + 1
        batch_id = f"bt-{n:04d}"
        (folder / f"{batch_id}.json").write_text("{}", encoding="utf-8")
    cfg = asdict(RunConfig(capital=capital, short_selling=shorts, symbols=symbols, instrument=instrument,
                           start_bar=lo))
    batch = {"id": batch_id, "created": datetime.now().replace(microsecond=0).isoformat(sep=" "), "home": str(home),
             "market_id": market_id, "profile": prof.to_dict(), "profile_label": prof.label, "run_config": cfg,
             "cut_bar": hi, "holdout_from": cut, "dev_start": str(day.iloc[lo]), "dev_end": str(day.iloc[hi - 1]),
             "holdout_end": str(day.iloc[-1]), "openings": [], "rows": rows, "status": "stopped", "done": 0,
             "total": len(rows)}
    ensure_data_trials(store)          # before any row is saved: the one-time fill must not count it twice
    _save(store, batch)
    try:
        _run(store, batch, "dev", rows, jobs, progress)
    finally:                                          # a stopped batch counts the rows that ran
        for sid in {r["strategy"] for r in rows}:
            n = sum(r["strategy"] == sid and r["dev"] is not None for r in rows)
            if n:
                record_trials(store, sid, n, "batch", batch_id, market={"market_id": market_id})
    return load(store, batch_id)


def best(batch: dict, n: int) -> list[int]:
    """The n rows with the highest development CAGR."""
    ran = [r for r in batch["rows"] if (r["dev"] or {}).get("cagr_pct") is not None]
    return [r["n"] for r in sorted(ran, key=lambda r: -r["dev"]["cagr_pct"])[:n]]


def open_holdout(store, batch_id: str, numbers: list[int], *, home: Path, jobs: int = 8, progress=None) -> dict:
    """Run the chosen rows on the holdout period. Every call is one counted opening, rows seen before included."""
    batch = load(store, batch_id)
    rows = [r for r in batch["rows"] if r["n"] in numbers]
    missing = set(numbers) - {r["n"] for r in rows}
    if missing or not rows:
        raise ValueError(f"{batch_id} has rows 1..{len(batch['rows'])}; unknown: {sorted(missing) or 'none given'}")
    opening = {"time": datetime.now().replace(microsecond=0).isoformat(sep=" "), "rows": sorted(numbers)}
    _update(store, batch_id, lambda b: b["openings"].append(opening))     # recorded before the first holdout number exists
    batch["home"] = str(home)                         # the app folder may have moved since the batch was made
    _run(store, batch, "holdout", rows, jobs, progress)
    return load(store, batch_id)
