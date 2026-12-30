"""Market screen: generate, list, inspect, chart, export."""

from __future__ import annotations

import re
import json
import threading

import pandas as pd

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from stm.api.deps import clean, guard, job_ref, state
from stm.api.state import AppState

router = APIRouter(prefix="/api", tags=["markets"])
_FETCH_LOCK = threading.Lock()


class MarketIn(BaseModel):
    model_config = ConfigDict(extra="allow")         # unknown fields (the removed `mix` / `intraday` / `timeframe`) answer 400, see generate()
    preset: str = "realistic"
    symbols: int = 10
    years: float = 10
    seed: int = 42
    start: str = "2015-01-02"
    options: dict = Field(default_factory=dict)
    shocks: list[dict] = Field(default_factory=list)
    script: list[dict] = Field(default_factory=list)
    day: str | None = None           # real intraweek: the (last) downloaded session; real forex: the end day (YYYY-MM-DD)
    days: int | None = None          # intraday: number of sessions (1-63 synthetic and real forex, 1-5 real stocks), 1Min bars
    hours: float | None = None       # forex: the first N hours of the session (<= 24)
    pairs: list[str] | None = None   # real forex: the pairs to build (default: the 7 USD ones)
    bars: str = "1Day"               # real stocks with a length in years: 1Day | 5Min (full downloaded history)


class ExportIn(BaseModel):
    symbols: list[str] | None = None


class FetchIn(BaseModel):
    symbols: list[str]
    timeframes: list[str] = Field(default_factory=lambda: ["1Day", "1Min"])
    years: float = 3.0
    update: bool = False             # only add what is new since the last download
    fine: bool = False               # trades (tick data) instead of bars
    days: int = 3                    # fine: the last N trading days (ignored when `day` is given)
    day: str | None = None           # fine: one session (YYYY-MM-DD)
    day_list: list[str] | None = None    # fine: several sessions (wins over `day`)
    quotes: bool = False             # stocks: also the NBBO quotes (last per second)


@router.post("/data/fetch")
@guard
def fetch_data(body: FetchIn, s: AppState = Depends(state)):
    from stm.marketdata import build as mdbuild, store as mdstore

    syms = list(body.symbols)
    if not syms:
        raise ValueError("no symbols to fetch")
    days = body.day_list or ([body.day] if body.day else None)
    if body.day_list:
        days = [str(pd.Timestamp(d).date()) for d in body.day_list]        # 400 now for a bad date

    def work_fine(ctx):
        def progress(sym, day, i, n):
            ctx.progress(i / max(n, 1), f"Downloading {sym} {day} ({i + 1} of {n})")

        r = mdbuild.fetch_fine(s.store.market_data_dir, syms, body.days, log=ctx.log, progress=progress,
                               should_stop=lambda: ctx.cancelled, day_list=days,
                               quotes=body.quotes)
        if r["stopped"]:
            ctx.progress(None, f"Cancelled. {r['done'] + r['skipped']} of {r['total']} symbol-days kept.")
        return r

    def work(ctx):
        failed: list[str] = []
        def log(line):                     # logged after each saved step: a safe cancel point
            ctx.log(line)
            ctx.check()

        root, known = s.store.market_data_dir, mdbuild.datasets()["symbols"]
        for i, sym in enumerate(syms):
            ctx.check()
            ctx.progress(i / len(syms), f"Downloading {sym} ({i + 1} of {len(syms)})")
            if sym in known and mdstore.read_meta(root, known[sym]["source"], sym).get("timeframes"):
                # a split since the last download changed all older prices: this loads them again before more are added
                bad = mdbuild.fetch(root, [sym], body.timeframes, body.years, update=True, log=log)
                if bad or body.update:
                    failed += bad
                    ctx.progress((i + 1) / len(syms))
                    continue
            failed += mdbuild.fetch(s.store.market_data_dir, [sym], body.timeframes, body.years, log=log)
            ctx.progress((i + 1) / len(syms))
        return {"fetched": [x for x in syms if x not in failed], "failed": failed}

    with _FETCH_LOCK:                                              # check+submit atomic: two POSTs cannot both pass
        _one_fetch(s)
        from stm.marketdata.fxdata import PAIRS

        if any(x in PAIRS for x in syms):
            raise ValueError("forex data comes from HistData: use Setup, Database, Forex (POST /api/data/forex)")
        if body.fine:
            mdbuild.fine_symbols(syms)                             # 400 now for non-Alpaca symbols
            return job_ref(s.jobs.submit("fetch", f"Tick data for {len(syms)} symbol(s)", work_fine))
        return job_ref(s.jobs.submit("fetch", f"Fetch {len(syms)} symbol(s)", work))


