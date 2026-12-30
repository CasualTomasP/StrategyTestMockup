"""Forex from histdata.com: download the free zips, check them and import them into market_data/.

Raw files: <db>/market_data_raw/fx/<PAIR>_<M1|T>_<year>[_<month>].zip, not needed after the import. ECB daily rates: market_data/.
File times are London time minus 5 hours (UTC-5 in European winter, UTC-4 in European summer). HistData calls
them "EST without daylight saving", but the files disagree: from the European spring change on, US 14:00 releases
and the Friday close sit where a UTC-4 clock puts them. M1 rows are bid only; tick rows are bid, ask.
Stored 1Min rows: from ticks = mid prices, volume = price updates; from M1 = *bid* prices with volume NaN (unknown).
The half spread is added to the NaN-volume rows when a market is built, so the import order does not matter.
HistData publishes no licence: the data stays on this PC.
"""

from __future__ import annotations

import io
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from http.client import HTTPException
from pathlib import Path

import numpy as np
import pandas as pd

from stm.marketdata import fxdata, sessions, store

SOURCE = "histdata"
SITE = "https://www.histdata.com"
ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
ECB_FILE = "ecb_eurofxref-hist.zip"
QUALITY_FILE = "_histdata_quality.json"
TO_LONDON = pd.Timedelta(hours=5)       # file time + 5 h = London local time
PAUSE = 5.0                      # seconds between two downloads
GAP_MIN = 15                     # a hole of more than this many minutes inside the trading week is a gap
NAME = re.compile(r"^([A-Z]{6})_(M1|T)_(\d{4})(?:_(\d{1,2}))?\.zip$")

REFUSED = "histdata.com refused the download. Wait a while, then try again."
CHANGED = "histdata.com changed its page. Downloading needs an app update."
OFFLINE = "Cannot reach histdata.com. Check your connection."
DAMAGED = "Damaged file. Download it again."
MISSING = "histdata.com has no file for this period."


_RUN_LOCK = threading.Lock()     # one writer of the quality table and the parquet .tmp files


class HistDataError(RuntimeError):
    """Stops the whole job (finished files stay)."""


class FileFailed(ValueError):
    """Only this file failed."""


def raw_dir(root: Path) -> Path:
    return Path(root).parent / "market_data_raw" / "fx"


def file_name(pair: str, tf: str, year: int, month: int | None = None) -> str:
    return f"{pair}_{tf}_{year}" + (f"_{month}" if month else "") + ".zip"


def cell_key(pair: str, tf: str, year: int, month: int | None = None) -> str:
    return f"{pair}:{tf}:{year}" + (f"-{month}" if tf == "T" else "")


def label(name: str) -> str:
    pair, _, year, month = NAME.match(name).groups()
    return f"{pair} {year}" + (f"-{int(month):02d}" if month else "")


def pip(pair: str) -> float:
    return 0.01 if pair.endswith("JPY") else 0.0001


def cell_files(raw: Path, pair: str, tf: str, year: int, month: int | None = None, now=None) -> list[str]:
    """The files that make up one grid cell (finished periods only). The running year comes month by month."""
    now = pd.Timestamp(now or pd.Timestamp.now())
    if pair not in fxdata.PAIRS or tf not in ("M1", "T"):
        raise ValueError(f"unknown forex file: {pair} {tf}")
    if tf == "T":
        return [file_name(pair, tf, year, month)] if month and (year, month) < (now.year, now.month) else []
    if year < now.year:                                     # a finished year is only offered as one file
        return [file_name(pair, tf, year)]
    return [file_name(pair, tf, year, m) for m in range(1, 13) if (year, m) < (now.year, now.month)]


# -- quality table ----------------------------------------------------------------------------------

def read_quality(root: Path) -> dict[str, dict]:
    f = Path(root) / QUALITY_FILE
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_quality(root: Path, table: dict) -> None:
    Path(root).mkdir(parents=True, exist_ok=True)
    tmp = Path(root) / (QUALITY_FILE + ".tmp")
    tmp.write_text(json.dumps(table, indent=1, sort_keys=True), encoding="utf-8")
    store.replace(tmp, Path(root) / QUALITY_FILE)


def _record(root: Path, name: str, entry: dict) -> None:
    table = read_quality(root)
    table[name] = entry
    _write_quality(root, table)


def imported(root: Path, name: str, table: dict | None = None) -> bool:
    e = (read_quality(root) if table is None else table).get(name)
    f = raw_dir(root) / name
    return bool(e) and e.get("status") != "failed" and (not f.is_file() or e.get("size") == f.stat().st_size)


