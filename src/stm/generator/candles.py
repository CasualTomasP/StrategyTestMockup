"""Calendar, timeframes and price path -> OHLCV bars.

Per bar:  log return = (mu + ou - jump_comp - h * sigma^2 / 2) * tau
                       + sqrt(h) * sigma * sqrt((1 - g) * tau) * z
          + overnight gap (first bar of a session): sqrt(h) * sigma * sqrt(g / 252) * z_gap
          + jumps (Poisson, per day) + scheduled earnings gaps
h is the volatility multiplier (GARCH(1,1) or log-normal stochastic vol,
updated once per day, mean 1); ou is the Ornstein-Uhlenbeck pull toward a
slowly moving anchor (mean-reversion strength per regime). The jump
compensation keeps mu the arithmetic drift (zero drift = martingale prices).

Only h, the OU term and the anchor are sequential; they are updated in a
plain-float loop over days, everything else is vectorised. The intrabar path
is a Brownian bridge from open to close, so High >= max(O, C), Low <= min(O, C).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from pandas.tseries.holiday import (AbstractHolidayCalendar, GoodFriday, Holiday, USLaborDay, USMartinLutherKingJr,
                                    USMemorialDay, USPresidentsDay, USThanksgivingDay, nearest_workday, sunday_to_monday)
from pandas.tseries.offsets import CustomBusinessDay

from stm.generator.processes import brownian_bridge

TRADING_DAYS = 252
SESSION_MINUTES = 390          # 09:30 - 16:00

# timeframe -> (bar minutes, intrabar sub-steps)
TIMEFRAMES: dict[str, tuple[int, int]] = {
    "1Day": (390, 32),
    "1Hour": (60, 16),
    "15Min": (15, 8),
    "5Min": (5, 6),
    "1Min": (1, 4),
}

# Volume model, refitted 2026-12-21 (scripts/others/fit_intraday_curves.py) on Alpaca SIP 1Min data of 20 US large caps (2023-26, 14,330 sessions).
# Intraday share curve per session minute: decay from the open, ramp into the close, auction prints at both ends.
_MIN = np.arange(SESSION_MINUTES, dtype=float)
VOLUME_CURVE = 0.6438 + 1.72 * np.exp(-_MIN / 51.92) + 2.643 * np.exp(-(SESSION_MINUTES - 1 - _MIN) / 12.43)
VOLUME_CURVE[0] += 9.419
VOLUME_CURVE[-1] += 9.131
VOLUME_CURVE /= VOLUME_CURVE.mean()
# Intraday volatility (variance) curve of a US session, mean 1, fitted by the same script (squared mean |log(C/O)| of the
# minute / the day's sd, in log-spaced minute bins) and refined through the generator (`--refine`: the bounce and intraday_sv noise
# flatten the ratios): open burst (first minute 25x, minute 30 3x), midday lull 0.4x, the close (the last 10 minutes 1.7x) as
# knots (session minute, variance). Not the volume curve: that one has auction prints at both ends.
VOL_KNOTS = ((0, 34.0), (1, 24.0), (2, 19.5), (3, 15.5), (4.5, 12.5), (7, 9.0), (10.5, 6.8), (15, 5.2),
             (21, 3.585), (29.5, 3.051), (42, 2.264), (59.5, 1.626), (84.5, 1.175), (119.5, 0.777), (169.5, 0.519),
             (239.5, 0.424), (309.5, 0.437), (354.5, 0.5), (374.5, 0.62), (382, 1.55), (387, 1.55))
# 2026-12-21 (fit loop 1): the open (first 15 min) x1.35 and the close x0.88 of the refined knots: with intraday_sv fitted to the
# deseasonalised bar |r| autocorrelation, the raw 1Min / 15Min one only matches real with this steeper curve (open30/midday stays in band).
VOL_CURVE = np.interp(_MIN, [k[0] for k in VOL_KNOTS], [k[1] for k in VOL_KNOTS])
VOL_CURVE /= VOL_CURVE.mean()
REV_DECAY = 0.3                                # daily decay of the short-term over-reaction (fast: daily lag-1 reversal, weekly autocorrelation about 0; broad-set fit)
# bar level: (log-volume slope on |bar return| / sd, residual sd, residual lag-1 autocorrelation within the day)
VOLUME_BAR = {"1Hour": (0.13, 0.45, 0.8), "15Min": (0.16, 0.31, 0.45),
              "5Min": (0.175, 0.37, 0.33), "1Min": (0.25, 0.49, 0.30)}
VOLUME_DAY_SLOPE = 0.215                      # daily log-volume per unit |day return| / sd
VOLUME_VOL_ELASTICITY = 0.38                  # log-volume per log of the day's volatility (vs the path median)
VOLUME_PANIC = 0.05                           # extra log-volume per sigma of a fall beyond 2 sigma
VOLUME_DAY_NOISE = ((0.7, 0.25), (0.99, 0.25))  # day-level AR(1) (phi, sd): fast and slow (tuned to real)
VOLUME_OPEN_SD = 0.5                         # sd of the day's log swing of the opening surge (all symbols share the day's draw)
TRADE_SIZE = 48.0                             # median shares per trade

# forex: 24 h session in market time (New York local + 7 h: 00:00 = the 17:00 rollover), activity by UTC hour
# (Asia ramp, London open 07-08, New York / overlap 12-16, trough 21-23; knowledge 6)
FX_MINUTES = 1440
FX_MAJORS = ("EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD")
FX_START = {"EURUSD": 1.08, "GBPUSD": 1.27, "USDJPY": 150.0, "USDCHF": 0.88, "AUDUSD": 0.66, "USDCAD": 1.36,
            "NZDUSD": 0.61}


def fx_tick(sym: str) -> float:
    """Half a pipette: mid prices of bid / ask on the pipette grid sit on this grid."""
    return 0.0005 if sym.endswith("JPY") else 0.000005


def _fx_curve() -> np.ndarray:
    u = (np.arange(FX_MINUTES) / 60.0 - 2.0) % 24.0          # UTC hour (winter time) of each market minute
    g = lambda c, w: np.exp(-0.5 * (((u - c + 12.0) % 24.0 - 12.0) / w) ** 2)
    c = 0.2 + 0.35 * g(3.0, 2.5) + 0.9 * g(8.0, 1.5) + 1.3 * g(14.5, 2.0)
    return c / c.mean()


FX_CURVE = _fx_curve()

BAR_COLUMNS =("timestamp", "open", "high", "low", "close", "volume", "trade_count", "vwap")


@dataclass(frozen=True)
class Session:
    timeframe: str
    offsets: np.ndarray     # minutes after the session open for each bar start
    durations: np.ndarray   # minutes in each bar
    substeps: int
    minutes: int = SESSION_MINUTES    # session length
    open_min: int = 570               # session open, minutes after market midnight (fx: 0)
    curve: np.ndarray | None = None   # intraday activity share per session minute (None: the US curve)
    volume_curve: np.ndarray | None = None   # forex tick volume per session minute, where it differs from `curve`
    us_curve: tuple = ()              # stocks: 13 half-hour factors on the variance curve VOL_CURVE

    @property
    def bars_per_day(self) -> int:
        return len(self.offsets)


def _half_hours(curve: tuple) -> np.ndarray:
    """48 half-hour values -> one per market minute, mean 1."""
    out = np.interp(np.arange(FX_MINUTES), np.arange(48) * 30 + 15, curve, period=FX_MINUTES)
    return out / out.mean()


def session_layout(timeframe: str, session: str = "us", curve: tuple = (), volume_curve: tuple = (), us_curve: tuple = ()) -> Session:
    if timeframe not in TIMEFRAMES:
        raise ValueError(f"unknown timeframe {timeframe!r}; use one of {', '.join(TIMEFRAMES)}")
    minutes, substeps = TIMEFRAMES[timeframe]
    if session == "fx":
        if timeframe == "1Day":
            raise ValueError("forex markets are intraday only (1Hour, 15Min, 5Min or 1Min)")
        offsets = np.arange(0, FX_MINUTES, minutes)
        per_min = _half_hours(curve) if curve else FX_CURVE      # fitted half-hour activity (scripts/others/fit_fx.py)
        return Session(timeframe, offsets.astype(int), np.minimum(minutes, FX_MINUTES - offsets).astype(int), substeps,
                       FX_MINUTES, 0, per_min, _half_hours(volume_curve) if volume_curve else None)
    offsets = np.arange(0, SESSION_MINUTES, minutes)
    durations = np.minimum(minutes, SESSION_MINUTES - offsets)
    return Session(timeframe, offsets.astype(int), durations.astype(int), substeps, us_curve=us_curve)


class _NYSE(AbstractHolidayCalendar):
    """Full-day NYSE closures (early closes are not modelled: bars per day are fixed)."""
    rules = [Holiday("New Year", month=1, day=1, observance=sunday_to_monday), USMartinLutherKingJr,
             USPresidentsDay, GoodFriday, USMemorialDay,
             Holiday("Juneteenth", month=6, day=19, start_date="2022-01-01", observance=nearest_workday),
             Holiday("Independence Day", month=7, day=4, observance=nearest_workday), USLaborDay,
             USThanksgivingDay, Holiday("Christmas", month=12, day=25, observance=nearest_workday)]


def vol_curve(session: Session) -> np.ndarray:
    """Variance share per session minute (mean 1): the forex activity curve, else the stock U-shape."""
    if session.curve is not None:
        return session.curve
    if not session.us_curve:
        return VOL_CURVE
    out = VOL_CURVE * np.repeat(session.us_curve, SESSION_MINUTES // len(session.us_curve))
    return out / out.mean()


def bar_var_weights(session: Session) -> np.ndarray:
    """Variance multiplier of each bar of a session (mean over the session 1: the daily variance is unchanged)."""
    return np.add.reduceat(vol_curve(session), session.offsets) / session.durations


def substep_weights(session: Session) -> np.ndarray:
    """(bars per day, substeps): share of each bar's variance in each bridge step, rows sum to 1."""
    c = np.concatenate(([0.0], np.cumsum(vol_curve(session))))
    k = session.substeps
    pos = session.offsets[:, None] + session.durations[:, None] * np.arange(k + 1)[None, :] / k
    w = np.diff(np.interp(pos, np.arange(len(c)), c), axis=1)
    return w / w.sum(axis=1, keepdims=True)


