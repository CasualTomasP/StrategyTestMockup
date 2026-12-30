"""Performance and risk metrics from an equity curve and a trade list.

Definitions (docs/knowledge.md sections 11-12):
  CAGR       (end / start) ^ (1 / years) - 1, years = trading days / 252; a blown account (end <= 0) is -100 %
  Trades     win: P&L > 0, loss: P&L < 0, break-even is neither (as TradingView) and ends both streaks
  Sharpe     mean(daily return) / sd * sqrt(252), risk-free 0
  Sortino    mean(daily return) / downside deviation * sqrt(252)
  Calmar     CAGR / |max drawdown|
  Ulcer      sqrt(mean(drawdown % ^ 2)) on daily equity
  CVaR 95 %  mean of the worst 5 % daily returns
  Longest DD bars from a peak to full recovery (or the end); recovery = trough to recovery
  Risk of ruin  share of paths that hit the kill-switch drawdown (or -50 % if drawdown tiers are off);
             paths = stationary block bootstrap of daily returns (positions overlap and losses cluster)
  Heat       sum of open risk to stops / equity
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

TRADING_DAYS = 252
SHORT_DAYS = 60       # fewer trading days: yearly figures (CAGR, Sharpe) mislead and are not shown


def _f(x) -> float | None:
    """JSON-friendly float (None for NaN / inf)."""
    if x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def daily_equity(equity: pd.DataFrame) -> pd.Series:
    """Last equity value of each trading day, indexed by date."""
    s = equity.set_index(pd.DatetimeIndex(equity["timestamp"]))["equity"]
    return s.groupby(s.index.normalize()).last()


def daily_returns(equity: pd.DataFrame, start_capital: float) -> np.ndarray:
    """Return of each trading day; once the account is gone there is nothing left to move."""
    dv = np.maximum(np.concatenate(([start_capital], daily_equity(equity).to_numpy(float))), 0.0)
    return np.divide(np.diff(dv), dv[:-1], out=np.zeros(len(dv) - 1), where=dv[:-1] > 0)


def block_indices(n: int, size: int, rng) -> np.ndarray:
    """(size, n) indices of a stationary block bootstrap (Politis & Romano), mean block max(5, n^(1/3))."""
    new = rng.random((size, n)) < 1.0 / max(5, round(n ** (1.0 / 3.0)))
    new[:, 0] = True
    starts = rng.integers(0, n, size=(size, n))
    step = np.arange(n)
    first = np.maximum.accumulate(np.where(new, step, 0), axis=1)     # where the current block began
    return (np.take_along_axis(starts, first, axis=1) + step - first) % n


def block_drawdowns(returns: np.ndarray, paths: int, rng) -> np.ndarray:
    """Max drawdown (%, positive) of each block-resampled path of daily returns."""
    out = []
    for k in [500] * (paths // 500) + [paths % 500]:          # in chunks: memory
        if k:
            curve = np.cumprod(1.0 + np.maximum(returns[block_indices(len(returns), k, rng)], -0.999999), axis=1)
            curve = np.concatenate((np.ones((k, 1)), curve), axis=1)
            out.append(-(curve / np.maximum.accumulate(curve, axis=1) - 1.0).min(axis=1))
    return np.concatenate(out) * 100.0


def drawdown_series(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=float)
    peak = np.maximum.accumulate(values)
    return values / peak - 1.0


def drawdown_periods(values: np.ndarray) -> list[dict]:
    """Underwater periods: start (peak), trough, end (recovery or last bar), recovered flag."""
    values = np.asarray(values, dtype=float)
    out = []
    peak_i = 0
    in_dd = False
    trough_i = 0
    for i in range(1, len(values)):
        if values[i] >= values[peak_i]:
            if in_dd:
                out.append({"start": peak_i, "trough": trough_i, "end": i, "recovered": True,
                            "depth": values[trough_i] / values[peak_i] - 1.0})
                in_dd = False
            peak_i = i
        else:
            if not in_dd:
                in_dd, trough_i = True, i
            elif values[i] < values[trough_i]:
                trough_i = i
    if in_dd:
        out.append({"start": peak_i, "trough": trough_i, "end": len(values) - 1, "recovered": False,
                    "depth": values[trough_i] / values[peak_i] - 1.0})
    return out


def equity_metrics(equity: pd.DataFrame, start_capital: float, bars_per_year: float,
                   days_per_year: float = TRADING_DAYS) -> dict:
    eq = equity["equity"].to_numpy(float)
    d = daily_equity(equity)
    dv = np.concatenate(([start_capital], d.to_numpy(float)))
    rets = daily_returns(equity, start_capital)
    end = float(eq[-1]) if len(eq) else start_capital
    years = len(d) / days_per_year if len(d) else 0.0
    total = end / start_capital
    cagr = max(total, 0.0) ** (1.0 / years) - 1.0 if years > 0 else math.nan
    sd = rets.std(ddof=1) if len(rets) > 1 else math.nan
    sharpe = rets.mean() / sd * math.sqrt(days_per_year) if sd and sd > 0 else math.nan
    downside = math.sqrt(np.mean(np.minimum(rets, 0.0) ** 2)) if len(rets) else math.nan
    sortino = rets.mean() / downside * math.sqrt(days_per_year) if downside and downside > 0 else math.nan
    full = np.concatenate(([start_capital], eq))
    dd = drawdown_series(full)
    max_dd = float(dd.min()) if len(dd) else 0.0
    peak = np.maximum.accumulate(full)
    max_dd_abs = float((full - peak).min()) if len(full) else 0.0
    trough = np.minimum.accumulate(full)
    max_runup_abs = float((full - trough).max()) if len(full) else 0.0
    periods = drawdown_periods(full)
    longest = max(periods, key=lambda p: p["end"] - p["start"], default=None)
    deepest = min(periods, key=lambda p: p["depth"], default=None)
    ddd = drawdown_series(dv) * 100.0
    ulcer = math.sqrt(np.mean(ddd ** 2)) if len(ddd) else math.nan
    k = max(1, int(math.ceil(0.05 * len(rets)))) if len(rets) else 0
    cvar = float(np.sort(rets)[:k].mean()) if k else math.nan
    heat_pct = (equity["heat"] / equity["equity"]).replace([np.inf, -np.inf], np.nan) * 100.0
    gross_pct = (equity["gross"] / equity["equity"]).replace([np.inf, -np.inf], np.nan) * 100.0
    return {
        "days": int(len(d)),
        "start_equity": start_capital,
        "end_equity": end,
        "net_profit": end - start_capital,
        "net_profit_pct": (total - 1.0) * 100.0,
        "cagr_pct": _f(cagr * 100.0),
        "volatility_pct": _f(sd * math.sqrt(days_per_year) * 100.0),
        "sharpe": _f(sharpe),
        "sortino": _f(sortino),
        "max_drawdown_pct": max_dd * 100.0,
        "max_drawdown_abs": max_dd_abs,
        "max_drawdown_bars": (deepest["end"] - deepest["start"]) if deepest else 0,
        "max_runup_abs": max_runup_abs,
        "calmar": _f(cagr / abs(max_dd)) if max_dd < 0 and math.isfinite(cagr) else None,
        "ulcer": _f(ulcer),
        "cvar95_pct": _f(cvar * 100.0),
        "longest_dd_bars": (longest["end"] - longest["start"]) if longest else 0,
        "longest_dd_recovery_bars": (longest["end"] - longest["trough"]) if longest and longest["recovered"] else None,
        "longest_dd_recovered": bool(longest["recovered"]) if longest else True,
        "avg_heat_pct": _f(heat_pct.mean()),
        "max_heat_pct": _f(heat_pct.max()),
        "time_in_market_pct": _f((equity["open_positions"] > 0).mean() * 100.0),
        "exposure_pct": _f(gross_pct.mean()),
        "years": years,
        "bars": int(len(eq)),
    }


def _streaks(pnl: np.ndarray) -> tuple[int, int]:
    best_w = best_l = cur_w = cur_l = 0
    for x in pnl:
        cur_w = cur_w + 1 if x > 0 else 0
        cur_l = cur_l + 1 if x < 0 else 0
        best_w, best_l = max(best_w, cur_w), max(best_l, cur_l)
    return best_w, best_l


def notional(trades: pd.DataFrame, price: str) -> np.ndarray:
    """Position value in the account currency at `price`; for USD/xxx pairs the quantity already is that money."""
    from stm.generator.candles import FX_MAJORS

    qty = trades["qty"].abs().to_numpy(float)
    value = qty * trades[price].to_numpy(float)
    if "symbol" not in trades:
        return value
    if "quote_usd" in trades:                # pairs without USD: the rate of the exit
        value = value * trades["quote_usd"].fillna(1.0).to_numpy(float)
    return np.where(trades["symbol"].isin([s for s in FX_MAJORS if not s.endswith("USD")]), qty, value)


def trade_metrics(trades: pd.DataFrame) -> dict:
    """TradingView-style trade statistics for one subset of trades."""
    n = len(trades)
    if n == 0:
        return {"total_trades": 0}
    pnl = trades["pnl"].to_numpy(float)
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    gp, gl = float(wins.sum()), float(losses.sum())
    r = trades["r"].to_numpy(float)
    r_ok = r[np.isfinite(r)]
    bars = trades["bars_held"].to_numpy(float)
    avg_w = float(wins.mean()) if len(wins) else 0.0
    avg_l = float(losses.mean()) if len(losses) else 0.0
    sw, sl = _streaks(pnl)
    return {
        "total_trades": n,
        "winning_trades": int(len(wins)),
        "losing_trades": int(len(losses)),
        "percent_profitable": len(wins) / n * 100.0,
        "net_profit": float(pnl.sum()),
        "gross_profit": gp,
        "gross_loss": gl,
        "profit_factor": _f(gp / abs(gl)) if gl < 0 else None,
        "commission_paid": float(trades["fees"].sum()),
        "avg_trade": float(pnl.mean()),
        "avg_win": avg_w,
        "avg_loss": avg_l,
        "win_loss_ratio": _f(avg_w / abs(avg_l)) if avg_l < 0 else None,
        "largest_win": float(pnl.max()),
        "largest_loss": float(pnl.min()),
        "avg_bars": float(bars.mean()),
        "avg_bars_win": _f(bars[pnl > 0].mean()) if len(wins) else None,
        "avg_bars_loss": _f(bars[pnl < 0].mean()) if len(losses) else None,
        "max_position_value": float(notional(trades, "entry_price").max()),
        "expectancy_r": _f(r_ok.mean()) if len(r_ok) else None,
        "median_r": _f(np.median(r_ok)) if len(r_ok) else None,
        "best_r": _f(r_ok.max()) if len(r_ok) else None,
        "worst_r": _f(r_ok.min()) if len(r_ok) else None,
        "longest_win_streak": sw,
        "longest_loss_streak": sl,
        "avg_mae_r": _f(np.nanmean(trades["mae_r"])) if trades["mae_r"].notna().any() else None,
        "avg_mfe_r": _f(np.nanmean(trades["mfe_r"])) if trades["mfe_r"].notna().any() else None,
    }


def risk_of_ruin(trades: pd.DataFrame, equity: pd.DataFrame, ruin_dd: float, *, capital: float | None = None,
                 paths: int = 2000, seed: int = 0) -> float | None:
    """Share of resampled paths of daily returns whose drawdown from peak reaches ruin_dd (0..1).
    Replaying trades one by one understated it: median real drawdown 16 % above the median replay on saved runs."""
    if len(trades) < 5:
        return None
    r = daily_returns(equity, capital or float(equity["equity"].iloc[0]))
    if len(r) < 2:
        return None
    return float((block_drawdowns(r, paths, np.random.default_rng(seed)) >= ruin_dd * 100.0).mean())


def r_histogram(trades: pd.DataFrame, lo: float = -3.0, hi: float = 6.0, step: float = 0.5) -> list[dict]:
    r = trades["r"].to_numpy(float) if len(trades) else np.array([])
    r = r[np.isfinite(r)]
    edges = np.arange(lo, hi + step, step)
    clipped = np.clip(r, lo, hi - 1e-9)
    counts, _ = np.histogram(clipped, bins=edges)
    return [{"from": float(a), "to": float(b), "count": int(c)} for a, b, c in zip(edges[:-1], edges[1:], counts)]


def group_stats(trades: pd.DataFrame, col: str) -> list[dict]:
    if len(trades) == 0 or col not in trades or trades[col].isna().all():
        return []
    out = []
    for key, g in trades.groupby(trades[col].fillna("n/a"), sort=False):
        r = g["r"].to_numpy(float)
        r = r[np.isfinite(r)]
        out.append({
            "key": str(key), "trades": int(len(g)), "pnl": float(g["pnl"].sum()),
            "win_rate_pct": float((g["pnl"] > 0).mean() * 100.0),
            "avg_r": _f(r.mean()) if len(r) else None,
        })
    out.sort(key=lambda x: -x["trades"])
    return out


WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
# market time of forex = New York + 7 h: London opens at 10:00 and New York at 15:00, an hour off while only one of them has summer time
FX_SESSIONS = ((0, "Asia"), (10, "London"), (15, "New York"))


def time_stats(trades: pd.DataFrame, *, intraday: bool, forex: bool) -> dict[str, list[dict]]:
    """Trades grouped by when they were entered (market time), in clock order: weekday, and on intraday bars
    the hour (stocks) or the session (forex)."""
    if not len(trades):
        return {}
    ts = pd.DatetimeIndex(trades["entry_time"])

    def group(keys, order) -> list[dict]:
        rows = {g["key"]: g for g in group_stats(trades.assign(_when=list(keys)), "_when")}
        return [rows[k] for k in order if k in rows]

    out = {"weekday": group((WEEKDAYS[d] for d in ts.day_of_week), WEEKDAYS)}
    if intraday and forex:
        names = [n for _, n in FX_SESSIONS]
        out["session"] = group((next(n for h0, n in reversed(FX_SESSIONS) if h >= h0) for h in ts.hour), names)
    elif intraday:
        out["hour"] = group((f"{h:02d}:00" for h in ts.hour), [f"{h:02d}:00" for h in range(24)])
    return out


def yearly_returns(equity: pd.DataFrame, start_capital: float) -> pd.Series:
    d = daily_equity(equity)
    year_end = d.groupby(d.index.year).last()
    prev = year_end.shift(1)
    prev.iloc[0] = start_capital
    return (year_end / prev - 1.0) * 100.0


def monthly_returns(equity: pd.DataFrame, start_capital: float) -> list[dict]:
    d = daily_equity(equity)
    m_end = d.groupby([d.index.year, d.index.month]).last()
    prev = m_end.shift(1)
    prev.iloc[0] = start_capital
    rets = (m_end / prev - 1.0) * 100.0
    return [{"year": int(y), "month": int(m), "return_pct": _f(v)} for (y, m), v in rets.items()]


def turnover(trades: pd.DataFrame, avg_equity: float, years: float) -> float | None:
    if not len(trades) or years <= 0 or avg_equity <= 0:
        return None
    traded = float(notional(trades, "entry_price").sum() + notional(trades, "exit_price").sum())
    return traded / avg_equity / years
