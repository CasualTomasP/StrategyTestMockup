"""Strategy API: Strategy base class, Context (`ctx`) and backward-indexed Series.

    class EmaCross(Strategy):
        id = "ema_cross"; version = "1.0"
        params = [Int("fast", 20, min=5, max=50), Int("slow", 50, min=20, max=200)]

        def on_bar(self, ctx):
            fast, slow = ctx.ema(self.fast), ctx.ema(self.slow)
            if ctx.crosses_above(fast, slow):
                return [Long(stop=ctx.close[0] - 2 * ctx.atr(14)[0], tag="cross")]
            if ctx.crosses_below(fast, slow):
                return [Close(tag="cross_down")]
            return []

`ctx` only exposes bars <= t: series[0] is the current bar, series[1] the
previous one; indexing further back than the first bar gives NaN. Indicator
calls (`ctx.ema(20)`, `ctx.atr(14)`, any name in stm.indicators.CATALOGUE) are
computed once per (symbol, indicator, arguments) and cached.
"""

from __future__ import annotations

import datetime
import math
import numbers
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from stm.strategies.params import Param, resolve_checked
from stm.strategies.signals import Add, Close, Long, Short, Signal


SESSION_END_MIN = 16 * 60      # default session close (synthetic markets, old exports); real markets bring their own


def session_close_array(session: dict | None, ts) -> float | np.ndarray:
    """Session close (minutes after midnight) for every bar from a market's meta `session`:
    close_min, with close_by_day overriding single days (early closes, Tokyo before 2024-11-05)."""
    if not session:
        return SESSION_END_MIN
    base = float(session.get("close_min", SESSION_END_MIN))
    by_day = session.get("close_by_day") or {}
    if not by_day:
        return base
    days = pd.DatetimeIndex(ts).strftime("%Y-%m-%d")
    return pd.Series(days).map(by_day).fillna(base).to_numpy(float)


