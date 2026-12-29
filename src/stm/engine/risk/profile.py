"""Risk profiles: a versioned set of 25 switchable rules (docs/knowledge.md section 11).

Every rule has an `on` switch plus typed values (the same Param specs as
strategies), so profiles can be validated, diffed, swept and exported.
"""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass, field
from typing import Any

from stm.strategies.params import Bool, Choice, Float, Int, Param, ParamError

log = logging.getLogger(__name__)
REMOVED_RULES = ("regime_multipliers", "leverage_cap")   # old profiles and manifests still carry them: skipped (leverage = cfd / fx block)

SIZING_METHODS = ("fixed_fractional", "volatility_target", "fixed_notional", "fractional_kelly")
STOP_TYPES = ("atr", "fixed_pct", "structure")


@dataclass(frozen=True)
class RuleSpec:
    key: str
    group: str
    label: str
    hint: str
    default_on: bool
    params: tuple[Param, ...] = ()
    always_on: bool = False   # sizing method cannot be switched off


GROUPS = (
    ("sizing", "Sizing"),
    ("per_trade", "Per trade"),
    ("portfolio", "Portfolio exposure"),
    ("loss_limits", "Loss limits & circuit breakers"),
    ("volatility", "Volatility"),
    ("execution", "Execution realism"),
)

