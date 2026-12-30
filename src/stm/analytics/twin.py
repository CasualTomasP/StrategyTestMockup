"""Random twin: the run's own trades (entry and exit bars, side, position size) on randomly picked symbols,
over several seeds. Only the picks are random. With a single symbol the entry bar is picked instead."""

from __future__ import annotations

import numpy as np
import pandas as pd

from stm.engine.broker import Costs


def random_twin(market, trades: pd.DataFrame, config: dict, profile, capital: float, symbols: list[str], *,
                seeds: int = 20, progress=None, check=None) -> dict:
    """`config` is the run's saved run_config. Returns median and 5-95 % of net return and max drawdown."""
    if not len(trades):
        return {"no_trades": True}
    lo, hi = config.get("start_bar") or 0, config.get("end_bar")
    bars = {s: market.bars[s].iloc[lo:hi].reset_index(drop=True) for s in symbols}
    ts = pd.DatetimeIndex(bars[symbols[0]]["timestamp"])
    n = len(ts)
    tns = ts.as_unit("ns").asi8
    days = ts.normalize().to_numpy()
    night = np.zeros(n)                                  # calendar days to the next close, on a session's last bar
    night[:-1] = (days[1:] - days[:-1]) / np.timedelta64(1, "D")
    col = {s: {k: df[k].to_numpy(float) for k in ("open", "close", "volume")} for s, df in bars.items()}
    for s, df in bars.items():
        col[s]["liq"] = df["liquidity"].to_numpy(float) if "liquidity" in df else np.ones(n)
        if "usd" in df:                                  # forex pairs without USD
            col[s]["usd"] = df["usd"].to_numpy(float)
        col[s]["ok"] = (col[s]["liq"] > 0) & ~(col[s]["volume"] <= 0)
    instrument = config.get("instrument", "shares")
    costs = Costs(profile, instrument, config.get("commission_pct"), config.get("slippage_bps"))

    def at(value) -> int:
        stamp = pd.Timestamp(value)
        if ts.tz is not None and stamp.tzinfo is None:
            stamp = stamp.tz_localize(ts.tz)
        return min(int(np.searchsorted(tns, stamp.as_unit("ns").value, "left")), n - 1)

    def usd(sym, price, i):                               # account currency per unit of price at bar i
        if instrument == "fx" and "usd" in col[sym]:
            return float(col[sym]["usd"][i])
        return 1.0 / price if instrument == "fx" and not sym.endswith("USD") else 1.0

    def fee(sym, qty, px, i):
        return costs.fee(qty, px * usd(sym, px, i)) if "usd" in col[sym] else costs.fee(qty, px, sym.endswith("USD"))

    def field(sym, i, price, side) -> str:                # a fill near the close stays a close fill in the twin
        gap = lambda k: abs(price - costs.price(col[sym][k][i], side, liquidity=float(col[sym]["liq"][i])))
        return "close" if gap("close") < gap("open") else "open"      # fills carry costs: compare with them

    # partial exits of one position are one pick
    groups: dict[tuple, list] = {}
    for t in trades.to_dict("records"):
        sym, i, j = str(t["symbol"]), at(t["entry_time"]), at(t["exit_time"])
        qty, price = abs(float(t["qty"])), float(t["entry_price"])
        side = 1 if t["side"] == "long" else -1
        first = t.get("first_price")                     # after adds entry_price is an average, no fill
        first = price if first is None or pd.isna(first) else float(first)
        groups.setdefault((i, sym), []).append({
            "j": j, "side": side, "value": qty * price * usd(sym, price, i),
            "in": field(sym, i, first, side), "out": field(sym, j, float(t["exit_price"]), -side),
            "open": t.get("exit_reason") == "end_of_data"})
    order = sorted(groups.items())

    def one(seed: int) -> tuple[float, float]:
        rng = np.random.default_rng(seed)
        curve = np.zeros(n)                              # profit so far at each bar's close
        longs, shorts = np.zeros(n), np.zeros(n)         # money held at each bar's close
        busy: dict[str, int] = {}                        # symbol -> bar its twin position ends
        for (i, _), parts in order:
            last = max(p["j"] for p in parts)
            if len(symbols) > 1:
                pool = [s for s in symbols if col[s]["ok"][i] and col[s]["ok"][last]]
                free = [s for s in pool if busy.get(s, -1) < i] or pool
                if not free:
                    raise ValueError(f"no symbol can be traded on {ts[i]:%Y-%m-%d}")
                sym, shift = free[int(rng.integers(len(free)))], 0
                busy[sym] = last
            else:
                sym = symbols[0]
                room = np.arange(n - (last - i))
                room = room[col[sym]["ok"][room] & col[sym]["ok"][room + last - i]]
                if not len(room):
                    raise ValueError("no free bar for a trade of this length")
                shift = int(room[rng.integers(len(room))]) - i
            c = col[sym]
            for p in parts:
                a, b, side = i + shift, p["j"] + shift, p["side"]
                px_in = costs.price(c[p["in"]][a], side, liquidity=float(c["liq"][a]))
                qty = p["value"] / (px_in * usd(sym, px_in, a))
                px_out = costs.price(c[p["out"]][b], -side, liquidity=float(c["liq"][b]))
                uv = usd(sym, px_out, b)
                fee_in, fee_out = fee(sym, qty, px_in, a), fee(sym, qty, px_out, b)
                curve[a:b] += side * (c["close"][a:b] - px_in) * qty * uv - fee_in
                curve[b:] += side * (px_out - px_in) * qty * uv - fee_in - fee_out
                held = b + p["open"]                     # still open at the end of data: that day is paid too
                (longs if side > 0 else shorts)[a:held] += c["close"][a:held] * qty
                if instrument == "cfd":
                    cf = profile.cfd
                    bench, mark = cf["benchmark_pct"] / 100.0, cf["markup_pct"] / 100.0
                    rate = bench + mark if side > 0 else -(bench - mark) + cf["borrow_pct"] / 100.0
                    for k in np.nonzero(night[a:b])[0] + a:
                        curve[k:] -= qty * c["close"][k] * rate / 360.0 * night[k]
                elif instrument == "fx":                 # swap points per night, x3 on Wednesday; positive = credit
                    pts = profile.fx["swap_long_pts" if side > 0 else "swap_short_pts"].get(sym, 0.0)
                    pip = 0.01 if sym.endswith("JPY") else 0.0001
                    for k in np.nonzero(night[a:b])[0] + a:
                        curve[k:] += pts * pip * qty * usd(sym, c["close"][k], k) * (3 if ts[k].weekday() == 2 else 1)
        if instrument == "shares" and costs.financing > 0:     # as the engine: shorts and borrowed money, per day
            paid, cost = 0.0, np.zeros(n)
            per_day = costs.financing / float((getattr(market, "meta", None) or {}).get("days_per_year", 252))
            for k in [*np.nonzero(night)[0], n - 1]:
                cost[k] = (shorts[k] + max(0.0, longs[k] - (capital + curve[k] - paid))) * per_day
                paid += cost[k]
            curve -= np.cumsum(cost)
        eq = np.concatenate(([capital], capital + curve))
        return float(curve[-1] / capital * 100.0), float((eq / np.maximum.accumulate(eq) - 1.0).min() * 100.0)

    out, error = [], ""
    for k in range(seeds):
        if check:
            check()
        if progress:
            progress(k + 1, seeds)
        try:
            out.append(one(k + 1))
        except ValueError as exc:
            error = str(exc)
    if not out:
        raise ValueError(error)
    ret, dd = np.array([o[0] for o in out]), np.array([-o[1] for o in out])     # drawdown as a positive number
    q = lambda v, p: float(np.percentile(v, p))
    return {"seeds": len(out), "failed": seeds - len(out), "returns": ret.tolist(),
            "median": {"return_pct": q(ret, 50), "max_dd_pct": q(dd, 50)},
            "p5": {"return_pct": q(ret, 5), "max_dd_pct": q(dd, 5)},
            "p95": {"return_pct": q(ret, 95), "max_dd_pct": q(dd, 95)}}