def trading_days(start, n_days: int, holidays: bool = False) -> pd.DatetimeIndex:
    """Weekdays from `start` (rolled forward to a weekday); with `holidays` also without NYSE closures."""
    if holidays:
        return pd.date_range(start=pd.Timestamp(start), periods=n_days, freq=CustomBusinessDay(calendar=_NYSE()))
    return pd.bdate_range(start=pd.Timestamp(start), periods=n_days)


def timestamps(days: pd.DatetimeIndex, session: Session) -> pd.DatetimeIndex:
    if session.timeframe == "1Day":
        return pd.DatetimeIndex(days.normalize())
    base = np.repeat(days.normalize().values, session.bars_per_day)
    offs = np.tile(session.offsets, len(days)).astype("timedelta64[m]")
    return pd.DatetimeIndex(base + np.timedelta64(pd.Timedelta(minutes=session.open_min)) + offs)


@dataclass(frozen=True)
class PathParams:
    start_price: float
    drift_mult: float = 1.0
    vol_mult: float = 1.0
    base_volume: float = 1_000_000.0
    tick: float = 0.01
    earnings_offset: int | None = None   # day offset of the first earnings gap (None = no earnings)
    alpha: float = 0.0                   # own additive annual drift
    reversal: float = 0.0                # short-term reversal strength k (idiosyncratic over-reaction fades over days)
    bounce_bps: float = 0.0              # 1Min bid-ask bounce (bp of price)
    range_noise: float = 0.0             # sd of the day-level log noise on the bar range (H / L)
    own_alpha: float = 0.0               # GARCH alpha of the own volatility state (0 = the preset's; persistence kept)