RULES: tuple[RuleSpec, ...] = (
    # -- Per trade ------------------------------------------------------------
    RuleSpec("sizing_method", "sizing", "Sizing method",
             "How position size is calculated. Fixed fractional risks a set % of equity per trade; volatility "
             "target sizes so each position has similar volatility; fixed notional uses the same money amount every "
             "time; fractional Kelly uses a fraction of the Kelly formula, capped.",
             True, (Choice("method", "fixed_fractional", options=SIZING_METHODS),
                    Float("notional", 2000.0, min=1.0, label="Fixed notional"),
                    Float("position_vol_pct", 10.0, min=0.5, max=100.0, label="Position vol target % (annual)"),
                    Bool("fractional_shares", False, label="Fractional shares")),
             always_on=True),
    RuleSpec("risk_per_trade", "sizing", "Risk per trade",
             "How much equity you lose if the stop is hit. With 1 % and $10,000, a stopped-out trade loses about $100.",
             True, (Float("pct", 1.0, min=0.01, max=20.0, step=0.25),)),
    RuleSpec("kelly", "sizing", "Kelly fraction & cap",
             "Full Kelly is too aggressive for noisy estimates. A quarter Kelly, capped at 2 % risk, is a common safe choice.",
             False, (Float("fraction", 0.25, min=0.01, max=1.0), Float("cap_pct", 2.0, min=0.01, max=20.0),
                     Int("min_trades", 20, min=5, max=1000, label="Trades before Kelly applies"))),
    RuleSpec("default_stop", "per_trade", "Stop type",
             "Where the stop goes if the strategy doesn't set one. ATR adapts to volatility; fixed % is simple; "
             "structure uses the last swing low (long) or high (short).",
             True, (Choice("type", "atr", options=STOP_TYPES), Float("atr_mult", 2.0, min=0.1, max=20.0),
                    Int("atr_n", 14, min=2, max=200), Float("pct", 5.0, min=0.1, max=50.0))),
    RuleSpec("max_stop_distance", "per_trade", "Max stop distance",
             "Skip trades whose stop is further away than this. Very wide stops mean tiny positions and slow, unclear trades.",
             False, (Float("pct", 8.0, min=0.1, max=100.0),)),
    RuleSpec("min_reward_risk", "per_trade", "Min reward : risk",
             "Skip trades whose target is less than this many times the risk. Needs the strategy to send a target.",
             True, (Float("r", 1.5, min=0.1, max=20.0),)),
    RuleSpec("max_position", "per_trade", "Max position size",
             "No single position can be worth more than this share of equity, however tight the stop.",
             True, (Float("pct", 20.0, min=0.1, max=1000.0),)),
    # -- Portfolio exposure --------------------------------------------------
    RuleSpec("max_heat", "portfolio", "Max portfolio heat",
             "Heat is the total you'd lose if every open stop were hit at once. New trades are blocked or shrunk to stay under it.",
             True, (Float("pct", 6.0, min=0.1, max=100.0),)),
    RuleSpec("max_open_positions", "portfolio", "Max open positions",
             "Maximum number of positions open at the same time.", True, (Int("n", 5, min=1, max=1000),)),
    RuleSpec("max_per_symbol", "portfolio", "Max exposure per symbol",
             "Caps total position value in one symbol, including adds.", True, (Float("pct", 25.0, min=0.1, max=1000.0),)),
    RuleSpec("gross_net", "portfolio", "Max gross / net exposure",
             "Gross = longs + shorts; net = longs − shorts. Limits overall market exposure.",
             False, (Float("gross_pct", 100.0, min=1.0, max=2000.0), Float("net_pct", 100.0, min=0.0, max=2000.0))),
    RuleSpec("correlation_cap", "portfolio", "Correlation cap",
             "Symbols that move together this closely count as one bet, so they share the per-symbol and heat limits.",
             True, (Float("threshold", 0.7, min=0.0, max=1.0), Int("lookback", 60, min=10, max=1000))),
    # -- Loss limits & circuit breakers -------------------------------------
    RuleSpec("daily_loss", "loss_limits", "Daily loss limit",
             "Stop opening new trades for the rest of the day once the day's loss reaches this.",
             True, (Float("pct", 2.0, min=0.1, max=100.0),)),
    RuleSpec("weekly_loss", "loss_limits", "Weekly loss limit", "Same, for the week.",
             False, (Float("pct", 4.0, min=0.1, max=100.0),)),
    RuleSpec("monthly_loss", "loss_limits", "Monthly loss limit", "Same, for the month.",
             False, (Float("pct", 8.0, min=0.1, max=100.0),)),
    RuleSpec("drawdown_tiers", "loss_limits", "Drawdown tiers",
             "Cut risk as drawdown from the equity peak grows. At the last tier trading stops until you reset it "
             "(or, optionally, equity recovers to a set level).",
             True, (Float("tier1_dd", 5.0, min=0.1, max=100.0), Float("tier1_mult", 0.5, min=0.0, max=1.0),
                    Float("tier2_dd", 10.0, min=0.1, max=100.0), Float("tier2_mult", 0.25, min=0.0, max=1.0),
                    Float("kill_dd", 15.0, min=0.1, max=100.0),
                    Int("resume_days", 0, min=0, max=10000, label="Resume after N days"),
                    Float("resume_dd", 0.0, min=0.0, max=100.0,
                          label="Resume when drawdown recovers to (0 = manual reset)"))),
    RuleSpec("cooldown", "loss_limits", "Cooldown after losses",
             "After several losses in a row, pause before trading again. Prevents revenge-trading a broken market.",
             False, (Int("losses", 3, min=1, max=100), Int("bars", 5, min=1, max=10000))),
    RuleSpec("max_trades", "loss_limits", "Max trades per period",
             "Caps how often the strategy can trade. Useful for intraday timeframes.",
             False, (Int("n", 3, min=1, max=10000), Choice("period", "day", options=("day", "week")))),
    # -- Volatility -----------------------------------------------------------
    RuleSpec("vol_targeting", "volatility", "Volatility targeting",
             "Shrinks positions when realised volatility rises above the target and grows them (up to the caps) when it falls.",
             False, (Float("target_pct", 15.0, min=1.0, max=200.0), Int("lookback", 20, min=5, max=500))),
    # -- Execution realism -------------------------------------------------------
    RuleSpec("commission", "execution", "Commission", "Broker fee charged on entry and exit.",
             True, (Choice("mode", "pct", options=("pct", "per_share")), Float("pct", 0.05, min=0.0, max=5.0),
                    Float("per_share", 0.005, min=0.0, max=10.0), Float("min_fee", 0.0, min=0.0, max=1000.0))),
    RuleSpec("spread", "execution", "Spread", "Half the spread is paid on each fill.",
             True, (Float("bps", 2.0, min=0.0, max=1000.0),)),
    RuleSpec("slippage", "execution", "Slippage",
             "Extra cost per fill from price moving before the order fills.", True, (Float("bps", 5.0, min=0.0, max=1000.0),)),
    RuleSpec("gap_fills", "execution", "Gap fills",
             "If price opens beyond your stop, the fill is at the open price, not the stop price. Turning this off "
             "makes backtests look better than reality.", True, ()),
    RuleSpec("liquidity_cap", "execution", "Liquidity cap",
             "An order can't be larger than this share of the bar's volume; the rest is not filled.",
             False, (Float("pct", 1.0, min=0.01, max=100.0),)),
    RuleSpec("financing", "execution", "Borrow / financing",
             "Yearly cost of holding short positions, charged daily.", False, (Float("pct", 3.0, min=0.0, max=100.0),)),
)

