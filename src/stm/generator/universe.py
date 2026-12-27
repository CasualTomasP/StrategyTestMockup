"""Market = synthetic INDEX (market factor) + N symbols.

Generator v2:
- the market regime chain (Markov or scripted) drives the INDEX;
- each symbol follows the market regime except during deviation episodes,
  when it follows its own chain (so a stock and the market can disagree);
- shocks follow a factor model: z_i = rho_m * z_market + rho_s * z_sector
  + sqrt(1 - rho_m^2 - rho_s^2) * z_own, giving realistic correlations and
  betas; market jumps reach every symbol scaled by its beta;
- volatility clustering (GARCH / SV), jumps, OU mean reversion in Range and
  scheduled earnings gaps come from the preset's process settings.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd

from stm import __version__
from stm.generator import labels as mlabels
from stm.generator import candles, personality, regimes, scenarios, shocks
from stm.generator.processes import innovations

INDEX_SYMBOL = "INDEX"
MAX_SYMBOLS = 200
MAX_YEARS = 50
MAX_INTRADAY_YEARS = 1.0      # intraday bars (1Hour ... 1Min) only for markets of a year or less
ONE_SESSION_YEARS = 1.0 / candles.TRADING_DAYS     # `years` of a one-session (intraday) market
MAX_BARS_PER_SYMBOL = 2_000_000


@dataclass(frozen=True)
class MarketSpec:
    preset: str = "realistic"
    symbols: int = 10
    years: float = 10
    seed: int = 42
    timeframe: str = "1Day"
    start: str = "2015-01-02"
    options: dict = field(default_factory=dict)   # process overrides, e.g. {"vol_model": "sv", "jumps": False}
    script: tuple = ()                           # scripted segments (overrides the preset's script)
    shocks: tuple = ()                           # injected shock events (see generator/shocks.py)

    def __post_init__(self):
        object.__setattr__(self, "options", dict(self.options or {}))
        object.__setattr__(self, "script", tuple(dict(s) for s in (self.script or ())))
        object.__setattr__(self, "shocks", tuple(dict(s) for s in (self.shocks or ())))

    def scenario(self, store=None) -> scenarios.Scenario:
        return scenarios.get(self.preset, store)

    def validate(self, store=None) -> "MarketSpec":
        scen = self.scenario(store)
        scen.process.with_options(self.options)
        session = scen.process.with_options(self.options).session
        candles.session_layout(self.timeframe, session)
        top = len(candles.FX_MAJORS) if session == "fx" else MAX_SYMBOLS
        if not isinstance(self.symbols, int) or not 1 <= self.symbols <= top:
            raise ValueError(f"symbols must be an integer 1..{top}")
        if not 0 < float(self.years) <= MAX_YEARS:
            raise ValueError(f"years must be > 0 and <= {MAX_YEARS}")
        if self.timeframe != "1Day" and float(self.years) > MAX_INTRADAY_YEARS:
            raise ValueError(f"intraday timeframes ({self.timeframe}) are for markets of {MAX_INTRADAY_YEARS:g} year "
                             "or less; use 1Day for longer markets")
        if not isinstance(self.seed, int) or self.seed < 0:
            raise ValueError("seed must be a non-negative integer")
        try:
            pd.Timestamp(self.start)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"invalid start date {self.start!r}") from exc
        if self.n_days < (1 if self.timeframe != "1Day" else 2):
            raise ValueError("market must cover at least 2 trading days (intraday: one session)")
        n_bars = self.n_bars(session)
        if n_bars > MAX_BARS_PER_SYMBOL:
            raise ValueError(f"{n_bars:,} bars per symbol exceeds {MAX_BARS_PER_SYMBOL:,}; "
                             "use fewer years or a larger timeframe")
        if self.script:
            regimes.scripted_chain(list(self.script), 1, scen.regimes, scen.transitions,
                                   np.random.default_rng(0))
        shocks.validate_events(self.shocks, self.n_days, self.symbol_names(session))
        return self

    @property
    def n_days(self) -> int:
        return int(round(float(self.years) * candles.TRADING_DAYS))

    # session comes from the resolved scenario: the preset name alone does not know custom presets
    def n_bars(self, session: str) -> int:
        return self.n_days * candles.session_layout(self.timeframe, session).bars_per_day

    def symbol_names(self, session: str) -> list[str]:
        if session == "fx":
            return list(candles.FX_MAJORS[:self.symbols])
        width = max(2, len(str(self.symbols)))
        return [f"SYM{i:0{width}d}" for i in range(1, self.symbols + 1)]

    def market_id(self, store=None) -> str:
        """Deterministic id: same spec (and same preset content) -> same id and data."""
        canon = asdict(self)
        canon["years"] = float(self.years)
        canon["start"] = pd.Timestamp(self.start).strftime("%Y-%m-%d")
        canon["script"] = [dict(s) for s in self.script]
        canon["shocks"] = [dict(s) for s in self.shocks]
        canon["scenario"] = self.scenario(store).to_dict()
        canon["generator"] = 2
        blob = json.dumps(canon, sort_keys=True, default=str).encode()
        digest = hashlib.sha1(blob).hexdigest()[:6]
        years = f"{float(self.years):g}".replace(".", "p")
        return f"{self.preset}-{self.seed}-{self.symbols}s-{years}y-{self.timeframe}-{digest}"


@dataclass
class Market:
    id: str
    spec: MarketSpec
    bars: dict[str, pd.DataFrame]
    regimes: dict[str, pd.DataFrame]
    meta: dict = field(default_factory=dict)
    subbars: dict[str, pd.DataFrame] = field(default_factory=dict)   # symbol -> bar, k, open, high, low, close, volume
    ticks: dict[str, pd.DataFrame] = field(default_factory=dict)     # one-session synthetic: symbol -> ts, price, size
    quotes: dict[str, pd.DataFrame] = field(default_factory=dict)    # one-session: symbol -> ts, bid, ask (market time)
    hidden: dict[str, pd.DataFrame] = field(default_factory=dict)    # index_from_stocks: bars of the INDEX stocks not shown (not saved)

    @property
    def symbols(self) -> list[str]:
        return list(self.bars)


def _regime_arrays(labels: np.ndarray, overrides: dict[str, np.ndarray] | None,
                   scen: scenarios.Scenario, jump_scale: float = 1.0, bpd: int = 1) -> candles.RegimeArrays:
    k = len(regimes.REGIMES)
    tab = {f: np.zeros(k) for f in regimes.OVERRIDE_FIELDS}
    for name, rs in scen.regimes.items():
        i = regimes.REGIME_INDEX[name]
        for f in regimes.OVERRIDE_FIELDS:
            tab[f][i] = getattr(rs, f)
    arr = {f: tab[f][labels] for f in regimes.OVERRIDE_FIELDS}
    if overrides:
        for f, ov in overrides.items():
            m = ~np.isnan(ov)
            if m.any():
                arr[f] = arr[f].copy()
                arr[f][m] = ov[m]
    hl = scen.process.regime_vol_halflife
    if hl > 0:                  # decay only: a rise is immediate, a fall follows the EWMA
        arr["vol"] = np.maximum(arr["vol"], pd.Series(arr["vol"]).ewm(halflife=hl * bpd).mean().to_numpy())
    return candles.RegimeArrays(mu=arr["drift"], sigma=arr["vol"], jump_intensity=arr["jump_intensity"] * jump_scale,
                                jump_mean=arr["jump_mean"], jump_sd=arr["jump_sd"], mr=arr["mr_strength"])


def _clip_pts(frame: pd.DataFrame, pts: np.ndarray) -> np.ndarray:
    """Bridge points inside the stored bar (shocks and halts may have changed it); the last one is the close."""
    c = np.clip(pts, frame["low"].to_numpy(float)[:, None], frame["high"].to_numpy(float)[:, None])
    c[:, -1] = frame["close"].to_numpy(float)
    return c


def _capped_weights(cap: np.ndarray, max_w: float) -> np.ndarray:
    """Cap weights summing to 1, none above `max_w` (the excess goes to the others)."""
    w = cap / cap.sum()
    max_w = max(max_w, 1.0 / len(w))
    for _ in range(len(w)):
        over = w > max_w + 1e-12
        if not over.any():
            break
        free = w < max_w - 1e-12
        excess = float((w[over] - max_w).sum())
        w[over] = max_w
        w[free] += excess * w[free] / w[free].sum()
    return w


def _stock_class(mix: dict, seed: int, i: int, kind: list) -> tuple[str, float]:
    """(class, log size) of constituent `i`: its own stream, so the symbol count never moves another stock's draw."""
    rng = np.random.default_rng([seed, 0x51, i + 1])
    share = np.array(kind[1:], float)
    name = "LMS"[int(rng.choice(3, p=share / share.sum()))]
    return name, mix["classes"][name]["size"] + mix.get("size_sd", 0.0) * float(rng.standard_normal())