@dataclass
class RegimeArrays:
    """Per-bar process parameters (after regime lookup and script overrides)."""
    mu: np.ndarray
    sigma: np.ndarray
    jump_intensity: np.ndarray
    jump_mean: np.ndarray
    jump_sd: np.ndarray
    mr: np.ndarray


@dataclass
class PathResult:
    log_close: np.ndarray
    gap: np.ndarray            # per bar (non-zero on session opens)
    ret: np.ndarray            # intraday part per bar
    intraday_sd: np.ndarray    # per bar, after the vol multiplier
    vol_mult: np.ndarray       # h per day
    jumps: np.ndarray          # log jump per day (systematic + own)


def simulate_path(ra: RegimeArrays, params: PathParams, process, session: Session,
                  z_bar: np.ndarray, z_gap: np.ndarray, rng: np.random.Generator,
                  market_jumps: np.ndarray | None = None, beta: float = 0.0,
                  market_h: np.ndarray | None = None, market_h_weight: float = 0.0,
                  extra_gap: np.ndarray | None = None, own: tuple | None = None,
                  gap_days: np.ndarray | None = None, sv_x: np.ndarray | None = None) -> PathResult:
    """Price path of one symbol from unit-variance shocks z_bar / z_gap (already
    combined with the factor model by the caller). `own` = the idiosyncratic parts (w_own * z_own_bar,
    w_own * z_own_gap) for the short-term reversal; `gap_days` = per day 1 where the weekend-gap variance is added;
    `sv_x` = per bar log variance factor of the intraday volatility clustering (see `intraday_sv_x`)."""
    n = len(ra.mu)
    bpd = session.bars_per_day
    if n == 0 or n % bpd:
        raise ValueError("bar count must be a whole, non-zero number of sessions")
    nd = n // bpd
    gap_fit = (process.candle_fit.get(session.timeframe) or {}).get("gap", 1.0)
    g = min(process.gap_share * gap_fit, 0.9)
    mu = ra.mu * params.drift_mult + params.alpha
    sigma = ra.sigma * params.vol_mult
    tau = np.tile(session.durations, nd).astype(float) / session.minutes / TRADING_DAYS

    # jumps: Poisson count per day from the regime at the session open
    first = np.arange(nd) * bpd
    lam_d = ra.jump_intensity[first] if process.jumps else np.zeros(nd)
    counts = rng.poisson(lam_d / TRADING_DAYS)
    jsize = counts * ra.jump_mean[first] + np.sqrt(counts) * ra.jump_sd[first] * rng.standard_normal(nd)
    jumps = np.where(counts > 0, jsize, 0.0)
    if market_jumps is not None and beta:
        jumps = jumps + beta * market_jumps
    jump_bar = first + rng.integers(0, bpd, nd)
    # compensation so jumps don't change the arithmetic drift
    comp = (ra.jump_intensity * (np.exp(ra.jump_mean + 0.5 * ra.jump_sd ** 2) - 1.0)) if process.jumps \
        else np.zeros(n)

    # earnings gaps (scheduled, idiosyncratic)
    earn = np.zeros(nd)
    if process.earnings and params.earnings_offset is not None:
        days = np.arange(nd)
        hit = (days >= params.earnings_offset) & ((days - params.earnings_offset) % process.earnings_every == 0)
        hit[0] = False
        earn[hit] = process.earnings_sd * rng.standard_normal(int(hit.sum()))

    # vectorised components
    c1 = (mu - comp) * tau
    c2 = 0.5 * sigma ** 2 * (1.0 - g) * tau          # convexity of the intraday part
    sd_bar = sigma * np.sqrt((1.0 - g) * tau)
    if process.intraday_vol_curve:                   # redistribute the variance within the day, not its total
        wv = np.tile(bar_var_weights(session), nd)
        if sv_x is not None:                         # clustering moves variance between the bars of a day, not out of it
            wm = wv * np.exp(sv_x)
            tw = (tau * wv).reshape(nd, bpd).sum(1)
            wv = wm * np.repeat(tw / (tau * wm).reshape(nd, bpd).sum(1), bpd)
        c2 = c2 * wv
        sd_bar = sd_bar * np.sqrt(wv)
    c3 = sd_bar * z_bar
    if gap_days is None:
        sd_gap = sigma[first] * math.sqrt(g / TRADING_DAYS)
    else:
        sd_gap = sigma[first] * np.sqrt((g + process.weekend_gap * gap_fit * gap_days) / TRADING_DAYS)
    G = sd_gap * z_gap[first]
    G[0] = 0.0
    S1 = c1.reshape(nd, bpd).sum(1)
    S2 = c2.reshape(nd, bpd).sum(1)
    S3 = c3.reshape(nd, bpd).sum(1)
    T = tau.reshape(nd, bpd).sum(1)
    gap_var = np.where(np.arange(nd) > 0, sd_gap ** 2, 0.0)
    sd_day = np.sqrt((sd_bar ** 2).reshape(nd, bpd).sum(1) + gap_var)
    Z = np.divide(S3 + G, sd_day, out=np.zeros(nd), where=sd_day > 0)
    G2 = (0.5 * sd_gap ** 2) * (np.arange(nd) > 0)   # convexity of the gap term
    mr_d = ra.mr[first]
    J = jumps
    E = earn if extra_gap is None else earn + extra_gap
    k_rev = params.reversal if own is not None else 0.0
    if k_rev:
        s_own = (sd_bar * own[0]).reshape(nd, bpd).sum(1) + sd_gap * own[1][first] * (np.arange(nd) > 0)
        Zown = np.divide(s_own, sd_day, out=np.zeros(nd), where=sd_day > 0).tolist()
        sdl = sd_day.tolist()
        x_rev = 0.0

    # sequential day loop (plain floats)
    h_d = np.empty(nd)
    ou_d = np.empty(nd)
    model = process.vol_model
    a, b = process.garch_alpha, process.garch_beta
    if params.own_alpha:
        a, b = params.own_alpha, a + b - params.own_alpha
    omega = 1.0 - a - b
    phi, eta = process.sv_phi, process.sv_eta
    lmean = -0.5 * eta ** 2 / (1.0 - phi ** 2) if model == "sv" else 0.0
    loggvar = lmean
    h = 1.0
    lp = math.log(params.start_price)
    anchor = lp
    k_anchor = 1.0 - math.exp(-math.log(2.0) / max(process.anchor_halflife, 1e-6))
    S1l, S2l, S3l, Gl, G2l, Tl, Zl, Jl, El, MRl = (x.tolist() for x in (S1, S2, S3, G, G2, T, Z, J, E, mr_d))
    mh = market_h.tolist() if market_h is not None and market_h_weight > 0 else None
    wm = market_h_weight
    h_own = 1.0
    for d in range(nd):
        # volatility regimes are largely market-wide: blend the market's state with the own one
        h = wm * mh[d] + (1.0 - wm) * h_own if mh is not None else h_own
        ou = -MRl[d] * (lp - anchor) if MRl[d] > 0 else 0.0
        sh = math.sqrt(h)
        day = S1l[d] + ou * Tl[d] - h * (S2l[d] + G2l[d]) + sh * (S3l[d] + Gl[d]) + Jl[d] + El[d]
        h_d[d] = h
        if k_rev:        # yesterday's over-reaction fades: spread over the day like the OU pull
            day -= k_rev * x_rev
            ou_d[d] = ou - k_rev * x_rev / Tl[d]
            x_rev = REV_DECAY * x_rev + sh * sdl[d] * Zown[d]
        else:
            ou_d[d] = ou
        lp += day
        anchor += (lp - anchor) * k_anchor
        z = Zl[d]
        if model == "garch":
            h_own = omega + a * h_own * z * z + b * h_own
        elif model == "sv":
            loggvar = lmean + phi * (loggvar - lmean) + eta * rng.standard_normal()
            h_own = math.exp(loggvar)
        h_own = min(max(h_own, 0.05), 25.0)

    hb = np.repeat(h_d, bpd)
    oub = np.repeat(ou_d, bpd)
    ret = c1 + oub * tau - hb * c2 + np.sqrt(hb) * c3
    np.add.at(ret, jump_bar, J)
    gap = np.zeros(n)
    gap[first] = np.sqrt(h_d) * G - h_d * G2 + E
    log_close = math.log(params.start_price) + np.cumsum(gap + ret)
    return PathResult(log_close, gap, ret, np.sqrt(hb) * sd_bar, h_d, J)


