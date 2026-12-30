"""Indicator library.

Every indicator is a plain function over numpy arrays (see `_core` for the
conventions: causal, NaN warmup). `CATALOGUE` describes each one for the
strategy layer: inputs, default params, outputs and the warmup bar count, which
Validate uses to derive a strategy's warmup from its largest lookback.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from functools import cached_property
from typing import Callable

from stm.indicators import levels, momentum, statistical, trend, volatility, volume
from stm.indicators._core import ema, highest, linreg, lowest, rma, sma, wma


@dataclass(frozen=True)
class IndicatorInfo:
    name: str
    func: Callable
    category: str
    inputs: tuple[str, ...]
    outputs: tuple[str, ...] = ("value",)
    warmup: Callable[..., int] = field(default=lambda **p: 0)
    description: str = ""

    @cached_property                      # inspect.signature is slow and bind() runs on every indicator call
    def params(self) -> dict[str, object]:
        """Parameter defaults taken from the function signature (after the inputs)."""
        sig = inspect.signature(self.func)
        out = {}
        for i, (k, p) in enumerate(sig.parameters.items()):
            if i < len(self.inputs):
                continue
            out[k] = None if p.default is inspect.Parameter.empty else p.default
        return out

    def warmup_bars(self, **params) -> int:
        merged = {**self.params, **params}
        return int(self.warmup(**merged))

    def __call__(self, *args, **kwargs):
        return self.func(*args, **kwargs)

    def bind(self, args, kwargs, *, session=None, periods_per_year=None, what=ValueError) -> dict:
        """Map positional args onto the parameter names, then inject the context's
        `session` / `periods_per_year` when the function accepts them and the caller gave none."""
        params = list(self.params)
        kw = {}
        for i, a in enumerate(args):
            if i >= len(params):
                raise what(f"{self.name}() takes at most {len(params)} parameters")
            kw[params[i]] = a
        kw.update(kwargs)
        for name, val in (("session", session), ("periods_per_year", periods_per_year)):
            if name in params and name not in kw and val is not None:
                kw[name] = val
        return kw




C, HL, HLC, HLCV, CV = ("close",), ("high", "low"), ("high", "low", "close"), \
    ("high", "low", "close", "volume"), ("close", "volume")
OHLC = ("open", "high", "low", "close")

_ENTRIES = [
    # trend
    IndicatorInfo("sma", sma, "trend", ("x",), warmup=lambda n, **_: n - 1, description="Simple moving average"),
    IndicatorInfo("ema", ema, "trend", ("x",), warmup=lambda n, **_: n - 1, description="Exponential MA (SMA seed)"),
    IndicatorInfo("wma", wma, "trend", ("x",), warmup=lambda n, **_: n - 1, description="Linearly weighted MA"),
    IndicatorInfo("hma", trend.hma, "trend", ("x",),
                  warmup=lambda n, **_: n - 1 + max(1, int(n ** 0.5)) - 1, description="Hull MA"),
    IndicatorInfo("kama", trend.kama, "trend", ("x",), warmup=lambda n, **_: n - 1, description="Kaufman adaptive MA"),
    IndicatorInfo("ma", trend.ma, "trend", ("x",),
                  warmup=lambda n, kind, **_: n - 1 + (max(1, int(n ** 0.5)) - 1 if kind == "hma" else 0),
                  description="Moving average by type: sma, ema, wma, hma, kama"),
    IndicatorInfo("rma", rma, "trend", ("x",), warmup=lambda n, **_: n - 1, description="Wilder MA"),
    IndicatorInfo("macd", trend.macd, "trend", C, ("macd", "signal", "hist"),
                  warmup=lambda slow, signal, **_: slow + signal - 2, description="MACD"),
    IndicatorInfo("adx", trend.adx, "trend", HLC, ("adx", "plus_di", "minus_di"),
                  warmup=lambda n, **_: 2 * n - 1, description="ADX with +DI / -DI (Wilder)"),
    IndicatorInfo("psar", trend.psar, "trend", HLC, ("sar", "trend"), warmup=lambda **_: 1,
                  description="Parabolic SAR"),
    IndicatorInfo("supertrend", trend.supertrend, "trend", HLC, ("line", "direction"),
                  warmup=lambda n, **_: n - 1, description="Supertrend (ATR bands)"),
    IndicatorInfo("ichimoku", trend.ichimoku, "trend", HL, ("tenkan", "kijun", "span_a", "span_b"),
                  warmup=lambda span_b_len, displacement, **_: span_b_len - 1 + displacement - 1,
                  description="Ichimoku (no Chikou span)"),
    IndicatorInfo("aroon", trend.aroon, "trend", HL, ("up", "down", "osc"), warmup=lambda n, **_: n,
                  description="Aroon up / down / oscillator"),
    IndicatorInfo("linreg_slope", trend.linreg_slope, "trend", ("x",), warmup=lambda n, **_: n - 1,
                  description="Rolling linear-regression slope per bar"),
    # momentum
    IndicatorInfo("rsi", momentum.rsi, "momentum", ("x",), warmup=lambda n, **_: n, description="Wilder RSI"),
    IndicatorInfo("stochastic", momentum.stochastic, "momentum", HLC, ("k", "d"),
                  warmup=lambda k, smooth_k, d, **_: k + smooth_k + d - 3, description="Slow stochastic"),
    IndicatorInfo("stoch_rsi", momentum.stoch_rsi, "momentum", C, ("k", "d"),
                  warmup=lambda rsi_n, stoch_n, k, d, **_: rsi_n + stoch_n + k + d - 3, description="Stochastic RSI"),
    IndicatorInfo("williams_r", momentum.williams_r, "momentum", HLC, warmup=lambda n, **_: n - 1,
                  description="Williams %R"),
    IndicatorInfo("cci", momentum.cci, "momentum", HLC, warmup=lambda n, **_: n - 1, description="Commodity channel index"),
    IndicatorInfo("roc", momentum.roc, "momentum", ("x",), warmup=lambda n, **_: n, description="Rate of change %"),
    IndicatorInfo("momentum", momentum.momentum, "momentum", ("x",), warmup=lambda n, **_: n,
                  description="Price change over n bars"),
    IndicatorInfo("tsi", momentum.tsi, "momentum", C, ("tsi", "signal"),
                  warmup=lambda long, short, signal, **_: long + short + signal - 2, description="True strength index"),
    IndicatorInfo("mfi", momentum.mfi, "momentum", HLCV, warmup=lambda n, **_: n, description="Money flow index"),
    IndicatorInfo("connors_rsi", momentum.connors_rsi, "momentum", C,
                  warmup=lambda rsi_n, streak_n, rank_n, **_: max(rsi_n, streak_n + 1, rank_n + 1),
                  description="Connors RSI"),
    IndicatorInfo("ibs", momentum.ibs, "momentum", HLC, warmup=lambda **_: 0, description="Internal bar strength"),
    IndicatorInfo("streak", momentum.streak, "momentum", ("x",), warmup=lambda **_: 1,
                  description="Consecutive up / down closes"),
    # volatility
    IndicatorInfo("true_range", volatility.true_range, "volatility", HLC, warmup=lambda **_: 0, description="True range"),
    IndicatorInfo("atr", volatility.atr, "volatility", HLC, warmup=lambda n, **_: n - 1, description="Average true range"),
    IndicatorInfo("bollinger", volatility.bollinger, "volatility", ("x",),
                  ("mid", "upper", "lower", "bandwidth", "percent_b"), warmup=lambda n, **_: n - 1,
                  description="Bollinger bands"),
    IndicatorInfo("keltner", volatility.keltner, "volatility", HLC, ("mid", "upper", "lower"),
                  warmup=lambda n, atr_n, **_: max(n, atr_n) - 1, description="Keltner channels"),
    IndicatorInfo("donchian", volatility.donchian, "volatility", HL, ("mid", "upper", "lower"),
                  warmup=lambda n, **_: n - 1, description="Donchian channel"),
    IndicatorInfo("ttm_squeeze", volatility.ttm_squeeze, "volatility", HLC, ("on", "momentum"),
                  warmup=lambda n, **_: 2 * n - 2, description="TTM squeeze"),
    IndicatorInfo("realized_vol", volatility.realized_vol, "volatility", C, warmup=lambda n, **_: n,
                  description="Annualised realised volatility"),
    IndicatorInfo("chandelier_exit", volatility.chandelier_exit, "volatility", HLC, ("long_stop", "short_stop"),
                  warmup=lambda n, **_: n - 1, description="Chandelier exit stops"),
    # volume
    IndicatorInfo("obv", volume.obv, "volume", CV, warmup=lambda **_: 0, description="On-balance volume"),
    IndicatorInfo("vwap", volume.vwap, "volume", HLCV, warmup=lambda **_: 0, description="Session VWAP"),
    IndicatorInfo("rolling_vwap", volume.rolling_vwap, "volume", HLCV, warmup=lambda n, **_: n - 1,
                  description="Rolling n-bar VWAP"),
    IndicatorInfo("ad_line", volume.ad_line, "volume", HLCV, warmup=lambda **_: 0, description="Accumulation / distribution"),
    IndicatorInfo("cmf", volume.cmf, "volume", HLCV, warmup=lambda n, **_: n - 1, description="Chaikin money flow"),
    # levels
    IndicatorInfo("highest", highest, "levels", ("x",), warmup=lambda n, **_: n - 1, description="Highest value over n bars"),
    IndicatorInfo("lowest", lowest, "levels", ("x",), warmup=lambda n, **_: n - 1, description="Lowest value over n bars"),
    IndicatorInfo("pivots", levels.pivots, "levels", HLC, ("p", "r1", "r2", "r3", "s1", "s2", "s3"),
                  warmup=lambda **_: 1, description="Pivot points (previous bar / session)"),
    IndicatorInfo("fibonacci", levels.fibonacci, "levels", HL, ("levels",), warmup=lambda n, **_: n - 1,
                  description="Fibonacci retracements of the n-bar range"),
    IndicatorInfo("pivot_high", levels.pivot_high, "levels", ("high",), warmup=lambda left, right, **_: left + right,
                  description="Confirmed pivot high"),
    IndicatorInfo("pivot_low", levels.pivot_low, "levels", ("low",), warmup=lambda left, right, **_: left + right,
                  description="Confirmed pivot low"),
    IndicatorInfo("swings", levels.swings, "levels", HLC, ("swing_high", "swing_low", "direction"),
                  warmup=lambda atr_n, **_: atr_n - 1, description="ATR zig-zag swing points"),
    # statistical
    IndicatorInfo("zscore", statistical.zscore, "statistical", ("x",), warmup=lambda n, **_: n - 1, description="Z-score"),
    IndicatorInfo("percent_rank", momentum.percent_rank, "statistical", ("x",), warmup=lambda n, **_: n,
                  description="Percent rank vs previous n values"),
    IndicatorInfo("hurst", statistical.hurst, "statistical", C, warmup=lambda n, **_: n - 1,
                  description="Rolling Hurst exponent"),
    IndicatorInfo("beta", statistical.beta, "statistical", ("asset_close", "market_close"),
                  warmup=lambda n, **_: n, description="Rolling beta vs market"),
    IndicatorInfo("correlation", statistical.correlation, "statistical", ("a_close", "b_close"),
                  warmup=lambda n, **_: n, description="Rolling return correlation"),
    IndicatorInfo("regression_momentum", statistical.regression_momentum, "statistical", C,
                  warmup=lambda n, **_: n - 1, description="Annualised exp. regression slope x R^2"),
]

def _e(name, func, category, inputs, description, warmup=lambda **_: 0, outputs=("value",)):
    return IndicatorInfo(name, func, category, inputs, outputs, warmup, description)


def _first(n, **_):               # warm-up of one window of n bars
    return n - 1


_ENTRIES += [
    _e("dema", trend.dema, "trend", ("x",), "Double EMA", lambda n, **_: 2 * n - 2),
    _e("tema", trend.tema, "trend", ("x",), "Triple EMA", lambda n, **_: 3 * n - 3),
    _e("lsma", trend.lsma, "trend", ("x",), "Least squares MA", _first),
    _e("alma", trend.alma, "trend", ("x",), "Arnaud Legoux MA", _first),
    _e("mcginley", trend.mcginley, "trend", ("x",), "McGinley dynamic", _first),
    _e("vwma", volume.vwma, "volume", CV, "Volume-weighted MA", _first),
    _e("alligator", trend.alligator, "trend", HL, "Williams Alligator",
       lambda jaw, jaw_shift, teeth, teeth_shift, lips, lips_shift, **_:
       max(jaw - 1 + jaw_shift, teeth - 1 + teeth_shift, lips - 1 + lips_shift), ("jaw", "teeth", "lips")),
    _e("vortex", trend.vortex, "trend", HLC, "Vortex", lambda n, **_: n, ("plus", "minus")),
    _e("trix", trend.trix, "trend", C, "TRIX", lambda n, **_: 3 * n - 2),
    _e("mass_index", trend.mass_index, "trend", HL, "Mass index", lambda n, **_: 15 + n),
    _e("dpo", trend.dpo, "trend", C, "Detrended price", lambda n, **_: n + n // 2),
    _e("awesome", momentum.awesome, "momentum", HL, "Awesome oscillator", lambda slow, **_: slow - 1),
    _e("accelerator", momentum.accelerator, "momentum", HL, "Accelerator oscillator",
       lambda slow, signal, **_: slow + signal - 2),
    _e("cmo", momentum.cmo, "momentum", ("x",), "Chande momentum", lambda n, **_: n),
    _e("ultimate", momentum.ultimate, "momentum", HLC, "Ultimate oscillator",
       lambda fast, mid, slow, **_: max(fast, mid, slow)),
    _e("ppo", momentum.ppo, "momentum", ("x",), "Price oscillator %",
       lambda slow, signal, **_: slow + signal - 2, ("ppo", "signal", "hist")),
    _e("coppock", momentum.coppock, "momentum", C, "Coppock curve", lambda long, short, n, **_: max(long, short) + n - 1),
    _e("kst", momentum.kst, "momentum", C, "Know sure thing",
       lambda r1, r2, r3, r4, s1, s2, s3, s4, signal, **_: max(r1 + s1, r2 + s2, r3 + s3, r4 + s4) + signal - 2,
       ("kst", "signal")),
    _e("fisher", momentum.fisher, "momentum", HL, "Fisher transform", lambda n, **_: n, ("fisher", "trigger")),
    _e("rvgi", momentum.rvgi, "momentum", OHLC, "Relative vigor index", lambda n, **_: n + 5, ("rvgi", "signal")),
    _e("smi", momentum.smi, "momentum", HLC, "Stochastic momentum", lambda k, d, e, **_: k + 2 * d - 3 + e - 1,
       ("smi", "signal")),
    _e("bop", momentum.bop, "momentum", OHLC, "Balance of power"),
    _e("elder_ray", momentum.elder_ray, "momentum", HLC, "Bull / bear power", _first, ("bull", "bear")),
    _e("envelope", volatility.envelope, "volatility", ("x",), "Envelope", _first, ("mid", "upper", "lower")),
    _e("chande_kroll", volatility.chande_kroll, "volatility", HLC, "Chande Kroll stop", lambda p, q, **_: p + q - 2,
       ("long_stop", "short_stop")),
    _e("volatility_stop", volatility.volatility_stop, "volatility", HLC, "Volatility stop", _first,
       ("line", "direction")),
    _e("stdev", volatility.stdev, "volatility", ("x",), "Standard deviation", _first),
    _e("choppiness", volatility.choppiness, "volatility", HLC, "Choppiness index", _first),
    _e("rel_volatility", volatility.rel_volatility, "volatility", C, "Relative volatility", lambda n, **_: n + 12),
    _e("chaikin_volatility", volatility.chaikin_volatility, "volatility", HL, "Chaikin volatility",
       lambda n, r, **_: n - 1 + r),
    _e("ulcer", volatility.ulcer, "volatility", C, "Ulcer index", lambda n, **_: 2 * n - 2),
    _e("volume", volume.volume_sma, "volume", ("volume",), "Volume with its SMA", outputs=("volume", "average")),
    _e("chaikin_osc", volume.chaikin_osc, "volume", HLCV, "Chaikin oscillator", lambda slow, **_: slow - 1),
    _e("pvt", volume.pvt, "volume", CV, "Price volume trend"),
    _e("force_index", volume.force_index, "volume", CV, "Force index", lambda n, **_: n),
    _e("eom", volume.eom, "volume", ("high", "low", "volume"), "Ease of movement", lambda n, **_: n),
    _e("klinger", volume.klinger, "volume", HLCV, "Klinger oscillator", lambda slow, signal, **_: slow + signal - 1,
       ("kvo", "signal")),
    _e("pvo", volume.pvo, "volume", ("volume",), "Volume oscillator %", lambda slow, signal, **_: slow + signal - 2,
       ("ppo", "signal", "hist")),
    _e("nvi", volume.nvi, "volume", CV, "Negative volume index", outputs=("line", "average")),
    _e("pvi", volume.pvi, "volume", CV, "Positive volume index", outputs=("line", "average")),
]

CATALOGUE: dict[str, IndicatorInfo] = {e.name: e for e in _ENTRIES}


def get(name: str) -> IndicatorInfo:
    try:
        return CATALOGUE[name]
    except KeyError:
        raise ValueError(f"unknown indicator {name!r}") from None


__all__ = ["CATALOGUE", "IndicatorInfo", "get", "linreg", "levels", "momentum",
           "statistical", "trend", "volatility", "volume"]
