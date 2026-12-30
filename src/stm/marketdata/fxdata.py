"""Forex tick data on disk (imported by histdata.py).

market_data/<PAIR>/ticks/<YYYY-MM-DD>.parquet  columns ts (UTC), bid, ask. The day is the fx session label:
the session that ends at 17:00 New York on that day (Monday starts Sunday 17:00).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from stm.marketdata import store

MAJORS = ("EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD")
CURRENCIES = ("EUR", "GBP", "AUD", "NZD", "USD", "CAD", "CHF", "JPY")      # in quoting order: the earlier one is the base
CROSSES = tuple(a + b for i, a in enumerate(CURRENCIES) for b in CURRENCIES[i + 1:] if "USD" not in (a, b))
PAIRS = MAJORS + CROSSES


def _ticks_dir(root: Path, pair: str) -> Path:
    return store.symbol_dir(root, "histdata", pair) / "ticks"


def quotes_local(ticks: pd.DataFrame, sess) -> pd.DataFrame:
    """ts (market time, naive), bid, ask for the engine."""
    from stm.marketdata import sessions

    return pd.DataFrame({"ts": sessions.to_local(ticks["ts"], sess).to_numpy(dtype="datetime64[ns]"),
                         "bid": ticks["bid"].to_numpy(float), "ask": ticks["ask"].to_numpy(float)})


def tick_days(root: Path, pairs=PAIRS) -> dict[str, list[str]]:
    """day -> [pair]."""
    out: dict[str, set] = {}
    for pair in pairs:
        d = _ticks_dir(root, pair)
        for f in (d.glob("*.parquet") if d.is_dir() else []):
            out.setdefault(f.stem, set()).add(pair)
    return {d: sorted(s) for d, s in sorted(out.items())}


def find_ticks(root: Path, pair: str, day: str) -> Path | None:
    f = _ticks_dir(root, pair) / f"{day}.parquet"
    return f if f.is_file() else None


def delete_ticks(root: Path, day: str | None = None) -> int:
    """Delete the stored forex tick files (one day or all); returns the files removed. Bars stay."""
    store.check_day(day)
    n = 0
    for pair in PAIRS:
        d = _ticks_dir(root, pair)
        for f in (list(d.glob(f"{day or '*'}.parquet*")) if d.is_dir() else []):
            f.unlink()
            n += 1
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    return n


def write_ticks(root: Path, source: str, pair: str, day: str, df: pd.DataFrame) -> None:
    store._atomic_parquet(df, store.symbol_dir(root, source, pair) / "ticks" / f"{day}.parquet")