def _one_fetch(s: AppState, waits: bool = False) -> None:
    """`waits`: the caller waits for a cancelled job itself (forex: histdata._RUN_LOCK)."""
    if any(j.kind == "fetch" and (j.status in ("queued", "running") if waits else j.active) for j in s.jobs.list()):
        raise ValueError("a data fetch is already running (a cancelled one needs a moment to stop)")    # concurrent fetches share parquet/.tmp files


# -- forex from HistData: the coverage grid ---------------------------------------------------------

class CellIn(BaseModel):
    pair: str
    tf: str                          # M1 (a year of minutes) | T (a month of ticks)
    year: int = Field(ge=2000, le=2100)
    month: int | None = Field(default=None, ge=1, le=12)


class ForexIn(BaseModel):
    cells: list[CellIn] = Field(default_factory=list)      # empty: import the files that are waiting


_FOREX_JOB: dict = {}                # the last forex job and its cells, so the screen can reattach


def _forex_job(s: AppState) -> dict | None:
    j = s.jobs.get(_FOREX_JOB.get("job", ""))
    return _FOREX_JOB if j and j.status in ("queued", "running") else None


@router.get("/data/forex")
@guard
def forex_status(s: AppState = Depends(state)):
    from stm.marketdata import build as mdbuild, histdata

    return clean({**histdata.status(s.store.market_data_dir), "job": _forex_job(s), "off": mdbuild.fx_off()})


class ForexOffIn(BaseModel):
    off: list[str]


@router.put("/data/forex")
@guard
def forex_off(body: ForexOffIn):
    """The imported pairs that Market leaves out."""
    from stm.marketdata import build as mdbuild

    return {"off": mdbuild.save_fx_off(body.off)}


@router.post("/data/forex")
@guard
def forex_run(body: ForexIn, s: AppState = Depends(state)):
    """Download the files of `cells` (and import each as it arrives); without cells, import the waiting raw files."""
    from stm.marketdata import histdata

    root = s.store.market_data_dir
    with _FETCH_LOCK:
        _one_fetch(s, waits=True)
        download = bool(body.cells)
        names: list[str] = []
        for c in body.cells:
            names += histdata.cell_files(histdata.raw_dir(root), c.pair, c.tf, c.year, c.month)
        names = list(dict.fromkeys(names)) if download else histdata.waiting(root)
        if not names:
            raise ValueError("nothing to download or import")

        def work(ctx):
            def progress(i, n, name):
                ctx.progress(i / n, f"{i + 1} of {n} · {histdata.label(name)}")

            r = histdata.run(root, names, download, progress=progress, should_stop=lambda: ctx.cancelled)
            return {**r, "download": download}

        ref = job_ref(s.jobs.submit("fetch", f"Forex: {len(names)} file{'s' if len(names) != 1 else ''}", work))
        cells = []
        for n in names:
            pair, tf, year, month = histdata.NAME.match(n).groups()
            cells.append(histdata.cell_key(pair, tf, int(year), int(month) if month else None))
        _FOREX_JOB.clear()
        _FOREX_JOB.update(ref, cells=cells, download=download)
    return ref


class StocksIn(BaseModel):
    symbols: list[str]
    random: list[str] | None = None        # the ones "Random ticker fill" drew; None = as saved


class TickerIn(BaseModel):
    symbol: str


def _ticker(sym: str) -> str:
    t = sym.strip().upper()
    if not re.fullmatch(r"[A-Z]{1,5}(\.[A-Z])?", t):
        raise ValueError(f"{sym!r} is not a ticker")
    return t


@router.get("/data/stocks")
@guard
def get_stocks(s: AppState = Depends(state)):
    from stm.marketdata import build as mdbuild
    p = mdbuild.datasets()["presets"][mdbuild.STOCKS_PRESET]
    return {"symbols": p["symbols"], "benchmark": p.get("benchmark")}


@router.post("/data/stocks/check")
@guard
def check_stock(body: TickerIn, s: AppState = Depends(state)):
    from stm.marketdata import alpaca
    t = _ticker(body.symbol)
    try:
        ok = alpaca.Client(*alpaca.get_keys()).asset_tradable(t)
    except alpaca.AlpacaError as exc:           # no keys / offline / rejected: not added
        raise ValueError(str(exc)) from None
    if not ok:
        raise ValueError(f"{t} is not a tradable US stock at Alpaca")
    return {"symbol": t}


