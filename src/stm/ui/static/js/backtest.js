/* Screen 3 · Backtest */
(function () {
  "use strict";
  const { api, runJob, toast, fmt, nav } = STM;
  const $ = (id) => document.getElementById(id);
  const S = { spec: null, presets: [], baseValues: {}, profile: null, last: null, pinned: null, runToken: 0, timer: null,
              mkt: null };
  let restored = null;        // what a saved run carries that has no control here (shorts, symbols, old version)
  let jobId = null;           // the running backtest
  let sort = { key: "entry_time", dir: 1 };
  const forex = () => !!S.mkt && S.mkt.asset === "forex";
  const EXIT = { stop: "Stop", target: "Target", trail: "Trail", exit_signal: "Exit signal", end_of_data: "End of data", session_close: "Session close",
                 margin_call: "Margin call", delisted: "Delisted" };

  /* ---------- loading ---------- */
  async function loadMarkets() {
    const ms = await api.get("/api/markets");
    const want = nav.param("market") || nav.recall("market", null);
    $("mkt").innerHTML = ms.filter((m) => !m.unsupported).map((m) => `<option value="${fmt.esc(m.id)}">${fmt.esc(m.label)} · ${m.symbols} sym · ${m.mode === "intraday" ? (m.n_days > 1 ? m.n_days + "d" : "1d") : m.years + "y"}${m.timeframe !== "1Day" ? " · " + m.timeframe : ""}</option>`).join("")
      || `<option value="">(no markets: generate one on the Market screen)</option>`;
    if (want && ms.some((m) => m.id === want)) $("mkt").value = want;
  }

  async function loadStrategies() {
    const ss = await api.get("/api/strategies");
    const mine = ss.filter((s) => s.source === "mine"), lib = ss.filter((s) => s.source === "library");
    const opt = (s) => `<option value="${fmt.esc(s.id)}">${fmt.esc(s.id)}</option>`;
    $("strat").innerHTML = (mine.length ? `<optgroup label="Mine">${mine.map(opt).join("")}</optgroup>` : "") +
      `<optgroup label="Library">${lib.map(opt).join("")}</optgroup>`;
    const want = (nav.param("strategy") || nav.recall("strategy", null) || "").split("@")[0];
    if (want && ss.some((s) => s.id === want)) $("strat").value = want;
  }

  async function loadProfiles() {
    const ps = await api.get("/api/risk/profiles");
    $("rprof").innerHTML = ps.map((p) => `<option value="${fmt.esc(p.name)}">${fmt.esc(p.name)}${p.instrument === "cfd" ? " · CFD" : ""}</option>`).join("");
    const want = nav.param("profile") || nav.recall("profile", "Normal");
    if (ps.some((p) => p.name === want)) $("rprof").value = want;
  }

  async function onStrategy(name) {
    const id = $("strat").value;
    nav.remember("strategy", id);
    const d = id.includes("+") ? { params: [], values: {} } : await api.get(`/api/strategies/${encodeURIComponent(name || id)}`);
    S.spec = d;
    S.baseValues = Object.assign({}, d.values);
    S.presets = id.includes("+") ? [] : await api.get(`/api/strategies/${encodeURIComponent(id)}/presets`);
    $("pre").innerHTML = `<option value="">defaults</option>` + S.presets.map((p) => `<option value="${fmt.esc(p.label)}">@${fmt.esc(p.label)}</option>`).join("");
    const wantPreset = (nav.param("strategy") || "").split("@")[1];
    if (wantPreset && S.presets.some((p) => p.label === wantPreset)) $("pre").value = wantPreset;
    renderParams(currentPresetValues());
    tickRules();
  }

  async function onMarket() {
    nav.remember("market", $("mkt").value);
    S.mkt = null;
    if ($("mkt").value) { try { S.mkt = await api.get(`/api/markets/${encodeURIComponent($("mkt").value)}`); } catch (e) { /* none */ } }
    tickRules();
    marketDates();
  }

  /* the date pickers cover the chosen market only */
  function marketDates() {
    ["from", "to"].forEach((id) => {
      const el = $(id);
      el.min = S.mkt && S.mkt.first ? String(S.mkt.first).slice(0, 10) : "";
      el.max = S.mkt && S.mkt.last ? String(S.mkt.last).slice(0, 10) : "";
      if (el.value && el.min && (el.value < el.min || el.value > el.max)) el.value = "";
    });
  }

  /* intrabar and ticks exist for forex markets only; tick UI only for intraday strategies on intraday markets */
  function tickRules() {
    const fx = forex();
    riskLink();
    $("intrabar").parentElement.hidden = !fx;
    if (!S.spec) return;
    const needs = !!S.spec.needs_intraday, m = S.mkt;
    const ui = needs && fx && !!m.intraday;
    $("dmode-box").hidden = !$("intrabar").checked || !ui;
    const why = needs && m && !m.intraday ? "Needs an intraday market."
      : !needs && fx && m.intraday ? "Ticks are not used: this strategy is not intraday." : "";
    $("tick-reason").textContent = why;
    $("tick-reason").hidden = !why;
    $("sec-exec").hidden = !fx && !why;
  }

  function currentPresetValues() {
    const label = $("pre").value;
    const p = S.presets.find((x) => x.label === label);
    return Object.assign({}, S.baseValues, p ? p.values : {});
  }

  /* ---------- parameter controls, built from the spec ---------- */
  function renderParams(values) {
    const box = $("params");
    box.innerHTML = "";
    (S.spec.params || []).forEach((p) => {
      const v = values[p.name] !== undefined ? values[p.name] : p.default;
      const id = "p_" + fmt.esc(p.name);
      const wrap = document.createElement("div");
      if (p.type === "bool") {
        wrap.innerHTML = `<label class="chk" for="${id}"><input id="${id}" data-param="${fmt.esc(p.name)}" type="checkbox"${v ? " checked" : ""}>${fmt.esc(p.label || p.name)}</label>`;
      } else if (p.type === "choice") {
        wrap.innerHTML = `<label class="lbl" for="${id}">${fmt.esc(p.label || p.name)}</label><select id="${id}" data-param="${fmt.esc(p.name)}" class="fld">` +
          p.options.map((o) => `<option${String(o) === String(v) ? " selected" : ""}>${fmt.esc(o)}</option>`).join("") + `</select>`;
      } else {
        const step = p.step || (p.type === "int" ? 1 : niceStep(p.min, p.max));
        const min = p.min !== null && p.min !== undefined ? p.min : 0;
        const max = p.max !== null && p.max !== undefined ? p.max : Math.max(1, v * 3);
        wrap.className = "pill";
        wrap.innerHTML = `<input id="${id}" data-param="${fmt.esc(p.name)}" data-type="${p.type}" type="range" class="rng" min="${min}" max="${max}" step="${step}" value="${v}">
          <label class="fl" for="${id}">${fmt.esc(p.label || p.name)}</label><input class="fld num" inputmode="decimal" id="${id}_v" aria-label="${fmt.esc(p.label || p.name)} value">`;
        const el = wrap.firstElementChild;
        el.addEventListener("pointerdown", () => { el.step = step; });      // a typed value may have freed the step
        wrap.lastElementChild.addEventListener("change", (e) => typeValue(el, p, e.target));
      }
      wrap.title = p.help || fallbackHelp(p);
      box.appendChild(wrap);
      const el = wrap.querySelector("input[type=range]");
      if (el) setRange(el, v);
    });
    box.querySelectorAll("[data-param]").forEach((el) => {
      showVal(el);
      el.addEventListener("input", () => { showVal(el); markModified(); scheduleLive(); });
      el.addEventListener("change", () => { markModified(); scheduleLive(); });
    });
    markModified();
  }

  /* a typed value: only the strategy's own limits apply, the slider widens to it */
  function typeValue(el, p, box) {
    const v = p.type === "int" ? Math.round(Number(box.value)) : Number(box.value), lo = p.min ?? -Infinity, hi = p.max ?? Infinity;
    if (box.value.trim() === "" || !Number.isFinite(v) || v < lo || v > hi) { toast(`${p.label || p.name}: must be a number${lo > -Infinity ? ` from ${lo}` : ""}${hi < Infinity ? ` up to ${hi}` : ""}`, true); showVal(el); return; }
    setRange(el, v);
    el.dispatchEvent(new Event("input"));
  }

  /* set a slider without letting its step or bounds change the value */
  function setRange(el, v) {
    el.value = v;
    if (Number(el.value) === Number(v)) return;
    el.min = Math.min(el.min, v); el.max = Math.max(el.max, v); el.step = "any"; el.value = v;
  }

  /* no help from the strategy: say so, so the missing text is not mistaken for a real hint */
  function fallbackHelp(p) {
    const d = p.type === "bool" ? (p.default ? "on" : "off") : p.default;
    const kind = { bool: "Yes/No", int: "Whole number", float: "Number" }[p.type];
    const what = !kind ? `One of ${(p.options || []).join(", ")}`
      : kind + (p.type !== "bool" && p.min != null && p.max != null ? ` ${p.min} to ${p.max}` : "");
    return `No description from the strategy. ${what} · default ${d}.`;
  }

  function niceStep(min, max) {
    const span = (max || 1) - (min || 0);
    return span <= 1 ? 0.01 : span <= 10 ? 0.05 : span <= 100 ? 0.5 : 1;
  }

  function showVal(el) {
    if (el.type !== "range") return;
    const out = document.getElementById(el.id + "_v");
    if (out) out.value = String(el.dataset.type === "int" ? parseInt(el.value, 10) : parseFloat(el.value));
  }

  function paramValues() {
    const out = {};
    $("params").querySelectorAll("[data-param]").forEach((el) => {
      const k = el.dataset.param;
      if (el.type === "checkbox") out[k] = el.checked;
      else if (el.tagName === "SELECT") out[k] = el.value;
      else out[k] = el.dataset.type === "int" ? parseInt(el.value, 10) : parseFloat(el.value);
    });
    return out;
  }

  function markModified() {
    const want = currentPresetValues(), now = paramValues();
    const mod = Object.keys(now).some((k) => want[k] !== undefined && String(want[k]) !== String(now[k]) &&
      !(typeof now[k] === "number" && Math.abs(now[k] - Number(want[k])) < 1e-9));
    $("pre-mod").hidden = !mod;
  }

  /* on a forex market the Risk screen opens with the rows forex uses */
  function riskLink() { if (S.profile) $("risk-link").href = `/robustness/risk?profile=${encodeURIComponent(S.profile.name)}${forex() ? "&group=fx" : ""}`; }

  /* ---------- risk profile: it also decides Shares / CFD, sizing and costs ---------- */
  async function onProfile() {
    nav.remember("profile", $("rprof").value);
    S.profile = await api.get(`/api/risk/profiles/${encodeURIComponent($("rprof").value)}`);
    riskLink();
    ownRisk(null);
  }

  /* a restored run may carry its own sizing and costs: kept for its re-runs until the profile changes or Reset */
  function ownRisk(own) {
    if (restored) restored.own = own;
    const n = own ? Object.entries(own.overrides).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`) : [];
    if (own && own.instrument !== "fx" && own.instrument !== S.profile.instrument) n.push(own.instrument === "cfd" ? "as CFD" : "as shares");
    $("risk-link").hidden = !n.length;
    $("risk-link").textContent = "Own values of this run ›";
    $("risk-link").dataset.tip = `This run changed the profile: ${n.join(", ")}. Reset goes back to the profile.`;
  }

  async function savePreset() {
    const id = $("strat").value;
    let label = "";
    const ok = await STM.ask({ title: "Save preset", confirmLabel: "Save",
      fields: [{ name: "label", label: "Preset name (letters, digits, _ -)", value: "my_preset" }],
      onConfirm: async (c) => {
        label = c.values().label;
        if (!label) throw new Error("Enter a name");
        await api.post(`/api/strategies/${encodeURIComponent(id)}/presets`, { label, values: paramValues() });
        return true;
      } });
    if (!ok) return;
    toast(`Saved ${id}@${label}`);
    S.presets = await api.get(`/api/strategies/${encodeURIComponent(id)}/presets`);
    $("pre").innerHTML = `<option value="">defaults</option>` + S.presets.map((p) => `<option value="${fmt.esc(p.label)}">@${fmt.esc(p.label)}</option>`).join("");
    $("pre").value = label;
    markModified();
  }

  /* ---------- running ---------- */
  function body(save) {
    const r = restored || {}, own = r.own || { overrides: {}, instrument: null };       // null: what the profile trades
    return { strategy: r.strategy || $("strat").value, market_id: $("mkt").value,
             params: (S.spec.params || []).length ? paramValues() : r.params || {},
             profile: $("rprof").value, overrides: own.overrides, instrument: own.instrument, intrabar: forex() && $("intrabar").checked, decision_mode: $("dmode").value,
             start: $("from").value || null, end: $("to").value || null,
             shorts: r.shorts !== false, on_close: !!r.on_close, symbols: r.symbols || null,
             save, baseline: save, notes: $("pre").value ? `preset @${$("pre").value}` : "" };
  }

  const datesOk = () => !($("from").value && $("to").value && $("from").value > $("to").value);

  function running(on) {
    $("run").classList.toggle("busy", on && S.saving);
    $("run").disabled = on && S.saving;
    $("cancel-run").hidden = !on;
    $("cancel-run").disabled = false;
    $("run-prog").hidden = !on;
    $("run-prog").firstElementChild.style.width = "0";
    $("results").style.opacity = on ? ".55" : "";
  }

  async function run(save) {
    if (!$("mkt").value) return toast("Generate a market on the Market screen first", true);
    $("date-err").hidden = datesOk();
    if (!datesOk()) return;
    const token = ++S.runToken;
    twinClose();
    S.saving = save;
    jobId = null;
    running(true);
    try {
      const res = await runJob("/api/backtest", body(save), (j) => {
        if (token !== S.runToken) return;
        jobId = j.id;
        $("run-info").textContent = j.message || "";
        $("run-prog").firstElementChild.style.width = (j.progress * 100).toFixed(0) + "%";
      });
      if (token !== S.runToken) return;          // a newer run superseded this one
      S.last = res;
      render(res);
      $("run-info").textContent = res.run_id ? `saved ${res.run_id}` : "live preview (not saved) · Run saves";
    } catch (e) {
      if (token !== S.runToken) return;          // replaced previews end silently
      $("run-info").textContent = e.message === "cancelled" ? "Cancelled." : `Run failed: ${e.message}`;
      if (e.message !== "cancelled") toast(`Run failed: ${e.message}`, true);
    } finally {
      if (token === S.runToken) running(false);
    }
  }

  function scheduleLive() {
    twinClose();
    $("date-err").hidden = datesOk();
    if (!$("live").checked || !S.last || !datesOk()) return;
    clearTimeout(S.timer);
    S.timer = setTimeout(() => run(false), 600);
  }

  /* ---------- restore a saved run (Runs screen: Open in Backtest) ---------- */
  async function restore(runId) {
    twinClose();
    const st = await api.get(`/api/runs/${encodeURIComponent(runId)}/setup`);
    if (st.market_exists) $("mkt").value = st.market_id;
    else toast(`The market of ${runId} was deleted: pick one`, true);
    await onMarket();
    const base = st.base;
    if (!Array.from($("strat").options).some((o) => o.value === base)) $("strat").add(new Option(base, base));
    $("strat").value = base;
    await onStrategy(st.strategy);
    renderParams(Object.assign({}, S.baseValues, st.params));
    const have = await api.get("/api/risk/profiles");
    const [name, version] = st.profile.split("@");
    const current = have.some((p) => p.name === name && String(p.version) === version);
    if (!current) $("rprof").add(new Option(st.profile, st.profile));
    $("rprof").value = current ? name : st.profile;
    await onProfile();
    $("intrabar").checked = st.intrabar;
    $("dmode").value = st.decision_mode;
    $("from").value = st.start || "";
    $("to").value = st.end || "";
    restored = { strategy: st.strategy, params: st.params, shorts: st.shorts, on_close: st.on_close, symbols: st.symbols };
    ownRisk({ overrides: st.overrides, instrument: st.instrument });
    tickRules();
    const d = await api.get(`/api/runs/${encodeURIComponent(runId)}`);
    if (d.chart) { S.last = { run_id: runId, summary: d.summary, chart: d.chart, trades: d.trades || [] }; render(S.last); }
    const extra = [!st.shorts && "shorts off", st.on_close && "fills on close", st.symbols && `${st.symbols.length} symbols`,
                   st.strategy !== base && `version ${st.strategy.split("@")[1]}`].filter(Boolean);
    $("run-info").textContent = `restored ${runId}${extra.length ? " (" + extra.join(", ") + ")" : ""} · Run to re-run`;
  }

  /* ---------- trades: sortable, click for the candles ---------- */
  const TRADE_TEXT = ["entry_time", "when", "symbol", "side", "true_regime", "exit_reason"], DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  /* weekday and time of the entry (market time); `when` sorts by both */
  const entryTime = (t) => { const s = String(t.entry_time), d = (new Date(s.slice(0, 10) + "T00:00Z").getUTCDay() + 6) % 7, hm = s.slice(11, 16); return { when: d + hm, at: DAYS[d] + (hm && hm !== "00:00" ? ` ${hm}` : "") }; };
  function sortedTrades() {
    const tr = (S.shown.trades || []).map((t, i) => Object.assign({ _i: i }, t, entryTime(t)));
    const k = sort.key;
    tr.sort((a, b) => (TRADE_TEXT.includes(k) ? String(a[k] ?? "").localeCompare(String(b[k] ?? "")) : (a[k] ?? -Infinity) - (b[k] ?? -Infinity)) * sort.dir);
    return tr;
  }

  function drawTrades() {
    const none = S.shown.summary.no_trades;
    document.querySelectorAll("#trades-head th").forEach((th) => {
      const b = th.querySelector("[data-sort]"), on = b.dataset.sort === sort.key;
      if (on) th.setAttribute("aria-sort", sort.dir > 0 ? "ascending" : "descending"); else th.removeAttribute("aria-sort");
      b.textContent = b.textContent.replace(/ [▲▼]$/, "") + (on ? (sort.dir > 0 ? " ▲" : " ▼") : "");
    });
    const action = !none ? "" : none.code === "intraday" ? ` <button type="button" class="linkbtn" data-act="market">Pick a market</button>`
      : none.code === "blocked" && S.shown.run_id && ((S.shown.summary.risk_metrics || {}).shown || {}).blocked !== false ? ` <a href="/robustness/risk?run=${S.shown.run_id}">See blocked</a>` : "";
    const short = ((S.shown.summary.market || {}).regimes || {}).too_short;       // under 60 days no regime is known
    const state = (g) => (short || !g ? "–" : `<span class="sq" style="background:${SVGCharts.REGIME[g] || "#3f3f46"}"></span>${fmt.esc(g[0].toUpperCase() + g.slice(1))}`);
    const inR = (v, text) => (v === null ? `<span data-tip="No R: this trade had no stop, so its risk is unknown.">–</span>` : text(v));
    $("trades").innerHTML = sortedTrades().map((t) => `<tr data-i="${t._i}" tabindex="0"><td class="num">${String(t.entry_time).slice(0, 10)}</td><td class="num muted">${t.at}</td><td>${fmt.esc(t.symbol)}</td><td>${t.side === "short" ? "Short" : "Long"}</td><td class="mstate">${state(t.true_regime)}</td>
      <td class="num ${fmt.cls(t.r)}">${inR(t.r, fmt.r)}</td><td class="num ${fmt.cls(t.pnl)}">${t.pnl >= 0 ? "+" : "−"}${Math.abs(Math.round(t.pnl))}</td>
      <td class="num muted">${inR(t.mae_r, (v) => v.toFixed(1))}</td><td class="num muted">${inR(t.mfe_r, (v) => (v >= 0 ? "+" : "") + v.toFixed(1))}</td>
      <td class="muted">${EXIT[t.exit_reason] || fmt.esc(t.exit_reason)}</td></tr>`).join("")
      || `<tr><td colspan="10" class="muted" style="white-space:normal">${fmt.esc(none ? none.text : "No trades.")}${action}</td></tr>`;
    markTrade(open);
  }

  async function openTrade(index) {
    return STM.tradeView.open(S.shown.trade_run || S.shown.run_id, index);
  }

  /* the open trade's row */
  let open = null;
  function markTrade(index) {
    open = index;
    markFig();
    document.querySelectorAll("#trades tr[data-i]").forEach((r) => { const on = Number(r.dataset.i) === index; r.classList.toggle("sel", on); if (on) r.setAttribute("aria-current", "true"); else r.removeAttribute("aria-current"); });
  }
  function focusTrade(index) {
    const row = document.querySelector(`#trades tr[data-i="${index}"]`);
    if (row) { row.focus({ preventScroll: true }); row.scrollIntoView({ block: "nearest" }); }
  }

  /* ---------- rendering ---------- */
  const { P, C, zone, box, hl, vl, poly, clamp } = STM.draw;
  let figs = [], fig = 0;            // the six figures of the shown run, and the one explained in the panel

  /* the figures with their weak / average / good limits: [weak below, good above] */
  function figures(res) {
    const k = res.summary.kpi, short = k.days !== undefined && k.days < 60, years = (k.days || 252) / 252;
    const good = Math.max(1, Math.round((1.04 ** years - 1) * 100));         // net profit: 4 % a year over the length of the run
    const pc = (x) => (x === null || x === undefined ? "–" : Math.round(x) + " %");
    return [
      ["Net profit", k.net_profit_pct, (x) => fmt.pct(x, short ? 2 : 1), [0, good], " %", "What was left after all costs."],
      ["Yearly growth", short ? null : k.cagr_pct, fmt.pct, [3, 8], " %", "The steady yearly rate with the same end result (CAGR)."],
      ["Worst fall", k.max_drawdown_pct, fmt.upct, [-30, -15], " %", "The largest drop from a peak to a low (max drawdown)."],
      ["Sharpe", short ? null : k.sharpe, fmt.num, [0.5, 1], "", "Return for each unit of up and down movement."],
      ["Trades", k.trades, String, [30, 100], "", "Closed trades. With few of them, luck decides the result."],
      ["Win rate", k.win_rate_pct, pc, [35, 50], " %", "Share of trades that made money. A low one is fine when wins are larger than losses."],
    ].map(([l, x, f, b, unit, hint]) => {
      const rated = x !== null && x !== undefined && k.trades > 0, band = !rated ? null : x < b[0] ? 0 : x < b[1] ? 1 : 2;
      return { l, x, v: f(x), hint, band, at: rated ? clamp(33.3 + 33.3 * (x - b[0]) / (b[1] - b[0]), 2, 98) : null,
        word: band === null ? (short && x === null ? "Needs 60+ days" : "Not rated") : ["Weak", "Average", "Good"][band],
        bands: `Weak below ${b[0]}${unit}, good above ${b[1]}${unit}`.replace(/ -/g, " −") };
    });
  }

  function drawFigs() {
    const pinned = S.pinned ? figures(S.pinned) : [];
    $("figs").innerHTML = figs.map((g, i) => `<button type="button" class="fig" data-fig="${i}" aria-pressed="${open === null && i === fig}" aria-label="${g.l} ${g.v}, ${g.word}"><span class="l">${g.l}</span><span class="v num">${g.v}</span>
      <span class="scale"><i></i><i></i><i></i>${pinned[i] && pinned[i].at !== null ? `<b class="pin" style="left:${pinned[i].at}%"></b>` : ""}${g.at === null ? "" : `<b style="left:${g.at}%"></b>`}</span></button>`).join("");
  }

  /* the picked figure; none while a trade is open */
  function markFig() { $("figs").querySelectorAll(".fig").forEach((b, j) => b.setAttribute("aria-pressed", String(open === null && j === fig))); }

  /* explain one figure: gauge and one sentence in the panel, highlight in the chart */
  function pickFig(i) {
    if (!figs[i]) return;
    fig = i;
    const g = figs[i], k = S.shown.summary.kpi, pinned = S.pinned && figures(S.pinned)[i], hist = i >= 4 ? S.shown.summary.detailed.r_histogram || [] : [];
    markFig();
    $("about").innerHTML = `<h2>${g.l}</h2><div class="big num">${g.v}</div>
      <div class="sub num">${[i === 0 && fmt.money(k.net_profit), pinned && `pinned ${pinned.v}`].filter(Boolean).join(", ") || "&nbsp;"}</div>
      <div id="gauge" style="height:80px"></div>
      <div class="mid" style="font-weight:600;color:var(--${["negative", "warning", "positive"][g.band] || "muted"})">${g.word}</div>
      <div class="mid sub">${g.bands}</div><p class="sub" style="margin:8px 0">${g.hint}</p>
      ${hist.length ? `<h2>Trades by result</h2><div id="hist" style="height:110px"></div>` : ""}`;
    STM.draw.show($("gauge"), STM.draw.gauge(g.at, `${g.l} ${g.v}, ${g.word}`));
    if (hist.length) {
      const max = Math.max(1, ...hist.map((b) => b.count)), w = 296 / hist.length, bars = (win) => hist.map((b, n) => (b.from >= 0) === win ? box(n * w + 1, 88 - b.count / max * 80, w - 2, b.count / max * 80) : "").join("");
      STM.draw.show($("hist"), { w: 296, h: 110, aria: "Number of trades by result in R", paths: [P(bars(false), C.bad), P(bars(true), C.good), P(hl(88, 0, 296), 0, C.border, 1)],
        labels: hist.map((b, n) => [b, n]).filter(([b]) => Number.isInteger(b.from) && b.from % 2 === 0).map(([b, n]) => [`${b.from} R`.replace("-", "−"), n * w, 101, n ? "mid muted" : "muted"]) });
    }
    drawEquity();
  }

  /* equity, buy & hold and the pinned run; the picked figure is marked in the chart.
     shortcut: dates are placed by calendar time, curves by bar, so a trade mark can sit a few pixels off */
  function drawEquity() {
    const c = S.shown.chart, eq = c.equity || [], bh = c.buy_hold || [], old = S.pinned ? S.pinned.chart.equity : [], k = S.shown.summary.kpi;
    if (eq.length < 2) { $("equity").innerHTML = `<div class="empty">No equity curve for this run.</div>`; return; }
    const all = [...eq, ...bh, ...old, c.start], hi = Math.max(...all), lo = Math.min(...all), span = hi - lo || 1;
    const Y = (v) => 14 + (hi + span * 0.04 - v) / (span * 1.08) * 258, X = (f) => 6 + f * 988, at = (i) => X(i / (eq.length - 1));
    const line = (e) => poly(e.map((v, i) => [X(i / Math.max(e.length - 1, 1)), Y(v)])), last = eq.length - 1;
    let pk = 0, a = 0, b = 0, dd = 0;
    eq.forEach((v, i) => { if (v >= eq[pk]) pk = i; if (1 - v / eq[pk] > dd) { dd = 1 - v / eq[pk]; a = pk; b = i; } });
    const steady = eq[0] > 0 && eq[last] > 0 ? eq.map((_, i) => eq[0] * (eq[last] / eq[0]) ** (i / last)) : [];
    const sd = steady.length ? Math.sqrt(eq.reduce((q, v, i) => q + (v / steady[i] - 1) ** 2, 0) / eq.length) : 0;
    const t0 = Date.parse(c.first), t1 = Date.parse(c.last) + 864e5, years = (t1 - t0) / 315576e5;
    const ticks = (win) => (S.shown.trades || []).filter((t) => fig === 4 || (win ? t.pnl > 0 : t.pnl < 0)).map((t) => vl(X(clamp((Date.parse(t.entry_time) - t0) / (t1 - t0), 0, 1)), 260, 274)).join("");
    const dots = (pts) => pts.map(([x, y]) => `M${x.toFixed(1)} ${y.toFixed(1)}h0.01`).join(""), end = [at(last) - 2, Y(eq[last])], bend = bh.length ? [at(last) - 2, Y(bh[bh.length - 1])] : null;
    const paths = [
      P(box(at(a), 4, at(b) - at(a), 270), C.bad, 0, 1, "", fig === 2 ? 0.34 : 0.13), P(hl(274, 0, 1000), 0, C.border, 1), P(hl(Y(c.start), 0, 1000), 0, C.border, 1, "4 4"),
      P(fig === 3 && steady.length ? poly([...steady.map((v, i) => [at(i), Y(v * (1 + 2 * sd))]), ...steady.map((v, i) => [at(i), Y(v * (1 - 2 * sd))]).reverse()]) + "z" : "", zone(C.accent)),
      P(bh.length ? line(bh) : "", 0, "#71717a", 1.5), P(old.length ? line(old) : "", 0, C.second, 1.5), P(line(eq), 0, C.accent, 2.2),
      P((fig === 1 || fig === 3) && steady.length ? line(steady) : "", 0, C.text, 1.6, "6 4"),
      P(fig === 0 && bend ? vl(end[0], end[1], bend[1]) : "", 0, C.text, 2, "3 3"),
      P(fig === 0 ? dots([[at(0), Y(eq[0])], end, ...(bend ? [bend] : [])]) : fig === 2 && dd ? dots([[at(a), Y(eq[a])], [at(b), Y(eq[b])]]) : "", 0, C.text, 8),
      P(fig >= 4 ? ticks(true) : "", 0, fig === 4 ? C.text : C.good, 1.4), P(fig === 5 ? ticks(false) : "", 0, C.bad, 1.4)];
    const day = (f) => new Date(t0 + f * (t1 - 864e5 - t0)).toLocaleDateString("en-GB", years > 1 ? { month: "short", year: "numeric", timeZone: "UTC" } : { day: "numeric", month: "short", timeZone: "UTC" });
    const labels = (c.first === c.last ? [0] : [0, 0.25, 0.5, 0.75, 1]).map((f) => [day(f), X(f), 288, `muted ${f === 0 ? "" : f === 1 ? "end" : "mid"}`]);
    if (dd) labels.push([`Worst fall ${fmt.upct(k.max_drawdown_pct)}`, at(a) + (at(a) > 820 ? -4 : 4), 11, at(a) > 820 ? "end" : ""]);
    if (fig === 0 && bend) {
      const gap = (eq[last] - bh[bh.length - 1]) / c.start * 100;
      labels.push([`${Math.abs(gap).toFixed(Math.abs(gap) < 10 ? 1 : 0)} points ${gap < 0 ? "behind" : "ahead"}`, 984, (end[1] + bend[1]) / 2, "end chip"]);
    }
    STM.draw.show($("equity"), { w: 1000, h: 300, paths, labels, aria: `Equity from ${c.first} to ${c.last}: strategy ${fmt.pct(k.net_profit_pct)}, worst fall ${fmt.upct(k.max_drawdown_pct)}` });
  }

  function render(res) {
    const s = res.summary, k = s.kpi, rm = s.risk_metrics;
    const id = (t) => `${t.symbol} ${t.side} ${String(t.entry_time).slice(0, 16).replace("T", " ").replace(" 00:00", "")}`, was = open === null || res.run_id ? null : S.shown.trades[open];
    const same = was ? (res.trades || []).findIndex((t) => id(t) === id(was)) : -1;      // a live re-run keeps the open trade
    if (same < 0) STM.tradeView.close(true);
    S.shown = res;
    ["to-robust", "twin"].forEach((id) => {
      $(id).disabled = !res.run_id || (id === "twin" && !!TW.run);
      $(id).title = res.run_id ? "" : "Run first to save this setup";
    });
    if (TW.shown && TW.shown !== res.run_id) twinClose();
    const ks = s.kill_switch;
    const paused = !ks ? "" : !ks.resume ? `Trading stopped ${ks.first}` : `Paused ${ks.count}×, last ${ks.last}${ks.stopped ? ", still stopped" : ""}`;
    const volume = ((s.meta && s.meta.notes) || []).find((n) => n.startsWith("This strategy uses volume"));
    $("stopped").textContent = [paused, volume].filter(Boolean).join(" · ");
    figs = figures(res);
    drawFigs();
    if (same < 0) pickFig(fig);                 // with a trade open it runs when the trade closes
    const sh = rm.shown || {}, items = [];
    const b = (label, v) => `<span>${label} <b class="num">${v}</b></span>`;
    if (sh.calmar) items.push(b("Calmar", fmt.num(rm.calmar)));
    if (sh.ulcer) items.push(b("Ulcer", fmt.num(rm.ulcer, 1)));
    if (sh.cvar95) items.push(b("CVaR 95 %", fmt.upct(rm.cvar95_pct)));
    if (sh.longest_dd) items.push(b("Longest DD", `${rm.longest_dd_bars} bars`));
    if (sh.max_losing_streak) items.push(b("Max losing streak", rm.max_losing_streak));
    if (sh.risk_of_ruin) items.push(b("Risk of ruin", rm.risk_of_ruin_pct === null ? "–" : rm.risk_of_ruin_pct.toFixed(1) + " %"));
    if (sh.heat) items.push(b("Avg / max heat", `${fmt.num(rm.avg_heat_pct, 1)} / ${fmt.num(rm.max_heat_pct, 1)} %`));
    if (sh.time_in_market) items.push(b("Time in market", Math.round(rm.time_in_market_pct) + " %"));
    // MAE / MFE are shown per trade in the Trades table (design), not in this list
    if (sh.blocked !== false) {
      const href = `/robustness/risk?run=${res.run_id}&profile=${encodeURIComponent($("rprof").value.split("@")[0])}`;
      items.push(`<a ${res.run_id ? `href="${href}"` : ""} title="${res.run_id ? "Open the blocked-trade log" : "Run (saved) to open the log"}">Blocked trades <b class="num">${rm.blocked}${res.run_id ? " ›" : ""}</b></a>`);
    }
    $("riskstrip").innerHTML = items.join("");
    edgeStrip(s.edge);

    const tr = res.trades || [];
    tickRules();
    $("trades-n").textContent = `${k.trades} trades${tr.length < k.trades ? `, first ${tr.length} shown` : ""}`;
    drawTrades();
    if (same >= 0) openTrade(same).catch((e) => toast(e.message, true));
  }

  /* SPY, money invested, cost drag and profit concentration; runs saved without them hide the list */
  function edgeStrip(e) {
    const el = $("edgestrip");
    el.hidden = !e;
    if (!e) return;
    const row = (label, text, tip, cls) => `<span data-tip="${fmt.esc(tip)}">${label} <b class="num ${cls || ""}" tabindex="0">${text}</b></span>`;
    const top2 = e.top2_share_pct;
    el.innerHTML = [
      row("SPY", fmt.pct(e.spy_return_pct), e.spy_return_pct === null ? e.spy_note : "SPY from the first to the last day of this run, first open to last close."),
      row("On invested money", fmt.pct(e.return_on_invested_pct), "Net profit divided by the average money in open positions (entry value; divided by leverage when the strategy has that parameter), over the bars that had one."),
      row("Before costs", fmt.money(e.gross_profit), "Net profit before all costs."),
      e.costs === null ? "" : row("Costs", `${fmt.money(-e.costs)}${e.costs_pct_of_gross === null ? "" : ` (${Math.round(e.costs_pct_of_gross)} %)`}`, "Commission, spread, slippage and overnight financing. In percent of the gross profit, when that is positive."),
      row("From the top 2 symbols", top2 === null ? "–" : `${Math.round(top2)} %`, top2 === null && e.trades ? "No profit to share" : "Share of the trade profit made by the two best symbols.", top2 >= 50 ? "warn" : ""),
      e.without_best === undefined || e.without_best === null ? "" : row(`Without best ${e.best_trades === 1 ? "trade" : `${e.best_trades} trades`}`, fmt.money(e.without_best), "Net profit without the best 5 % of trades (at least one). A loss here means a few lucky trades made the result.", e.without_best < 0 ? "warn" : ""),
    ].join("");
  }

  /* ---------- random twin: same exits, sizes and trade count, random picks (not saved) ---------- */
  const TW = { run: null, shown: null, jobId: null, token: 0 };
  const twinHead = (title) => `<div class="between"><div class="section-title">${title}</div><button class="btn2" type="button" id="twin-x">Close</button></div>`;

  function twinClose() {
    if (TW.run && TW.jobId) api.del(`/api/jobs/${TW.jobId}`).catch(() => {});
    TW.token++; TW.run = TW.shown = TW.jobId = null;
    $("twin-card").hidden = true;
    $("twin").classList.remove("busy");
    $("twin").disabled = !(S.shown && S.shown.run_id);
  }

  function twinShow(html) {
    const card = $("twin-card");
    card.innerHTML = html;
    card.hidden = false;
    const x = $("twin-x");
    if (x) x.addEventListener("click", () => { twinClose(); $("twin").focus(); });
  }

  async function twin() {
    const run = S.shown && S.shown.run_id;
    if (!run) return;
    twinClose();
    const token = TW.token;
    TW.run = TW.shown = run;
    $("twin").classList.add("busy"); $("twin").disabled = true;
    twinShow(`<div class="section-title">Random twin</div><div class="progress" role="progressbar" aria-label="Random twin progress"><div></div></div>
      <div class="row"><span class="sub" id="twin-msg">Starting...</span><button class="btn2" type="button" id="twin-cancel">Cancel</button></div>`);
    $("twin-cancel").addEventListener("click", twinClose);
    try {
      const t = await runJob(`/api/runs/${encodeURIComponent(run)}/twin`, {}, (j) => {
        if (token !== TW.token) { api.del(`/api/jobs/${j.id}`).catch(() => {}); return; }   // cancelled before its id arrived
        TW.jobId = j.id;
        const bar = document.querySelector("#twin-card .progress > div");
        if (bar) { bar.style.width = (j.progress * 100).toFixed(0) + "%"; $("twin-msg").textContent = j.message || "Starting..."; }
      });
      if (token !== TW.token) return;
      if (t.no_trades) return twinShow(twinHead("Random twin") + `<div class="sub">Not run: this run has no trades.</div>`);
      const range = (k, f) => `${f(t.p5[k]).replace(" %", "")} to ${f(t.p95[k])}`;
      const row = (label, k, f) => `<tr><td>${label}</td><td class="num">${f(t.run[k])}</td><td class="num">${f(t.median[k])}</td><td class="num">${range(k, f)}</td></tr>`;
      twinShow(twinHead(`Random twin · ${t.seeds} seeds${t.failed ? ` · ${t.failed} seeds did not run` : ""}`)
        + `<div>Beats ${t.beats} of ${t.seeds} random picks on net return</div>
          <div class="scroll-x"><table><thead><tr><th></th><th>This run</th><th>Random median</th><th>Random 5–95 %</th></tr></thead>
          <tbody>${row("Net return", "return_pct", (v) => fmt.pct(v))}${row("Max drawdown", "max_dd_pct", (v) => fmt.upct(v))}</tbody></table></div>
          <div class="sub">${t.adds ? "Same exits and trade count. This run added to positions: the twin holds each full position from its first bar, so its picks hold more money earlier than this run did." : "Same exits, position size and trade count."} Only the picks are random.</div>`);
    } catch (e) {
      if (token !== TW.token) return;
      twinShow(twinHead("Random twin") + `<div class="neg" role="alert">Random twin failed: ${fmt.esc(e.message)}</div>
        <div><button class="btn2" type="button" id="twin-again">Try again</button></div>`);
      $("twin-again").addEventListener("click", twin);
    } finally {
      if (token === TW.token) { TW.run = TW.jobId = null; $("twin").classList.remove("busy"); $("twin").disabled = false; }
    }
  }

  function pin() {
    if (!S.last) return toast("Run first, then pin the result", true);
    S.pinned = S.pinned ? null : S.last;
    $("pin").textContent = S.pinned ? "Unpin" : "Pin";
    $("pin-legend").hidden = !S.pinned;
    render(S.last);
  }

  /* ---------- wiring ---------- */
  document.addEventListener("DOMContentLoaded", async () => {
    try {
      await Promise.all([loadMarkets(), loadStrategies(), loadProfiles()]);
      await Promise.all([onStrategy(), onProfile()]);
    } catch (e) { toast(e.message, true); return; }
    ["mouseover", "focusin", "click"].forEach((t) => $("figs").addEventListener(t, (e) => { const b = e.target.closest("[data-fig]"); if (!b) return; const n = Number(b.dataset.fig); if (STM.tradeView.close(true) || n !== fig) pickFig(n); }));
    STM.tradeView.init({ order: () => sortedTrades().map((t) => t._i), mark: markTrade, focus: focusTrade, closed: () => pickFig(fig) });
    $("reset").addEventListener("click", async () => { renderParams(currentPresetValues()); await onProfile(); scheduleLive(); });
    $("mkt").addEventListener("change", async () => { await onMarket(); scheduleLive(); });
    await onMarket();
    $("strat").addEventListener("change", async () => { restored = null; await onStrategy(); if (STM.tradeView.close(true)) pickFig(fig); S.last = S.shown = null; twinClose(); $("to-robust").disabled = true; showLatest().catch(() => {}); });
    $("mkt").addEventListener("change", () => { restored = null; twinClose(); });
    $("twin").addEventListener("click", twin);
    ["from", "to"].forEach((id) => $(id).addEventListener("change", scheduleLive));
    $("cancel-run").addEventListener("click", () => {
      if (!jobId) return;
      $("cancel-run").disabled = true;
      api.del(`/api/jobs/${jobId}`).catch((e) => toast(e.message, true));
    });
    $("to-robust").addEventListener("click", () => nav.go("robustness", { run: S.last.run_id }));
    document.querySelectorAll("details.sec").forEach((d) => {
      d.open = nav.recall("bt." + d.id, d.open);
      d.addEventListener("toggle", () => nav.remember("bt." + d.id, d.open));
    });
    $("trades-head").addEventListener("click", (e) => {
      const b = e.target.closest("[data-sort]");
      if (!b || !S.shown) return;
      sort = { key: b.dataset.sort, dir: sort.key === b.dataset.sort ? -sort.dir : 1 };
      drawTrades();
    });
    const pickTrade = (e) => {
      if (e.target.closest('[data-act="market"]')) return $("mkt").focus();
      const row = e.target.closest("tr[data-i]");
      if (row) openTrade(Number(row.dataset.i)).catch((err) => toast(err.message, true));
    };
    $("trades").addEventListener("click", pickTrade);
    $("trades").addEventListener("keydown", (e) => { if (e.key === "Enter") pickTrade(e); });
    $("pre").addEventListener("change", () => { renderParams(currentPresetValues()); scheduleLive(); });
    $("rprof").addEventListener("change", async () => { await onProfile(); scheduleLive(); });
    $("run").addEventListener("click", () => run(true));
    $("intrabar").checked = nav.recall("intrabar", false);
    $("dmode").value = nav.recall("dmode", "per_second");
    tickRules();
    $("intrabar").addEventListener("change", () => { nav.remember("intrabar", $("intrabar").checked); tickRules(); scheduleLive(); });
    $("dmode").addEventListener("change", () => { nav.remember("dmode", $("dmode").value); scheduleLive(); });
    $("pin").addEventListener("click", pin);
    $("save-preset").addEventListener("click", () => savePreset().catch((e) => toast(e.message, true)));
    if (nav.param("restore")) restore(nav.param("restore")).catch((e) => toast(e.message, true));
    else if (nav.param("run") === "1") run(true);
    else showLatest().catch(() => {});
  });

  /* Show the newest saved run of this strategy on this market (instead of an empty screen). */
  async function showLatest() {
    const id = $("strat").value, mkt = $("mkt").value;
    const rows = (await api.get("/api/runs")).reverse();
    const explicit = !!(nav.param("market") || nav.recall("market", null));
    const options = new Set(Array.from($("mkt").options).map((o) => o.value));
    for (const r of rows.filter((x) => x.strategy.split("@")[0] === id).slice(0, 8)) {
      const d = await api.get(`/api/runs/${encodeURIComponent(r.run_id)}`);
      if (!d.chart) continue;
      if (d.config.market_id !== mkt) {
        if (explicit || !options.has(d.config.market_id)) continue;
        $("mkt").value = d.config.market_id;            // no market chosen yet: follow the newest run
      }
      S.last = { run_id: r.run_id, summary: d.summary, chart: d.chart, trades: d.trades || [] };
      render(S.last);
      $("run-info").textContent = `showing saved run ${r.run_id} · Run to re-run`;
      return;
    }
  }
})();