def twin_of_run(store, run_id: str, *, seeds: int = 20, progress=None, check=None) -> dict:
    """The random twin of a saved run, with the run's own numbers beside it."""
    from stm.engine.risk.profile import RiskProfile
    from stm.generator import storage
    from stm.workspace import runs as runstore

    d = runstore.run_dir(store, run_id)
    cfg, summary = runstore.load_config(store, run_id), runstore.load_summary(store, run_id)
    trades = pd.read_csv(d / "trades.csv")
    if not len(trades):
        return {"no_trades": True}
    market = storage.load(store, cfg["market_id"])
    rc = cfg["run_config"]
    out = random_twin(market, trades, rc, RiskProfile.from_dict(cfg["risk_profile"]), rc["capital"],
                      cfg["symbols"], seeds=seeds, progress=progress, check=check)
    k = summary["kpi"]
    out["run"] = {"return_pct": k["net_profit_pct"], "max_dd_pct": abs(k["max_drawdown_pct"])}
    out["beats"] = sum(1 for r in out.pop("returns") if k["net_profit_pct"] > r)
    dec = pd.read_csv(d / "decisions.csv")               # a saved run has no add fills: the twin can't replay them
    out["adds"] = bool(((dec["signal"] == "Add") & (dec["outcome"] == "accepted")).any())
    return out