def us_holidays(year: int) -> set:
    """Regular NYSE full-day holidays (unscheduled closures cannot be known ahead)."""
    D, W = datetime.date, datetime.timedelta

    def nth(month, weekday, n):
        first = D(year, month, 1)
        return first + W(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))

    def observed(d):
        return d + W(days={5: -1, 6: 1}.get(d.weekday(), 0))

    a, b, c = year % 19, year // 100, year % 100                      # Easter (Meeus / Jones / Butcher)
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    el = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * el) // 451
    easter = D(year, (h + el - 7 * m + 114) // 31, (h + el - 7 * m + 114) % 31 + 1)
    may = D(year, 5, 31)
    out = {nth(1, 0, 3), nth(2, 0, 3), easter - W(days=2), may - W(days=may.weekday()), observed(D(year, 7, 4)),
           nth(9, 0, 1), nth(11, 3, 4), observed(D(year, 12, 25))}
    if D(year, 1, 1).weekday() != 5:                                  # a Saturday New Year is not observed
        out.add(observed(D(year, 1, 1)))
    if year >= 2022:
        out.add(observed(D(year, 6, 19)))
    return out


class Series:
    """Backward-indexed view of an array at the context's current bar."""

    __slots__ = ("_a", "_ctx")

    def __init__(self, arr: np.ndarray, ctx: "Context"):
        self._a = arr
        self._ctx = ctx

    def __getitem__(self, k: int) -> float:
        if isinstance(k, slice):
            raise TypeError("Series does not support slicing; use series.window(n)")
        k = int(k)
        if k < 0:
            raise IndexError("negative offsets would read the future")
        i = self._ctx.t - k
        return float(self._a[i]) if i >= 0 else math.nan

    def window(self, n: int) -> np.ndarray:
        """The last n values, oldest first (shorter at the start of history)."""
        t = self._ctx.t
        return self._a[max(0, t - n + 1): t + 1].copy()

    @property
    def value(self) -> float:
        return self[0]

    def __len__(self) -> int:
        return self._ctx.t + 1

    def _op(self, other, fn):
        b = other._a if isinstance(other, Series) else other
        return Series(fn(self._a, b), self._ctx)

    def __add__(self, o): return self._op(o, np.add)
    def __radd__(self, o): return self._op(o, lambda a, b: np.add(b, a))
    def __sub__(self, o): return self._op(o, np.subtract)
    def __rsub__(self, o): return self._op(o, lambda a, b: np.subtract(b, a))
    def __mul__(self, o): return self._op(o, np.multiply)
    def __rmul__(self, o): return self._op(o, lambda a, b: np.multiply(b, a))

    def __truediv__(self, o):
        def div(a, b):
            with np.errstate(divide="ignore", invalid="ignore"):
                r = np.divide(a, b)
            return np.where(np.isfinite(r), r, np.nan)
        return self._op(o, div)

    def __neg__(self): return Series(-self._a, self._ctx)

    def __repr__(self) -> str:
        return f"Series(t={self._ctx.t}, value={self[0]:.6g})"


@dataclass
class PositionView:
    """Read-only snapshot of the open position for the strategy."""
    qty: float = 0.0
    entry_price: float = math.nan
    stop: float | None = None
    target: float | None = None
    bars_held: int = 0
    tag: str = ""
    entry_bar: int = -1

    @property
    def direction(self) -> int:
        return 1 if self.qty > 0 else -1 if self.qty < 0 else 0

    @property
    def is_long(self) -> bool:
        return self.qty > 0

    @property
    def is_short(self) -> bool:
        return self.qty < 0

    @property
    def is_flat(self) -> bool:
        return self.qty == 0


class _BarIndex(int):
    """ctx.bar_index. Notes how many bars a "too early" guard asked for, so a run without trades can say
    "needs N bars" even when the strategy returns before it calls any indicator."""

    def __new__(cls, t: int, need: list):
        self = super().__new__(cls, t)
        self.need = need
        return self

    def __reduce__(self):                    # copies and pickles (ctx.state) are plain ints
        return int, (int(self),)

    def _guard(self, r, other, extra, early):
        # an array or Series comparison has no single answer and is not a warm-up guard
        if isinstance(other, numbers.Real) and bool(r) is early and other + extra < 1e12:
            self.need[0] = max(self.need[0], math.ceil(other + extra))
        return r

    def __lt__(self, other):
        return self._guard(int(self) < other, other, 0, True)

    def __le__(self, other):
        return self._guard(int(self) <= other, other, 1, True)

    def __ge__(self, other):
        return self._guard(int(self) >= other, other, 0, False)

    def __gt__(self, other):
        return self._guard(int(self) > other, other, 1, False)


class Context:
    """Per-symbol view the strategy sees in on_bar."""

    def __init__(self, symbol: str, bars: dict[str, np.ndarray], timestamps: np.ndarray,
                 index_bars: dict[str, np.ndarray] | None = None, session: np.ndarray | None = None,
                 periods_per_year: float = 252.0,
                 session_close_min: float | np.ndarray = SESSION_END_MIN, calendar: str = "us"):
        self.symbol = symbol
        self.t = 0
        self.listed_bars = (0, len(timestamps))     # broad universes: the bars [first, last) a symbol can be bought on
        self.warmup_asked = [0]                      # bars asked for by bar_index guards
        self._bars = bars
        self._ts = pd.DatetimeIndex(timestamps)
        iso = self._ts.isocalendar()
        self._day_key = (self._ts.year * 10000 + self._ts.month * 100 + self._ts.day).to_numpy()
        self._week_key = (iso['year'] * 100 + iso['week']).to_numpy()
        self._month_key = (self._ts.year * 100 + self._ts.month).to_numpy()
        self._close_min = session_close_min          # scalar, or one value per bar (early closes)
        self._calendar = calendar                    # session id: whose holidays apply past the last bar
        self._bar_min = None                         # minutes per intraday bar (None: daily, or not known yet)
        self._week_ends: np.ndarray | None = None
        self._last_of_day = self._last_bar_flags((self._ts.hour * 60 + self._ts.minute).to_numpy())
        self._session = session
        self._cache: dict[tuple, Any] = {}
        self._used: dict[Any, Any] = {}              # indicators asked for on this bar (the engine clears it), for the decision log
        self._kept: dict[Any, Any] = {}              # those asked for in init(): the strategy may read them on any bar
        self._keepalive: list[np.ndarray] = []
        self._trunc = False                          # tick replay: indicators see only bars 0..t (nothing later is readable)
        self.periods_per_year = periods_per_year
        self.state: dict[str, Any] = {}          # free per-symbol storage for the strategy
        self.position = PositionView()
        self.equity = math.nan
        self.cash = math.nan
        self.open = Series(bars["open"], self)
        self.high = Series(bars["high"], self)
        self.low = Series(bars["low"], self)
        self.close = Series(bars["close"], self)
        self._volume = Series(bars["volume"], self)
        self.used_volume = False                     # read by the strategy: forex runs warn when it is unknown
        self.index = None
        if index_bars is not None:
            self.index = _IndexView({k: Series(v, self) for k, v in index_bars.items()})
        self._index_arrays = index_bars

    @property
    def volume(self) -> "Series":
        self.used_volume = True
        return self._volume

    # -- bar info -----------------------------------------------------------
    @property
    def time(self):
        return self._ts[self.t]

    @property
    def bar_index(self) -> int:
        return _BarIndex(self.t, self.warmup_asked)

    @property
    def n_bars(self) -> int:
        return len(self._ts)

    @property
    def is_listed(self) -> bool:
        return self.listed_bars[0] <= self.t < self.listed_bars[1]

    # -- calendar ------------------------------------------------------------
    def _changed(self, keys) -> bool:
        return self.t == 0 or keys[self.t] != keys[self.t - 1]

    @property
    def is_new_day(self) -> bool:
        return self._changed(self._day_key)

    @property
    def is_new_week(self) -> bool:
        return self._changed(self._week_key)

    @property
    def is_new_month(self) -> bool:
        return self._changed(self._month_key)

    def _last_bar_flags(self, mins: np.ndarray) -> np.ndarray:
        """True where the bar ends at or after the session close. The bar length is the smallest
        same-day gap between bars; midnight stamps mean daily bars (each one is its day's last)."""
        if (mins == 0).all():
            return np.ones(len(mins), dtype=bool)
        step = np.diff(mins)[self._day_key[1:] == self._day_key[:-1]]
        step = step[step > 0]
        self._bar_min = int(step.min()) if len(step) else None
        # shortcut: with no same-day pair yet the bar length is unknown, so no bar is flagged
        return mins + step.min() >= self._close_min if len(step) else np.zeros(len(mins), dtype=bool)

    @property
    def is_last_bar_of_day(self) -> bool:
        """Calendar fact (bar end >= session end), not "is the last row", so it is the same in a
        backtest and in a live window that stops at the current bar."""
        return bool(self._last_of_day[self.t])

    @property
    def weekday(self) -> int:
        """0 = Monday."""
        return int(self._ts[self.t].weekday())

    @property
    def is_last_day_of_week(self) -> bool:
        """True on every bar of the week's last trading day, holidays included. Inside the data the next session
        decides; on the newest day (a live window) the exchange's holiday rules do."""
        if self._week_ends is None:
            days, first = np.unique(self._day_key, return_index=True)
            ends = np.zeros(len(days), dtype=bool)
            ends[:-1] = self._week_key[first[1:]] != self._week_key[first[:-1]]
            d = self._ts[-1].date()
            week = d.isocalendar()[:2]
            off = us_holidays(d.year) | us_holidays(d.year + 1) if self._calendar == "us" else set()
            d += datetime.timedelta(days=1)
            while d.isocalendar()[:2] == week and (d.weekday() >= 5 or d in off):
                d += datetime.timedelta(days=1)
            ends[-1] = d.isocalendar()[:2] != week
            self._week_ends = ends[np.searchsorted(days, self._day_key)]
        return bool(self._week_ends[self.t])

    @property
    def minutes_to_close(self) -> int:
        """Minutes from this bar's end to the session close (0 on the last bar and on daily bars)."""
        if self._bar_min is None:
            return 0
        t = self._ts[self.t]
        close = self._close_min if np.ndim(self._close_min) == 0 else self._close_min[self.t]
        return max(0, int(close) - (t.hour * 60 + t.minute) - self._bar_min)

    def bars(self, minutes: float) -> int:
        """An indicator length given in minutes, as bars of this market (at least 1). A daily bar is one session."""
        size = self._bar_min or (1440 if self._calendar == "fx" else 390)
        return max(1, int(round(minutes / size)))

    @property
    def bar_of_day(self) -> int:
        """0 for the first bar of the session."""
        i = self.t
        k = self._day_key[i]
        j = i
        while j > 0 and self._day_key[j - 1] == k:
            j -= 1
        return i - j

    # -- position helpers -----------------------------------------------------------
    def since_entry(self, series: "Series", how: str = "max") -> float:
        """Highest / lowest value of a series since the position was opened (NaN if flat)."""
        if self.position.is_flat:
            return math.nan
        w = series.window(self.position.bars_held + 1)
        w = w[~np.isnan(w)]
        if not len(w):
            return math.nan
        return float(w.max() if how == "max" else w.min())

    def target_percent(self, pct: float, *, tag: str = "", tolerance: float = 0.2,
                       stop: float | None = None) -> list[Signal]:
        """Signals that move the position toward pct % of equity (negative = short).
        Small differences (within `tolerance` of the target) are left alone to avoid churn."""
        price = self.close[0]
        eq = self.equity
        if not (price > 0 and eq > 0):
            return []
        qty = self.position.qty
        cur = qty * price
        target = eq * pct / 100.0
        if abs(pct) < 1e-9:
            return [Close(tag=tag)] if qty else []
        side = 1 if pct > 0 else -1
        if qty == 0 or (qty > 0) != (side > 0):
            cls = Long if side > 0 else Short
            return [cls(size_pct=abs(pct), stop=stop, tag=tag)]
        diff = target - cur
        if abs(diff) <= tolerance * abs(target):
            return []
        if abs(target) > abs(cur):
            return [Add(size_pct=abs(diff) / eq * 100.0, tag=tag)]
        return [Close(fraction=min(1.0, abs(diff) / abs(cur)), tag=tag)]

    # -- helpers ------------------------------------------------------------
    @staticmethod
    def crosses_above(a, b) -> bool:
        a0, a1 = _val(a, 0), _val(a, 1)
        b0, b1 = _val(b, 0), _val(b, 1)
        return a0 > b0 and a1 <= b1

    @staticmethod
    def crosses_below(a, b) -> bool:
        a0, a1 = _val(a, 0), _val(a, 1)
        b0, b1 = _val(b, 0), _val(b, 1)
        return a0 < b0 and a1 >= b1

    def series(self, arr) -> Series:
        """Wrap a full-length array (e.g. a custom calculation) as a Series."""
        arr = np.asarray(arr, dtype=float)
        if len(arr) != len(self._ts):
            raise ValueError("array must have one value per bar")
        return Series(arr, self)

    # -- indicators ---------------------------------------------------------
    def indicator(self, name: str, *args, src: str | Series | None = None, **kwargs):
        # fast path: cached result (called ~50k times per backtest)
        if src is None or isinstance(src, str):
            key = (name, src, args, tuple(sorted(kwargs.items())) if kwargs else ())
        else:
            key = (name, ("series", id(src._a)), args, tuple(sorted(kwargs.items())) if kwargs else ())
        hit = self._cache.get(key)
        if hit is not None:
            self._used[key] = hit
            return hit
        if isinstance(src, Series):
            self._keepalive.append(src._a)       # keeps id() unique while cached (only on a miss)
        info = _catalogue()[name] if name in _catalogue() else _indicator_info(name)
        inputs = [self._input(i, src) for i in info.inputs]
        call_kw = info.bind(args, kwargs, session=self._session, periods_per_year=self.periods_per_year,
                            what=TypeError)
        result = self._wrap(self.compute(info.func, inputs, call_kw, to_t=self._trunc))
        self._cache[key] = self._used[key] = result
        return result

    def note(self, name: str, value: float) -> float:
        """Show a self-calculated value (a return, a volatility) beside the indicators of this bar's decision."""
        self._used["note:" + name] = lambda: {name: float(value)} if math.isfinite(value) else {}
        return value

    def readings(self) -> dict[str, float]:
        """{"ema(20)": value at bar t} of the indicators used on this bar; not known yet (NaN) is left out."""
        out: dict[str, float] = {}
        for key, v in {**({} if self._trunc else self._kept), **self._used}.items():
            if callable(v):                          # YAML strategies name their own expressions
                out.update(v())
                continue
            name, src, args, kwargs = key
            words = [src if isinstance(src, str) else "series"] if src is not None else []
            label = f"{name}({', '.join([*words, *map(str, args), *(f'{k}={x}' for k, x in kwargs)])})"
            if isinstance(v, Series):
                parts = [("", v)]
            else:
                parts = [("." + k, s) for k, s in (v.items() if isinstance(v, dict) else v._asdict().items())]
            for field, s in parts:
                x, text, n = s[0], label + field, 2
                while text in out:                   # two calculated inputs share the word "series"
                    text, n = f"{label}{field} #{n}", n + 1
                if math.isfinite(x):
                    out[text] = x
        return out

    def compute(self, func, inputs: list, kwargs: dict, to_t: bool = False):
        """func over the bars that exist, NaN on the others: a late-listed symbol's indicators start at its listing
        bar, and tick replay (`to_t`) stops at bar t. There may be none yet (window or replay before the listing)."""
        full = len(self._ts)
        first = self.listed_bars[0]
        if not (first and any(np.isnan(a[:first]).all() for a in inputs)):
            first = 0
        end = full
        if to_t and all(not isinstance(v, np.ndarray) or v is self._session for v in kwargs.values()):
            end = self.t + 1
        if end <= first:                    # indicators fail on empty input: only the output's shape is wanted
            return _each(func(*inputs, **kwargs), lambda a: np.full(full, np.nan))
        if first == 0 and end == full:
            return func(*inputs, **kwargs)
        trim = lambda a: a[first:end] if isinstance(a, np.ndarray) and len(a) == full else a   # noqa: E731
        out = func(*[trim(a) for a in inputs], **{k: trim(v) for k, v in kwargs.items()})
        if end < full:
            out = _pad(out, end - first, full - first)
        return _lead(out, first) if first else out

    def _input(self, name: str, src):
        if name == "x":
            if src is None:
                return self._bars["close"]
            if isinstance(src, Series):
                return src._a
            self.used_volume |= src == "volume"
            return self._bars[src]
        if name in self._bars:
            self.used_volume |= name == "volume"
            return self._bars[name]
        if name in ("asset_close", "a_close"):
            return self._bars["close"]
        if name in ("market_close", "b_close"):
            if self._index_arrays is None:
                raise ValueError("this indicator needs the market INDEX")
            return self._index_arrays["close"]
        raise ValueError(f"unsupported indicator input {name!r}")

    def _wrap(self, out):
        if isinstance(out, np.ndarray):
            return Series(out, self)
        if isinstance(out, tuple) and hasattr(out, "_fields"):
            return type(out)(*(Series(np.asarray(a, dtype=float), self) for a in out))
        if isinstance(out, dict):
            return {k: Series(v, self) for k, v in out.items()}
        raise TypeError(f"unexpected indicator output {type(out).__name__}")

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        if name in _catalogue():
            ind = self.indicator

            def call(*a, **k):
                return ind(name, *a, **k)

            self.__dict__[name] = call            # bind once: later ctx.<name> skips __getattr__
            return call
        raise AttributeError(f"ctx has no attribute or indicator {name!r}")


def _pad(out, cut: int, full: int):
    """Back to full length with NaN after bar `cut - 1` (indicators are causal: those values are never read)."""
    if isinstance(out, np.ndarray):
        return np.concatenate([out, np.full(full - cut, np.nan)]) if len(out) == cut else out
    if isinstance(out, tuple) and hasattr(out, "_fields"):
        return type(out)(*(_pad(a, cut, full) for a in out))
    if isinstance(out, dict):
        return {k: _pad(v, cut, full) for k, v in out.items()}
    return out


def _lead(out, n: int):
    """`n` NaN bars in front of an indicator computed from the listing bar on."""
    return _each(out, lambda a: np.concatenate([np.full(n, np.nan), a]))


def _each(out, fn):
    """fn on every array of an indicator result (array, named tuple or dict of levels)."""
    if isinstance(out, np.ndarray):
        return fn(out)
    if isinstance(out, tuple) and hasattr(out, "_fields"):
        return type(out)(*(_each(a, fn) for a in out))
    if isinstance(out, dict):
        return {k: _each(v, fn) for k, v in out.items()}
    return out


_CAT = None


def _catalogue():
    global _CAT
    if _CAT is None:
        from stm.indicators import CATALOGUE
        _CAT = CATALOGUE
    return _CAT


def _indicator_info(name):
    from stm.indicators import get
    return get(name)


class _IndexView:
    def __init__(self, series: dict[str, Series]):
        self.__dict__.update(series)


class Universe:
    """The contexts at the same bar of all symbols listed on it (for cross-sectional strategies)."""

    def __init__(self, contexts: dict[str, "Context"]):
        self._ctx = contexts

    @property
    def symbols(self) -> list[str]:
        return [c.symbol for c in self]

    def __getitem__(self, symbol: str) -> "Context":
        return self._ctx[symbol]

    def __iter__(self):
        return (c for c in self._ctx.values() if c.is_listed)

    def __len__(self) -> int:
        return sum(1 for _ in self)


def _val(x, k: int) -> float:
    if isinstance(x, Series):
        return x[k]
    return float(x)


class Strategy:
    """Base class. Subclasses set id, version, params and implement on_bar."""

    id: str = ""
    version: str = "1.0"
    description: str = ""
    family: str = "other"
    params: list[Param] = []
    constraints: list[str] = []
    needs_intraday: bool = False
    holding: str = ""             # declared holding window: "intraday" (flat overnight) or "week" (flat over weekends); "" = none

    def __init__(self, **values: Any):
        self.param_values = resolve_checked(type(self).params, values, type(self).constraints)
        for k, v in self.param_values.items():
            setattr(self, k, v)

    @classmethod
    def param_specs(cls) -> list[Param]:
        return list(cls.params)

    @property
    def label(self) -> str:
        return f"{self.id}@{self.version}"

    def triggers(self) -> dict[str, str]:
        """{signal tag: the condition behind it, with the parameter values}, for the trade view."""
        return {}

    def init(self, ctx: Context) -> None:
        """Called once per symbol before the first bar."""

    def on_bar(self, ctx: Context) -> list[Signal]:  # pragma: no cover - abstract
        raise NotImplementedError