RULE_BY_KEY: dict[str, RuleSpec] = {r.key: r for r in RULES}

METRICS: tuple[tuple[str, str, bool, str], ...] = (
    ("calmar", "Calmar ratio", True, "CAGR divided by max drawdown. Higher is better; above 1 is strong."),
    ("ulcer", "Ulcer index", True, "Measures how deep and how long drawdowns are. Lower is better."),
    ("cvar95", "CVaR 95 %", True, "Average loss on the worst 5 % of days."),
    ("longest_dd", "Longest drawdown & recovery", True,
     "Longest time below a previous equity peak, and how long recovery took."),
    ("max_losing_streak", "Max losing streak", False, "Most losses in a row."),
    ("risk_of_ruin", "Risk of ruin", True, "Chance of hitting the kill-switch drawdown, estimated from the daily results in blocks."),
    ("heat", "Avg / max portfolio heat", True, "Typical and peak total open risk."),
    ("time_in_market", "Time in market", False, "Share of bars with at least one open position."),
    ("mae_mfe", "MAE / MFE per trade", True,
     "How far each trade went against you (MAE) and in your favour (MFE) before closing. Helps tune stops and targets."),
    ("blocked", "Blocked trades", True, "How many signals the risk layer blocked or shrank, by reason."),
)


# Cost models of the CFD and FX instruments (not rules: no on/off switch, no change to the 25-rule count).
# cfd on: 1 = runs with this profile trade stocks as CFDs, 0 = shares. A run may still name its instrument itself.
# fx swap_*_pts: {pair: points per lot per night}, positive = credit, negative = debit; missing pair = 0.
CFD_DEFAULTS: dict[str, Any] = {"on": 0.0, "spread_bps": 2.0, "commission_pct": 0.0, "benchmark_pct": 4.3, "markup_pct": 3.0,
                                "borrow_pct": 0.0, "leverage": 5.0}
# leverage L: positions together up to L x equity, margin 100/L %, the size limits x L. Shares have none: own money only.
# Older blocks: margin_pct m = leverage 100/m; fx leverage 0 = the default.
# fx commission: IBKR spot currencies tier I. Blocks stored with commission_per_lot and no commission_bps stay per lot.
FX_DEFAULTS: dict[str, Any] = {"commission_bps": 0.2, "min_commission": 2.0, "spread_bps": 0.5, "slippage_bps": 0.3, "swap_long_pts": {}, "swap_short_pts": {}, "leverage": 30.0}
MAX_LEVERAGE = 30        # forex
CFD_LABELS = {"on": "Trade as CFD", "spread_bps": "Spread (bps, if no quotes)", "commission_pct": "Commission (% per side)",
              "benchmark_pct": "Benchmark rate % (SOFR)", "markup_pct": "Financing markup %",
              "borrow_pct": "Short borrow fee % p.a.", "leverage": "Leverage"}
