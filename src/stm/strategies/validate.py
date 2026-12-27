"""Validate and lookahead probe (Strategy screen buttons, `stm strategy validate / probe`).

Validate: code loads (syntax / import), params valid against their specs,
constraints hold, a short backtest runs without errors, warmup bars derived
from the largest indicator lookback, lint for hard-coded indicator lengths.

Lookahead probe: re-run on copies of a market whose bars after t are replaced
by a different future, for several t; every decision up to t must be identical.

Both can run on a chosen saved market instead of the synthetic one (`market`), for a strategy whose signal is too
rare to trade there. No trades stays inconclusive.

User code runs in a separate worker process with a timeout (run_isolated).
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import time
import traceback
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

OK, WARN, ERR = "ok", "warn", "error"


@dataclass
class Report:
    ok: bool = True
    lines: list[tuple[str, str]] = field(default_factory=list)   # (ok|warn|error, text)
    warmup: int | None = None
    seconds: float = 0.0
    inconclusive: bool = False      # nothing traded: the run proves nothing (never a pass)

    def add(self, status: str, text: str) -> None:
        self.lines.append((status, text))
        if status == ERR:
            self.ok = False

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Report":
        r = cls(ok=d.get("ok", False), warmup=d.get("warmup"), seconds=d.get("seconds", 0.0),
                inconclusive=d.get("inconclusive", False))
        r.lines = [tuple(x) for x in d.get("lines", [])]
        return r


def _probe_market(seed: int = 11, years: float | None = None, symbols: int = 2, intraday: bool = False):
    from stm.generator import MarketSpec, generate
    if intraday:            # an intraday strategy does nothing on daily bars: probing those would prove nothing
        return generate(MarketSpec(preset="realistic", symbols=symbols, years=years or 21 / 252, timeframe="5Min",
                                   seed=seed))
    return generate(MarketSpec(preset="realistic", symbols=symbols, years=years or 3.0, seed=seed))


def _saved_market(store, market_id: str):
    from stm.generator import storage
    m = storage.load(store, market_id)
    m.subbars, m.ticks, m.quotes = {}, {}, {}           # the probe's altered copies have none: compare like with like
    return m


def _other_future(market, seed: int = 12):
    """A saved market with every bar moved by a random factor: the different future the probe splices in."""
    from stm.generator.universe import Market
    rng, bars = np.random.default_rng(seed), {}
    for s, df in market.bars.items():
        df, factor = df.copy(), np.exp(rng.normal(0, 0.05, len(df)))
        for col in ("open", "high", "low", "close", "vwap", "volume"):
            if col in df:
                df[col] = (df[col].to_numpy(float) * factor).astype(df[col].dtype)     # volume is whole shares
        bars[s] = df
    return Market(id=market.id, spec=market.spec, bars=bars, regimes=market.regimes, meta=market.meta)


def _probe_run(name: str, store, params, seed: int, intraday: bool, check, market=None):
    """(market, engine, result) of a probe market long enough for the warm-up: a run without trades is repeated
    on a longer market while the warm-up it revealed asks for one. A chosen `market` is run once, as it is."""
    from stm.engine.runner import Engine, RunConfig
    from stm.strategies import registry

    years = None
    while True:
        mkt = market or _probe_market(seed=seed, years=years, intraday=intraday)
        eng = Engine(mkt, registry.create(name, params, store), config=RunConfig(capital=10_000.0))
        eng.check = check
        res = eng.run()
        if market or len(res.trades) or not res.warmup:
            return mkt, eng, res
        # the warm-up plus the usual room to trade: 3 years of daily bars, 21 sessions of 5-minute bars
        need = min((res.warmup / 78 + 21) / 252, 1.0) if intraday else min((res.warmup + 756) / 252, 40.0)
        if need <= mkt.spec.years * 1.01:
            return mkt, eng, res
        years = need


def _source_lint(path) -> list[str]:
    from stm.indicators import CATALOGUE
    out = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, OSError):
        return out
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                and n.func.value.id == "ctx" and n.func.attr in CATALOGUE):
            for a in n.args[:1]:
                if isinstance(a, ast.Constant) and isinstance(a.value, (int, float)) and not isinstance(a.value, bool) \
                        and a.value >= 2:
                    out.append(f"Line {n.lineno}: {n.func.attr} length is hard-coded; consider a param")
    return out


def _warmup_from_calls(calls) -> int:
    from stm.indicators import CATALOGUE
    w = 0
    for name, kw in calls:
        info = CATALOGUE.get(name)
        if info is None:
            continue
        try:
            w = max(w, info.warmup_bars(**{k: v for k, v in kw.items() if k in info.params}))
        except (TypeError, ValueError):
            continue
    return w


def _ctx_calls(engine) -> list:
    calls = []
    for ctx in engine.ctx.values():
        for key in ctx._cache:
            name, _src, args, kwargs = key
            from stm.indicators import CATALOGUE
            info = CATALOGUE.get(name)
            if info is None:
                continue
            kw = dict(zip(list(info.params), args))
            kw.update(dict(kwargs))
            calls.append((name, kw))
        dsl = ctx.state.get("dsl") if isinstance(ctx.state, dict) else None
        if dsl is not None:
            calls.extend(dsl.calls)
        for part in (ctx.state.get("_parts") or []) if isinstance(ctx.state, dict) else []:
            if isinstance(part, dict) and part.get("dsl") is not None:
                calls.extend(part["dsl"].calls)
    return calls


def validate(name: str, store=None, params: dict | None = None, check=None, market: str | None = None) -> Report:
    from stm.strategies import registry, userstore
    from stm.strategies.params import ParamError, check_constraints, resolve

    t0 = time.perf_counter()
    rep = Report()
    base = name.split("@", 1)[0]
    try:
        cls = registry.get_class(name, store)
    except (userstore.StrategyLoadError, userstore.StrategyNotFound, ValueError) as exc:
        rep.add(ERR, str(exc))
        rep.seconds = time.perf_counter() - t0
        return rep
    # params
    try:
        for p in cls.params:
            p.coerce(p.default)
        _, values, _ = registry.values_for(name, store, params)
        resolved = resolve(cls.params, values)
        bad = check_constraints(cls.constraints, resolved)
        if bad:
            rep.add(ERR, "constraint violated: " + "; ".join(bad) + " with " +
                    ", ".join(f"{k}={v}" for k, v in resolved.items() if any(k in c for c in cls.constraints)))
        else:
            cons = f" · constraint {', '.join(cls.constraints)} ok" if cls.constraints else ""
            rep.add(OK, f"{len(cls.params)} params valid{cons}")
    except ParamError as exc:
        rep.add(ERR, f"params: {exc}")
        rep.seconds = time.perf_counter() - t0
        return rep
    for p in cls.params:
        if not p.help:
            rep.add(WARN, f"Param '{p.name}' has no help text; the UI hint will be empty.")
    # run
    chosen = None
    if market:
        try:
            chosen = _saved_market(store, market)
        except Exception as exc:
            rep.add(ERR, f"cannot load market {market}: {exc}")
            rep.seconds = time.perf_counter() - t0
            return rep
    try:
        intraday = bool(getattr(cls, "needs_intraday", False))
        mkt, eng, res = _probe_run(name, store, params, 11, intraday, check, chosen)
        rep.warmup = res.warmup
        if len(res.trades):
            n_sig = int((res.decisions["outcome"] != "ignored").sum()) if len(res.decisions) else 0
            rep.add(OK, f"warmup {rep.warmup} bars · test run{f' on market {market}' if market else ''}: "
                        f"{len(res.trades)} trades, {n_sig} signals")
        else:
            rep.inconclusive = True
            where = f"market {market}" if market else f"a {round(mkt.spec.years, 2):g}-year test market"
            rep.add(WARN, f"Validate inconclusive: no trades in {where} (warm-up {rep.warmup} bars)")
        if intraday and (chosen is None or chosen.meta.get("timeframe") == "1Day"):
            rep.add(WARN, "needs an intraday market (1Hour or shorter); on daily bars it does nothing")
    except Exception as exc:  # user code
        if check:
            check()             # a cancel is not a strategy error: raise it again
        tb = traceback.extract_tb(exc.__traceback__)
        user = [f for f in tb if "stm_user_" in f.filename or f.filename.endswith(("strategy.py",))]
        where = f"line {user[-1].lineno}: " if user else ""
        rep.add(ERR, f"runtime error in on_bar: {where}{type(exc).__name__}: {exc}")
    # lint
    if store is not None and userstore.kind(store, base) == "python":
        for w in _source_lint(userstore.code_file(store, base)):
            rep.add(WARN, w)
    else:
        from stm.strategies.dsl import DslStrategy, literal_warnings
        if issubclass(cls, DslStrategy):
            for w in literal_warnings(cls):
                rep.add(WARN, w)
    rep.seconds = time.perf_counter() - t0
    return rep


def _altered(market, t: int, other):
    """Copy of `market` whose bars after t come from `other`, rescaled to continue at the same price."""
    from stm.generator.universe import Market
    bars = {}
    for s, df in market.bars.items():
        alt = other.bars[s]
        k = float(df["close"].iloc[t]) / float(alt["close"].iloc[t])
        new = df.copy()
        for col in ("open", "high", "low", "close", "vwap"):
            new.loc[t + 1:, col] = alt[col].iloc[t + 1:].to_numpy() * k
        for col in ("volume", "trade_count", "liquidity"):
            if col in alt:
                new.loc[t + 1:, col] = alt[col].iloc[t + 1:].to_numpy()
        bars[s] = new
    return Market(id=market.id + f"-probe{t}", spec=market.spec, bars=bars, regimes=market.regimes, meta=market.meta)


def lookahead_probe(name: str, store=None, params: dict | None = None, samples: int = 4, check=None,
                    market: str | None = None) -> Report:
    from stm.engine.runner import Engine, RunConfig
    from stm.strategies import registry

    t0 = time.perf_counter()
    rep = Report()
    try:
        intraday = getattr(registry.get_class(name.split("+")[0], store), "needs_intraday", False)
        chosen = _saved_market(store, market) if market else None
        mkt, _, base_res = _probe_run(name, store, params, 11, intraday, check, chosen)
        other = _other_future(mkt) if market else _probe_market(seed=12, years=mkt.spec.years, intraday=intraday)
        base = base_res.decisions
        rep.warmup = base_res.warmup
    except Exception as exc:
        if check:
            check()
        rep.add(ERR, f"cannot run the strategy: {type(exc).__name__}: {exc}")
        return rep
    n = len(mkt.bars[mkt.symbols[1]])
    lo = min(max((rep.warmup or 0) + 20, 60), n - 60)
    ts = np.unique(np.linspace(lo, n - 40, samples).astype(int))
    timestamps = pd.DatetimeIndex(mkt.bars[mkt.symbols[1]]["timestamp"])
    cols = ["time", "symbol", "signal", "outcome", "qty", "rule"]
    seen = 0
    for t in ts:
        cut = timestamps[t]
        eng = Engine(_altered(mkt, int(t), other), registry.create(name, params, store), config=RunConfig())
        eng.check = check
        res = eng.run()
        a = base[base["time"] <= cut][cols].reset_index(drop=True)
        b = res.decisions[res.decisions["time"] <= cut][cols].reset_index(drop=True)
        seen += len(a)
        if not (a.empty and b.empty) and not a.equals(b):   # empty frames with different dtypes are "no decisions"
            m = min(len(a), len(b))
            diff = next((i for i in range(m) if not a.iloc[i].equals(b.iloc[i])), m)
            when = (a.iloc[diff]["time"] if diff < len(a) else b.iloc[diff]["time"])
            rep.add(ERR, f"Lookahead probe failed: decisions at {str(when)[:10]} changed when bars after "
                         f"{str(cut)[:10]} were altered (the strategy reads future data)")
            rep.seconds = time.perf_counter() - t0
            return rep
    on = f" on market {market}" if market else ""
    if len(base_res.trades) and (seen or not market):       # rare signals can all come after the last cut point
        rep.add(OK, f"Lookahead probe passed{on} (decisions unchanged when future bars altered; {len(ts)} cut points)")
    else:
        rep.inconclusive = True
        why = "no decisions before the cut points" if len(base_res.trades) else "no trades"
        rep.add(WARN, f"Lookahead probe inconclusive: {why}{on}, so nothing was checked")
    rep.seconds = time.perf_counter() - t0
    return rep


def worker_command(args: list[str]) -> list[str]:
    if getattr(sys, "frozen", False):
        from stm.config import cli_executable
        return [cli_executable(), *args]
    return [sys.executable, "-m", "stm", *args]


def run_worker(args: list[str], timeout: float, check=None) -> tuple[str, str]:
    """(stdout, stderr) of `stm <args>` in its own process, without the Alpaca keys: it runs user code.
    `check` is polled while it runs; if it raises (job cancelled) or time is up (TimeoutError), the worker is killed."""
    from stm.marketdata.alpaca import ENV_KEYS

    keys = {k for pair in ENV_KEYS for k in pair}
    t0 = time.perf_counter()
    with subprocess.Popen(worker_command(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding="utf-8", errors="replace",
                          env={k: v for k, v in os.environ.items() if k.upper() not in keys},
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:   # no console flash
        try:
            while True:
                if check:
                    check()
                try:
                    return proc.communicate(timeout=0.5)
                except subprocess.TimeoutExpired:
                    if time.perf_counter() - t0 > timeout:
                        raise TimeoutError(f"timed out after {timeout:.0f} s (endless loop in the strategy?)") from None
        finally:
            proc.kill()                 # no-op once it has exited


def run_isolated(kind: str, name: str, home: str, params: dict | None = None, timeout: float = 120.0,
                 check=None, market: str | None = None) -> Report:
    """Run validate / probe in a separate process (user code can't hang or crash the app).
    `check` is polled while it runs; if it raises (job cancelled) the worker is killed."""
    t0 = time.perf_counter()
    args = ["_worker", kind, name, "--home", home]
    if market:
        args += ["--market", market]
    if params:
        args += ["--params", json.dumps(params)]
    try:
        out, errs = run_worker(args, timeout, check)
    except TimeoutError as exc:
        r = Report()
        r.add(ERR, f"{kind} {exc}")
        return r
    line = next((x for x in reversed(out.splitlines()) if x.startswith("{")), None)
    if line is None:
        r = Report()
        err = (errs or out).strip().splitlines()
        r.add(ERR, f"{kind} worker failed: {err[-1] if err else 'no output'}")
        r.seconds = time.perf_counter() - t0
        return r
    return Report.from_dict(json.loads(line))