@router.put("/data/stocks")
@guard
def put_stocks(body: StocksIn, s: AppState = Depends(state)):
    from stm.marketdata import build as mdbuild
    return {"symbols": mdbuild.save_stocks([_ticker(x) for x in body.symbols], body.random)}


@router.get("/data/fine")
@guard
def fine_status(asset: str = "stocks", s: AppState = Depends(state)):
    """Downloaded tick days, newest first: day, symbol count, symbol list, whether quotes exist (stocks)."""
    from stm.marketdata import fxdata

    root = s.store.market_data_dir
    if asset == "forex":
        return [{"day": d, "symbols": len(p), "symbol_list": p, "quotes": False}
                for d, p in sorted(fxdata.tick_days(root).items(), reverse=True)]
    from stm.marketdata import build as mdbuild
    rows = mdbuild.tick_days(root)
    win = mdbuild.session_windows(root, [r["day"] for r in rows])      # the server's calendar: holidays are not "missing"
    return [{**r, "sessions": win[r["day"]]} for r in rows]


@router.get("/data/fine/options")
@guard
def fine_options(s: AppState = Depends(state)):
    """Stocks: the finished trading days whose ticks are not complete, newest first, back to where every stock has minute bars."""
    from stm.marketdata import build as mdbuild

    root = s.store.market_data_dir
    names = mdbuild.datasets()["presets"][mdbuild.STOCKS_PRESET]["symbols"]
    have = {r["day"]: r["symbols"] for r in mdbuild.tick_days(root)}
    first = [r["timeframes"]["1Min"]["first"] for r in mdbuild.coverage(root, mdbuild.STOCKS_PRESET)["symbols"] if "1Min" in r["timeframes"]]
    since = max(first) if first else (pd.Timestamp.now() - pd.DateOffset(years=3)).strftime("%Y-%m-%d")
    return [d for d in reversed(mdbuild.trading_days(root, since)) if have.get(d, 0) < len(names)]


@router.delete("/data/fine/{symbol}")
@guard
def fine_delete(symbol: str, day: str | None = None, s: AppState = Depends(state)):
    from stm.marketdata import store as mdstore
    return {"deleted": mdstore.delete_trades(s.store.market_data_dir, "alpaca", symbol, day)}


@router.delete("/data/fine")
@guard
def fine_delete_all(day: str | None = None, asset: str = "stocks", s: AppState = Depends(state)):
    from stm.marketdata import store as mdstore

    if asset == "forex":
        from stm.marketdata import histdata

        _one_fetch(s, waits=True)
        return {"deleted": histdata.delete_ticks(s.store.market_data_dir, day)}
    return {"deleted": mdstore.delete_trades(s.store.market_data_dir, "alpaca", None, day)}


@router.get("/presets")
@guard
def presets(s: AppState = Depends(state)):
    from stm.generator import scenarios
    from stm.marketdata import build as mdbuild

    out = []
    for name in scenarios.available(s.store):
        sc = scenarios.get(name, s.store)
        out.append({"name": name, "kind": "synthetic", "description": sc.description,
                    "builtin": name in scenarios.PRESETS,
                    "scripted": bool(sc.script), "randomized": sc.process.randomize > 0, "shocks": sc.process.shocks,
                    "session": sc.process.session})
    for name in mdbuild.datasets()["presets"]:             # "Real data": coverage of what is downloaded
        c = mdbuild.coverage(s.store.market_data_dir, name)
        p = mdbuild.datasets()["presets"][name]
        out.append({"name": name, "kind": "real", "description": c["description"], "builtin": True,
                    "scripted": False, "randomized": False, "shocks": False, "session": c["session"],
                    "symbols": [r["symbol"] for r in c["symbols"]], "coverage": c,
                    "fill": mdbuild.stock_fill() if name == mdbuild.STOCKS_PRESET else None,
                    "class": p["class"], "benchmark": p.get("benchmark"), "group": p["group"],
                    "pairs": mdbuild.fx_pairs(s.store.market_data_dir) if p["class"] == "forex" else None})
    return out


@router.get("/markets")
@guard
def list_markets(s: AppState = Depends(state)):
    from stm.generator import storage
    return storage.list_saved(s.store)


