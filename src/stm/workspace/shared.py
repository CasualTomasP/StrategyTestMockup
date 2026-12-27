"""One trade of a saved run: why it opened and closed, and the package Claude reads over MCP.

db/runs/<run_id>/shared/<n>/
  package.json   note, strategy with code, setup, run results, the trade with its reasons, similar trades
  candles.csv    the bars around it, at most 400 rows
  chart.png      picture of the trade view, if the app could make one
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
import shutil
import uuid
from datetime import datetime

from stm.workspace import runs as runstore
from stm.workspace.fileio import clean
from stm.workspace.store import Store

TOOL = "get_shared_trade"
MAX_NOTE = 2000
MAX_PNG = 2 * 1024 * 1024
AFTER_EXIT = (1, 5, 10, 20, 50)
_ID = re.compile(r"^(r-\d+)/(\d+)$")


def _num(v) -> float | None:
    import math
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _text(v) -> str:
    return v if isinstance(v, str) else ""


_PLAIN_EXITS = {"time", "exit", "close", "sell"}


def _trigger(tag: str, rows, conditions: dict, ids=(), signal: str = "", reads=()) -> str:
    """What fired a signal: its condition, else its tag in words. A tag shared by entries and exits, or the strategy's
    own name (`ids`), names no trigger: then the indicators the signal read, or "Exit signal"."""
    head, sep, rest = tag.partition(":")
    reverse = head == "reverse" and bool(sep)
    key = rest if reverse else tag
    text = conditions.get(key, "")
    if not text:
        kinds = set(rows.loc[(rows["tag"] == key) & (rows["outcome"] == "accepted"), "signal"]) if len(rows) else set()
        name = key.rpartition(":")[2]
        if signal == "Close" and (name in _PLAIN_EXITS or name in ids or len(kinds) > 1):
            return "Exit signal"
        if name in ids or ("Close" in kinds and len(kinds) > 1):
            return ", ".join(reads)
        text = name.replace("_", " ")
    return f"reversed: {text}" if reverse and text else text


def _trades(store: Store, run_id: str, index: int):
    """(all trades, trade `index`) of a run."""
    import pandas as pd

    try:
        trades = pd.read_csv(runstore.run_dir(store, run_id) / "trades.csv")
    except (OSError, ValueError) as exc:
        raise ValueError(f"{run_id} has no trades") from exc
    if not 0 <= index < len(trades):
        raise ValueError(f"{run_id} has no trade {index}")
    return trades, trades.iloc[index].to_dict()


def reasons(store: Store, run_id: str, index: int) -> dict:
    """Why trade `index` opened, was added to and closed, from what the run stored. Nothing is derived: a run saved
    before the decisions were linked to its trades gives `older` and leaves those parts out."""
    import pandas as pd

    from stm.analytics.metrics import time_stats
    from stm.engine.risk.profile import RULE_BY_KEY

    trades, t = _trades(store, run_id, index)
    cfg = runstore.load_config(store, run_id)
    rc = cfg.get("run_config") or {}
    try:
        rows = pd.read_csv(runstore.run_dir(store, run_id) / "decisions.csv")
    except (OSError, ValueError):
        rows = pd.DataFrame()

    ids = {p.partition("@")[0].strip() for p in str(cfg.get("strategy") or "").split("+")}

    def decision(row) -> dict | None:
        k = _num(row)
        if k is None or not 0 <= k < len(rows):
            return None
        d = rows.iloc[int(k)].to_dict()
        rule, tag = _text(d.get("rule")), _text(d.get("tag"))
        reads = json.loads(_text(d.get("indicators")) or "{}")
        return {"time": str(d["time"]), "signal": d["signal"], "tag": tag,
                "trigger": _trigger(tag, rows, cfg.get("triggers") or {}, ids, d["signal"], reads), "outcome": d["outcome"],
                "qty": _num(d.get("qty")), "rule": rule, "rule_label": RULE_BY_KEY[rule].label if rule in RULE_BY_KEY else rule,
                "text": _text(d.get("reason")), "indicators": reads}

    def partial(when: str) -> str:
        """The liquidity cap can cut an order when it fills."""
        if not len(rows):
            return ""
        hit = rows[(rows["symbol"] == t["symbol"]) & (rows["signal"] == "fill") & (rows["time"].astype(str) == when)]
        return _text(hit["reason"].iloc[-1]) if len(hit) else ""

    adds = json.loads(_text(t.get("adds")) or "[]")
    first = _num(t.get("first_price"))
    summary = runstore.load_summary(store, run_id)
    timeframe = (summary.get("meta") or {}).get("timeframe") or (cfg.get("market_spec") or {}).get("timeframe") or "1Day"
    when = time_stats(trades.iloc[[index]], intraday=timeframe != "1Day", forex=rc.get("instrument") == "fx")
    return {
        "older": "entry_decision" not in t,
        "entry": {"time": str(t["entry_time"]), "price": _num(t["entry_price"]) if first is None else first,
                  "stop": _num(t.get("first_stop")), "target": _num(t.get("first_target")),
                  "partial": partial(str(t["entry_time"])), "decision": decision(t.get("entry_decision"))},
        "adds": [{"time": a[0], "price": a[1], "partial": partial(a[0]), "decision": decision(a[2] if len(a) > 2 else None)}
                 for a in adds],
        "exit": {"time": str(t["exit_time"]), "price": _num(t["exit_price"]), "reason": t["exit_reason"],
                 "tag": _text(t.get("exit_tag")), "stop": _num(t.get("exit_stop")), "target": _num(t.get("exit_target")),
                 "decision": decision(t.get("exit_decision"))},
        "context": {"regime": _text(t.get("true_regime")) or None, **{k: v[0]["key"] for k, v in when.items()}},
    }


def _source(store: Store, base: str, version: str) -> dict:
    """Code of a strategy in the version the run used."""
    import inspect

    from stm.strategies import registry, userstore

    out = {"id": base, "version": version}
    try:
        cls = registry.get_class(base, store)
        out["description"] = cls.description
        if userstore.kind(store, base) is None:
            code = inspect.getsource(cls)
        else:
            name = userstore.code_file(store, base).name
            if version and version != str(cls.version) and version in userstore.history(store, base):
                return {**out, "source": userstore.read_version(store, base, version, name)}
            code = userstore.read_file(store, base, name)
        if version and version != str(cls.version):
            out["note"] = f"the code of version {version} was not kept; this is version {cls.version}"
        out["source"] = code
    except Exception as exc:                          # deleted or broken strategy: the rest is still worth sending
        out["note"] = f"code not available ({type(exc).__name__})"
    return out


def _similar(trades, index: int, col: str, value) -> dict | None:
    """The other trades with the same value in `col`."""
    if col not in trades or not isinstance(value, str):
        return None
    g = trades[(trades[col] == value) & (trades.index != index)]
    if not len(g):
        return {col: value, "trades": 0}
    return {col: value, "trades": len(g), "win_rate_pct": float((g["pnl"] > 0).mean() * 100), "pnl": float(g["pnl"].sum()),
            "avg_r": _num(g["r"].mean()), "median_r": _num(g["r"].median()), "avg_mae_r": _num(g["mae_r"].mean()),
            "avg_mfe_r": _num(g["mfe_r"].mean()), "avg_bars_held": _num(g["bars_held"].mean()) if "bars_held" in g else None}


def build(store: Store, run_id: str, index: int, note: str = "") -> tuple[dict, str]:
    """(package, candles as CSV). Only named fields go in: no file paths, keys or app settings."""
    from stm.generator import storage

    trades, t = _trades(store, run_id, index)
    w = runstore.trade_window(store, run_id, index)
    cfg, summary = runstore.load_config(store, run_id), runstore.load_summary(store, run_id)
    rc, meta, prof = cfg.get("run_config") or {}, summary.get("meta") or {}, cfg.get("risk_profile") or {}
    spec, d, rm = cfg.get("market_spec") or {}, summary.get("detailed") or {}, summary.get("risk_metrics") or {}
    bars = storage.load_bars(store, cfg["market_id"], str(t["symbol"]))
    csv = runstore.merge_bars(bars, w["from"], w["to"], w["bars_per_candle"])
    csv = csv[[c for c in ("timestamp", "open", "high", "low", "close", "volume") if c in csv]].rename(columns={"timestamp": "time"})
    ids = runstore.base_names(cfg["strategy"])
    versions = str(cfg.get("version") or "").split("+")
    side, exit_price, close = (-1 if t["side"] == "short" else 1), float(t["exit_price"]), bars["close"].to_numpy(float)
    after = [{"bars": n, "close": float(close[w["exit_bar"] + n]),
              "move_pct": (float(close[w["exit_bar"] + n]) / exit_price - 1) * 100,
              "for_the_trade_pct": (float(close[w["exit_bar"] + n]) / exit_price - 1) * 100 * side}
             for n in AFTER_EXIT if w["exit_bar"] + n < len(close)]
    fx = prof.get("fx") or {}
    instrument = rc.get("instrument", "shares")
    rules = prof.get("rules") or {}
    costs = fx if instrument == "fx" else prof.get("cfd") or {} if instrument == "cfd" else \
        {k: rules[k] for k in ("commission", "spread", "slippage") if k in rules}
    from stm.engine.risk.profile import RiskProfile
    if instrument in ("fx", "cfd"):                   # an untouched cost block is not stored with the profile
        costs = getattr(RiskProfile.from_dict(prof), instrument)
        costs.pop("on", None)                         # the run's own instrument is given above
    package = {
        "run_id": run_id, "trade_index": index, "created": datetime.now().replace(microsecond=0).isoformat(sep=" "),
        "note": note,
        "strategy": {"label": cfg["strategy"], "params": cfg.get("params"),
                     "parts": [_source(store, b, versions[i] if i < len(versions) else "") for i, b in enumerate(ids)]},
        "setup": {
            "market": {"id": cfg["market_id"], "preset": spec.get("preset"), "seed": spec.get("seed"),
                       "symbols": len(cfg.get("symbols") or [])},
            "first_bar": meta.get("first_bar"), "last_bar": meta.get("last_bar"),
            "timeframe": meta.get("timeframe") or spec.get("timeframe"),
            "instrument": instrument, "capital": rc.get("capital"), "short_selling": rc.get("short_selling"),
            "intrabar_decisions": rc.get("intrabar"), "fills_on_close": rc.get("process_orders_on_close"),
            "risk_profile": {"name": prof.get("name"), "version": prof.get("version"), "rules": rules},
            "overrides": cfg.get("overrides") or {},
            "leverage": (fx.get("leverage") or None) if instrument == "fx" else None,
            "costs": {**costs, **{k: rc[k] for k in ("commission_pct", "slippage_bps") if rc.get(k) is not None}},
        },
        "run_results": {"kpi": summary.get("kpi"), "risk_metrics": rm, "edge": summary.get("edge"),
                        "by_market_state": d.get("by_true_regime"), "by_entry_time": d.get("by_time"),
                        "by_exit_reason": d.get("exits_by_reason"), "blocked_by_rule": rm.get("blocked_by_rule")},
        "trade": {**{k: v for k, v in t.items() if k not in ("entry_decision", "exit_decision", "adds")},
                  "price_digits": w["digits"], "why": reasons(store, run_id, index)},
        "other_trades": {"same_symbol": _similar(trades, index, "symbol", t["symbol"]),
                         "same_market_state": _similar(trades, index, "true_regime", t.get("true_regime"))},
        "after_exit": {"moves": after, "note": "close of later bars against the exit price; not known when the trade closed"},
        "candles": {"file": "candles.csv", "rows": len(csv), "bars_per_row": w["bars_per_candle"],
                    "entry_row": w["entry"], "exit_row": w["exit"]},
    }
    return clean(package), csv.to_csv(index=False, lineterminator="\n")


def _png(picture: str | None) -> bytes | None:
    if not picture:
        return None
    if len(picture) > MAX_PNG * 4 // 3 + 4:
        raise ValueError("the picture is over 2 MB")
    try:
        data = base64.b64decode(picture, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("the picture is not a PNG") from None
    if len(data) > MAX_PNG:
        raise ValueError("the picture is over 2 MB")
    if not (data.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in data[-12:]):
        raise ValueError("the picture is not a PNG")
    return data


def save(store: Store, run_id: str, index: int, *, note: str = "", picture: str | None = None) -> str:
    """Check everything, then write the package in one step; returns its id, e.g. "r-0173/1"."""
    if runstore.PREVIEW_RE.match(run_id):
        raise ValueError("Run the backtest first: only trades of saved runs can be sent")
    note = note.strip()
    if len(note) > MAX_NOTE:
        raise ValueError(f"the note is over {MAX_NOTE} characters")
    png = _png(picture)
    package, csv = build(store, run_id, index, note)
    root = runstore.run_dir(store, run_id) / "shared"
    tmp = root / f".{uuid.uuid4().hex}"
    try:
        tmp.mkdir(parents=True)
        (tmp / "candles.csv").write_text(csv, encoding="utf-8", newline="")
        if png:
            (tmp / "chart.png").write_bytes(png)
        n = max((int(p.name) for p in root.iterdir() if p.name.isdigit()), default=0) + 1
        while True:
            sid = f"{run_id}/{n}"
            (tmp / "package.json").write_text(json.dumps({"id": sid, **package, "picture": bool(png)}, indent=1), encoding="utf-8")
            if not (root / str(n)).exists():
                try:
                    os.rename(tmp, root / str(n))
                    return sid
                except OSError:
                    if not (root / str(n)).exists():      # not a second send that took this number
                        raise
            n += 1
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        if root.is_dir() and not any(root.iterdir()):
            root.rmdir()
        raise


def load(store: Store, sid: str = "latest") -> tuple[dict, str, bytes | None]:
    """(package, candles CSV, PNG or None) of a shared trade; "latest" = the newest one."""
    sid = (sid or "latest").strip()
    if sid == "latest":
        found = [p for p in store.runs_dir.glob("r-*/shared/*/package.json") if p.parent.name.isdigit()]
        if not found:
            raise LookupError("no shared trades yet: pick a trade on the Backtest screen and send it")
        d = max(found, key=lambda p: (p.stat().st_mtime_ns, int(p.parent.name))).parent
    else:
        m = _ID.match(sid)
        d = store.run_dir(m[1]) / "shared" / m[2] if m else None
        if d is None or not (d / "package.json").is_file():
            raise LookupError(f"shared trade {sid!r} not found; ids look like r-0173/1, or use 'latest'")
    png = d / "chart.png"
    return (json.loads((d / "package.json").read_text(encoding="utf-8")), (d / "candles.csv").read_text(encoding="utf-8"),
            png.read_bytes() if png.is_file() else None)
