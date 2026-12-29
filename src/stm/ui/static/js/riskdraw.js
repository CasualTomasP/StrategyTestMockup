/* What each risk rule looks like: value text, slider range and the four drawings of the Risk screen.
   c = {v: rules of the profile, on: {rule: bool}, cap: account size}. Formulas follow engine/risk/pipeline.py.
   shortcut: a made-up market (stocks: ATR 4 %, swing stop 6 %, 18 % volatility; forex: see MARKET); a backtest has the real numbers. */
(function () {
  "use strict";
  const { C, f1, clamp, zone, P, box, hl, vl, poly } = STM.draw;
  const num = (x) => String(Math.round(x * 1000) / 1000);
  const money = (x) => "$" + Math.round(x).toLocaleString("en-US");
  const MARKET = { shares: { atr: 4, swing: 6, vol: 18, own: 5 }, fx: { atr: 0.5, swing: 0.75, vol: 8, own: 1 } };      // own: a strategy's own stop
  const mkt = (c) => MARKET[c.instr] || MARKET.shares;
  const lots = (usd) => (Math.floor(usd / 1000 + 1e-9) / 100).toFixed(2) + " lots";      // a unit is taken as $1; orders are whole 0.01 lots

  /* "rule.setting": [label, slider from, to, step, unit]. The number box takes the full range of the schema. */
  const FIELDS = {
    "sizing_method.method": ["Method"], "sizing_method.notional": ["Fixed amount", 500, 10000, 500, "$"],
    "sizing_method.position_vol_pct": ["Volatility target", 1, 40, 1, "%"], "sizing_method.fractional_shares": ["Fractional shares"],
    "sizing_method.pct": ["Risk per trade", 0.25, 5, 0.25, "%"],
    "kelly.fraction": ["Fraction", 0.05, 1, 0.05, "×"], "kelly.cap_pct": ["Cap", 0.5, 10, 0.5, "%"], "kelly.min_trades": ["Trades first", 5, 100, 5, ""],
    "default_stop.type": ["Type"], "default_stop.atr_mult": ["Distance", 0.5, 6, 0.5, "× ATR"], "default_stop.atr_n": ["ATR length", 5, 50, 1, "bars"],
    "default_stop.pct": ["Fixed distance", 1, 20, 0.5, "%"],
    "max_stop_distance.pct": ["Furthest stop", 1, 30, 1, "%"], "min_reward_risk.r": ["Target at least", 0.5, 5, 0.5, "R"],
    "max_position.pct": ["Share of equity", 5, 100, 5, "%"], 
    "max_heat.pct": ["Share of equity", 1, 25, 1, "%"], "max_open_positions.n": ["Positions", 1, 20, 1, ""],
    "max_per_symbol.pct": ["Share of equity", 5, 100, 5, "%"],
    "gross_net.gross_pct": ["Longs + shorts", 10, 400, 10, "%"], "gross_net.net_pct": ["Longs − shorts", 0, 400, 10, "%"],
    "correlation_cap.threshold": ["One bet above", 0, 1, 0.05, ""], "correlation_cap.lookback": ["Measured over", 10, 250, 10, "bars"],
    "daily_loss.pct": ["Loss in a day", 0.5, 15, 0.5, "%"], "weekly_loss.pct": ["Loss in a week", 1, 25, 1, "%"], "monthly_loss.pct": ["Loss in a month", 1, 40, 1, "%"],
    "drawdown_tiers.tier1_dd": ["First cut at", 1, 40, 1, "%"], "drawdown_tiers.tier1_mult": ["Size after it", 0, 1, 0.05, "×"],
    "drawdown_tiers.tier2_dd": ["Second cut at", 2, 50, 1, "%"], "drawdown_tiers.tier2_mult": ["Size after it", 0, 1, 0.05, "×"],
    "drawdown_tiers.kill_dd": ["Stop trading at", 3, 60, 1, "%"], "drawdown_tiers.resume_days": ["Resume after", 0, 250, 5, "days"],
    "drawdown_tiers.resume_dd": ["Resume at fall", 0, 30, 1, "%"],
    "cooldown.losses": ["Losses in a row", 1, 15, 1, ""], "cooldown.bars": ["Pause for", 1, 100, 1, "bars"],
    "max_trades.n": ["Trades", 1, 50, 1, ""], "max_trades.period": ["Per"],
    "vol_targeting.target_pct": ["Target per year", 1, 60, 1, "%"], "vol_targeting.lookback": ["Measured over", 5, 120, 5, "bars"],
    "commission.mode": ["Charged as"], "commission.pct": ["Per side", 0, 0.5, 0.01, "%"], "commission.per_share": ["Per share", 0, 0.05, 0.001, "$"],
    "commission.min_fee": ["Minimum fee", 0, 5, 0.25, "$"], "spread.bps": ["Full spread", 0, 30, 1, "bps"], "slippage.bps": ["Per fill", 0, 30, 1, "bps"],
    "liquidity_cap.pct": ["Share of volume", 0.5, 20, 0.5, "%"], "financing.pct": ["Yearly rate", 0, 20, 0.5, "%"],
  };
  Object.assign(FIELDS, {
    "cfd_commission.commission_pct": ["Per side", 0, 0.5, 0.01, "%"], "cfd_spread.spread_bps": ["Full spread", 0, 30, 1, "bps"],
    "cfd_financing.benchmark_pct": ["Benchmark rate", 0, 10, 0.1, "% a year"], "cfd_financing.markup_pct": ["Broker markup", 0, 10, 0.1, "% a year"],
    "cfd_financing.borrow_pct": ["Short borrow fee", 0, 20, 0.5, "% a year"], "cfd_leverage.leverage": ["Leverage", 1, 20, 1, "×"],
    "fx_leverage.leverage": ["Leverage", 1, 30, 1, "×"],
    "fx_commission.commission_bps": ["Per side", 0, 2, 0.05, "bps"], "fx_commission.min_commission": ["Minimum fee", 0, 5, 0.25, "$ / order"],
    "fx_commission.commission_per_lot": ["Per lot (older)", 0, 10, 0.5, "$ / side"],
    "fx_spread.spread_bps": ["Full spread", 0, 5, 0.1, "bps"], "fx_slippage.slippage_bps": ["Per fill", 0, 5, 0.1, "bps"],
    "fx_swap.swap_long_pts": ["Long"], "fx_swap.swap_short_pts": ["Short"],
  });
  /* rows of one instrument only: settings of the profile's cfd / fx block. `replaces`: the share rule the engine ignores there */
  const N = (name, max = 1000, min = 0) => ({ name, type: "float", min, max });
  const LEVERAGE = "All positions together can be worth this many times your equity. The size limits grow with it; risk per trade, heat and loss limits do not.";
  const EXTRA = [
    ["cfd", "commission", "commission", "Commission", "Broker fee on entry and exit. Many CFD brokers charge none on top of the spread.", [N("commission_pct")]],
    ["cfd", "spread", "spread", "Spread", "Half is paid on each fill. Used when the market has no bid and ask quotes.", [N("spread_bps")]],
    ["cfd", "financing", "financing", "Overnight financing", "Charged on the full value for each night held. Longs pay benchmark + markup, shorts receive benchmark − markup, less the borrow fee.", [N("benchmark_pct"), N("markup_pct"), N("borrow_pct")]],
    ["cfd", "leverage", "", "Leverage", LEVERAGE, [N("leverage", 1000, 1)]],
    ["fx", "leverage", "", "Leverage", LEVERAGE, [N("leverage", 30, 1)]],
    ["fx", "commission", "commission", "Commission", "Share of trade value per side, with a minimum per order.", [N("commission_bps"), N("min_commission"), N("commission_per_lot")]],
    ["fx", "spread", "spread", "Spread", "Half is paid on each fill. Used when the market has no bid and ask quotes.", [N("spread_bps")]],
    ["fx", "slippage", "slippage", "Slippage", "Extra cost per fill from price moving before the order fills.", [N("slippage_bps")]],
    ["fx", "swap", "financing", "Swap", "Points per lot per night at 17:00 New York, three times on Wednesday. Minus = you pay.", [{ name: "swap_long_pts", type: "swap" }, { name: "swap_short_pts", type: "swap" }]],
  ].map(([kind, name, replaces, label, hint, params]) => ({ key: `${kind}_${name}`, kind, replaces, group: replaces ? "execution" : "sizing", label, hint, params, always_on: true }));
  const CHOICES = { fixed_fractional: "Fixed %", volatility_target: "Vol target", fixed_notional: "Fixed $", fractional_kelly: "Kelly",
    atr: "ATR", fixed_pct: "Fixed %", structure: "Swing", pct: "Percent", per_share: "Per share", day: "Per day", week: "Per week" };
  const pct = (v) => num(v.pct) + " %";
  /* a fixed % with risk per trade off is what the engine sizes as a fixed amount */
  const method = (c) => (c.v.sizing_method.method === "fixed_fractional" && !c.on.risk_per_trade ? "fixed_notional" : c.v.sizing_method.method);
  const SUM = {
    sizing_method: (v, c) => ({ fixed_fractional: `${num(c.v.risk_per_trade.pct)} % risk`, fixed_notional: "$" + num(v.notional), volatility_target: `Vol ${num(v.position_vol_pct)} %` }[method(c)] || CHOICES[v.method]), kelly: (v) => num(v.fraction) + " ×",
    default_stop: (v) => (v.type === "atr" ? num(v.atr_mult) + " × ATR" : v.type === "fixed_pct" ? pct(v) : "Swing"),
    min_reward_risk: (v) => num(v.r) + " R", max_open_positions: (v) => String(v.n),
    gross_net: (v) => `${num(v.gross_pct)} / ${num(v.net_pct)} %`, correlation_cap: (v) => "over " + num(v.threshold),
    drawdown_tiers: (v) => `${num(v.tier1_dd)} / ${num(v.tier2_dd)} / ${num(v.kill_dd)} %`, cooldown: (v) => `${v.losses} → ${v.bars} bars`,
    max_trades: (v) => `${v.n} a ${v.period}`, vol_targeting: (v) => num(v.target_pct) + " %",
    commission: (v) => (v.mode === "pct" ? pct(v) : "$" + num(v.per_share)), spread: (v) => num(v.bps) + " bps", slippage: (v) => num(v.bps) + " bps",
    gap_fills: () => "at open",
    cfd_commission: (v) => num(v.commission_pct) + " %", cfd_spread: (v) => num(v.spread_bps) + " bps", cfd_financing: (v) => num(v.benchmark_pct + v.markup_pct) + " % a year",
    cfd_leverage: (v) => num(v.leverage) + " ×", fx_leverage: (v) => num(v.leverage) + " ×",
    fx_commission: (v) => (v.commission_bps === undefined ? `$${num(v.commission_per_lot)} a lot` : num(v.commission_bps) + " bps"),
    fx_spread: (v) => num(v.spread_bps) + " bps", fx_slippage: (v) => num(v.slippage_bps) + " bps",
    fx_swap: (v) => { const n = new Set([...Object.keys(v.swap_long_pts), ...Object.keys(v.swap_short_pts)]).size; return n ? `${n} pair${n > 1 ? "s" : ""}` : "None"; },
  };
  const value = (c, k) => (!c.on[k] ? "Off" : SUM[k] ? SUM[k](c.v[k], c) : c.v[k].pct !== undefined ? pct(c.v[k]) : "On");

  /* settings the chosen method does not use */
  function unused(c, k, n) {
    const v = c.v[k];
    if (k === "sizing_method") {
      const m = method(c), uses = { notional: ["fixed_notional"], position_vol_pct: ["volatility_target"], pct: ["fixed_fractional", "fractional_kelly"] }[n];
      return !!uses && !uses.includes(m);
    }
    if (k === "default_stop") return (n === "atr_mult" && v.type === "fixed_pct") || (n === "atr_n" && v.type === "fixed_pct") || (n === "pct" && v.type !== "fixed_pct");
    if (k === "commission") return (n === "pct" && v.mode !== "pct") || (n === "per_share" && v.mode !== "per_share");
    return v[n] === undefined;                  // the forex commission model not in use
  }

  const tiersBroken = (c) => { const d = c.v.drawdown_tiers; return !(d.tier1_dd < d.tier2_dd && d.tier2_dd < d.kill_dd); };   // refused on save, also when the rule is off
  const stopPct = (c) => { const s = c.v.default_stop; return !c.on.default_stop ? mkt(c).own : s.type === "atr" ? s.atr_mult * mkt(c).atr : s.type === "fixed_pct" ? s.pct : mkt(c).swing; };
  const tooFar = (c) => c.on.max_stop_distance && c.on.default_stop && stopPct(c) > c.v.max_stop_distance.pct + 1e-9;
  /* cap on all open positions together; the sample trades are all long, so net = gross */
  const lev = (c) => (c.instr === "fx" ? c.v.fx_leverage.leverage : c.instr === "cfd" ? c.v.cfd_leverage.leverage : 1);      // multiplies the size limits; shares are bought with own money
  const grossPct = (c) => Math.min(100, c.on.gross_net ? Math.min(c.v.gross_net.gross_pct, c.v.gross_net.net_pct) : Infinity) * lev(c);
  function sizePct(c) {
    if (tooFar(c)) return 0;
    const v = c.v, m = method(c);
    let z = m === "fixed_notional" ? v.sizing_method.notional / c.cap * 100
      : m === "volatility_target" ? v.sizing_method.position_vol_pct / mkt(c).vol * 100
      : m === "fractional_kelly" ? Math.min(v.kelly.fraction * 40, v.kelly.cap_pct / stopPct(c) * 100)
      : v.risk_per_trade.pct / stopPct(c) * 100;
    if (c.on.vol_targeting) z *= v.vol_targeting.target_pct / mkt(c).vol;
    if (c.on.max_position) z = Math.min(z, v.max_position.pct * lev(c));
    if (c.on.max_per_symbol) z = Math.min(z, v.max_per_symbol.pct * lev(c));
    if (c.on.max_heat) z = Math.min(z, v.max_heat.pct / stopPct(c) * 100);
    return Math.min(z, grossPct(c));
  }
  const skipped = (c) => (tooFar(c) ? "Trade skipped: stop too far" : sizePct(c) > 0 ? "" : "Trade skipped: no room left");
  const lossPct = (c) => Math.min(sizePct(c) * stopPct(c) / 100, 100);
  function streak(c) {
    const d = c.v.drawdown_tiers, on = c.on.drawdown_tiers, risk = lossPct(c), a = [100];
    let e = 100;
    while (risk && a.length < 61) {
      const f = 100 - e;
      if (on && f >= d.kill_dd) break;
      const m = !on || f < d.tier1_dd ? 1 : f < d.tier2_dd ? d.tier1_mult : d.tier2_mult;
      if (m === 0) break;
      e -= e * risk * m / 100;
      a.push(e);
    }
    return a;
  }
  /* how many positions fit at once: position limit, heat limit and the cap on total value */
  function openFit(c) {
    const size = sizePct(c), risk = lossPct(c), gross = grossPct(c), slots = c.on.max_open_positions ? c.v.max_open_positions.n : Infinity;
    const heat = c.on.max_heat && size ? Math.floor(c.v.max_heat.pct / risk + 1e-9) : Infinity, cap = size ? Math.floor(gross / size + 1e-9) : Infinity;
    const fit = size ? Math.min(slots, heat, cap) : 0;
    return { fit, n: Math.min(40, slots < Infinity ? slots : fit < Infinity ? fit + 2 : 12),
      text: skipped(c) || (slots < Infinity ? `${fit} of ${slots} trades fit` : fit < Infinity ? `${fit} trades fit, no position limit` : "No position limit"),
      at: cap < Math.min(slots, heat) ? gross / size * risk : 0,          // only when total value is what stops the next trade
      cap: gross === lev(c) * 100 ? (lev(c) > 1 ? `Leverage ${num(lev(c))} ×` : "All your money") : `Exposure cap ${num(gross)} %` };
  }
  /* price distance (%) -> height: ever rising but bounded, so any stop and target fit */
  const soft = (span, half) => (x) => 10 + span * x / (x + half);
  const STOP = soft(126, 20), GOAL = soft(98, 10);

  function trade(c) {
    const why = skipped(c), sp = stopPct(c), zoom = 4 / mkt(c).atr, sh = c.on.default_stop ? STOP(sp * zoom) : 0, r = c.on.min_reward_risk ? c.v.min_reward_risk.r : 0, th = r ? GOAL(r * sp * zoom) : 0;
    const E = 128, size = sizePct(c), z = size ? clamp(size * 2 / lev(c), 2, 200) : 0, good = why ? C.off : C.good, red = why ? C.off : C.bad, loss = lossPct(c) * c.cap / 100;
    return { fig: why || `Lose ${money(loss)}${r ? ` · Win ${money(loss * r)}` : ""}`,
      paths: [P(box(190, E - th, 180, th), zone(good), good, 1), P(box(190, E, 180, sh), zone(red), red, 1),
        P(poly([[8, 112], [30, 120], [52, 100], [76, 138], [100, 118], [128, 146], [156, 122], [190, E]]), 0, C.text, 1.8), P(hl(E, 190, 370), 0, C.text, 1, "2 3"),
        P(box(404, 220 - z, 34, z), C.accent), P(box(404, 20, 34, 200), 0, C.border, 1), P(c.on.max_position ? hl(220 - clamp(c.v.max_position.pct * 2, 2, 200), 396, 446) : "", 0, C.warn, 2)],
      labels: [["Entry", 186, E + 16, "end"], sh ? [`Stop −${num(f1(sp))} %`, 280, E + sh / 2, "mid"] : ["Stop: Off", 280, E + 20, "mid"],
        r ? [`Target ${num(r)} R`, 280, E - th / 2, "mid"] : ["Target: Off", 280, E - 20, "mid"], [c.instr === "fx" ? lots(size * c.cap / 100) : `Size ${Math.round(size)} %`, 421, 232, "mid"]] };
  }

  function open(c) {
    const q = openFit(c), risk = lossPct(c), heat = c.v.max_heat.pct, on = c.on.max_heat;
    const k = 440 / (Math.max(on ? heat : 0, risk * q.n, 0.01) * 1.08), x = 8 + heat * k;
    let a = "", b = "";
    for (let i = 0; i < q.n; i++) { const d = box(8 + i * risk * k + 1, 60, Math.max(risk * k - 3, 0.5), 120); if (i < q.fit) a += d; else b += d; }
    return { fig: q.text, paths: [P(a, C.accent), P(b, C.off), P(on ? vl(x, 30, 188) : "", 0, C.warn, 2.5), P(q.at ? vl(8 + q.at * k, 52, 188) : "", 0, C.text, 2, "5 3")],
      labels: [[q.at ? q.cap + " (dashed line)" : "One block is one trade", 8, 196], on ? [`Heat limit ${num(heat)} %`, x, 18, x > 300 ? "end" : ""] : ["Heat limit: Off", 448, 18, "end"]] };
  }

  /* labels of one column: at least 17 units apart, inside the drawing */
  function apart(labels) {
    const l = [...labels].sort((a, b) => a[2] - b[2]).map((q) => [...q]);
    l.forEach((q, i) => { if (i) q[2] = Math.max(q[2], l[i - 1][2] + 17); });
    for (let i = l.length - 1, max = 231; i >= 0; max = l[i--][2] - 17) l[i][2] = Math.min(l[i][2], max);
    return l;
  }
  function losses(c) {
    const e = streak(c), n = e.length - 1, d = c.v.drawdown_tiers, on = c.on.drawdown_tiers;
    const lim = [["daily_loss", "day"], ["weekly_loss", "week"], ["monthly_loss", "mth"]].filter(([k]) => c.on[k]);
    const deep = Math.max(100 - e[n], 4, ...(on ? [d.tier1_dd, d.tier2_dd, d.kill_dd] : []), ...lim.map(([k]) => c.v[k].pct)) * 1.12;
    const y = (f) => 24 + f / deep * 186, x = (i) => 40 + i * 408 / Math.max(n, 1);
    let s = `M${x(0)} ${y(0)}`;
    for (let i = 1; i <= n; i++) s += `H${f1(x(i))}V${f1(y(100 - e[i]))}`;
    return { fig: skipped(c) || (n >= 60 ? "60+ losses" : `${n} losses`) + (on ? " until trading stops" : " in a row"),
      paths: [P(s, 0, on && tiersBroken(c) ? C.bad : C.accent, 2), P(on ? hl(y(d.tier1_dd), 40, 448) : "", 0, C.warn, 1, "5 4"), P(on ? hl(y(d.tier2_dd), 40, 448) : "", 0, C.warn, 1, "5 4"),
        P(on ? hl(y(d.kill_dd), 40, 448) : "", 0, C.bad, 2), P(lim.map(([k]) => hl(y(c.v[k].pct), 6, 24)).join(""), 0, C.text, 2), P(hl(y(0), 40, 448), 0, C.border, 1)],
      labels: [...apart([[money(c.cap), 448, 12, "end chip"], ...(on ? [[`cut ${num(d.tier1_dd)} %`, 448, y(d.tier1_dd) - 9, "end chip"], [`cut ${num(d.tier2_dd)} %`, 448, y(d.tier2_dd) - 9, "end chip"],
        [`stop ${num(d.kill_dd)} %`, 448, y(d.kill_dd) + 11, "end chip"]] : [["Drawdown tiers: Off", 448, 220, "end"]])]), ...apart(lim.map(([k, t]) => [t, 2, y(c.v[k].pct) - 9]))] };
  }

  /* one $2,000 round trip: 20 shares at $100 (forex: 0.02 lots), two fills */
  function costs(c) {
    const v = c.v, m = v.commission, fc = v.fx_commission, cfd = c.instr === "cfd", fx = c.instr === "fx";
    const side = cfd ? v.cfd_commission.commission_pct * 20 : !fx ? (c.on.commission ? Math.max(m.min_fee, (m.mode === "pct" ? m.pct : m.per_share) * 20) : 0)
      : fc.commission_bps === undefined ? fc.commission_per_lot * 0.02 : Math.max(fc.min_commission, fc.commission_bps * 0.2);
    const spread = cfd ? v.cfd_spread.spread_bps : fx ? v.fx_spread.spread_bps : c.on.spread ? v.spread.bps : 0;
    const slip = fx ? v.fx_slippage.slippage_bps : c.on.slippage ? v.slippage.bps : 0;
    const parts = [["Commission", side * 2, C.accent], ["Spread", spread * 0.2, C.second], ["Slippage", slip * 0.4, C.third]];
    const f = v.cfd_financing, night = cfd ? [[`Plus $${((f.benchmark_pct + f.markup_pct) * 20 / 360).toFixed(2)} a night (long), $${((f.markup_pct + f.borrow_pct - f.benchmark_pct) * 20 / 360).toFixed(2)} (short)`.replace(/\$-/g, "−$"), 8, 216]] : [];
    const sum = parts.reduce((a, q) => a + q[1], 0), span = Math.max(sum * 1.1, 6);
    let x = 8;
    return { fig: `$${sum.toFixed(2)} per round trip`, paths: parts.map(([, v, col]) => { const w = v / span * 440, d = box(x, 70, w - 1, 90); x += w; return P(d, col); }),
      labels: [[`Cost of a $2,000 trade${fx ? " (0.02 lots)" : ""}`, 8, 40], ...parts.map(([l, v], i) => [l + (v ? ` $${v.toFixed(2)}` : ": Off"), 8 + i * 150, 192, "sw" + i]), ...night] };
  }

  const DRAW = [["Trade", trade], ["Open trades", open], ["Losing streak", losses], ["Costs", costs]];

  /* the settings of a rule that leave every drawing the same over their whole slider: say so, or a drag looks broken */
  function undrawn(c, rule) {
    if (!c.on[rule.key]) return "";
    const look = (t) => JSON.stringify(DRAW.map(([, fn]) => fn(t)));
    const ps = rule.params.filter((p) => !unused(c, rule.key, p.name));
    const dead = ps.filter((p) => {
      const f = FIELDS[`${rule.key}.${p.name}`] || [];
      const all = p.type === "choice" ? p.options : p.type === "bool" ? [false, true] : f.length > 1 ? Array.from({ length: Math.round((f[2] - f[1]) / f[3]) + 1 }, (_, i) => f[1] + i * f[3]) : [];
      const k = p.rule || rule.key, seen = all.map((x) => look({ ...c, v: { ...c.v, [k]: { ...c.v[k], [p.name]: x } } }));
      return seen.every((s) => s === seen[0]);
    });
    if (!dead.length) return ps.length ? "" : "This rule is not drawn";
    return dead.length < ps.length ? "Not drawn: " + dead.map((p) => (FIELDS[`${rule.key}.${p.name}`] || [p.label || p.name])[0]).join(", ") : "This rule does not change the drawings with these settings";
  }

  STM.risk = { FIELDS, EXTRA, CHOICES, DRAW, value, method, unused, tiersBroken, undrawn, sizePct, lossPct, streak, openFit };
})();