def waiting(root: Path) -> list[str]:
    """Raw files that are on this PC and not imported (ticks first). Failed files need a new download."""
    table = read_quality(root)
    names = [f.name for f in raw_dir(root).glob("*.zip") if NAME.match(f.name)]
    names = [n for n in names if not imported(root, n, table) and table.get(n, {}).get("status") != "failed"]
    return sorted(names, key=lambda n: ("_M1_" in n, n))


def delete_ticks(root: Path, day: str | None = None) -> int:
    """Delete the stored tick files: their raw files count as not imported again (bars stay)."""
    with _RUN_LOCK:      # a cancelled job may still be writing them and the quality table
        n = fxdata.delete_ticks(root, day)
        # a session starts the evening before, so its ticks can come from the previous month's file too
        months = {f"{d:%Y-%m}" for d in (pd.Timestamp(day), pd.Timestamp(day) - pd.Timedelta(days=1))} if day else None
        if n:
            _write_quality(root, {k: e for k, e in read_quality(root).items()
                                  if "_T_" not in k or (months and f"{e['year']}-{e['month']:02d}" not in months)})
        return n


# -- import -----------------------------------------------------------------------------------------

def read_ecb(root: Path) -> pd.DataFrame | None:
    """ECB reference rates (currency per EUR), one row per date; None when the file is not there or damaged."""
    f = Path(root) / ECB_FILE
    if not f.is_file():
        return None
    try:
        with zipfile.ZipFile(f) as z, z.open(next(n for n in z.namelist() if n.endswith(".csv"))) as fh:
            df = pd.read_csv(fh, index_col="Date", parse_dates=["Date"], na_values=["N/A"])
    except (zipfile.BadZipFile, zlib.error, StopIteration, ValueError, EOFError):
        return None
    return df.sort_index()


def _ecb_rate(ecb: pd.DataFrame, pair: str) -> pd.Series:
    base, quote = pair[:3], pair[3:]
    per_eur = lambda c: 1.0 if c == "EUR" else ecb[c]           # noqa: E731
    return (per_eur(quote) / per_eur(base)).dropna()


def usd_per_quote(root: Path, pair: str, days: pd.DatetimeIndex) -> np.ndarray:
    """USD per unit of the pair's quote currency on each day: the ECB rate of the day before, so no look-ahead."""
    ecb = read_ecb(root)
    if ecb is not None:
        rate = _ecb_rate(ecb, pair[3:] + "USD")
        at = rate.index.searchsorted(days, "left") - 1
        if len(rate) and at.min() >= 0 and (days - rate.index[at]).max() <= pd.Timedelta(days=14):
            return rate.to_numpy(float)[at]
    raise ValueError(f"no ECB rates to convert {pair} profits to USD on these days: download forex data again")


def _read_csv(path: Path, sep: str, names: list[str], fmt: str) -> pd.DataFrame:
    try:
        with zipfile.ZipFile(path) as z, z.open(next(n for n in z.namelist() if n.endswith(".csv"))) as fh:
            df = pd.read_csv(fh, sep=sep, header=None, names=names, dtype={"t": str})
        ts = (pd.to_datetime(df.pop("t"), format=fmt) + TO_LONDON).dt.tz_localize(          # the clock change falls
            "Europe/London", ambiguous="NaT", nonexistent="NaT")                            # on a closed Sunday
        df.insert(0, "ts", ts.dt.tz_convert("UTC").dt.as_unit("ns"))
        df = df.astype({n: "float64" for n in names[1:]}).dropna()
    except (zipfile.BadZipFile, zlib.error, StopIteration, ValueError, EOFError) as exc:
        raise FileFailed(DAMAGED) from exc
    if df.empty:
        raise FileFailed(DAMAGED)
    return df


