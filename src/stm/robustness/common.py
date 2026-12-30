"""Shared machinery for robustness tests: one backtest job (picklable, runs in a
worker process), a parallel map, compact result metrics and the trial counter."""

from __future__ import annotations

import hashlib
import json
import math
import os
from concurrent.futures import ProcessPoolExecutor, wait
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

PASS, WATCH, FAIL = "Pass", "Watch", "Fail"
NA = "N/A"                  # the test cannot run here: not counted in the verdict


@dataclass
class Job:
    """Everything a worker needs to rebuild a backtest from scratch."""
    home: str                                 # app folder (custom presets / user strategies)
    strategy: str
    params: dict = field(default_factory=dict)
    profile: dict | None = None               # RiskProfile.to_dict(); None = Normal
    market: dict = field(default_factory=dict)  # MarketSpec fields, or {"market_id": ...}
    scenario: dict | None = None              # optional Scenario.to_dict() override (adversarial search)
    config: dict = field(default_factory=dict)  # RunConfig fields
    altered: dict | None = None               # e.g. {"noise": 0.2, "delay": 1}
    keep: tuple = ()                          # extra outputs: "trades", "daily", "bench"
    tag: object = None                        # caller's key, returned unchanged


@dataclass
class JobResult:
    tag: object
    ok: bool
    error: str = ""
    metrics: dict = field(default_factory=dict)
    daily_returns: list = field(default_factory=list)
    realism: dict | None = None
    days_per_year: float = 252.0                        # the market's trading days per year
    bench: dict | None = None                           # daily excess over the index; None: no index


_MARKET_CACHE: dict = {}


def _market(job: Job, store):
    from stm.generator import MarketSpec, generate, storage
    from stm.generator.scenarios import Scenario

    if "market_id" in job.market:
        key = ("id", job.market["market_id"])
        if key not in _MARKET_CACHE:
            _MARKET_CACHE.clear()
            _MARKET_CACHE[key] = storage.load(store, job.market["market_id"])
        return _MARKET_CACHE[key]
    spec = MarketSpec(**job.market)
    key = ("spec", json.dumps(job.market, sort_keys=True, default=str), json.dumps(job.scenario, sort_keys=True,
                                                                                  default=str))
    if key not in _MARKET_CACHE:
        if len(_MARKET_CACHE) > 4:
            _MARKET_CACHE.clear()
        scen = Scenario.from_dict(job.scenario) if job.scenario else None
        _MARKET_CACHE[key] = generate(spec, store, scenario=scen)
    return _MARKET_CACHE[key]


def _alter(market, altered: dict, seed: int):
    """Noise injection: multiplicative noise on OHLC (fraction of each bar's range)."""
    from stm.generator.storage import market_asset
    from stm.generator.universe import Market
    from stm.workspace.runs import price_digits

    noise = float(altered.get("noise", 0.0))
    if noise <= 0:
        return market
    rng = np.random.default_rng(seed)
    bars = {}
    forex = market_asset(market.meta)[0] == "forex"
    for s, df in market.bars.items():
        d = df.copy()
        digits = price_digits(s, forex)
        rngs = (d["high"] - d["low"]).to_numpy(float)
        for col in ("open", "close"):
            d[col] = np.round(d[col].to_numpy(float) + noise * rngs * rng.standard_normal(len(d)), digits)
        d["high"] = np.maximum.reduce([d["high"].to_numpy(float), d["open"].to_numpy(float), d["close"].to_numpy(float)])
        d["low"] = np.minimum.reduce([d["low"].to_numpy(float), d["open"].to_numpy(float), d["close"].to_numpy(float)])
        d["low"] = np.maximum(d["low"], 10.0 ** -digits)
        bars[s] = d
    return Market(id=f"{market.id}-noise{noise:g}-{seed}", spec=market.spec, bars=bars, regimes=market.regimes, meta=market.meta)


class _Delayed:
    """Wraps a strategy so every signal is executed one bar later (entry-shift test)."""

    def __init__(self, inner, bars: int = 1):
        self.inner = inner
        self.bars = bars
        for a in ("id", "version", "param_values", "family"):
            setattr(self, a, getattr(inner, a))
        self.run_label = getattr(inner, "run_label", inner.label)
        self.label = self.run_label

    def init(self, ctx):
        self.inner.init(ctx)
        ctx.state.setdefault("_delay_q", [])

    def on_bar(self, ctx):
        q = ctx.state.setdefault("_delay_q", [])
        q.append(self.inner.on_bar(ctx) or [])
        return q.pop(0) if len(q) > self.bars else []


