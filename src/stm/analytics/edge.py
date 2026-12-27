"""What every run is measured against: SPY over the same dates, cost drag, profit concentration and the
return on the money actually invested."""

from __future__ import annotations

import math

from stm.analytics import benchmarks
from stm.analytics.metrics import _f


BEST_SHARE = 0.05             # the best trades left out by `without_best`: 5 %, at least one


def edge(result, market, net_profit: float) -> dict:
    cfg, trades, eq = result.config, result.trades, result.equity
    spy, spy_note = None, None
    meta = (getattr(market, "meta", None) or {}) if market is not None else {}
    if meta.get("kind") != "real":
        spy_note = "Synthetic market"
    elif meta.get("asset") != "forex" and "INDEX" in market.bars:
        lo = cfg.get("start_bar") or 0
        if cfg.get("trade_from"):
            lo = max(lo, int((market.bars["INDEX"]["timestamp"].dt.strftime("%Y-%m-%d") < cfg["trade_from"]).sum()))
        spy = benchmarks.index_return_pct(market, lo, cfg.get("end_bar"))
    else:
        spy_note = "No SPY bars for these dates"

    costs = sum(float(cfg.get(k) or 0.0) for k in ("fees_paid", "financing_paid", "price_costs"))
    gross = top2 = invested = on_invested = without = None
    n_best = 0
    if len(trades):
        gross = net_profit + costs
        n_best = max(1, math.ceil(len(trades) * BEST_SHARE))
        # winners only: leaving out a loser would raise the profit
        without = net_profit - float(trades["pnl"].nlargest(n_best).clip(lower=0.0).sum())
        by = trades.groupby("symbol")["pnl"].sum()
        if net_profit > 0 and by.sum() > 0:
            top2 = float(by.nlargest(2).sum() / by.sum() * 100.0)
        held = eq["invested"][eq["invested"] > 0] if "invested" in eq else []
        if len(held):
            invested = float(held.mean())
            on_invested = net_profit / invested * 100.0
    return {"spy_return_pct": _f(spy), "spy_note": spy_note, "gross_profit": _f(gross),
            "costs": _f(costs) if gross is not None else None,
            "costs_pct_of_gross": _f(costs / gross * 100.0) if gross and gross > 0 else None,
            "top2_share_pct": _f(top2), "without_best": _f(without), "best_trades": n_best,
            "avg_invested": _f(invested), "return_on_invested_pct": _f(on_invested),
            "trades": int(len(trades))}