def build_bars(path: PathResult, params: PathParams, session: Session, rng: np.random.Generator,
               points_out: dict | None = None, process=None, open_z: np.ndarray | None = None,
               common: tuple | None = None) -> dict[str, np.ndarray]:
    """OHLCV + VWAP + trade count from a simulated path. `points_out` (optional) receives the tick-rounded
    bridge points (n bars x substeps) for the intrabar sub-bar table; it draws no random numbers."""
    n = len(path.ret)
    bpd = session.bars_per_day
    log_p0 = math.log(params.start_price)
    log_close = path.log_close
    end = path.ret
    if params.bounce_bps and session.timeframe == "1Min":
        # printed close = efficient close +- bounce; the next bar opens at the printed close (the efficient path is unchanged)
        log_close = log_close + params.bounce_bps * 1e-4 * (2.0 * rng.integers(0, 2, n) - 1.0)
    log_open = np.concatenate(([log_p0], log_close[:-1])) + path.gap
    if log_close is not path.log_close:
        end = log_close - log_open
    sig = np.maximum(path.intraday_sd, 1e-12)
    fit = (process.candle_fit.get(session.timeframe) or {}) if process is not None else {}
    s_n = fit.get("range_sd", params.range_noise)
    if s_n:   # day-level noise on the range only (mean-one variance multiplier)
        sig = sig * np.repeat(np.exp(0.5 * (s_n * rng.standard_normal(n // bpd) - 0.5 * s_n * s_n)), bpd)
    if fit:      # fitted wick size and its bar-to-bar spread
        w_sd = fit.get("wick_sd", 0.0)
        sig = sig * fit.get("wick", 1.0)
        if w_sd:
            sig = sig * np.exp(w_sd * rng.standard_normal(n) - 0.5 * w_sd * w_sd)
    wts = candles_weights(session, n // bpd) if process is not None and process.intraday_vol_curve else None
    # bridge from open to close; jumps are part of ret and may sit anywhere in the bar
    bridge = brownian_bridge(rng, end, sig, session.substeps, wts, common)
    lpath = log_open[:, None] + bridge
    log_high = np.maximum(log_open, lpath.max(axis=1))
    log_low = np.minimum(log_open, lpath.min(axis=1))
    if process is not None and process.range_fix:     # Broadie-Glasserman-Kou continuity correction of the discrete bridge
        step = 0.5826 * sig / math.sqrt(session.substeps)
        log_high, log_low = log_high + step, log_low - step
    vwap = np.exp(lpath).mean(axis=1)

    tick = params.tick
    if points_out is not None:
        points_out["pts"] = _round_tick(np.exp(lpath), tick)
    o = _round_tick(np.exp(log_open), tick)
    c = _round_tick(np.exp(log_close), tick)
    h = np.maximum(_round_tick(np.exp(log_high), tick), np.maximum(o, c))
    lo = np.minimum(_round_tick(np.exp(log_low), tick), np.minimum(o, c))
    vwap = np.clip(np.round(vwap, 4), lo, h)

    rel_range = np.log(np.maximum(log_high - log_low, 1e-6)) if fit else None
    volume = params.base_volume * _volume_factor(path, session, rng, open_z, fit, rel_range)
    volume = np.maximum(np.round(volume), 1).astype(np.int64)
    avg_trade = TRADE_SIZE * np.exp(rng.normal(0.0, 0.2, n))
    trade_count = np.maximum(np.round(volume / avg_trade), 1).astype(np.int64)
    return {"open": o, "high": h, "low": lo, "close": c,
            "volume": volume, "trade_count": trade_count, "vwap": vwap}


# knobs of `candle_fit` that may differ between seeds (`sd_<knob>` = spread around the fitted value) and their limits;
# append only: the order fixes which random number a knob gets
SEED_SPREAD = {"v_sd": (0.0, 1.2), "v_phi": (0.0, 0.97), "v_range": (-0.3, 2.0), "v_ret": (-0.2, 0.8),
               "v_day": (0.0, 2.5), "v_shape": (0.2, 1.6), "v_open": (0.1, 2.5), "v_close": (0.1, 2.5),
               "wick": (0.4, 2.0), "range_sd": (0.0, 1.4), "gap": (0.05, 2.5), "sv": (0.0, 2.0)}


def seed_fit(fit: dict, seed: int) -> dict:
    """This seed's candle and volume knobs: real periods differ in both. Own stream, so no other draw shifts."""
    z = np.random.default_rng([seed, 0x70]).standard_normal(len(SEED_SPREAD))
    out = dict(fit)
    for (k, (lo, hi)), x in zip(SEED_SPREAD.items(), z):
        if fit.get(f"sd_{k}"):
            out[k] = float(np.clip(fit.get(k, 1.0) + fit[f"sd_{k}"] * x, lo, hi))
    return out


def intraday_sv_x(rng: np.random.Generator, nd: int, session: Session, halflife: float, sd: float) -> np.ndarray:
    """Log variance factor of every bar: a stationary AR(1) per day (halflife in minutes, marginal sd `sd`)."""
    phi = math.exp(-math.log(2.0) * float(session.durations.max()) / halflife)
    return _ar1(rng, nd, session.bars_per_day, phi, sd).ravel()


def candles_weights(session: Session, nd: int) -> np.ndarray:
    return np.tile(substep_weights(session), (nd, 1))


def _ar1(rng: np.random.Generator, rows: int, cols: int, phi: float, sd: float) -> np.ndarray:
    """Stationary AR(1) along axis 1 with marginal sd `sd`, mean -sd^2/2 (exp of it has mean 1)."""
    z = rng.normal(0.0, sd, (rows, cols))
    k = math.sqrt(1.0 - phi * phi)
    for j in range(1, cols):
        z[:, j] = phi * z[:, j - 1] + k * z[:, j]
    return z - 0.5 * sd * sd


def _log_mean_exp_abs(a: float) -> float:
    """log E[exp(a |z|)], z standard normal: keeps the activity term mean 1."""
    return a * a / 2.0 + math.log(1.0 + math.erf(a / math.sqrt(2.0)))


def _volume_factor(path: PathResult, session: Session, rng: np.random.Generator, open_z: np.ndarray | None = None,
                   fit: dict | None = None, rel_range: np.ndarray | None = None) -> np.ndarray:
    """Volume per bar as a multiple of the mean daily volume: intraday share x day level x bar level."""
    fit = fit or {}
    bpd = session.bars_per_day
    nd = len(path.ret) // bpd
    per_min = session.volume_curve if session.volume_curve is not None else session.curve
    share = np.tile(np.add.reduceat(VOLUME_CURVE if per_min is None else per_min, session.offsets) / session.minutes, nd)
    if fit and bpd > 1 and fit.get("v_shape", 1.0) != 1.0:       # flatter or steeper time-of-day profile, same daily total
        total = share.reshape(nd, bpd).sum(axis=1)
        share = share ** fit["v_shape"]
        share = share * np.repeat(total / share.reshape(nd, bpd).sum(axis=1), bpd)
    ends = (("v_open", session.offsets < 30), ("v_close", session.offsets + session.durations > session.minutes - 30))
    if bpd > 1 and any(fit.get(k, 1.0) != 1.0 for k, _ in ends):     # size of the first / last half hour, same daily total
        total = share.reshape(nd, bpd).sum(axis=1)
        for k, m in ends:
            share = share * np.tile(np.where(m, fit.get(k, 1.0), 1.0), nd)
        share = share * np.repeat(total / share.reshape(nd, bpd).sum(axis=1), bpd)
    sd = np.maximum(path.intraday_sd, 1e-12).reshape(nd, bpd)
    day_ret = (path.ret + path.gap).reshape(nd, bpd).sum(axis=1)
    sd_day = np.sqrt((sd ** 2).sum(axis=1))
    z = day_ret / sd_day
    z = z / (np.median(np.abs(z)) / 0.6745)       # robust sd 1 (the gap and jumps are not in sd)
    a = fit.get("v_ret", VOLUME_DAY_SLOPE) if bpd == 1 else VOLUME_DAY_SLOPE
    log_day = a * np.minimum(np.abs(z), 10.0) - _log_mean_exp_abs(a)
    log_day += VOLUME_VOL_ELASTICITY * np.log(sd_day / np.median(sd_day))   # busier (more volatile) markets trade more
    # panic selling: falls beyond 2 sigma draw extra volume (crash capitulation spikes)
    log_day += VOLUME_PANIC * np.clip(-z - 2.0, 0.0, 8.0)
    noise = VOLUME_DAY_NOISE
    if bpd == 1 and fit:
        noise = ((fit.get("v_phi", noise[0][0]), fit.get("v_sd", noise[0][1])), noise[1])
    if bpd > 1 and fit.get("v_day", 1.0) != 1.0:       # size of the day-level swings of intraday volume
        noise = tuple((phi, s * fit["v_day"]) for phi, s in noise)
    for phi, s in noise:
        log_day += _ar1(rng, 1, nd, phi, s)[0]
    log_v = np.repeat(log_day, bpd)
    if bpd > 1:
        a, s, phi = VOLUME_BAR[session.timeframe]
        a, s, phi = fit.get("v_ret", a), fit.get("v_sd", s), fit.get("v_phi", phi)
        xb = np.minimum(np.abs(path.ret.reshape(nd, bpd)) / sd, 10.0)
        log_v += (a * xb - _log_mean_exp_abs(a) + _ar1(rng, nd, bpd, phi, s)).ravel()
    if open_z is not None and bpd > 1:       # market-wide day-to-day swing of the opening surge (quad-witching vs quiet days)
        g = np.add.reduceat(np.exp(-_MIN / 51.92), session.offsets) / session.durations
        log_v += (VOLUME_OPEN_SD * open_z[:, None] * g - 0.5 * (VOLUME_OPEN_SD * g) ** 2).ravel()
    if rel_range is not None and fit.get("v_range"):      # volume goes with the bar's range, not only its return
        log_v += fit["v_range"] * (rel_range - rel_range.mean())
    return share * np.exp(log_v)


def _round_tick(x: np.ndarray, tick: float) -> np.ndarray:
    return np.maximum(np.round(np.round(x / tick) * tick, 10), tick)
