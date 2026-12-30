"""Portfolio accounting: one net position per symbol, cash, equity, trades.

Shorts carry negative quantity; equity = cash + sum(qty * price).
Each position keeps its initial risk (entry to stop) so P&L can be expressed
in R, and tracks MAE / MFE from the bars it was open.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field


@dataclass
class Position:
    symbol: str
    qty: float
    entry_price: float           # average fill price (after slippage/spread)
    entry_time: object
    entry_bar: int
    stop: float | None
    target: float | None
    trail: float | None
    tag: str
    initial_risk: float          # |entry - stop| * qty at entry (money); 0 if no stop
    risk_per_share: float        # |entry - stop| at entry
    fees: float = 0.0
    true_regime: str | None = None
    high_water: float = math.nan  # best price since entry (for trailing and MFE)
    low_water: float = math.nan
    mae: float = 0.0             # worst excursion per share against the position (>= 0)
    mfe: float = 0.0             # best excursion per share in favour (>= 0)
    sized_by: str = ""
    usd_quote: bool = True       # FX: quote currency is USD (EURUSD); False for USDJPY: P&L converts at 1 / price
    first_price: float = math.nan  # the first fill; entry_price moves with every add
    first_stop: float = math.nan   # the stop set with that fill; stop moves with adds and trails
    adds: list = field(default_factory=list)   # (time, price[, decision row]) of each add
    first_target: float = math.nan
    decision: int = -1             # row in the run's decisions that opened it
    rates: dict | None = None      # FX pairs without USD: symbol -> USD per quote unit now (kept current by the engine)

    @property
    def direction(self) -> int:
        return 1 if self.qty > 0 else -1

    def uv(self, price: float) -> float:
        """Account currency (USD) per quote-currency unit at `price`."""
        if self.usd_quote:
            return 1.0
        return self.rates[self.symbol] if self.rates and self.symbol in self.rates else 1.0 / price

    def value(self, price: float) -> float:
        if self.usd_quote:
            return self.qty * price
        return self.qty * price * self.uv(price) if self.rates and self.symbol in self.rates else self.qty

    def open_risk(self, price: float) -> float:
        """Money lost if the stop is hit from here (0 if the stop locks in profit or no stop)."""
        if self.stop is None:
            return 0.0
        k = self.uv(price)
        return max(0.0, (price - self.stop) * self.qty) * k if self.qty > 0 else max(0.0, (self.stop - price) * -self.qty) * k

    def touch(self, price: float) -> None:
        """MAE / MFE up to a price the position surely saw (its exit)."""
        gain = (price - self.entry_price) * self.direction
        self.mae, self.mfe = max(self.mae, -gain), max(self.mfe, gain)

    def update_excursion(self, high: float, low: float) -> None:
        if math.isnan(self.high_water):
            self.high_water, self.low_water = high, low
        self.high_water = max(self.high_water, high)
        self.low_water = min(self.low_water, low)
        if self.qty > 0:
            self.mae = max(self.mae, self.entry_price - low)
            self.mfe = max(self.mfe, high - self.entry_price)
        else:
            self.mae = max(self.mae, high - self.entry_price)
            self.mfe = max(self.mfe, self.entry_price - low)


@dataclass
class Trade:
    symbol: str
    side: str
    entry_time: object
    exit_time: object
    entry_price: float
    exit_price: float
    qty: float
    pnl: float
    fees: float
    r: float
    mae_r: float
    mfe_r: float
    exit_reason: str
    tag: str
    bars_held: int
    true_regime: str | None
    exit_tag: str = ""
    first_price: float = math.nan
    adds: str = ""               # JSON [[time, price], ...] as stored in trades.csv
    first_stop: float = math.nan
    exit_stop: float = math.nan  # stop (or tighter trail) in force at the exit
    first_target: float = math.nan
    exit_target: float = math.nan
    quote_usd: float = math.nan  # FX pairs without USD: USD per quote unit at the exit
    entry_decision: int = -1     # rows of decisions.csv; -1 = no signal behind it (stop, session close, ...)
    exit_decision: int = -1


@dataclass
class Portfolio:
    cash: float
    positions: dict[str, Position] = field(default_factory=dict)
    trades: list[Trade] = field(default_factory=list)
    fees_paid: float = 0.0
    financing_paid: float = 0.0
    pnl_model: bool = False                 # FX: cash moves only by fees and realised P&L (no notional outlay)
    usd_quote: object = None                # FX: callable symbol -> bool
    rates: dict | None = None               # FX pairs without USD, see Position.rates

    def equity(self, prices: dict[str, float]) -> float:
        if self.pnl_model:
            return self.cash + sum(p.qty * (prices[s] - p.entry_price) * p.uv(prices[s]) for s, p in self.positions.items())
        return self.cash + sum(p.value(prices[s]) for s, p in self.positions.items())

    def gross(self, prices: dict[str, float]) -> float:
        return sum(abs(p.value(prices[s])) for s, p in self.positions.items())

    def net(self, prices: dict[str, float]) -> float:
        return sum(p.value(prices[s]) for s, p in self.positions.items())

    def heat(self, prices: dict[str, float]) -> float:
        return sum(p.open_risk(prices[s]) for s, p in self.positions.items())

    # -- fills ----------------------------------------------------------------
    def open_or_add(self, symbol: str, qty: float, price: float, fee: float, time, bar: int, *,
                    stop, target, trail, tag, true_regime, sized_by="", decision: int = -1) -> Position:
        self.cash -= (0.0 if self.pnl_model else qty * price) + fee
        self.fees_paid += fee
        pos = self.positions.get(symbol)
        if pos is None:
            rps = abs(price - stop) if stop is not None else 0.0
            uq = self.usd_quote(symbol) if self.usd_quote else True
            pos = Position(symbol, qty, price, time, bar, stop, target, trail, tag,
                           initial_risk=0.0, risk_per_share=rps, fees=fee, rates=self.rates,
                           true_regime=true_regime, sized_by=sized_by, usd_quote=uq, first_price=price,
                           first_stop=math.nan if stop is None else stop,
                           first_target=math.nan if target is None else target, decision=decision)
            pos.initial_risk = rps * abs(qty) * pos.uv(price)
            self.positions[symbol] = pos
            return pos
        # add in the same direction: average price, tighten nothing automatically
        new_qty = pos.qty + qty
        pos.adds.append((str(time), price) if decision < 0 else (str(time), price, decision))
        pos.entry_price = (pos.entry_price * pos.qty + price * qty) / new_qty
        pos.qty = new_qty
        pos.fees += fee
        if stop is not None:
            pos.stop = stop
        if target is not None:
            pos.target = target
        if trail is not None:
            pos.trail = trail
        if pos.stop is not None:
            # a stop past the average price locks in profit: no new risk, the first one stays (the max below)
            pos.risk_per_share = max(0.0, (pos.entry_price - pos.stop) * pos.direction)
            pos.initial_risk = max(pos.initial_risk, pos.risk_per_share * abs(pos.qty) * pos.uv(price))
        return pos

    def close(self, symbol: str, price: float, fee: float, time, bar: int, reason: str,
              fraction: float = 1.0, exit_tag: str = "", exit_stop: float = math.nan, decision: int = -1) -> Trade | None:
        pos = self.positions.get(symbol)
        if pos is None:
            return None
        fraction = min(max(fraction, 0.0), 1.0)
        qty = pos.qty * fraction
        if abs(qty) < 1e-12:
            return None
        k = pos.uv(price)
        self.cash += ((price - pos.entry_price) * qty * k if self.pnl_model else qty * price) - fee
        self.fees_paid += fee
        entry_fee_share = pos.fees * fraction
        pnl = (price - pos.entry_price) * qty * k - fee - entry_fee_share
        risk = pos.initial_risk * fraction
        rps = risk / (abs(qty) * k)              # per share, the same risk as R (an add moves the stop, not R)
        trade = Trade(
            symbol=symbol, side="long" if qty > 0 else "short",
            entry_time=pos.entry_time, exit_time=time,
            entry_price=pos.entry_price, exit_price=price, qty=abs(qty),
            pnl=pnl, fees=fee + entry_fee_share,
            r=pnl / risk if risk > 0 else math.nan,
            mae_r=-(pos.mae / rps) if rps > 0 else math.nan,
            mfe_r=(pos.mfe / rps) if rps > 0 else math.nan,
            exit_reason=reason, tag=pos.tag, bars_held=bar - pos.entry_bar,
            true_regime=pos.true_regime, exit_tag=exit_tag, first_price=pos.first_price,
            first_stop=pos.first_stop,
            adds=json.dumps(pos.adds) if pos.adds else "", exit_stop=exit_stop,
            first_target=pos.first_target, exit_target=math.nan if pos.target is None else pos.target,
            entry_decision=pos.decision, exit_decision=decision,
            quote_usd=k if pos.rates and symbol in pos.rates else math.nan,
        )
        self.trades.append(trade)
        if fraction >= 1.0 - 1e-12:
            del self.positions[symbol]
        else:
            pos.qty -= qty
            pos.fees -= entry_fee_share
            pos.initial_risk -= risk
        return trade