def _check(bars: pd.DataFrame, local: pd.Series, pair: str, ecb: pd.DataFrame | None) -> dict:
    """Gaps and ECB comparison of the in-session 1Min bars (sorted; `local` = market time)."""
    mins = (local - pd.Timestamp("1970-01-05")) // pd.Timedelta(minutes=1)      # minutes since a Monday
    traded = mins // (7 * 1440) * (5 * 1440) + (mins % (7 * 1440)).clip(upper=5 * 1440)     # weekends cut out
    gaps = int((traded.diff() > GAP_MIN).sum())
    out = {"rows": int(len(bars)), "gaps": gaps, "over5": None, "median_ecb": None}
    if ecb is not None and len(bars):
        rate = _ecb_rate(ecb, pair)
        day = local.dt.normalize()
        ref = rate.reindex(rate.index.union(pd.DatetimeIndex(day.unique()))).ffill()
        ref = ref.reindex(day).to_numpy()
        off = np.maximum(np.abs(bars["high"].to_numpy() / ref - 1.0), np.abs(bars["low"].to_numpy() / ref - 1.0))
        out["over5"] = int((off > 0.05).sum())
        close = pd.Series(bars["close"].to_numpy(), index=pd.DatetimeIndex(day)).groupby(level=0).last()
        diff = (close / rate.reindex(close.index) - 1.0).abs().dropna()
        out["median_ecb"] = float(diff.median()) if len(diff) else None
    out["status"] = "check" if (out["median_ecb"] or 0) >= 0.003 or out["over5"] else "ok"
    return out


def _save_bars(root: Path, pair: str, bars: pd.DataFrame, spread_month: tuple[str, list] | None = None) -> None:
    store.write_bars(root, SOURCE, pair, "1Min", bars)
    meta = store.refresh_meta(root, SOURCE, pair, {"vendor_symbol": pair, "session": "fx", "price_side": "mid"}, "1Min")
    if spread_month:
        meta.setdefault("spread_months", {})[spread_month[0]] = spread_month[1]
        store.write_meta(root, SOURCE, pair, meta)


def half_spread(meta: dict) -> np.ndarray | None:
    """Typical half spread per market hour (0-23), the median over the imported tick months."""
    months = meta.get("spread_months")
    return np.median(np.array(list(months.values()), dtype=float), axis=0) / 2.0 if months else None


def _import_m1(root: Path, pair: str, path: Path, ecb) -> dict:
    df = _read_csv(path, ";", ["t", "open", "high", "low", "close", "v"], "%Y%m%d %H%M%S")
    n = len(df)
    df = df.drop_duplicates("ts", keep="last").sort_values("ts").reset_index(drop=True)
    dup = n - len(df)
    local = sessions.to_local(df["ts"], sessions.get("fx"))
    inside = sessions.in_session(local, sessions.get("fx"))
    df, local = df[inside], local[inside]
    entry = {**_check(df, local, pair, ecb), "duplicates": int(dup), "outside": int((~inside).sum())}
    bars = df.rename(columns={"ts": "timestamp"}).assign(volume=np.nan, trade_count=np.nan, vwap=df["close"])
    have = store.read_bars(root, SOURCE, pair, "1Min", since=bars["timestamp"].min())
    bars = bars[~bars["timestamp"].isin(have.loc[have["volume"].notna(), "timestamp"])]      # tick bars win
    _save_bars(root, pair, bars)
    return entry


def _import_ticks(root: Path, pair: str, year: int, month: int, path: Path, ecb) -> dict:
    df = _read_csv(path, ",", ["t", "bid", "ask", "v"], "%Y%m%d %H%M%S%f")[["ts", "bid", "ask"]]
    n = len(df)
    df = df.drop_duplicates().sort_values("ts", kind="stable").reset_index(drop=True)
    dup = n - len(df)
    df = df[(df["bid"] > 0) & (df["ask"] >= df["bid"])]
    local = sessions.to_local(df["ts"], sessions.get("fx"))
    inside = (local.dt.day_of_week < 5).to_numpy()
    df, local = df[inside], local[inside]
    if df.empty:
        raise FileFailed(DAMAGED)
    # one file per fx session; a session cut by the month's edge is completed by the neighbouring month
    for day, part in df.groupby(local.dt.strftime("%Y-%m-%d")):
        f = store.symbol_dir(root, SOURCE, pair) / "ticks" / f"{day}.parquet"
        if f.is_file():
            part = pd.concat([pd.read_parquet(f), part]).drop_duplicates().sort_values("ts", kind="stable")
        fxdata.write_ticks(root, SOURCE, pair, day, part.reset_index(drop=True))
    mid = (df["bid"] + df["ask"]) / 2.0
    g = mid.groupby(df["ts"].dt.floor("min"))
    bars = pd.DataFrame({"open": g.first(), "high": g.max(), "low": g.min(), "close": g.last(),
                         "volume": g.count().astype(float), "trade_count": g.count().astype(float), "vwap": g.mean()})
    bars = bars.rename_axis("timestamp").reset_index()
    spread = (df["ask"] - df["bid"]).groupby(local.dt.hour).median()
    spread = spread.reindex(range(24)).fillna(spread.median())
    entry = {**_check(bars, sessions.to_local(bars["timestamp"], sessions.get("fx")), pair, ecb),
             "duplicates": int(dup), "outside": int((~inside).sum()), "spread": [float(x) for x in spread]}
    _save_bars(root, pair, bars, (f"{year}-{month:02d}", entry["spread"]))
    return entry


