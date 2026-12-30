"""Inputs shared by all robustness tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from stm.robustness.common import Job, JobResult, run_jobs


def generated_spec(meta: dict) -> dict:
    """MarketSpec fields for generated test markets shaped like a saved one (real data: its paired synthetic preset)."""
    from stm.marketdata import build as mdbuild

    ms = meta.get("spec") or {}
    spec = {k: ms[k] for k in ("preset", "symbols", "years", "timeframe", "start") if k in ms}
    real = mdbuild.datasets()["presets"].get(spec.get("preset"))
    if real:
        spec["preset"] = real.get("synthetic", "realistic")
        if real.get("broad"):
            spec["symbols"] = min(spec.get("symbols", 30), 30)     # ~180 generated stocks would take hours
        if spec["preset"] == "fx_majors":
            spec["symbols"] = min(spec.get("symbols", 7), 7)
    elif ms.get("options"):
        spec["options"] = ms["options"]
    if spec.get("timeframe", "1Day") != "1Day":
        spec["years"] = min(float(spec.get("years", 1.0)), 1.0)
    return spec


@dataclass
class SuiteInput:
    home: str                       # app folder
    store: object                   # workspace Store (main process only)
    strategy: str
    params: dict = field(default_factory=dict)
    profile: object = None          # RiskProfile
    dev_market: dict = field(default_factory=dict)   # {"market_id": ...} or MarketSpec fields
    spec: dict = field(default_factory=dict)         # MarketSpec fields for generated test markets
    n_markets: int = 50
    seed_base: int = 1000
    workers: int | None = None
    config: dict = field(default_factory=dict)       # RunConfig fields (capital, short_selling, ...)
    mc_dd_limit: float = 15.0
    progress: Callable[[str, int, int], None] | None = None
    check: Callable[[], None] | None = None           # raises when the job is cancelled
    base: JobResult | None = None   # cached dev-market run (trades + daily)
    multi: list | None = None       # cached multiverse runs: several tests judge the same markets
    dev_config: dict = field(default_factory=dict)   # extra RunConfig fields of the dev market only (date range, symbols)
    run_id: str | None = None       # the saved run being tested: only it gets the verdict
    setup_name: str = ""            # "@preset" when a parameter preset is tested
    ran: list = field(default_factory=lambda: [0])   # backtests finished so far (shared by copies)
    dev_ran: list = field(default_factory=lambda: [0])   # those of them on the development market
    variants: list | None = None    # daily returns of the sweep's variants (for PBO; never saved)
    note: str = ""                  # appended to result lines when the test markets differ from the tested setup

    def __post_init__(self):
        if self.profile is not None and not self.config.get("instrument"):
            self.config = {**self.config, "instrument": self.profile.instrument}

    def job(self, **kw) -> Job:
        base = dict(home=self.home, strategy=self.strategy, params=dict(self.params),
                    profile=self.profile.to_dict() if self.profile is not None else None,
                    market=dict(self.dev_market), config=dict(self.config))
        over = kw.pop("config", None)
        base.update(kw)
        if base["market"] == self.dev_market:
            base["config"].update(self.dev_config)
        base["config"].update(over or {})
        return Job(**base)

    def run(self, jobs: list[Job], label: str = "") -> list[JobResult]:
        seen = [0]
        dev = all(j.market == self.dev_market for j in jobs)

        def cb(i, n):
            self.ran[0] += i - seen[0]           # before progress: it raises on cancel
            if dev:
                self.dev_ran[0] += i - seen[0]
            seen[0] = i
            if self.progress:
                self.progress(label, i, n)
        return run_jobs(jobs, self.workers, cb)

    def base_run(self) -> JobResult:
        if self.base is None:
            self.base = self.run([self.job(keep=("trades", "daily", "bench"))], "base run")[0]
        return self.base

    def market_spec(self, **over) -> dict:
        d = dict(self.spec)
        d.update(over)
        return d

    def is_forex(self) -> bool:
        from stm.generator.scenarios import is_fx

        return self.config.get("instrument") == "fx" or is_fx(self.spec.get("preset", "realistic"), self.store)

    def fit_intraday(self) -> None:
        """Test markets the setup can really run on. An intraday strategy does nothing on daily bars: 5-minute
        markets (forex 1Min) of 63 sessions. Forex has no daily markets: 1-hour bars, at most a year."""
        from stm.generator.candles import FX_MAJORS
        from stm.generator.scenarios import is_fx
        from stm.strategies import registry

        if self.spec.get("timeframe", "1Day") != "1Day":
            return
        fx = is_fx(self.spec.get("preset", "realistic"), self.store)
        intraday = all(registry.get_class(p, self.store).needs_intraday for p in self.strategy.split("+"))
        if not (intraday or fx):
            return
        if fx:
            self.spec["symbols"] = min(int(self.spec.get("symbols", len(FX_MAJORS))), len(FX_MAJORS))
        if intraday:
            self.spec["timeframe"], self.spec["years"] = "1Min" if fx else "5Min", 63 / 252
        else:
            self.spec["timeframe"] = "1Hour"
            self.spec["years"] = min(float(self.spec.get("years", 1.0)), 1.0)
            self.note = f" · test markets: 1Hour bars, {self.spec['years']:.2g} y"
            if "market_id" in self.dev_market:          # the saved market itself stays the development market
                return
        self.dev_market = {**self.spec, "seed": self.dev_market.get("seed", 42)}
        self.dev_config, self.base, self.multi = {}, None, None