def _pair_draws(process, seed: int, n: int, dof: float | None) -> dict:
    """Forex: this seed's correlation matrix, pair volatilities and correlated unit shocks (bar and gap) of the 7 pairs."""
    rng = np.random.default_rng([seed, 0xC0])
    corr = np.array(process.pair_corr, float)
    k = len(corr)
    if process.corr_dof >= k:
        x = np.linalg.cholesky(corr) @ rng.standard_normal((k, int(process.corr_dof)))
        cov = x @ x.T
        d = np.sqrt(np.diag(cov))
        corr = cov / np.outer(d, d)
    common_sd, own_sd = process.pair_vol_sd or (0.0, 0.0)
    vol = np.array(process.pair_vol) * np.exp(common_sd * rng.standard_normal() + own_sd * rng.standard_normal(k))
    chol = np.linalg.cholesky(corr + 1e-9 * np.eye(k))
    val, vec = np.linalg.eigh(corr)
    load = np.clip(vec[:, -1] * math.sqrt(val[-1]), -0.99, 0.99)     # first principal component: the shared intrabar noise
    return {"corr": corr, "vol": vol, "load": load,
            "z_bar": chol @ innovations(rng, (k, n), dof), "z_gap": chol @ innovations(rng, (k, n), dof)}


def _subbar_table(frame: pd.DataFrame, pts: np.ndarray) -> pd.DataFrame:
    """Sub-bars of every bar from its bridge points: o = previous point (bar open first), c = point, h / l = the two,
    clipped into the stored bar (shocks may have changed it); volume split evenly."""
    n, k = pts.shape
    o_bar, h_bar, l_bar, v_bar = (frame[c].to_numpy(float) for c in ("open", "high", "low", "volume"))
    c = np.clip(pts, l_bar[:, None], h_bar[:, None])
    c[:, -1] = frame["close"].to_numpy(float)
    o = np.concatenate((o_bar[:, None], c[:, :-1]), axis=1)
    return pd.DataFrame({"bar": np.repeat(np.arange(n), k), "k": np.tile(np.arange(k), n),
                         "open": o.ravel(), "high": np.maximum(o, c).ravel(), "low": np.minimum(o, c).ravel(),
                         "close": c.ravel(), "volume": np.repeat(v_bar / k, k)})