FX_LABELS = {"commission_bps": "Commission (bps of trade value per side)", "min_commission": "Minimum commission per order (USD)",
             "commission_per_lot": "Commission per lot per side (USD, older profile)",
             "spread_bps": "Spread (bps, fills without a quote)", "slippage_bps": "Slippage (bps per fill)",
             "leverage": "Leverage",
             "swap_long_pts": "Swap long (points per lot per night, per pair)",
             "swap_short_pts": "Swap short (points per lot per night, per pair)"}


def merge_extra(kind: str, cur: dict, new: dict) -> dict[str, Any]:
    """Block `cur` edited by `new`; setting one fx commission model drops the other."""
    values = {**cur, **new}
    if kind == "fx" and "commission_bps" not in new:
        if "commission_per_lot" in new:
            values.pop("commission_bps", None)
        elif "min_commission" in new:
            values.setdefault("commission_bps", FX_DEFAULTS["commission_bps"])
    return values


def _clean_extra(kind: str, values: dict | None) -> dict[str, Any]:
    """Defaults overlaid with `values`; numbers must be >= 0 (swap points: any number, per pair)."""
    base = copy.deepcopy(CFD_DEFAULTS if kind == "cfd" else FX_DEFAULTS)
    values = dict(values or {})
    try:
        margin = float(values.pop("margin_pct", 0) or 0)
        if not float(values.get("leverage") or 0):
            values.pop("leverage", None)
            if margin > 0:
                values["leverage"] = min(max(round(100.0 / margin, 4), 1.0), MAX_LEVERAGE if kind == "fx" else 1000.0)
    except (TypeError, ValueError):
        raise ParamError(f"{kind}.leverage must be a number") from None
    if kind == "fx":
        if "commission_bps" in values:
            values.pop("commission_per_lot", None)
        elif "commission_per_lot" in values:
            del base["commission_bps"], base["min_commission"]
            values.pop("min_commission", None)
            base["commission_per_lot"] = 0.0
    for k, v in values.items():
        if k not in base:
            raise ParamError(f"unknown {kind.upper()} cost {k!r}; use {', '.join(base)}")
        if isinstance(base[k], dict):
            if not isinstance(v, dict):
                raise ParamError(f"{kind}.{k} needs a {{pair: points}} mapping")
            base[k] = {str(a): float(b) for a, b in v.items()}
            continue
        try:
            x = float(v)
        except (TypeError, ValueError):
            raise ParamError(f"{kind}.{k} must be a number") from None
        if k == "on":
            x = float(bool(x))
        if not 0 <= x <= 1000:
            raise ParamError(f"{kind}.{k} must be between 0 and 1000")
        if k == "leverage" and (x < 1 or kind == "fx" and x > MAX_LEVERAGE):
            raise ParamError(f"{kind} leverage must be 1 to {MAX_LEVERAGE if kind == 'fx' else 1000}, got {x:g}")
        base[k] = x
    return base


def _defaults() -> dict[str, dict[str, Any]]:
    out = {}
    for r in RULES:
        d = {"on": r.default_on}
        d.update({p.name: p.default for p in r.params})
        out[r.key] = d
    return out


