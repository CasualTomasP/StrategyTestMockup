"""Run persistence: db/runs/<run_id>/ + one row in db/run_log.csv; run exports.

db/runs/<run_id>/
  trades.csv equity.csv summary.json report.html
  risk_log.csv decisions.csv shadow_trades.csv halts.csv
  shared/<n>/   trades sent to Claude (workspace/shared.py); deleted with the run
  config.json   strategy + exact params, risk profile (full) + overrides, market, run config
db/runs/preview-<key>/   trades, decisions, summary and config of the newest live preview, for its trade view
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import re
import shutil
from datetime import datetime
from pathlib import Path

from stm.workspace import runlog
from stm.workspace.fileio import clean
from stm.workspace.store import Store, StoreError

RUN_FILES = ("trades.csv", "equity.csv", "summary.json", "report.html", "risk_log.csv",
             "decisions.csv", "shadow_trades.csv", "halts.csv", "config.json", "chart.json")
PREVIEW_RE = re.compile(r"^preview-[0-9a-f]{16}$")     # the trades of the newest live preview: not a run, replaced by the next one


class RunNotFound(LookupError):
    pass


def dump_json(obj, path: Path) -> None:
    path.write_text(json.dumps(clean(obj), indent=2), encoding="utf-8")


def _fmt(v, d=2):
    return "" if v is None else f"{v:.{d}f}"


def _save_trades(d: Path, run_id: str, result, summary: dict, *, spec: dict, overrides: dict | None,
                 strategy_label: str | None = None, start: str | None = None, end: str | None = None) -> None:
    """What the trade view reads."""
    result.trades.to_csv(d / "trades.csv", index=False, lineterminator="\n")
    result.decisions.to_csv(d / "decisions.csv", index=False, lineterminator="\n")
    dump_json(summary, d / "summary.json")
    dump_json({
        "run_id": run_id,
        "strategy": result.strategy, "strategy_label": strategy_label or result.strategy,
        "params": result.params,
        "risk_profile": result.profile.to_dict(), "overrides": overrides or {},
        "market_id": result.market_id, "market_spec": spec,
        "run_config": result.config, "symbols": result.symbols,
        "version": result.version, "start": start, "end": end, "triggers": getattr(result, "triggers", {}),
    }, d / "config.json")


def save_preview(store: Store, key: str, result, summary: dict, *, market, overrides: dict | None = None) -> str:
    """Keep the trades of a live preview so they can be opened; the one before it goes."""
    name = f"preview-{key}"
    for old in store.runs_dir.glob("preview-*"):
        if PREVIEW_RE.match(old.name) and old.name != name:
            shutil.rmtree(old, ignore_errors=True)
    d = store.runs_dir / name
    d.mkdir(parents=True, exist_ok=True)
    _save_trades(d, name, result, summary, spec=market.meta.get("spec", {}), overrides=overrides)
    return name


def save_run(store: Store, result, summary: dict, *, market=None, report_html: str | None = None,
             overrides: dict | None = None, notes: str = "", strategy_label: str | None = None,
             chart: dict | None = None, start: str | None = None, end: str | None = None,
             trial_key: str | None = None) -> str:
    from stm.robustness.common import ensure_data_trials
    ensure_data_trials(store)          # before this run is logged: the one-time fill must not count it twice
    run_id, d = store.new_run_dir()
    summary.setdefault("meta", {})["run_id"] = run_id
    spec = (getattr(market, "meta", {}) or {}).get("spec", {}) if market is not None else {}
    _save_trades(d, run_id, result, summary, spec=spec, overrides=overrides, strategy_label=strategy_label, start=start, end=end)
    result.equity.to_csv(d / "equity.csv", index=False, lineterminator="\n")
    result.risk_log.to_csv(d / "risk_log.csv", index=False, lineterminator="\n")
    result.shadow_trades.to_csv(d / "shadow_trades.csv", index=False, lineterminator="\n")
    result.halts.to_csv(d / "halts.csv", index=False, lineterminator="\n")
    if report_html is not None:
        (d / "report.html").write_text(report_html, encoding="utf-8")
    if chart is None and market is not None:
        try:
            from stm.analytics.chartdata import run_chart
            chart = run_chart(result, market)
        except Exception:
            chart = None
    if chart is not None:
        dump_json(chart, d / "chart.json")
    k = summary["kpi"]
    first = summary["meta"].get("first_bar") or ""
    last = summary["meta"].get("last_bar") or ""
    run_notes = notes or ("; ".join(summary["meta"].get("notes") or []))
    if overrides:
        run_notes = (run_notes + "; " if run_notes else "") + "modified: " + ", ".join(f"{a}={b}" for a, b in overrides.items())
    runlog.append_row(store.run_log_path, {
        "run_id": run_id,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "strategy": strategy_label or result.strategy,
        "market": (f"{spec.get('preset', '?')} · {spec.get('seed', '?')}" if spec else result.market_id)
                  + (f" · {result.config['instrument'].upper()}" if result.config.get("instrument", "shares") != "shares" else ""),
        "period": f"{first[:10]}..{last[:10]}",
        "net_profit": _fmt(k["net_profit"]),
        "cagr": _fmt(k["cagr_pct"]),
        "max_dd": _fmt(k["max_drawdown_pct"]),
        "sharpe": _fmt(k["sharpe"]),
        "trades": str(k["trades"]),
        "win_rate": _fmt(k["win_rate_pct"], 1),
        "verdict": "",
        "export_status": "",
        "notes": run_notes,
        "used_ticks": "true" if result.config.get("used_ticks") else "",
        "return_pct": _fmt(k["net_profit_pct"]),
        "days": str(k.get("days", "")),
        "no_trades": (summary.get("no_trades") or {}).get("text", ""),
    })
    from stm.robustness.common import record_trials
    count = (store, strategy_label or result.strategy, 1, "run", run_id)
    try:
        record_trials(*count, key=trial_key, market={"market_id": result.market_id})
    except Exception:
        try:                      # a damaged data file must not lose the strategy's own count
            record_trials(*count, key=trial_key)
        except Exception:
            pass
    return run_id


def run_dir(store: Store, run_id: str) -> Path:
    try:
        d = store.runs_dir / run_id if PREVIEW_RE.match(run_id) else store.run_dir(run_id)
    except StoreError as exc:
        raise RunNotFound(str(exc)) from exc
    if not (d / "summary.json").is_file():
        raise RunNotFound(f"run {run_id!r} not found in {store.runs_dir}")
    return d


def load_summary(store: Store, run_id: str) -> dict:
    return json.loads((run_dir(store, run_id) / "summary.json").read_text(encoding="utf-8"))


def load_config(store: Store, run_id: str) -> dict:
    return json.loads((run_dir(store, run_id) / "config.json").read_text(encoding="utf-8"))


def shared_count(store: Store, run_id: str) -> int:
    """Trades of a run that were sent to Claude (workspace/shared.py)."""
    d = store.runs_dir / run_id / "shared"
    return sum(p.name.isdigit() for p in d.iterdir()) if d.is_dir() else 0


def list_runs(store: Store, text_filter: str = "") -> list[dict]:
    rows = runlog.read_rows(store.run_log_path)
    if text_filter:
        f = text_filter.lower()
        rows = [r for r in rows if any(f in str(v).lower() for v in r.values())]
    return rows


def base_names(label: str) -> list[str]:
    return [p.split("@", 1)[0].strip() for p in label.split("+") if p.strip()]


def current_version(store: Store, label: str) -> str | None:
    """Current version(s) of the strategy behind a run label; None when it cannot be loaded."""
    from stm.strategies import registry
    try:
        return "+".join(str(registry.outline(b, store)["version"]) for b in base_names(label))
    except Exception:
        return None


def run_rows(store: Store, text_filter: str = "") -> list[dict]:
    """Run-log rows for the Runs screen: old rows get days / net return from their summary, plus
    `has_setup` (can be re-run exactly) and `outdated` (verdict of another strategy version or older formulas)."""
    rows = list_runs(store, text_filter)
    versions: dict[str, str | None] = {}
    for r in rows:
        d = store.runs_dir / r["run_id"]
        if not r.get("days") or not r.get("return_pct"):
            try:
                s = json.loads((d / "summary.json").read_text(encoding="utf-8"))
                eq = s.get("equity") or {}
                r["days"] = str(eq.get("days") or round((eq.get("years") or 0) * 252) or "")
                r["return_pct"] = _fmt(s["kpi"].get("net_profit_pct"))
            except (OSError, ValueError, KeyError, TypeError):
                pass
        r["has_setup"] = (d / "config.json").is_file()
        r["shared"] = shared_count(store, r["run_id"])
        label = r.get("strategy", "")
        if label not in versions:
            versions[label] = current_version(store, label)
        tested, _, formulas = (r.get("verdict_version") or "").partition("#")
        r["outdated"] = bool(r.get("verdict") and (formulas != runlog.FORMULAS
                             or (tested and versions[label] and versions[label] != tested)))
    return rows


def setup(store: Store, run_id: str) -> dict:
    """The full setup of a saved run, as needed to run or test exactly that again."""
    from stm.engine.risk.profile import RiskProfile
    from stm.strategies import registry, userstore

    try:
        cfg = load_config(store, run_id)
        rc, prof, label, params = cfg["run_config"], cfg["risk_profile"], cfg["strategy"], cfg["params"]
        spec = cfg.get("market_spec") or {}
    except (OSError, ValueError, KeyError) as exc:
        raise ValueError(f"{run_id}: setup not stored") from exc
    bases = base_names(label)
    tags = [p.partition("@")[2].strip() for p in label.split("+") if p.strip()]
    stored = str(cfg.get("version") or "")
    versions = stored.split("+") if stored else tags
    parts, differs = [], []
    for i, base in enumerate(bases):
        ver = versions[i] if i < len(versions) else ""
        cls = registry.get_class(base, store)
        old = bool(ver) and ver != str(cls.version) and userstore.kind(store, base) is not None \
            and ver in userstore.history(store, base)
        if old:
            cls = registry.get_class(f"{base}@{ver}", store)
        parts.append(f"{base}@{ver}" if old else base)
        prefix = f"{base}." if len(bases) > 1 else ""
        differs += [[prefix + p.name, params[prefix + p.name]] for p in cls.params
                    if prefix + p.name in params and params[prefix + p.name] != p.default]
    overrides = dict(cfg.get("overrides") or {})
    for key, field in (("commission", "commission_pct"), ("slippage", "slippage_bps")):
        if rc.get(field) is not None:            # an explicit slider value, even when equal to the profile's
            overrides[key] = rc[field]
    market_id = cfg.get("market_id") or ""
    forex = is_forex(store, market_id, rc.get("instrument"))
    from stm.marketdata import build as mdbuild
    vault_preset = spec.get("preset")               # a run on real data is judged by its class's synthetic vault
    if not vault_preset or vault_preset in mdbuild.datasets()["presets"] or (spec.get("options") or {}).get("real"):
        vault_preset = "fx_majors" if forex else "realistic"
    return {
        "vault_preset": vault_preset,
        "run_id": run_id, "strategy": "+".join(parts), "base": "+".join(bases), "version": "+".join(versions),
        "params": params, "differs": differs,
        "profile": RiskProfile.from_dict(prof).label, "profile_rules": prof, "overrides": overrides,
        "market_id": market_id, "market_exists": bool(market_id) and (store.market_dir(market_id) / "meta.json").is_file(),
        "market_spec": spec, "run_config": rc, "symbols": rc.get("symbols"),
        "instrument": rc.get("instrument", "shares"), "forex": forex, "intrabar": forex and bool(rc.get("intrabar")),
        "decision_mode": rc.get("decision_mode", "per_second"),
        "shorts": bool(rc.get("short_selling", True)), "on_close": bool(rc.get("process_orders_on_close")),
        "start": cfg.get("start"), "end": cfg.get("end"),
    }


FOREX_ONLY = "intrabar decisions are for forex markets only"


def is_forex(store: Store, market_id: str, instrument: str | None = None) -> bool:
    """Forex by the market's meta; a deleted market: by the run's cost model (forex always runs as fx)."""
    from stm.generator import storage

    try:
        return storage.market_asset(storage.load_meta(store, market_id))[0] == "forex"
    except (storage.MarketNotFound, OSError, ValueError):
        return instrument == "fx"


def price_digits(symbol: str, forex: bool) -> int:
    return (3 if symbol.endswith("JPY") else 5) if forex else 2


MAX_CANDLES = 400


def merge_bars(bars, lo: int, hi: int, per: int):
    """Bars [lo, hi) with `per` of them merged into one."""
    win = bars.iloc[lo:hi]
    if per <= 1:
        return win
    how = {"timestamp": "first", "open": "first", "high": "max", "low": "min", "close": "last",
           "volume": lambda v: v.sum(min_count=1)}               # all unknown stays unknown (forex)
    return win.groupby([k // per for k in range(len(win))]).agg({k: f for k, f in how.items() if k in win})


def trade_window(store: Store, run_id: str, index: int, around: int = 30, lo: int | None = None,
                 hi: int | None = None) -> dict:
    """Bars from `around` before the entry of trade `index` to `around` after its exit, or the bars [lo, hi) of its
    market; a window over 400 bars is drawn with merged candles. `first` / `stop` are None for runs saved before
    the first fill and its stop were stored."""
    import pandas as pd

    from stm.generator import storage

    d = run_dir(store, run_id)
    try:
        trades = pd.read_csv(d / "trades.csv")
        t = trades.iloc[index] if index >= 0 else None
        cfg = load_config(store, run_id)
        bars = storage.load_bars(store, cfg["market_id"], str(t["symbol"]))
    except (OSError, ValueError, KeyError, IndexError, TypeError, LookupError) as exc:
        raise ValueError("candles not available for this run") from exc
    ts = bars["timestamp"]

    def at(value) -> int:
        stamp = pd.Timestamp(value)
        if ts.dt.tz is not None and stamp.tzinfo is None:
            stamp = stamp.tz_localize(ts.dt.tz)
        return min(int(ts.searchsorted(stamp, "left")), len(ts) - 1)

    i, j = at(t["entry_time"]), at(t["exit_time"])
    if lo is None or hi is None:
        lo, hi = max(i - around, 0), min(j + around + 1, len(ts))
        per = max(1, math.ceil((hi - lo) / MAX_CANDLES))     # bars merged into one candle: a long trade stays drawable
    else:
        lo, hi = max(lo, 0), min(hi, len(ts))
        if hi <= lo:
            raise ValueError("no bars in this range")
        per = max(1, math.ceil((hi - lo) / MAX_CANDLES))
        while math.ceil((hi - lo // per * per) / per) > MAX_CANDLES:
            per += 1
        lo = lo // per * per                                 # the same bars stay together while the view moves
    win = merge_bars(bars, lo, hi, per)
    first = t.get("first_price")
    first = float(first) if first is not None and pd.notna(first) else None
    adds = t.get("adds")
    adds = [{"i": (at(a[0]) - lo) // per, "bar": at(a[0]), "price": a[1], "time": a[0][:16]}
            for a in json.loads(adds)] if isinstance(adds, str) and adds else []
    stop = t.get("first_stop")     # unknown in older runs: derived from P&L and R it would be wrong after adds
    stop = float(stop) if stop is not None and pd.notna(stop) else None
    daily = str(ts.iloc[min(1, len(ts) - 1)] - ts.iloc[0]) >= "1 days"
    return {
        "index": index, "count": len(trades), "trade": t.to_dict(), "stop": stop,
        "entry": (i - lo) // per, "exit": (j - lo) // per,
        "entry_bar": i, "exit_bar": j, "from": lo, "to": hi, "total": len(ts),
        "digits": price_digits(str(t["symbol"]), is_forex(store, cfg["market_id"], (cfg.get("run_config") or {}).get("instrument"))),
        "bars_per_candle": per, "first": first, "adds": adds,
        "candles": [[str(a)[:10] if daily else str(a)[:16], o, h, lw, c] for a, o, h, lw, c in
                    zip(win["timestamp"], win["open"], win["high"], win["low"], win["close"])],
    }


def export_run(store: Store, run_id: str) -> Path:
    """Copy a run's files to exports/runs/<run_id>/ and mark it in the run log."""
    src = run_dir(store, run_id)
    dst = store.export_dir("runs") / run_id
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for name in RUN_FILES:
        if (src / name).is_file():
            shutil.copy2(src / name, dst / name)
    try:
        runlog.update_row(store.run_log_path, run_id, export_status="run exported")
    except runlog.RunLogError:
        pass
    return dst