def import_file(root: Path, name: str, ecb: pd.DataFrame | None = None) -> str:
    """Import one raw zip and record its quality row. Returns done | skipped | failed."""
    pair, tf, year, month = NAME.match(name).groups()
    if imported(root, name):
        return "skipped"
    path = raw_dir(root) / name
    base = {"pair": pair, "tf": tf, "year": int(year), "month": int(month) if month else None,
            "size": path.stat().st_size}
    try:
        entry = _import_m1(root, pair, path, ecb) if tf == "M1" else \
            _import_ticks(root, pair, int(year), int(month), path, ecb)
    except FileFailed as exc:
        _record(root, name, {**base, "status": "failed", "error": str(exc)})
        return "failed"
    _record(root, name, {**base, **entry})
    return "done"


# -- download ---------------------------------------------------------------------------------------

def _get(url: str, data: bytes | None = None, referer: str | None = None, should_stop=lambda: False) -> bytes | None:
    """One request; None when stopped."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; personal-research-script)"}
    if referer:
        headers["Referer"] = referer
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=60) as r:
            chunks = []
            while chunk := r.read(1 << 16):
                if should_stop():
                    return None
                chunks.append(chunk)
            return b"".join(chunks)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise FileFailed(MISSING) from None
        raise HistDataError(REFUSED) from None
    except (OSError, HTTPException) as exc:
        raise HistDataError(OFFLINE) from exc


def _save_zip(raw: Path, name: str, body: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            if z.testzip():
                raise FileFailed(DAMAGED)
    except (zipfile.BadZipFile, zlib.error, EOFError):
        raise FileFailed(DAMAGED) from None
    raw.mkdir(parents=True, exist_ok=True)
    tmp = raw / (name + ".part")
    tmp.write_bytes(body)
    os.replace(tmp, raw / name)


def fetch_file(raw: Path, name: str, get=_get, sleep=time.sleep, should_stop=lambda: False) -> bool:
    """Download one zip into `raw` the way the site's own download form does. False when stopped."""
    pair, tf, year, month = NAME.match(name).groups()
    kind = "1-minute-bar-quotes" if tf == "M1" else "tick-data-quotes"
    url = f"{SITE}/download-free-forex-historical-data/?/ascii/{kind}/{pair.lower()}/{year}" + (f"/{month}" if month else "")
    html = get(url, should_stop=should_stop)
    if html is None:
        return False
    form = re.search(r'<form id="file_down".*?</form>', html.decode("utf-8", "replace"), re.S)
    fields = dict(re.findall(r'name="(\w+)" id="\w+" value="([^"]*)"', form.group(0))) if form else {}
    if fields.get("fxpair") != pair or fields.get("timeframe") != tf:
        raise HistDataError(CHANGED)
    sleep(2)
    body = get(SITE + "/get.php", urllib.parse.urlencode(fields).encode(), url, should_stop=should_stop)
    if body is None:
        return False
    if not body.startswith(b"PK"):
        raise HistDataError(REFUSED)
    _save_zip(raw, name, body)
    return True


def _pause(seconds: float, sleep, should_stop) -> None:
    for _ in range(int(seconds / 0.25)):
        if should_stop():
            return
        sleep(0.25)