@router.post("/markets")
@guard
def generate(body: MarketIn, s: AppState = Depends(state)):
    from stm.generator import storage
    from stm.marketdata import build as mdbuild
    from stm.workspace.markets import real_rules

    if body.model_extra:
        raise ValueError(f"unknown field(s): {', '.join(body.model_extra)}")
    real = mdbuild.is_real(body.preset)
    if body.preset.startswith("real-") and not real:
        raise ValueError(mdbuild.unknown_preset(body.preset))
    if body.pairs is not None and not real:
        raise ValueError("pairs applies to real forex only")
    if body.day and not real:
        raise ValueError("a day applies to real markets only")
    if real:
        fx, body.hours = real_rules(body.preset, body.days, body.hours)
        short = bool(body.days or body.hours)
        timeframe = "1Min" if short else "1Day"            # bar size follows the length
        if body.bars not in ("1Day", "5Min"):
            raise ValueError("bars must be 1Day or 5Min")
        if body.bars == "5Min" and not short:
            timeframe = "5Min"
        if body.pairs is not None and not fx:
            raise ValueError("pairs applies to real forex only")
        if body.day and (short or fx):
            pd.Timestamp(body.day)                         # 400 now for a bad date
        elif body.days and not fx:
            raise ValueError("give the (last) day to build")
        title = f"Build {body.preset} · {timeframe}" + (f" · {body.day}" if body.day else "")

        def build(ctx):
            ctx.progress(0.1, f"building {body.preset} · {timeframe}")
            m = mdbuild.build_real(s.store, body.preset, timeframe, day=body.day, days=body.days, hours=body.hours,
                                   years=body.years, check=ctx.check, pairs=body.pairs)
            ctx.check()
            ctx.progress(0.8, "saving")
            storage.save(s.store, m)
            return {"market_id": m.id, "market": _summary(m.meta)}

        return job_ref(s.jobs.submit("generate", title, build))
    from stm.workspace import markets as wsm

    kw = dict(symbols=body.symbols, years=body.years, seed=body.seed, start=body.start, options=body.options,
              days=body.days, hours=body.hours, script=body.script, shocks=body.shocks)
    spec = wsm.synthetic_spec(body.preset, store=s.store, **kw)[0]      # 400 now, not in the job

    def work(ctx):
        m = wsm.build_synthetic(s.store, body.preset, progress=ctx.progress, check=ctx.check, **kw)
        return {"market_id": m.id, "market": _summary(m.meta)}

    return job_ref(s.jobs.submit("generate", f"Generate {spec.preset} · {spec.seed}", work))


def storage_asset(meta: dict) -> str:
    from stm.generator import storage
    return storage.market_asset(meta)[0]


def _open_meta(s: AppState, market_id: str) -> dict:
    from stm.generator import storage

    meta = storage.load_meta(s.store, market_id)
    if storage.market_asset(meta)[1]:
        raise ValueError(f"market {market_id} was built by a removed feature (hybrid or old forex) and cannot be opened")
    return meta


def _summary(meta: dict) -> dict:
    from stm.generator.storage import market_label, shown_checks

    spec = meta.get("spec", {})
    per = meta.get("per_symbol", {})
    return clean({
        "id": meta["id"], "spec": spec, "kind": meta.get("kind", "synthetic"),
        "label": market_label(meta), "name": (meta.get("real") or {}).get("label") or spec.get("preset"), "hours": meta.get("hours"),
        "symbols": meta["symbols"], "timeframe": meta.get("timeframe"), "n_bars": meta.get("n_bars"),
        "asset": meta.get("asset") or storage_asset(meta), "mode": meta.get("mode") or ("intraday" if meta.get("n_days") == 1 else "daily"),
        "day": (meta.get("intraday") or {}).get("day"), "n_days": meta.get("n_days"),
        "spread_estimated": (meta.get("real") or {}).get("spread_estimated", False),
        "intraday": meta.get("timeframe", "1Day") != "1Day",
        "generator": (meta.get("generator") or "").partition("generator ")[2] or None,    # "v3": results differ from older ones
        "first": meta.get("first_timestamp"), "last": meta.get("last_timestamp"),
        "regimes": meta.get("regimes"), "personality": meta.get("personality") or {},
        "shocks": {k: v for k, v in (meta.get("shocks") or {}).items() if k != "market_gaps"},
        "realism": {sym: shown_checks(meta, sym) for sym in per},
        "per_symbol": {sym: {k: p.get(k) for k in ("sector", "beta", "corr_with_index", "first_close", "last_close",
                                                   "halts", "regime_agreement",
                                                   "corr_with_real", "regime_agreement_real")} for sym, p in per.items()},
    })


@router.get("/markets/{market_id}")
@guard
def market(market_id: str, s: AppState = Depends(state)):
    return _summary(_open_meta(s, market_id))


_CHART_CACHE: dict[tuple, object] = {}


def _has_index(meta: dict, symbol: str) -> bool:
    return symbol != "INDEX" and "INDEX" in (meta.get("symbols") or [])


