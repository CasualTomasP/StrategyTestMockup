"""The Market chart's indicator catalog (platform defaults) and the user's choice of indicators.

Values come from `stm.indicators`; its own defaults stay, saved strategies use them. The choice is kept in
db/chart_indicators.json (the app window clears localStorage)."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

from stm.workspace.fileio import locked, read_text, write_atomic

# popup column order
GROUPS = ("Moving averages", "Levels", "Trend", "Statistics", "Momentum", "Volatility", "Volume")
INTRADAY = ("1Min", "5Min", "10Min", "15Min", "30Min", "1Hour")


@dataclass(frozen=True)
class Field:
    key: str                  # parameter of the indicator function
    label: str
    default: float
    integer: bool = True
    min: int = 1              # integers only; a float must be above 0


@dataclass(frozen=True)
class Line:
    key: str                  # output of the indicator ("value" for a single one)
    name: str = ""            # shown in the hover box when the indicator has several lines
    style: str = "line"       # line | hist | dots | volume (bars coloured by candle direction)


@dataclass(frozen=True)
class Entry:
    id: str
    name: str
    short: str
    group: str
    fields: tuple = ()
    lines: tuple = (Line("value"),)
    price: bool = False       # drawn on the price; else in its own pane
    guides: tuple = ()
    func: str = ""            # indicator name, "" = id
    needs: str = ""           # "volume" | "vwap" (volume and intraday bars) | "index"
    multi: bool = False       # may be on more than once
    scale: float = 1.0
    fill: tuple = ()          # two line keys to fill between
    sparse: bool = False      # single events: a candle shows the last one inside it
    fixed: dict = field(default_factory=dict)

    @property
    def indicator(self) -> str:
        return self.func or self.id


def F(key, label, default, min=1):
    return Field(key, label, default, True, min)


def X(key, label, default):
    return Field(key, label, default, False)


def N(default, min=1):
    return (F("n", "Length", default, min),)


def L(*keys, style="line"):
    return tuple(Line(k, k.replace("_", " "), style) for k in keys)


def _fsg(fast, slow, signal):
    return F("fast", "Fast", fast), F("slow", "Slow", slow), F("signal", "Signal", signal)


_OSC = (Line("ppo", "line"), Line("signal", "signal"), Line("hist", "hist", "hist"))
_CHANNEL = L("upper", "mid", "lower")
_STOPS = (Line("long_stop", "long"), Line("short_stop", "short"))


def MA(id, name, short, *fields, **kw):
    return Entry(id, name, short, "Moving averages", fields, price=True, multi=True, **kw)


def G(group, price=False):
    def make(id, name, short, fields=(), **kw):
        return Entry(id, name, short, group, tuple(fields), price=price, **kw)
    return make


_trend_o, _trend = G("Trend", True), G("Trend")
_mom, _vola_o, _vola = G("Momentum"), G("Volatility", True), G("Volatility")
_vlm_o, _vlm = G("Volume", True), G("Volume")
_lvl, _stat = G("Levels", True), G("Statistics")

ENTRIES = (
    MA("sma", "Simple", "SMA", *N(9)),
    MA("ema", "Exponential", "EMA", *N(9)),
    MA("wma", "Weighted", "WMA", *N(9)),
    MA("hma", "Hull", "HMA", *N(9, 2)),
    MA("rma", "Smoothed (Wilder)", "RMA", *N(7)),
    MA("kama", "Kaufman adaptive", "KAMA", *N(10), F("fast", "Fast", 2), F("slow", "Slow", 30)),
    MA("dema", "Double EMA", "DEMA", *N(9)),
    MA("tema", "Triple EMA", "TEMA", *N(9)),
    MA("lsma", "Least squares", "LSMA", *N(25, 2)),
    MA("alma", "Arnaud Legoux", "ALMA", *N(9), X("offset", "Offset", 0.85), X("sigma", "Sigma", 6)),
    MA("mcginley", "McGinley dynamic", "McGinley", *N(14)),
    MA("vwma", "Volume weighted", "VWMA", *N(20), needs="volume"),

    _lvl("pivots", "Pivot points", "Pivots", lines=L("p", "r1", "r2", "r3", "s1", "s2", "s3")),
    _lvl("fibonacci", "Fibonacci retracement", "Fib", N(100),
         lines=tuple(Line(str(r), f"{r * 100:g} %") for r in (0.0, 0.236, 0.382, 0.5, 0.618, 0.786, 1.0))),
    _lvl("pivot_hl", "Pivot highs / lows", "Pivot H/L", (F("left", "Left", 5), F("right", "Right", 5)),
         lines=(Line("high", "high", "dots"), Line("low", "low", "dots")), sparse=True, func="pivot_high"),
    _lvl("swings", "Swing points", "Swings", (X("atr_mult", "Mult", 2), F("atr_n", "Length", 14)),
         lines=(Line("swing_high", "high"), Line("swing_low", "low"))),

    _trend_o("supertrend", "Supertrend", "Supertrend", (*N(10), X("mult", "Mult", 3)), lines=(Line("line"),)),
    _trend_o("psar", "Parabolic SAR", "PSAR",
             (X("af_start", "Start", 0.02), X("af_step", "Step", 0.02), X("af_max", "Max", 0.2)),
             lines=(Line("sar", "sar", "dots"),)),
    _trend_o("ichimoku", "Ichimoku", "Ichimoku",
             (F("conversion", "Conversion", 9), F("base", "Base", 26), F("span_b_len", "Span B", 52),
              F("displacement", "Shift", 26)),
             lines=L("tenkan", "kijun", "span_a", "span_b"), fill=("span_a", "span_b")),
    _trend_o("alligator", "Alligator", "Alligator",
             (F("jaw", "Jaw", 13), F("jaw_shift", "Shift", 8), F("teeth", "Teeth", 8), F("teeth_shift", "Shift", 5),
              F("lips", "Lips", 5), F("lips_shift", "Shift", 3)), lines=L("jaw", "teeth", "lips")),
    _trend("macd", "MACD", "MACD", _fsg(12, 26, 9), guides=(0,),
           lines=(Line("macd", "macd"), Line("signal", "signal"), Line("hist", "hist", "hist"))),
    _trend("adx", "ADX / DI", "ADX", N(14), guides=(25,),
           lines=(Line("adx", "adx"), Line("plus_di", "+DI"), Line("minus_di", "-DI"))),
    _trend("aroon", "Aroon", "Aroon", N(25), lines=L("up", "down")),
    _trend("aroon_osc", "Aroon oscillator", "Aroon osc", N(25), func="aroon", lines=(Line("osc"),), guides=(-90, 0, 90)),
    _trend("linreg_slope", "Regression slope", "LR slope", N(14, 2), guides=(0,)),
    _trend("vortex", "Vortex", "Vortex", N(14), lines=(Line("plus", "VI+"), Line("minus", "VI-"))),
    _trend("trix", "TRIX", "TRIX", N(18), guides=(0,)),
    _trend("mass_index", "Mass index", "Mass", N(10)),
    _trend("dpo", "Detrended price", "DPO", N(21), guides=(0,)),

    _stat("zscore", "Z-score", "Z", N(20), guides=(-2, 0, 2)),
    _stat("percent_rank", "Percent rank", "Rank", N(100)),
    _stat("hurst", "Hurst exponent", "Hurst", (F("n", "Length", 100, 16), F("max_lag", "Max lag", 20, 2)),
          guides=(0.5,)),
    _stat("regression_momentum", "Regression momentum", "Reg mom", N(90, 2), guides=(0,)),
    _stat("ibs", "Internal bar strength", "IBS", guides=(0.2, 0.8)),
    _stat("streak", "Up / down streak", "Streak", guides=(0,)),
    _stat("beta", "Beta to index", "Beta", N(60, 2), guides=(1,), needs="index"),
    _stat("correlation", "Correlation to index", "Corr", N(60, 2), guides=(-1, 0, 1), needs="index"),

    _mom("rsi", "RSI", "RSI", N(14), guides=(30, 50, 70)),
    _mom("stochastic", "Stochastic", "Stoch", (F("k", "%K", 14), F("smooth_k", "Smooth", 3), F("d", "%D", 3)),
         lines=L("k", "d"), guides=(20, 50, 80)),
    _mom("stoch_rsi", "Stochastic RSI", "Stoch RSI",
         (F("rsi_n", "RSI", 14), F("stoch_n", "Stoch", 14), F("k", "%K", 3), F("d", "%D", 3)),
         lines=L("k", "d"), guides=(20, 50, 80)),
    _mom("williams_r", "Williams %R", "%R", N(14), guides=(-80, -50, -20)),
    _mom("cci", "Commodity channel", "CCI", N(20), guides=(-100, 0, 100)),
    _mom("roc", "Rate of change", "ROC", N(10), guides=(0,)),
    _mom("momentum", "Momentum", "Mom", N(10), guides=(0,)),
    _mom("tsi", "True strength", "TSI", (F("long", "Long", 25), F("short", "Short", 13), F("signal", "Signal", 13)),
         lines=(Line("tsi", "line"), Line("signal", "signal")), guides=(0,)),
    _mom("connors_rsi", "Connors RSI", "CRSI",
         (F("rsi_n", "RSI", 3), F("streak_n", "Streak", 2), F("rank_n", "Rank", 100)), guides=(30, 50, 70)),
    _mom("awesome", "Awesome oscillator", "AO", (F("fast", "Fast", 5), F("slow", "Slow", 34)),
         lines=(Line("value", "", "hist"),), guides=(0,)),
    _mom("accelerator", "Accelerator oscillator", "AC", _fsg(5, 34, 5), lines=(Line("value", "", "hist"),), guides=(0,)),
    _mom("cmo", "Chande momentum", "CMO", N(9), guides=(0,)),
    _mom("ultimate", "Ultimate oscillator", "UO", (F("fast", "Fast", 7), F("mid", "Middle", 14), F("slow", "Slow", 28)),
         guides=(30, 70)),
    _mom("ppo", "Price oscillator %", "PPO", _fsg(12, 26, 9), lines=_OSC, guides=(0,)),
    _mom("coppock", "Coppock curve", "Coppock", (F("n", "WMA", 10), F("long", "Long", 14), F("short", "Short", 11)),
         guides=(0,)),
    _mom("kst", "Know sure thing", "KST",
         (*(F(f"r{i}", f"ROC {i}", v) for i, v in enumerate((10, 15, 20, 30), 1)),
          *(F(f"s{i}", f"SMA {i}", v) for i, v in enumerate((10, 10, 10, 15), 1)), F("signal", "Signal", 9)),
         lines=(Line("kst", "line"), Line("signal", "signal")), guides=(0,)),
    _mom("fisher", "Fisher transform", "Fisher", N(9), lines=L("fisher", "trigger"), guides=(-1.5, -0.75, 0, 0.75, 1.5)),
    _mom("rvgi", "Relative vigor", "RVGI", N(10), lines=(Line("rvgi", "line"), Line("signal", "signal")), guides=(0,)),
    _mom("smi", "Stochastic momentum", "SMI", (F("k", "%K", 10), F("d", "%D", 3), F("e", "Signal", 3)),
         lines=(Line("smi", "line"), Line("signal", "signal")), guides=(-40, 0, 40)),
    _mom("bop", "Balance of power", "BOP", guides=(0,)),
    _mom("elder_ray", "Bull / bear power", "Elder", N(13), lines=L("bull", "bear"), guides=(0,)),

    _vola_o("bollinger", "Bollinger bands", "Bollinger", (*N(20), X("k", "Mult", 2)), lines=_CHANNEL),
    _vola_o("keltner", "Keltner channels", "Keltner", (*N(20), X("mult", "Mult", 2), F("atr_n", "ATR", 10)),
            lines=_CHANNEL),
    _vola_o("donchian", "Donchian channel", "Donchian", N(20), lines=_CHANNEL),
    _vola_o("chandelier_exit", "Chandelier exit", "Chandelier", (*N(22), X("mult", "Mult", 3)), lines=_STOPS),
    _vola_o("envelope", "Envelope", "Envelope", (*N(20), X("pct", "%", 10)), lines=_CHANNEL),
    _vola_o("chande_kroll", "Chande Kroll stop", "Kroll", (F("p", "Length", 10), X("mult", "Mult", 1), F("q", "Stop", 9)),
            lines=_STOPS),
    _vola_o("volatility_stop", "Volatility stop", "Vol stop", (*N(20), X("mult", "Mult", 2)),
            lines=(Line("line", "", "dots"),)),
    _vola("atr", "Average true range", "ATR", N(14)),
    _vola("true_range", "True range", "TR"),
    _vola("percent_b", "Bollinger %B", "%B", (*N(20), X("k", "Mult", 2)), func="bollinger",
          lines=(Line("percent_b"),), guides=(0, 0.5, 1)),
    _vola("bandwidth", "Bollinger bandwidth", "BBW", (*N(20), X("k", "Mult", 2)), func="bollinger",
          lines=(Line("bandwidth"),)),
    _vola("ttm_squeeze", "TTM squeeze", "Squeeze", (*N(20, 2), X("bb_k", "BB", 2), X("kc_mult", "KC", 1.5)),
          lines=(Line("momentum", "momentum", "hist"), Line("on", "on", "dots")), guides=(0,)),
    _vola("realized_vol", "Realised volatility %", "Real vol", N(20, 2), scale=100.0),
    _vola("stdev", "Standard deviation", "StDev", N(20)),
    _vola("choppiness", "Choppiness", "Chop", N(14, 2), guides=(38.2, 50, 61.8)),
    _vola("rel_volatility", "Relative volatility", "RVI", N(10), guides=(20, 50, 80)),
    _vola("chaikin_volatility", "Chaikin volatility", "Chaikin vol", (*N(14), F("r", "Change", 10)), guides=(0,)),
    _vola("ulcer", "Ulcer index", "Ulcer", N(14)),

    _vlm_o("vwap", "VWAP", "VWAP", needs="vwap"),
    _vlm_o("rolling_vwap", "Rolling VWAP", "RVWAP", N(20), needs="volume"),
    _vlm("volume", "Volume", "Volume", N(20), needs="volume",
         lines=(Line("volume", "volume", "volume"), Line("average", "SMA"))),
    _vlm("obv", "On-balance volume", "OBV", needs="volume"),
    _vlm("ad_line", "Accumulation / distribution", "A/D", needs="volume"),
    _vlm("cmf", "Chaikin money flow", "CMF", N(20), needs="volume", guides=(0,)),
    _vlm("mfi", "Money flow index", "MFI", N(14), needs="volume", guides=(20, 50, 80)),
    _vlm("chaikin_osc", "Chaikin oscillator", "Chaikin osc", (F("fast", "Fast", 3), F("slow", "Slow", 10)),
         needs="volume", guides=(0,)),
    _vlm("pvt", "Price volume trend", "PVT", needs="volume"),
    _vlm("force_index", "Force index", "Force", N(13), needs="volume", guides=(0,)),
    _vlm("eom", "Ease of movement", "EOM", (*N(14), X("div", "Divisor", 10000)), needs="volume", guides=(0,)),
    _vlm("klinger", "Klinger oscillator", "Klinger", _fsg(34, 55, 13), needs="volume", guides=(0,),
         lines=(Line("kvo", "line"), Line("signal", "signal"))),
    _vlm("pvo", "Volume oscillator %", "PVO", _fsg(12, 26, 9), needs="volume", guides=(0,), lines=_OSC),
    _vlm("nvi", "Negative volume index", "NVI", N(255), needs="volume", lines=(Line("line"), Line("average", "EMA"))),
    _vlm("pvi", "Positive volume index", "PVI", N(255), needs="volume", lines=(Line("line"), Line("average", "EMA"))),
)

BY_ID = {e.id: e for e in ENTRIES}


def available(entry: Entry, *, volume: bool, intraday: bool, index: bool) -> bool:
    return {"volume": volume, "vwap": volume and intraday, "index": index}.get(entry.needs, True)


def catalog(market: dict | None = None) -> list[dict]:
    """The popup's rows; `market` = the flags of `available` (None: no market, everything is offered)."""
    order = {g: i for i, g in enumerate(GROUPS)}
    return [{"id": e.id, "name": e.name, "short": e.short, "group": e.group, "multi": e.multi,
             "pane": "price" if e.price else "own",
             "available": market is None or available(e, **market),
             "fields": [{"key": f.key, "label": f.label, "default": f.default, "integer": f.integer,
                         "min": f.min if f.integer else 0} for f in e.fields]}
            for e in sorted(ENTRIES, key=lambda e: order[e.group])]