def run(root: Path, names: list[str], download: bool = False, progress=lambda i, n, name: None,
        should_stop=lambda: False, get=_get, sleep=time.sleep, log=lambda line: None) -> dict:
    """Import `names`, downloading the missing (or failed) ones first; one file at a time.
    Returns {done, skipped, failed: [names], stopped}. HistDataError stops the run."""
    with _RUN_LOCK:      # a cancelled job may still be importing: the next one waits for it
        raw, ecb_file = raw_dir(root), Path(root) / ECB_FILE
        out = {"done": 0, "skipped": 0, "failed": [], "stopped": False}
        if download and names and (not ecb_file.is_file() or time.time() - ecb_file.stat().st_mtime > 7 * 86400):
            try:
                body = get(ECB_URL, should_stop=should_stop)
                if body:
                    _save_zip(Path(root), ECB_FILE, body)
            except (HistDataError, FileFailed):
                log("ECB rates not downloaded: the price check uses what is stored")
        ecb = read_ecb(root)
        if ecb is None and names and ecb_file.is_file():
            out["warning"] = f"{ECB_FILE} is damaged: prices were not checked. Delete it and download again."
            log(out["warning"])
        fetched = False
        for i, name in enumerate(names):
            if should_stop():
                break
            progress(i, len(names), name)
            pair, tf, year, month = NAME.match(name).groups()
            try:
                if download and not imported(root, name) and (not (raw / name).is_file() or read_quality(root).get(name, {}).get("status") == "failed"):
                    if fetched:
                        _pause(PAUSE, sleep, should_stop)
                    fetched = True
                    if should_stop() or not fetch_file(raw, name, get, sleep, should_stop):
                        break
                r = import_file(root, name, ecb)
            except FileFailed as exc:
                _record(root, name, {"pair": pair, "tf": tf, "year": int(year), "month": int(month) if month else None,
                                     "status": "failed", "error": str(exc)})
                r = "failed"
            if r == "failed":
                out["failed"].append(name)
                log(f"{label(name)}: {read_quality(root)[name].get('error')}")
            else:
                out[r] += 1
                log(f"{label(name)}: {r}")
        out["stopped"] = bool(should_stop())
        return out


# -- what the screen and the CLI show ---------------------------------------------------------------

def table(root: Path) -> list[dict]:
    """One row per imported (or failed) pair and period, rows that need a look first."""
    meta = {p: half_spread(store.read_meta(root, SOURCE, p)) for p in fxdata.PAIRS}
    rows = []
    for name, e in read_quality(root).items():
        half = np.array(e["spread"]) / 2.0 if e.get("spread") else meta.get(e["pair"])
        pips = None if half is None else [round(float(x) * 2.0 / pip(e["pair"]), 2) for x in half]
        rows.append({**e, "name": name, "label": label(name), "spread": pips,
                     "typical": None if pips is None else round(float(np.median(pips)), 2)})
    rank = {"failed": 0, "check": 1, "ok": 2}
    return sorted(rows, key=lambda r: (rank[r["status"]], r["label"], r["tf"]))


def status(root: Path, now=None) -> dict:
    """The grid: every cell with a raw file or a quality row (the others are just "not downloaded"), and the table."""
    now = pd.Timestamp(now or pd.Timestamp.now())
    raw = raw_dir(root)
    rows = table(root)
    by_name = {r["name"]: r for r in rows}
    names = {f.name for f in raw.glob("*.zip") if NAME.match(f.name)} | set(by_name)
    keys = {(p, tf, int(y), int(m) if tf == "T" else None) for p, tf, y, m in (NAME.match(n).groups() for n in names)
            if p in fxdata.PAIRS}
    cells = {}
    for pair, tf, year, month in keys:
        files = cell_files(raw, pair, tf, year, month, now)
        if not files:
            continue
        whole, wanted = file_name(pair, tf, year), files       # wanted = what a download would ask for
        if tf == "M1" and year < now.year and whole not in by_name and not (raw / whole).is_file():
            # months fetched while the year was running keep showing until the whole-year file replaces them
            files = [n for n in (file_name(pair, tf, year, m) for m in range(1, 13)) if n in names] + files
        got = [by_name[n] for n in files if n in by_name]
        bad = [r for r in got if r["status"] == "failed"]
        ok = [r for r in got if r["status"] != "failed"]
        on_disk = [n for n in files if (raw / n).is_file()]
        missing = len([n for n in files if n not in on_disk and n not in by_name])
        if bad:
            cell = {"state": "failed", "error": bad[0]["error"]}
        elif any(n for n in on_disk if not imported(root, n, by_name)):
            cell = {"state": "raw"}
        elif ok:
            diffs = [r["median_ecb"] for r in ok if r["median_ecb"] is not None]
            cell = {"state": "check" if any(r["status"] == "check" for r in ok) else "ok",
                    **{k: sum(r[k] or 0 for r in ok) for k in ("rows", "duplicates", "gaps", "over5", "outside")},
                    "median_ecb": float(np.median(diffs)) if diffs else None,
                    "spread": ok[-1]["spread"], "typical": ok[-1]["typical"]}
        else:
            continue
        cell["open"] = cell["state"] == "failed" or (missing > 0 and cell["state"] != "raw")
        cell["files"] = sum(by_name[n]["status"] == "failed" if n in by_name else n not in on_disk for n in wanted)
        cells[cell_key(pair, tf, year, month)] = cell
    return {"pairs": list(fxdata.PAIRS), "year": int(now.year), "month": int(now.month), "cells": cells,
            "waiting": len(waiting(root)), "rows": rows}