def run_job(job: Job) -> JobResult:
    from stm import config as cfgmod
    from stm.analytics.metrics import daily_returns, equity_metrics, trade_metrics
    from stm.engine.risk.profile import RiskProfile, builtin
    from stm.engine.runner import RunConfig, run_backtest
    from stm.strategies import registry
    from stm.workspace.store import Store

    try:
        store = Store.from_config(cfgmod.load(Path(job.home)))
        mkt = _market(job, store)
        if job.altered:
            mkt = _alter(mkt, job.altered, seed=int(job.altered.get("seed", 0)))
        strat = registry.create(job.strategy, job.params or None, store)
        if job.altered and job.altered.get("delay"):
            strat = _Delayed(strat, int(job.altered["delay"]))
        prof = RiskProfile.from_dict(job.profile) if job.profile else builtin("Normal")
        cfg = RunConfig(**{k: v for k, v in job.config.items() if k in RunConfig.__dataclass_fields__})
        res = run_backtest(mkt, strat, prof, cfg)
        eq = res.equity                       # without the flat warm-up bars of a later start
        if cfg.trade_from is not None:
            eq = eq.iloc[max(0, cfg.trade_from - cfg.start_bar):].reset_index(drop=True)
        eqm = equity_metrics(eq, cfg.capital, res.bars_per_year, res.days_per_year)
        tm = trade_metrics(res.trades)
        m = {
            "return_pct": eqm["net_profit_pct"], "cagr_pct": eqm["cagr_pct"], "max_dd_pct": eqm["max_drawdown_pct"],
            "sharpe": eqm["sharpe"], "calmar": eqm["calmar"], "trades": tm.get("total_trades", 0),
            "win_rate_pct": tm.get("percent_profitable"), "expectancy_r": tm.get("expectancy_r"),
            "fees": float(res.config.get("fees_paid", 0.0)), "years": eqm["years"],
            "fees_pct": float(res.config.get("fees_paid", 0.0)) / cfg.capital * 100.0, "days": eqm["days"],
            "warmup": res.warmup,
        }
        out = JobResult(tag=job.tag, ok=True, metrics=m, days_per_year=res.days_per_year)
        if "trades" in job.keep and len(res.trades):
            out.metrics["trade_r"] = [x for x in res.trades["r"].to_numpy(float).tolist() if x == x]
        if "daily" in job.keep:
            out.daily_returns = daily_returns(eq, cfg.capital).tolist()
        if "bench" in job.keep and "INDEX" in mkt.bars:
            from stm.robustness.benchmark import excess_returns
            out.bench = {"excess": excess_returns(eq, mkt.bars["INDEX"], cfg.capital).tolist(),
                         "index": _index_name(mkt.meta)}
        if "realism" in job.keep:
            meta = mkt.meta.get("per_symbol", {})
            out.realism = {"index": (meta.get("INDEX") or {}).get("realism"),
                           "index_close": [float(mkt.bars["INDEX"]["close"].iloc[0]),
                                           float(mkt.bars["INDEX"]["close"].iloc[-1])] if "INDEX" in mkt.bars else None}
        return out
    except Exception as exc:  # report, keep the suite going
        return JobResult(tag=job.tag, ok=False, error=f"{type(exc).__name__}: {exc}")


def _index_name(meta: dict) -> str:
    if meta.get("kind") != "real":
        return "market index"
    from stm.marketdata import build as mdbuild
    preset = mdbuild.datasets()["presets"].get((meta.get("real") or {}).get("preset")) or {}
    return preset.get("benchmark") or "market index"


def run_jobs(jobs: list[Job], workers: int | None = None, progress=None) -> list[JobResult]:
    """Run jobs, in parallel worker processes when there are enough of them."""
    if workers is None:
        workers = min(8, os.cpu_count() or 1)
    out: list[JobResult] = []
    if workers <= 1 or len(jobs) < 6:
        for i, j in enumerate(jobs):
            out.append(run_job(j))
            if progress:
                progress(i + 1, len(jobs))
        return out
    ex = ProcessPoolExecutor(max_workers=workers)
    finished = False
    try:
        futures = [ex.submit(run_job, j) for j in jobs]
        pending = set(futures)
        while pending:
            _, pending = wait(pending, timeout=0.5)
            if progress:                       # also the cancel point: it may raise
                progress(len(jobs) - len(pending), len(jobs))
        out = [f.result() for f in futures]
        finished = True
    finally:
        # cancelled: drop the queued backtests and don't wait for the running ones
        ex.shutdown(wait=finished, cancel_futures=True)
    return out


def pct(values, q) -> float | None:
    v = [x for x in values if x is not None and math.isfinite(x)]
    return float(np.percentile(v, q)) if v else None


# -- trial counter -------------------------------------------------------------------------

def family_of(strategy: str) -> str:
    return "+".join(sorted(p.split("@", 1)[0].strip() for p in strategy.split("+") if p.strip()))


def _trials_path(store) -> Path:
    return store.db_dir / "trials.json"


# -- attempts per market data (all strategies together; deleting one never lowers it) -------

def _data_path(store) -> Path:
    return store.db_dir / "trials_data.json"