def label(entry: Entry, params: dict) -> str:
    return " ".join([entry.short] + [f"{params[f.key]:g}" for f in entry.fields])


# -- the user's choice --------------------------------------------------------------------------------

class ChoiceError(ValueError):
    """A wrong field value: `item` is its position in the list, `field` the parameter."""

    def __init__(self, message: str, item: int, field: str = ""):
        super().__init__(message)
        self.item, self.field = item, field


def _params(entry: Entry, given: dict, item: int) -> dict:
    unknown = set(given) - {f.key for f in entry.fields}
    if unknown:
        raise ChoiceError(f"{entry.name}: unknown setting {sorted(unknown)[0]}", item)
    out = {}
    for f in entry.fields:
        v = given.get(f.key, f.default)
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        if f.integer:
            if not ok or v != int(v) or v < f.min:
                raise ChoiceError(f"Whole number, {f.min} or more", item, f.key)
            v = int(v)
        elif not ok or v <= 0:
            raise ChoiceError("Above 0", item, f.key)
        out[f.key] = v
    if "fast" in out and "slow" in out and out["fast"] >= out["slow"]:
        raise ChoiceError("Fast must be under slow", item, "fast")
    return out


def normalize(items: list[dict]) -> list[dict]:
    """Checked items [{id, params, colors}] in the order switched on. A line without a colour takes the lowest
    free number (the UI draws number % 10 as the colour, number // 10 as the dash pattern)."""
    out, used = [], set()
    for i, raw in enumerate(items):
        entry = BY_ID.get(raw.get("id"))
        if entry is None:
            raise ChoiceError(f"unknown indicator {raw.get('id')!r}", i)
        if not entry.multi and any(x["id"] == entry.id for x in out):
            raise ChoiceError(f"{entry.name} is already on", i)
        colors = raw.get("colors")
        if not (isinstance(colors, list) and len(colors) == len(entry.lines)
                and all(c is None or (isinstance(c, int) and c >= 0) for c in colors)):
            colors = None
        out.append({"id": entry.id, "params": _params(entry, raw.get("params") or {}, i), "colors": colors})
        used |= set(colors or ())
    free = 0
    for item in out:
        if item["colors"] is not None:
            continue
        colors = []
        for line in BY_ID[item["id"]].lines:
            if line.style in ("hist", "volume"):                  # drawn green / red
                colors.append(None)
                continue
            while free in used:
                free += 1
            used.add(free)
            colors.append(free)
        item["colors"] = colors
    return out


def _default() -> dict:
    return {"on": True, "items": normalize([{"id": "sma", "params": {"n": 50}}, {"id": "sma", "params": {"n": 200}}])}


def _path(store):
    return store.db_dir / "chart_indicators.json"


def load(store) -> dict:
    """The stored choice; the start choice (SMA 50 and 200) when there is none or it can't be read."""
    p = _path(store)
    if not p.is_file():
        return _default()
    try:
        data = json.loads(read_text(p))
        return {"on": bool(data["on"]), "items": normalize([x for x in data["items"] if x.get("id") in BY_ID])}
    except (ValueError, KeyError, TypeError, AttributeError):
        return _default()


def save(store, on: bool, items: list[dict]) -> dict:
    data = {"on": bool(on), "items": normalize(items)}
    with locked(_path(store)):
        write_atomic(_path(store), json.dumps(data, indent=1))
    return data