def _chart_series(s: AppState, market_id: str, symbol: str):
    """ChartSeries of one symbol, cached while its files are unchanged (zooming re-reads nothing)."""
    from stm.analytics import chartdata
    from stm.generator import labels, storage

    meta = _open_meta(s, market_id)                       # relabels markets saved with older rules (once)
    folder = s.store.market_dir(market_id)
    index = _has_index(meta, symbol)
    files = [f"bars_{symbol}.parquet", f"regimes_{symbol}.parquet"] + (["bars_INDEX.parquet"] if index else [])
    stamp = tuple((folder / f).stat().st_mtime_ns if (folder / f).is_file() else 0 for f in files)
    key = (str(folder), symbol, stamp)
    hit = _CHART_CACHE.get(key)
    if hit is None:
        bars = storage.load_bars(s.store, market_id, symbol)
        reg = storage.load_regimes(s.store, market_id, symbol)
        idx = None
        if index:
            other = storage.load_bars(s.store, market_id, "INDEX").set_index("timestamp")["close"]
            idx = other.reindex(bars["timestamp"]).to_numpy(float)
        hit = chartdata.ChartSeries(bars, reg, meta.get("timeframe") or "1Day", 0 if meta.get("asset") == "forex" else 570,
                                    index_close=idx, bars_per_year=float(meta.get("bars_per_year", 252)))
        hit.summary = labels.summary(bars["timestamp"], hit.lab)
        hit.digits = _digits(meta, symbol)
        if len(_CHART_CACHE) >= 6:
            _CHART_CACHE.pop(next(iter(_CHART_CACHE)))
        _CHART_CACHE[key] = hit
    return hit


def _digits(meta: dict, symbol: str) -> int:
    from stm.generator import storage
    from stm.workspace.runs import price_digits

    return price_digits(symbol, storage.market_asset(meta)[0] == "forex")


@router.get("/markets/{market_id}/chart")
@guard
def chart(market_id: str, symbol: str = "SYM01", start: int | None = None, end: int | None = None,
                max: int = 160, points: int | None = None, choice: str | None = None, s: AppState = Depends(state)):
    """Candles of bars [start, end) (default: all) at the finest calendar candle size that fits `max` candles
    (native bars when zoomed in), with the true-regime strip and the chosen indicators of that window,
    plus the symbol's regime summary. `choice` ({on, items} as JSON) replaces the stored choice for this answer:
    the UI sends it when saving failed."""
    from stm.analytics import chartcat

    cs = _chart_series(s, market_id, symbol)
    if choice:
        given = json.loads(choice)
        choice = {"on": bool(given["on"]), "items": chartcat.normalize(given["items"])}
    else:
        choice = chartcat.load(s.store)
    win = cs.window(start, end, points or max, choice["items"] if choice["on"] else [])
    return clean({"symbol": symbol, **win, "digits": cs.digits, "summary": cs.summary})


class IndicatorsIn(BaseModel):
    on: bool = True
    items: list[dict] = Field(default_factory=list)


@router.get("/chart/indicators")
@guard
def chart_indicators(market_id: str | None = None, symbol: str = "SYM01", s: AppState = Depends(state)):
    """The user's choice and the popup catalog; with a market, `available` says what its data can feed."""
    from stm.analytics import chartcat

    have = _chart_series(s, market_id, symbol).has() if market_id else None
    return {**chartcat.load(s.store), "groups": list(chartcat.GROUPS), "catalog": chartcat.catalog(have)}


@router.put("/chart/indicators")
@guard
def save_chart_indicators(body: IndicatorsIn, s: AppState = Depends(state)):
    from stm.analytics import chartcat

    try:
        return chartcat.save(s.store, body.on, body.items)
    except chartcat.ChoiceError as exc:
        raise HTTPException(400, {"message": str(exc), "item": exc.item, "field": exc.field}) from None


@router.post("/markets/{market_id}/export")
@guard
def export(market_id: str, body: ExportIn | None = None, s: AppState = Depends(state)):
    from stm.generator import storage
    paths = storage.export_csv(s.store, market_id, (body.symbols if body else None) or None)
    return {"files": [str(p) for p in paths], "folder": str(s.store.export_dir("market"))}


@router.delete("/markets/{market_id}")
@guard
def delete(market_id: str, s: AppState = Depends(state)):
    from stm.generator import storage
    if any(j.market == market_id and j.active for j in s.jobs.list()):
        raise ValueError("this market is used by a running job; cancel it or wait")
    storage.delete(s.store, market_id)
    return {"deleted": market_id}