@dataclass
class RiskProfile:
    name: str = "Normal"
    version: str = "1.0"
    rules: dict[str, dict[str, Any]] = field(default_factory=_defaults)
    metrics: dict[str, bool] = field(default_factory=lambda: {k: on for k, _, on, _ in METRICS})
    description: str = ""
    cfd: dict[str, Any] = field(default_factory=lambda: _clean_extra("cfd", None))
    fx: dict[str, Any] = field(default_factory=lambda: _clean_extra("fx", None))

    # -- access -------------------------------------------------------------
    def on(self, key: str) -> bool:
        spec = RULE_BY_KEY[key]
        return True if spec.always_on else bool(self.rules[key]["on"])

    def get(self, key: str, name: str) -> Any:
        return self.rules[key][name]

    @property
    def label(self) -> str:
        return f"{self.name}@{self.version}"

    @property
    def instrument(self) -> str:
        return "cfd" if self.cfd["on"] else "shares"

    @property
    def rules_on(self) -> int:
        return sum(1 for r in RULES if self.on(r.key))

    @property
    def rules_total(self) -> int:
        return len(RULES)

    # -- edit -----------------------------------------------------------------
    def copy(self, **kw) -> "RiskProfile":
        p = copy.deepcopy(self)
        for k, v in kw.items():
            setattr(p, k, v)
        return p

    def set(self, key: str, name: str, value: Any) -> None:
        if key in ("cfd", "fx"):
            if name == "margin_pct":
                raise ParamError(f"{key}.margin_pct is now {key}.leverage (100 / margin %)")
            setattr(self, key, _clean_extra(key, merge_extra(key, getattr(self, key), {name: value})))
            return
        spec = RULE_BY_KEY.get(key)
        if spec is None:
            raise ParamError(f"unknown risk rule {key!r}")
        if name == "on":
            if spec.always_on and not bool(value):
                raise ParamError(f"{key} cannot be switched off")
            self.rules[key]["on"] = Bool("on", True).coerce(value)
            return
        params = {p.name: p for p in spec.params}
        if name not in params:
            raise ParamError(f"rule {key} has no setting {name!r}; settings: on, {', '.join(params)}")
        self.rules[key][name] = params[name].coerce(value)

    def apply(self, changes: dict[str, Any]) -> list[str]:
        """Apply {"rule.setting": value} or {"rule": {"setting": value}}; returns change lines."""
        lines = []
        triples = []
        for k, v in changes.items():
            if isinstance(v, dict):
                triples += [(k, name, value) for name, value in v.items()]
            elif "." in k:
                rule, name = k.split(".", 1)
                triples.append((rule, name, v))
            else:
                raise ParamError(f"use 'rule.setting' keys, got {k!r}")
        extras = {k: dict(getattr(self, k)) for k in ("cfd", "fx")}
        for rule, name, value in triples:
                old = (getattr(self, rule) if rule in ("cfd", "fx") else self.rules.get(rule, {})).get(name)
                self.set(rule, name, value)
                new = (getattr(self, rule) if rule in ("cfd", "fx") else self.rules[rule])[name]
                if old != new:
                    lines.append(f"{rule}.{name} {old} → {new}")
        for kind, was in extras.items():      # keys a commission model switch dropped or filled in
            now = getattr(self, kind)
            lines += [f"{kind}.{n} {was.get(n)} → {now.get(n)}" for n in {**was, **now}
                      if (n in was) != (n in now) and all((kind, n) != t[:2] for t in triples)]
        return lines

    def validate(self) -> "RiskProfile":
        clean = _defaults()
        for key, values in list(self.rules.items()):
            if key in REMOVED_RULES:
                del self.rules[key]
                continue
            if key not in RULE_BY_KEY:
                raise ParamError(f"unknown risk rule {key!r}")
            for name, value in values.items():
                tmp = RiskProfile(rules=clean)
                tmp.set(key, name, value)
        for key in RULE_BY_KEY:
            clean[key].update(self.rules.get(key, {}))
        t = clean["drawdown_tiers"]
        if not t["tier1_dd"] < t["tier2_dd"] < t["kill_dd"]:
            raise ParamError("drawdown tiers must increase: tier1 < tier2 < kill")
        unknown = set(self.metrics) - {m[0] for m in METRICS}
        if unknown:
            raise ParamError(f"unknown metric(s): {', '.join(sorted(unknown))}")
        self.rules = clean
        self.cfd, self.fx = _clean_extra("cfd", self.cfd), _clean_extra("fx", self.fx)
        return self

    def to_dict(self) -> dict:
        d = {"name": self.name, "version": self.version, "description": self.description,
             "rules": copy.deepcopy(self.rules), "metrics": dict(self.metrics)}
        if self.cfd != CFD_DEFAULTS:                  # only when changed: profiles and exports of share users stay as before
            d["cfd"] = copy.deepcopy(self.cfd)
            if not d["cfd"]["on"]:                    # unused: stored as before the setting existed
                del d["cfd"]["on"]
        if self.fx != FX_DEFAULTS:
            d["fx"] = copy.deepcopy(self.fx)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "RiskProfile":
        p = cls(name=d.get("name", "unnamed"), version=str(d.get("version", "1.0")),
                description=d.get("description", ""))
        for key, values in (d.get("rules") or {}).items():
            if key in REMOVED_RULES:
                (log.debug if key == "leverage_cap" else log.warning)("ignoring removed risk rule %s", key)
                continue
            if key not in RULE_BY_KEY:
                raise ParamError(f"unknown risk rule {key!r}")
            p.rules[key].update(values)
        p.metrics.update(d.get("metrics") or {})
        p.cfd, p.fx = _clean_extra("cfd", d.get("cfd")), _clean_extra("fx", d.get("fx"))
        return p.validate()

    def diff(self, other: "RiskProfile") -> list[str]:
        out = [f"{k}.{n}: {a} → {getattr(other, k).get(n)}" for k in ("cfd", "fx")
               for n in {**getattr(self, k), **getattr(other, k)}
               if (a := getattr(self, k).get(n)) != getattr(other, k).get(n)]
        for r in RULES:
            a, b = self.rules[r.key], other.rules[r.key]
            for name in a:
                if a[name] != b.get(name):
                    out.append(f"{r.key}.{name}: {a[name]} → {b.get(name)}")
        return out