def export_log(store: Store, text_filter: str = "") -> Path:
    """Export the (filtered) run log as CSV to exports/runs/."""
    import csv

    rows = list_runs(store, text_filter)
    out = store.export_dir("runs") / f"run_log_{datetime.now():%Y%m%d_%H%M%S}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=runlog.COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in runlog.COLUMNS})
    return out


def prepare_backtest(store: Store, cfg, *, strategy: str, market_id: str, params: dict | None = None,
                     profile: str = "Normal", overrides: dict | None = None, capital: float | None = None,
                     shorts: bool = True, on_close: bool = False, symbols: list[str] | None = None,
                     baseline: bool = True,
                     save: bool = True, notes: str = "", activity_source: str | None = None,
                     intrabar: bool = False, decision_mode: str = "per_second", instrument: str | None = None,
                     start: str | None = None, end: str | None = None, preview: bool = False):
    """Validate the inputs now, return `execute(ctx=None)` that runs, analyses and (optionally) saves.

    The one backtest pipeline for the CLI, the API and MCP. `activity_source` set = log the run to the activity feed.
    `instrument`: None = what the risk profile trades. `start` / `end`: inclusive dates; only bars inside the range are traded."""
    import pandas as pd
    from types import SimpleNamespace

    from stm.analytics import analyze, chartdata
    from stm.analytics.report import render
    from stm.engine.risk import store as rstore
    from stm.engine.risk.profile import with_overrides
    from stm.engine.runner import Engine, RunConfig
    from stm.generator import storage
    from stm.strategies import registry

    strat = registry.create(strategy, params or None, store)
    loaded = rstore.load(store, profile)
    meta = storage.load_meta(store, market_id)           # 404 early
    instrument = instrument or loaded.instrument
    if instrument not in ("shares", "cfd", "fx"):
        raise ValueError(f"instrument must be shares, cfd or fx, got {instrument!r}")
    if meta.get("asset") == "forex":
        instrument = "fx"                                # forex always uses spread and swap
    if intrabar and storage.market_asset(meta)[0] != "forex":
        raise ValueError(FOREX_ONLY)
    prof, applied = with_overrides(loaded, overrides or None, instrument)
    commission = (overrides or {}).get("commission") if instrument == "cfd" else None   # the slider wins over the profile
    fx_slippage = (overrides or {}).get("slippage") if instrument == "fx" else None   # a run override beats the FX default
    if decision_mode not in ("per_second", "fast"):
        raise ValueError(f"decision_mode must be per_second or fast, got {decision_mode!r}")

    first = last = None
    try:
        first = pd.Timestamp(start).tz_localize(None) if start else None
        last = pd.Timestamp(end).tz_localize(None) if end else None
    except (ValueError, TypeError) as exc:
        raise ValueError(f"invalid start / end date: {exc}") from None
    if first is not None and last is not None and first > last:
        raise ValueError(f"start {start} is after end {end}")

    # one "setting" for the Deflated Sharpe attempt count
    trial_key = hashlib.sha1(json.dumps(
        [strat.version, getattr(strat, "param_values", None), prof.to_dict(), shorts, on_close, symbols, intrabar,
         decision_mode, instrument, market_id, start, end], sort_keys=True, default=str).encode()).hexdigest()[:16]

    def execute(ctx=None):
        progress = ctx.progress if ctx else (lambda *a, **k: None)
        check = getattr(ctx, "check", None) or (lambda: None)
        progress(0.05, "loading market")
        mkt = storage.load(store, market_id)
        progress(0.15, "running backtest")
        lo, hi = 0, None
        if first is not None or last is not None:
            ref = mkt.bars[(symbols or [x for x in mkt.bars if x != "INDEX"])[0]]["timestamp"]
            tz = ref.dt.tz
            bound = lambda t: t if t is None or tz is None else t.tz_localize(tz)
            lo = int(ref.searchsorted(bound(first), "left")) if first is not None else 0
            hi = int(ref.searchsorted(bound(last + pd.Timedelta(days=1)), "left")) if last is not None else len(ref)
            if hi <= lo:
                raise ValueError(f"no bars between {start or 'the first bar'} and {end or 'the last bar'} "
                                 f"(market covers {ref.iloc[0]:%Y-%m-%d} .. {ref.iloc[-1]:%Y-%m-%d})")
        rc = RunConfig(capital=capital or cfg.starting_capital, short_selling=shorts,
                       process_orders_on_close=on_close, symbols=symbols or None, intrabar=intrabar, decision_mode=decision_mode,
                       instrument=instrument,
                       commission_pct=commission, slippage_bps=fx_slippage, start_bar=lo, end_bar=hi)
        check()
        engine = Engine(mkt, strat, prof, rc)
        engine.check = check
        with getattr(ctx, "interruptible", None) or contextlib.nullcontext():
            res = engine.run()
        check()
        if lo or hi is not None:
            res.notes.append(f"date range {start or 'first'} .. {end or 'last'}: indicators warm up inside the range, "
                             "so the first trades come late")
        progress(0.6, "analysing (random-entry baseline)" if baseline else "analysing")
        summary = analyze(res, mkt, baseline=baseline, overrides=applied)
        chart = chartdata.run_chart(res, mkt)
        check()                                  # a cancelled run is not saved
        run_id = trade_run = None
        if preview and not save:
            trade_run = save_preview(store, trial_key, res, summary, market=mkt, overrides=applied)
            from stm.robustness.common import record_trials
            record_trials(store, res.strategy, 1, "preview", key=trial_key, market={"market_id": market_id})
        if save:
            progress(0.85, "saving")
            run_id = save_run(store, res, summary, market=mkt, overrides=applied, notes=notes, chart=chart,
                              start=start, end=end, trial_key=trial_key)
            (run_dir(store, run_id) / "report.html").write_text(render(res, summary, mkt, run_id), encoding="utf-8")
            if activity_source:
                who = "Claude" if activity_source == "claude" else "You"
                store.log_activity(f"{who} ran backtest {run_id}", source=activity_source)
        return SimpleNamespace(res=res, mkt=mkt, prof=prof, applied=applied, summary=summary, chart=chart,
                               run_id=run_id, trade_run=run_id or trade_run)

    return execute


def run_backtest_job(store: Store, cfg, **kw):
    """`work(ctx)` for the job queue (API) and MCP: the pipeline's result as a JSON-ready dict."""
    execute = prepare_backtest(store, cfg, **kw)

    def work(ctx):
        o = execute(ctx)
        return clean({"run_id": o.run_id, "trade_run": o.trade_run, "summary": o.summary, "chart": o.chart,
                      "trades": o.res.trades.head(200).to_dict("records"),
                      "blocked": o.res.risk_log.head(500).to_dict("records")})

    return work