def data_key(store, market: dict) -> str | None:
    """What one data count belongs to. Real markets: their dataset preset, so rebuilt snapshots share it;
    others: the market id, or a hash of the spec when never saved. None: the saved market is gone."""
    if "market_id" in market:
        try:
            meta = json.loads((store.market_dir(market["market_id"]) / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        real = meta.get("real") or {}
        return (meta.get("kind") == "real" and real.get("preset")) or market["market_id"]
    from stm.generator import MarketSpec

    spec = asdict(MarketSpec(**market))
    spec["years"] = float(spec["years"])                      # 10 and 10.0 are the same data
    return "spec-" + hashlib.sha1(json.dumps(spec, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _bump(markets: dict, key: str, n: int, kind: str) -> None:
    entry = markets.setdefault(key, {"count": 0, "by_kind": {}})
    entry["count"] += int(n)
    entry["by_kind"][kind] = entry["by_kind"].get(kind, 0) + int(n)


def _past_attempts(store) -> dict:
    """The attempts still on disk from before data counts existed: saved runs and batch rows."""
    from stm.workspace import runlog
    from stm.workspace.fileio import read_text

    out: dict = {}

    def add(market_id, n, kind):
        key = data_key(store, {"market_id": market_id or ""})
        if key and n:
            _bump(out, key, n, kind)

    for row in runlog.read_rows(store.run_log_path):
        try:
            cfg = json.loads((store.run_dir(row["run_id"]) / "config.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        add(cfg.get("market_id"), 1, "run")
    for path in sorted((store.db_dir / "batches").glob("bt-*.json")):
        try:
            b = json.loads(read_text(path))
        except (OSError, ValueError):
            continue
        add(b.get("market_id"), sum(r.get("dev") is not None for r in b.get("rows", [])), "batch")
    return out


def ensure_data_trials(store) -> None:
    """Create the file from history, once. Call before writing or deleting a run or batch."""
    from stm.workspace.fileio import locked, write_atomic

    path = _data_path(store)
    if path.is_file():
        return
    past = _past_attempts(store)                              # outside the lock: it can take a while
    with locked(path):
        if not path.is_file():
            write_atomic(path, json.dumps({"markets": past}, indent=1))


def _read_counts(path: Path) -> dict:
    """trials.json / trials_data.json; a damaged file is an error, never zero attempts."""
    from stm.workspace.fileio import read_text
    try:
        return json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is damaged ({exc}); fix or delete it") from None


def data_trials(store, market: dict) -> int:
    ensure_data_trials(store)
    data = _read_counts(_data_path(store))
    return data["markets"].get(data_key(store, market), {}).get("count", 0)


def _record_data(store, market: dict, n: int, kind: str) -> None:
    from stm.workspace.fileio import locked, write_atomic

    key = data_key(store, market)
    if not key or n <= 0:
        return
    path = _data_path(store)
    with locked(path):
        data = _read_counts(path)
        _bump(data["markets"], key, n, kind)
        write_atomic(path, json.dumps(data, indent=1))


def record_trials(store, strategy: str, n: int, kind: str, note: str = "", key: str | None = None,
                  market: dict | None = None, data_n: int | None = None) -> int:
    """Count n attempts for the strategy family; returns the new total.

    `key` identifies one setting: kind "preview" counts it once, and a later saved run of a
    previewed setting is not counted again. `market` also counts them for its data (`data_n` when
    only part of them ran on it)."""
    from stm.workspace.fileio import locked, write_atomic

    if market is not None:
        ensure_data_trials(store)
    path = _trials_path(store)
    with locked(path):   # app threads and the MCP process all count trials
        data = _read_counts(path) if path.is_file() else {}
        fam = family_of(strategy)
        entry = data.setdefault(fam, {"count": 0, "by_kind": {}, "events": []})
        if key is not None:
            seen = entry.setdefault("previewed", [])
            if key in seen:
                return entry["count"]
            if kind == "preview":
                entry["previewed"] = (seen + [key])[-2000:]
        if market is not None:       # first: a damaged data file raises before anything is counted
            _record_data(store, market, n if data_n is None else data_n, kind)
        entry["count"] += int(n)
        entry["by_kind"][kind] = entry["by_kind"].get(kind, 0) + int(n)
        entry["events"] = (entry["events"] + [{"time": datetime.now().replace(microsecond=0).isoformat(sep=" "),
                                                "kind": kind, "n": int(n), "strategy": strategy, "note": note}])[-300:]
        write_atomic(path, json.dumps(data, indent=1))
    return entry["count"]


def trials(store, strategy: str) -> dict:
    path = _trials_path(store)
    data = _read_counts(path) if path.is_file() else {}
    return data.get(family_of(strategy), {"count": 0, "by_kind": {}, "events": []})


@dataclass
class TestResult:
    __test__ = False            # not a pytest test class
    key: str
    name: str
    status: str                 # Pass / Watch / Fail
    result: str                 # one line, e.g. "Break-even at 22 bps"
    details: dict = field(default_factory=dict)
    seconds: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def not_run(key: str, name: str, error, details: dict | None = None) -> TestResult:
    """A test that could not run: never a Fail, and the reason on one line."""
    return TestResult(key, name, NA, "Not run: " + " ".join(str(error).split())[:300], details or {})


def first_error(results) -> str:
    return next((r.error for r in results if not r.ok), "no runs")