# per-run overrides (CLI, MCP and runs saved with them)
OVERRIDE_KEYS = {
    "sizing_method": ("sizing_method", "method"),
    "risk_per_trade": ("risk_per_trade", "pct"),
    "commission": ("commission", "pct"),
    "slippage": ("slippage", "bps"),
    "leverage": ("fx", "leverage"),
}


def with_overrides(profile: RiskProfile, overrides: dict[str, Any] | None,
                   instrument: str = "shares") -> tuple[RiskProfile, dict]:
    """Copy of the profile with per-run sizing and cost overrides; returns (profile, applied).
    instrument "fx": slippage is the FX block's, not the share rule."""
    if not overrides:
        return profile, {}
    p = profile.copy()
    applied = {}
    for k, v in overrides.items():
        if k not in OVERRIDE_KEYS:
            raise ParamError(f"unknown override {k!r}; use {', '.join(OVERRIDE_KEYS)}")
        if k == "leverage" and instrument != "fx":
            raise ParamError("leverage is for forex markets only")
        rule, name = ("fx", "slippage_bps") if instrument == "fx" and k == "slippage" else OVERRIDE_KEYS[k]
        p.set(rule, name, v)
        new, old = (x.fx if rule == "fx" else x.rules[rule] for x in (p, profile))
        if new[name] != old[name]:
            applied[k] = new[name]
    return p, applied


def builtin(name: str) -> RiskProfile:
    p = RiskProfile(name=name, version="1.0")
    table = {
        "Conservative": dict(risk=0.5, heat=3.0, pos=3, daily=1.0, kill=10.0, t1=3.0, t2=6.0),
        "Normal": dict(risk=1.0, heat=6.0, pos=5, daily=2.0, kill=15.0, t1=5.0, t2=10.0),
        "Aggressive": dict(risk=2.0, heat=10.0, pos=8, daily=4.0, kill=25.0, t1=8.0, t2=16.0),
    }
    if name not in table:
        raise ValueError(f"unknown built-in profile {name!r}; use {', '.join(table)}")
    v = table[name]
    p.rules["risk_per_trade"]["pct"] = v["risk"]
    p.rules["max_heat"]["pct"] = v["heat"]
    p.rules["max_open_positions"]["n"] = v["pos"]
    p.rules["daily_loss"]["pct"] = v["daily"]
    p.rules["drawdown_tiers"].update(tier1_dd=v["t1"], tier2_dd=v["t2"], kill_dd=v["kill"])
    p.description = f"Built-in {name} profile"
    return p.validate()


BUILTIN_PROFILES = ("Conservative", "Normal", "Aggressive")
