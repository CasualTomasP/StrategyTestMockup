"""The one synthetic-market builder for the CLI, the HTTP job and the MCP tool."""

from __future__ import annotations

import pandas as pd


def real_rules(preset: str, days: int | None, hours: float | None) -> tuple[bool, float | None]:
    """Length rules of a real-data build. Returns (is forex, hours); ValueError on bad input."""
    from stm.marketdata import build as mdbuild

    fx = mdbuild.datasets()["presets"][preset].get("class") == "forex"
    if days is not None and not 1 <= days <= (63 if fx else 5):
        raise ValueError(f"days must be 1 to {63 if fx else 5} (real data)")
    if hours is not None and not 1 / 60 <= hours <= 24:
        raise ValueError("hours must be at least 1 minute (0.0167) and at most 24")
    if hours is not None and not fx:
        raise ValueError("hours applies to forex markets only")
    if days is not None and hours is not None:
        raise ValueError("give hours or days, not both")
    return fx, hours


def synthetic_spec(preset: str, *, symbols: int = 10, years: float = 10, seed: int = 42, start: str = "2015-01-02",
                   options: dict | None = None, days: int | None = None, hours: float | None = None,
                   script=(), shocks=(), timeframe: str = "1Day", store=None):
    """Apply the days / hours / forex rules and validate. Returns (spec, intraday, hours); ValueError on bad input."""
    from stm.generator import MarketSpec, scenarios
    from stm.generator.universe import ONE_SESSION_YEARS

    if days is not None and not 1 <= days <= 63:
        raise ValueError("days must be 1 to 63")
    if hours is not None and not 1 / 60 <= hours <= 24:
        raise ValueError("hours must be at least 1 minute (0.0167) and at most 24")
    fx = scenarios.is_fx(preset, store)
    if fx and hours is None and days is None:
        hours = 24.0
    if fx and hours is not None and days is not None:
        raise ValueError("give hours or days, not both")
    if hours is not None and not fx:
        raise ValueError("hours applies to forex markets only")
    first = pd.Timestamp(start)
    if fx and days and days <= 5 and first.weekday() + days > 5:       # up to a week of forex stays inside one week
        start = f"{first + pd.Timedelta(days=7 - first.weekday()):%Y-%m-%d}"
    intra = bool(days or fx)
    spec = MarketSpec(preset=preset, symbols=min(symbols, 7) if fx else symbols,
                      years=(days or 1) * ONE_SESSION_YEARS if intra else years, seed=seed,
                      timeframe="1Min" if intra else timeframe, start=start, options=options or {},
                      script=tuple(script), shocks=() if intra else tuple(shocks))
    return spec.validate(store), intra, hours


def build_synthetic(store, preset: str, *, progress=None, save: bool = True, check=lambda: None, **kw):
    """Generate (with ticks and quotes for intraday), crop forex hours and save. Keywords as in `synthetic_spec`."""
    from stm.generator import generate, storage, ticks as gticks

    spec, intra, hours = synthetic_spec(preset, store=store, **kw)
    say = progress or (lambda *a: None)
    say(0.1, f"generating {spec.preset} · seed {spec.seed}")
    m = generate(spec, store, check=check)
    if intra:
        say(0.5, "making ticks and quotes")
        m.ticks, m.quotes = gticks.generate(m, check_cancel=check)
        m.meta["mode"] = "intraday"
        if hours:
            gticks.crop_hours(m, hours)
            if hours < 24:            # the spec has no hours: each crop needs its own id
                m.id = m.meta["id"] = f"{m.id}-{f'{hours:g}'.replace('.', 'p')}h"
    check()
    if save:
        say(0.8, "saving")
        storage.save(store, m)
    return m