def _daily_logret(close: np.ndarray, bpd: int) -> np.ndarray:
    c = close[bpd - 1::bpd] if bpd > 1 and len(close) > bpd else close
    return np.diff(np.log(c))


def generate(spec: MarketSpec, store=None, scenario: scenarios.Scenario | None = None,
             check=lambda: None) -> Market:
    """Generate a market. `scenario` overrides the preset lookup (used by calibration)."""
    from dataclasses import replace as _replace

    if scenario is None:
        spec.validate(store)
    scen = scenario or spec.scenario(store)
    process = scen.process.with_options(spec.options)
    fit = process.candle_fit.get(spec.timeframe)
    if fit and any(k.startswith("sd_") for k in fit):
        process = _replace(process, candle_fit={**process.candle_fit, spec.timeframe: candles.seed_fit(fit, spec.seed)})
    scen = _replace(scen, process=process)
    fx = process.session == "fx"
    us_curve = () if spec.timeframe == "1Day" else process.us_curve      # daily candles are fitted with the plain curve
    session = candles.session_layout(spec.timeframe, process.session, *((process.fx_curve, process.fx_volume_curve) if fx else ((), (), us_curve)))
    bpd = session.bars_per_day
    days = candles.trading_days(spec.start, spec.n_days, process.holidays and not fx)
    ts = candles.timestamps(days, session)
    n = spec.n_bars(process.session)
    nd = spec.n_days

    # streams: 0 market chain, 1 index, 2 sector factors, 3 personality + shocks, 4.. symbols (in order)
    seqs = np.random.SeedSequence(spec.seed).spawn(4 + spec.symbols)
    p_seq, shock_seq = seqs[3].spawn(2)
    draws = {}
    prng = np.random.default_rng(p_seq)
    if process.randomize > 0:
        scen, draws = personality.personalize(scen, prng, process.randomize)
        process = scen.process
    if process.index_drift:                 # per-seed equity premium: the preset's decade is not replayed
        draws["index_drift"] = float(prng.uniform(*process.index_drift))
        scen = personality.index_drift_shift(scen, draws["index_drift"])
    rev_scale = float(np.sqrt(prng.uniform())) if process.reversal[1] > 0 else 0.0   # some seeds have (almost) no reversal
    if rev_scale:
        draws["reversal_scale"] = rev_scale
    gap_days = None
    if process.weekend_gap > 0:
        gap_days = np.concatenate(([0.0], (np.diff(days.values).astype("timedelta64[D]").astype(int) > 1).astype(float)))
    script = list(spec.script or scen.script)
    events = shocks.validate_events(spec.shocks, nd, spec.symbol_names(process.session))
    shock_rng = np.random.default_rng(shock_seq)
    sv_x_m, sv_seqs = None, None
    sv = process.intraday_sv
    if sv:                                  # the bar size's own share of the clustering (fitted, 1 = as set)
        fit = process.candle_fit.get(spec.timeframe) or {}
        sv = (sv[0] * fit.get("sv_hl", 1.0), sv[1] * fit.get("sv", 1.0))
    if sv and bpd > 1:     # own streams (a root of their own): the other draws never shift
        sv_seqs = np.random.SeedSequence([spec.seed, 0x5F5]).spawn(1 + spec.symbols)
        sv_x_m = candles.intraday_sv_x(np.random.default_rng(sv_seqs[0]), nd, session, *sv)
    open_z = np.random.default_rng([spec.seed, 0x0FE]).standard_normal(nd) if sv_x_m is not None and not fx else None   # one draw per day, shared by all symbols

    chain_rng = np.random.default_rng(seqs[0])
    if script:
        m_labels, m_over = regimes.scripted_chain(script, n, scen.regimes, scen.transitions, chain_rng,
                                                  bars_per_day=bpd)
    else:
        m_labels = regimes.simulate_chain(n, scen.regimes, scen.transitions, chain_rng,
                                          start=scen.start, bars_per_day=bpd)
        m_over = None
    crash_i = regimes.REGIME_INDEX["crash"]
    first = np.arange(nd) * bpd
    crash_day = m_labels[first] == crash_i

    # market factor = INDEX (market-wide gap shocks are part of its path)
    m_gap, random_gaps = shocks.market_gaps(nd, process, events, shock_rng)
    irng = np.random.default_rng(seqs[1])
    z_m_bar = innovations(irng, n, process.dof)
    z_m_gap = innovations(irng, n, process.dof)
    m_ra = _regime_arrays(m_labels, m_over, scen, bpd=bpd)

    def gap_comp(rate, mean, sd, scale=1.0):
        # random shocks add risk, not expected return: compensate them in the drift (like jumps)
        if not process.shocks or rate <= 0:
            return 0.0
        return rate * (np.exp(scale * mean + 0.5 * (scale * sd) ** 2) - 1.0)

    m_ra.mu = m_ra.mu - gap_comp(process.gap_shock_rate, process.gap_shock_mean, process.gap_shock_sd)
    idx_params = candles.PathParams(start_price=1000.0, vol_mult=process.index_vol_mult, base_volume=50_000_000.0,
                                  tick=process.tick)
    idx_path = candles.simulate_path(m_ra, idx_params, process, session, z_m_bar, z_m_gap, irng, extra_gap=m_gap,
                                     gap_days=gap_days, sv_x=sv_x_m)
    mkt = shocks.market_conditions(nd, process, events, shock_rng, crash_day, idx_path.vol_mult)
    corr_bar = np.repeat(mkt["corr"], bpd)
    stressed_bar = ~np.isnan(corr_bar)

    stress_bar = None
    if process.corr_stress > 0 and process.factor_model:     # market vol state vs its median, per bar (no random numbers)
        state = m_ra.sigma[first] * np.sqrt(idx_path.vol_mult)
        stress_bar = np.repeat((state / np.median(state)) ** process.corr_stress, bpd)

    srng = np.random.default_rng(seqs[2])
    n_sec = max(1, process.sectors)
    z_s_bar = innovations(srng, (n_sec, n), process.dof)
    z_s_gap = innovations(srng, (n_sec, n), process.dof)

    bars: dict[str, pd.DataFrame] = {}
    regs: dict[str, pd.DataFrame] = {}
    sym_meta: dict[str, dict] = {}
    bars_per_year = candles.TRADING_DAYS * bpd
    cats = list(regimes.REGIMES)
    true_cats = list(mlabels.TRUE_REGIMES)
    columns = list(candles.BAR_COLUMNS) + ["liquidity"]
    subbars: dict[str, pd.DataFrame] = {}

    from_stocks = process.index_from_stocks > 0 and not fx
    pairs = _pair_draws(process, spec.seed, n, process.dof) if fx and process.pair_corr else None
    sub_z = None
    if from_stocks or pairs:                # shared noise inside the bar: the paths of one market move together
        sub_z = np.random.default_rng([spec.seed, 0x5B]).standard_normal((n, session.substeps))

    def build(path, params, rng, halt=None, liq_day=None, rho=0.0):
        pts_out: dict = {}
        common = (sub_z, rho) if sub_z is not None else None
        cols = candles.build_bars(path, params, session, rng, pts_out, process, open_z, common)
        liq_bar = np.repeat(liq_day if liq_day is not None else np.ones(nd), bpd)
        cols = shocks.apply_to_bars(cols, halt if halt is not None else np.zeros(n, dtype=bool), liq_bar)
        return pd.DataFrame({"timestamp": ts, **cols})[columns], pts_out["pts"]

    def finish(sym, frame, pts, params, labels, extra):
        bars[sym] = frame
        subbars[sym] = _subbar_table(frame, pts)
        close = frame["close"].to_numpy()
        # true regime = what the price did (docs/knowledge.md section 7); the hidden generator chain is kept as `state`
        lab, quality = mlabels.symbol_quality(frame, False, candles.TRADING_DAYS)
        regs[sym] = pd.DataFrame({"timestamp": ts, "regime": pd.Categorical(lab, categories=true_cats),
                                  "state": pd.Categorical.from_codes(labels, categories=cats)})
        sym_meta[sym] = {
            "params": {k: v for k, v in asdict(params).items()},
            **extra,
            "first_close": float(frame["close"].iloc[0]),
            "last_close": float(frame["close"].iloc[-1]),
            **quality,                  # realism is checked on daily closes (minute returns are dominated by gaps)
        }

    if not from_stocks:
        frame, pts = build(idx_path, idx_params, irng, liq_day=mkt["liquidity"])
        finish(INDEX_SYMBOL, frame, pts, idx_params, m_labels, {"role": "market factor"})

    # compensation for market jumps passed to symbols (keeps their arithmetic drift)
    def market_jump_comp(beta):
        if not process.jumps or beta == 0:
            return None
        lam = m_ra.jump_intensity
        return lam * (np.exp(beta * m_ra.jump_mean + 0.5 * (beta * m_ra.jump_sd) ** 2) - 1.0)

    total_halts = 0
    names = spec.symbol_names(process.session)
    n_all = max(len(names), process.index_from_stocks) if from_stocks else len(names)
    mix = process.stock_mix if not fx else {}
    if mix:
        kinds = mix["kinds"]
        kp = np.array([k[0] for k in kinds], float)
        kind_i = int(np.random.default_rng([spec.seed, 0x51]).choice(len(kinds), p=kp / kp.sum()))
        draws["stock_kind"] = ["giants", "normal", "weak"][kind_i] if len(kinds) == 3 else kind_i
    hidden_names = [f"_H{j:03d}" for j in range(n_all - len(names))]
    hidden_seqs = np.random.SeedSequence([spec.seed, 0x1DE]).spawn(len(hidden_names)) if hidden_names else []
    hidden_sv = np.random.SeedSequence([spec.seed, 0x5F5, 1]).spawn(len(hidden_names)) if hidden_names and sv_x_m is not None else []
    base_vol = None
    if pairs:                               # stationary regime volatility of the preset: a pair's level replaces it
        w = np.array([r.mean_len for r in scen.regimes.values()])
        base_vol = float(np.dot(w, [r.vol for r in scen.regimes.values()]) / w.sum())
    constituents = []                       # (start price, log size, frame, bridge points) for the INDEX
    hidden_bars: dict[str, pd.DataFrame] = {}
    for i, sym in enumerate(names + hidden_names):
        check()                              # cancel point: it may raise
        shown = i < len(names)
        rng = np.random.default_rng(seqs[4 + i] if shown else hidden_seqs[i - len(names)])
        start_price = float(np.round(np.exp(rng.uniform(*np.log(process.price_range))), 2))
        if fx:
            start_price = candles.FX_START[sym]
        drift_mult = float(rng.uniform(*process.drift_mult_range))
        vol_mult = float(rng.uniform(*process.vol_mult_range))
        if process.vol_log:                  # same draw, mapped onto the log scale
            lo_v, hi_v = process.vol_mult_range
            vol_mult = float(lo_v * (hi_v / lo_v) ** ((vol_mult - lo_v) / (hi_v - lo_v))) if hi_v > lo_v else lo_v
        base_volume = float(np.round(np.exp(rng.uniform(*np.log(process.volume_range))), -3))
        rho_m = float(rng.uniform(*process.market_corr))
        rho_s = float(rng.uniform(*process.sector_corr))
        sector = int(rng.integers(0, n_sec))
        earn_off = int(rng.integers(1, process.earnings_every))
        own_chain = regimes.simulate_chain(n, scen.regimes, scen.transitions, rng, bars_per_day=bpd)
        mask = regimes.deviation_mask(n, process.regime_deviation if len(scen.regimes) > 1 else 0.0,
                                      process.deviation_len, rng, bpd)
        if process.shocks:
            mask &= m_labels != crash_i            # in a market crash everything falls together
        labels = np.where(mask, own_chain, m_labels).astype(np.int8)
        over = None
        if m_over is not None:
            over = {f: np.where(mask, np.nan, v) for f, v in m_over.items()}
        z_own_bar = innovations(rng, n, process.dof)
        z_own_gap = innovations(rng, n, process.dof)
        if pairs:
            j = candles.FX_MAJORS.index(sym)
            z_bar, z_gap, beta_j, jump_scale = pairs["z_bar"][j], pairs["z_gap"][j], 0.0, 1.0
            own = (z_bar, z_gap)
            vol_mult = float(pairs["vol"][j] / base_vol)
            rho_m, rho_s = float(np.mean(np.abs(np.delete(pairs["corr"][j], j)))) ** 0.5, 0.0
        elif process.factor_model:
            rm = np.where(stressed_bar, corr_bar, rho_m) if stressed_bar.any() else rho_m
            if stress_bar is not None:
                rm = np.fmax(np.clip(rho_m * stress_bar, 0.0, 0.95), np.where(stressed_bar, corr_bar, 0.0))
            sgn = -1.0 if process.usd_factor and sym.startswith("USD") else 1.0
            rs = rho_s * np.sqrt(np.maximum(1.0 - np.square(rm), 0.0) / max(1.0 - rho_m ** 2, 1e-9))
            w_own = np.sqrt(np.maximum(1.0 - np.square(rm) - np.square(rs), 0.0))
            kb = kg = 1.0
            if process.own_gap_share > 0:      # the own part gaps less than the market part (the shares stay: total variance 1)
                kb = math.sqrt((1.0 - process.own_gap_share) / (1.0 - process.gap_share))
                kg = math.sqrt(process.own_gap_share / process.gap_share)
            z_bar = sgn * rm * z_m_bar + rs * z_s_bar[sector] + w_own * kb * z_own_bar
            z_gap = sgn * rm * z_m_gap + rs * z_s_gap[sector] + w_own * kg * z_own_gap
            own = (z_bar - sgn * rm * z_m_bar, z_gap - sgn * rm * z_m_gap)    # everything but the market factor
            beta_j = sgn * rho_m * vol_mult / process.index_vol_mult
            jump_scale = 1.0 - rho_m ** 2
        else:
            z_bar, z_gap, beta_j, jump_scale = z_own_bar, z_own_gap, 0.0, 1.0
            own = (z_own_bar, z_own_gap)
        ra = _regime_arrays(labels, over, scen, jump_scale, bpd)
        mcomp = market_jump_comp(beta_j)
        if mcomp is not None:
            ra.mu = ra.mu - mcomp / max(drift_mult, 1e-9)   # compensation survives the drift multiplier
        g_scale = beta_j if process.factor_model else 1.0
        shock_comp = (gap_comp(process.gap_shock_rate, process.gap_shock_mean, process.gap_shock_sd, g_scale)
                      + gap_comp(process.news_gap_rate, process.news_gap_mean, process.news_gap_sd))
        if shock_comp:
            ra.mu = ra.mu - shock_comp / max(drift_mult, 1e-9)
        sl = shocks.symbol_layer(sym, nd, bpd, process, events, rng)
        extra_gap = sl["gap"] + (beta_j if process.factor_model else 1.0) * m_gap
        alpha = float(rng.normal(0.0, process.alpha_sd)) if process.alpha_sd > 0 else 0.0
        k_rev = rev_scale * float(rng.uniform(*process.reversal)) if rev_scale else 0.0
        bounce = float(rng.uniform(*process.bounce_bps)) if process.bounce_bps[1] > 0 else 0.0
        params = candles.PathParams(start_price=start_price, drift_mult=drift_mult, vol_mult=vol_mult,
                                    base_volume=base_volume, tick=candles.fx_tick(sym) * (2.0 if pairs else 1.0) if fx else process.tick,  # pairs: whole pipettes, like real bars
                                    earnings_offset=earn_off if process.earnings else None,
                                    alpha=alpha, reversal=k_rev, bounce_bps=bounce, range_noise=process.range_noise,
                                    own_alpha=process.own_garch_alpha if process.vol_model == "garch" else 0.0)
        log_size = 0.0
        if mix:
            cls_name, log_size = _stock_class(mix, spec.seed, i, kinds[kind_i])
            c = mix["classes"][cls_name]
            params = _replace(params, alpha=params.alpha + c["drift"], vol_mult=params.vol_mult * c["vol"],
                              base_volume=float(np.round(params.base_volume * c["volume"], -3)))
        sv_x = None
        if sv_x_m is not None:                 # market-wide part + own part, blended like the volatility state h
            w_sv = rho_m ** 2 + rho_s ** 2 if process.factor_model else 0.0
            if pairs:        # forex clustering is shared news: an own part per pair would pull the fitted correlations down
                w_sv = 1.0
            sv_x = math.sqrt(w_sv) * sv_x_m + math.sqrt(1.0 - w_sv) * candles.intraday_sv_x(
                np.random.default_rng(sv_seqs[1 + i] if shown else hidden_sv[i - len(names)]), nd, session,
                *sv)
        path = candles.simulate_path(ra, params, process, session, z_bar, z_gap, rng,
                                     market_jumps=idx_path.jumps if beta_j else None, beta=beta_j,
                                     market_h=idx_path.vol_mult if process.factor_model else None,
                                     market_h_weight=rho_m ** 2 + rho_s ** 2 if process.factor_model else 0.0,
                                     extra_gap=extra_gap, own=own, gap_days=gap_days, sv_x=sv_x)
        rho_sub = float(pairs["load"][candles.FX_MAJORS.index(sym)]) if pairs else (rho_m if process.factor_model else 0.0)
        frame, pts = build(path, params, rng, halt=sl["halt"], liq_day=np.minimum(mkt["liquidity"], sl["liquidity"]),
                           rho=rho_sub)
        if from_stocks:
            constituents.append((params.start_price, log_size, frame, _clip_pts(frame, pts)))
        if not shown:
            hidden_bars[sym] = frame
            continue
        total_halts += sl["halts"]
        finish(sym, frame, pts, params, labels, {
            "sector": sector, "market_corr": rho_m if process.factor_model else 0.0,
            "sector_corr": rho_s if process.factor_model else 0.0,
            "regime_deviation_share": float(mask.mean()),
            "regime_agreement": float((labels == m_labels).mean()),
            "halts": sl["halts"], "halted_bars": int(sl["halt"].sum()),
            "news_gaps": int((sl["gap"] != 0).sum()),
            "_sret": _daily_logret(np.exp(path.log_close), bpd),
        })

    index_meta = None
    if from_stocks:                          # INDEX = size-weighted value of the stocks, bar by bar from their paths
        cap = np.exp(np.array([c[1] for c in constituents]))
        w = _capped_weights(cap, mix.get("max_weight", 1.0) if mix else 1.0)
        shares = w / np.array([c[0] for c in constituents])
        total = {k: sum(q * c[2][k].to_numpy(float) for q, c in zip(shares, constituents))
                 for k in ("open", "high", "low", "close", "vwap")}
        path_sum = sum(q * c[3] for q, c in zip(shares, constituents)) * idx_params.start_price
        o, h, lo, c_, vw = (total[k] * idx_params.start_price for k in ("open", "high", "low", "close", "vwap"))
        step = 0.5826 * idx_path.intraday_sd / math.sqrt(session.substeps) if process.range_fix else 0.0
        tick = idx_params.tick
        o, c_ = candles._round_tick(o, tick), candles._round_tick(c_, tick)
        high = np.minimum(path_sum.max(axis=1) * np.exp(step), h)      # never above all stocks at their highs at once
        low = np.maximum(path_sum.min(axis=1) * np.exp(-step), lo)
        high = np.maximum(candles._round_tick(high, tick), np.maximum(o, c_))
        low = np.minimum(candles._round_tick(low, tick), np.minimum(o, c_))
        frame = pd.DataFrame({
            "timestamp": ts, "open": o, "high": high, "low": low, "close": c_,
            "volume": sum(c[2]["volume"].to_numpy() for c in constituents),
            "trade_count": sum(c[2]["trade_count"].to_numpy() for c in constituents),
            "vwap": np.clip(np.round(vw, 4), low, high), "liquidity": np.round(mkt["liquidity"].repeat(bpd), 4)})[columns]
        finish(INDEX_SYMBOL, frame, path_sum, idx_params, m_labels, {"role": "size-weighted value of the stocks"})
        index_meta = {"constituents": len(constituents), "base": idx_params.start_price,
                      "weights": {sym: float(x) for sym, x in zip(names + hidden_names, w)}}
        bars, regs, subbars = ({k: d[k] for k in [INDEX_SYMBOL, *names]} for d in (bars, regs, subbars))
    idx_ret = _daily_logret(bars[INDEX_SYMBOL]["close"].to_numpy(float) if not fx else np.exp(idx_path.log_close), bpd)
    for sym in names:
        sret = sym_meta[sym].pop("_sret")
        sym_meta[sym]["beta"] = float(np.cov(sret, idx_ret)[0, 1] / np.var(idx_ret, ddof=1)) if np.var(idx_ret) > 0 else None
        sym_meta[sym]["corr_with_index"] = (float(np.corrcoef(sret, idx_ret)[0, 1])
                                            if np.std(sret) > 0 and np.std(idx_ret) > 0 else None)

    summary = regimes.summarize(m_labels)          # hidden generator state of the market
    if fx and INDEX_SYMBOL in bars:                # the market factor drives the pairs but is not a tradeable or shown series
        for d in (bars, regs, subbars):
            d.pop(INDEX_SYMBOL)
    meta = {
        "id": spec.market_id(store) if scenario is None else f"{scen.name}-{spec.seed}-candidate",
        "kind": "synthetic",
        "format_version": 4,              # 4: true regimes from the price path (labels.py), state = hidden chain
        "labels_version": mlabels.VERSION,
        "generator": f"stm {__version__} / generator v{3 if from_stocks or pairs or process.candle_fit else 2}",
        "created": datetime.now().replace(microsecond=0).isoformat(),
        "spec": {**asdict(spec), "script": [dict(s) for s in spec.script], "shocks": [dict(s) for s in spec.shocks]},
        "scenario": scen.to_dict(),
        "process": {k: (list(v) if isinstance(v, tuple) else v) for k, v in asdict(process).items()},
        "personality": draws,
        "shocks": {
            "events": events, "market_gaps": random_gaps,
            "crunch_days": int((mkt["liquidity"] < 1).sum()),
            "corr_spike_days": int((~np.isnan(mkt["corr"])).sum()),
            "halts": total_halts,
        },
        "script_used": script,
        "timeframe": spec.timeframe,
        "bars_per_day": bpd,
        "bars_per_year": bars_per_year,
        "n_bars": n,
        "n_days": nd,
        "first_timestamp": ts[0].isoformat(),
        "last_timestamp": ts[-1].isoformat(),
        "symbols": ([] if fx else [INDEX_SYMBOL]) + names,
        "regimes": sym_meta[names[0] if fx else INDEX_SYMBOL]["regimes"],     # true regimes of the INDEX (labels.py)
        "state_regimes": {k: {"share": v["share"], "mean_len_bars": v["mean_len"], "visits": v["visits"]}
                    for k, v in summary.items()},
        "per_symbol": {k: v for k, v in sym_meta.items() if not (fx and k == INDEX_SYMBOL)},
        "index": index_meta,
        "asset": "forex" if fx else "stocks",
        "mode": "intraday" if spec.timeframe != "1Day" else "daily",
    }
    if fx:
        meta["session"] = {"id": "fx", "tz": "America/New_York", "shift_hours": 7, "close_min": candles.FX_MINUTES,
                           "close_by_day": {}, "days_per_year": candles.TRADING_DAYS}
    return Market(id=meta["id"], spec=spec, bars=bars, regimes=regs, meta=meta, subbars=subbars, hidden=hidden_bars)
