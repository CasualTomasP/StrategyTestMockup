/* Risk screen: every rule in one grid, the settings of the picked one below, drawings of their effect on the right */
(function () {
  "use strict";
  const { api, busy, toast, fmt, nav, seg } = STM;
  const { FIELDS, CHOICES, DRAW, value, unused, tiersBroken, undrawn } = STM.risk;
  const { P, C, show } = STM.draw;
  const $ = (id) => document.getElementById(id);
  const S = { schema: null, profiles: [], name: null, saved: null, work: null, sel: "risk_per_trade", tab: "rule", ghost: null, cap: 10000, run: null, blocked: [] };
  let builtin = null;                                     // the segmented switch of the built-in profiles
  const BUILTIN = ["Conservative", "Normal", "Aggressive"];

  // group -> [name on this screen, column, drawing]
  const GROUPS = { per_trade: ["Per trade", 0, 0], portfolio: ["Open trades", 0, 1], loss_limits: ["Losing streaks", 1, 2], execution: ["Costs", 1, 3], volatility: ["Volatility", 1, 0] };
  const FIRST = ["risk_per_trade", "max_open_positions", "daily_loss", "commission"];      // rule opened by a drawing's title
  const TABS = { rule: "Rule", cfd: "CFD costs", fx: "FX costs", metrics: "Metrics", blocked: "Blocked" };
  const TAB_HINT = { rule: "Settings of the rule picked above.",
    cfd: "Switch on to trade stocks as CFDs with this profile: underlying spread (from quotes when the market has them), optional commission, overnight financing on positions held over a session close, margin.",
    fx: "Used on forex markets: commission in bps of trade value with a minimum per order, swap in points per lot per night at 17:00 New York (x3 on Wednesday), margin.",
    metrics: "Which risk figures a backtest shows.", blocked: "Trades the rules blocked or shrunk, with the reason." };
  const COST = { spread_bps: ["Spread", "bps"], slippage_bps: ["Slippage", "bps"], commission_pct: ["Commission", "%"], benchmark_pct: ["Benchmark rate", "% p.a."], markup_pct: ["Markup", "% p.a."],
    borrow_pct: ["Borrow fee", "% p.a."], margin_pct: ["Margin", "%"], leverage: ["Leverage", "x, 0 = off"], commission_bps: ["Commission", "bps / side"], min_commission: ["Minimum fee", "$ / order"], commission_per_lot: ["Per lot (older)", "$ / side"],
    swap_long_pts: ["Swap long", ""], swap_short_pts: ["Swap short", ""] };

  const ruleOf = (k) => S.schema.rules.find((r) => r.key === k);
  const isOn = (rules, r) => r.always_on || rules[r.key].on;
  const conf = (w) => ({ v: w.rules, on: Object.fromEntries(S.schema.rules.map((r) => [r.key, isOn(w.rules, r)])), cap: S.cap });
  const drawing = (k) => (GROUPS[ruleOf(k).group] || ["", 0, 0])[2];

  async function init() {
    let status;
    [S.schema, status] = await Promise.all([api.get("/api/risk/schema"), api.get("/api/status")]);
    S.cap = status.account.starting_capital;
    const g = nav.param("group"), run = nav.param("run");       // "CFD costs" / "Blocked" links on Backtest and Robustness
    if (g === "cfd" || g === "fx") S.tab = g;
    if (run) S.tab = "blocked";
    await loadProfiles(nav.param("profile") || nav.recall("profile", "Normal"));
    if (g) { const first = $("dock").querySelector("input:not([type=checkbox])"); if (first) first.focus(); }
    await loadBlocked(run);
  }

  async function loadProfiles(select) {
    S.profiles = await api.get("/api/risk/profiles");
    const pick = S.profiles.find((p) => p.name === select) || S.profiles.find((p) => p.name === "Normal") || S.profiles[0];
    await openProfile(pick.name);
  }

  function renderProfiles() {
    const mine = S.profiles.filter((p) => !BUILTIN.includes(p.name)), own = mine.some((p) => p.name === S.name);
    $("builtin").innerHTML = BUILTIN.map((n) => `<button type="button" class="zbtn" role="radio" data-v="${n}">${n}</button>`).join("");
    builtin.set(S.name);
    if (own) $("builtin").firstElementChild.tabIndex = 0;       // nothing checked: keep the group reachable by keyboard
    $("mine").hidden = !mine.length;
    $("mine").innerHTML = `<option value="" disabled${own ? "" : " selected"}>My profiles</option>` + mine.map((p) => `<option${p.name === S.name ? " selected" : ""}>${fmt.esc(p.name)}</option>`).join("");
  }

  async function switchTo(name) {
    if (isModified() && !await STM.ask({ title: `Discard unsaved changes to ${S.name}?`, confirmLabel: "Discard", danger: true })) return renderProfiles();
    await openProfile(name);
  }

  async function openProfile(name) {
    S.saved = await api.get(`/api/risk/profiles/${encodeURIComponent(name)}`);
    S.name = name;
    S.work = snap(S.saved);
    S.ghost = null;
    nav.remember("profile", name);
    renderProfiles();
    renderAll();
  }

  const snap = (p) => JSON.parse(JSON.stringify({ rules: p.rules, metrics: p.metrics, cfd: p.cfd, fx: p.fx }));
  function isModified() { return S.work && JSON.stringify(S.work) !== JSON.stringify(snap(S.saved)); }

  /* how many rules, costs and metrics differ from the saved profile */
  function changed() {
    const was = snap(S.saved);
    return Object.keys(was).reduce((n, part) => n + [...new Set([...Object.keys(was[part]), ...Object.keys(S.work[part])])]
      .filter((k) => JSON.stringify(was[part][k]) !== JSON.stringify(S.work[part][k])).length, 0);
  }

  function renderHeader() {
    const c = conf(S.work), bad = tiersBroken(c), n = changed();
    $("subtitle").textContent = bad ? "Drawdown tiers: each level must be deeper than the one before"
      : `@${S.saved.version}, ${Object.values(c.on).filter(Boolean).length} of ${S.schema.rules.length} rules on${n ? `, ${n} changed` : ""}`;
    $("subtitle").classList.toggle("neg", bad);
    $("subtitle").title = S.saved.history && S.saved.history.length ? "Versions: " + S.saved.history.join(", ") : "";
    $("save").disabled = $("apply").disabled = bad;
  }

  /* ---------- grid ---------- */
  function renderGrid() {
    const cols = ["", ""];
    S.schema.groups.slice().sort((a, b) => Object.keys(GROUPS).indexOf(a.key) - Object.keys(GROUPS).indexOf(b.key)).forEach((g) => {
      const [label, col] = GROUPS[g.key] || [g.label, 1];
      cols[col] += `<h2>${fmt.esc(label)}</h2>` + g.rules.map((k) => {
        const r = ruleOf(k);
        return `<div class="rr" data-row="${k}" data-tip="${fmt.esc((r.always_on ? "Always on. " : "") + r.hint)}">
          <input type="checkbox" role="switch" class="sw" aria-label="Enable ${fmt.esc(r.label)}" data-toggle="${k}"${r.always_on ? " disabled" : ""}>
          <button type="button" data-pick="${k}"><span class="rn">${fmt.esc(r.label)}</span><span class="mb"><i></i></span><span class="rv num"></span></button></div>`;
      }).join("");
    });
    $("rules").innerHTML = cols.map((h) => `<div>${h}</div>`).join("");
  }

  function syncGrid() {
    const c = conf(S.work), bad = tiersBroken(c);
    $("rules").querySelectorAll("[data-row]").forEach((row) => {
      const k = row.dataset.row, r = ruleOf(k), on = c.on[k];
      const p = r.params.find((x) => (FIELDS[`${k}.${x.name}`] || []).length > 1 && !unused(c, k, x.name)), f = p && FIELDS[`${k}.${p.name}`];
      row.classList.toggle("off", !on);
      row.classList.toggle("bad", bad && k === "drawdown_tiers");
      row.classList.toggle("sel", k === S.sel);
      row.querySelector(".sw").checked = on;
      row.querySelector("button").setAttribute("aria-pressed", String(k === S.sel));
      row.querySelector(".rv").textContent = value(c, k);
      row.querySelector(".mb i").style.width = (f ? STM.draw.clamp((c.v[k][p.name] - f[1]) / (f[2] - f[1]) * 100, 0, 100) : on ? 100 : 0) + "%";
    });
  }

  /* ---------- dock: the picked rule, costs, metrics, blocked trades ---------- */
  function field(r, p) {
    const at = `data-rule="${r.key}" data-p="${p.name}"`, [label, from, to, step, unit] = FIELDS[`${r.key}.${p.name}`] || [p.label || p.name];
    const v = S.work.rules[r.key][p.name], aria = `aria-label="${fmt.esc(`${r.label}: ${label}`)}"`, name = `<span class="fl">${fmt.esc(label)}</span>`;
    if (p.type === "choice") {
      return `<div class="rf wide">${name}<div class="row seg bar" role="radiogroup" ${at} ${aria}>${p.options.map((o) =>
        `<button type="button" class="zbtn" role="radio" data-v="${o}">${fmt.esc(CHOICES[o] || o)}</button>`).join("")}</div></div>`;
    }
    if (p.type === "bool") return `<label class="rf">${name}<input type="checkbox" role="switch" class="sw" ${at}${v ? " checked" : ""}></label>`;
    return `<div class="rf">${name}${step ? `<input type="range" class="rng" ${at} ${aria} min="${from}" max="${to}" step="${step}">` : ""}
      <input class="fld num" inputmode="decimal" ${at} ${aria}><span class="unit">${unit || ""}</span></div>`;
  }

  const swapText = (v) => Object.entries(v).map(([a, b]) => `${a}=${b}`).join(", ");
  function costField(kind, k) {
    if (k === "on") return `<label class="rf"><span class="fl">${fmt.esc(S.schema[kind].labels[k])}</span><input type="checkbox" role="switch" class="sw" data-x="${kind}.on"${S.work[kind].on ? " checked" : ""}></label>`;
    const full = fmt.esc(S.schema[kind].labels[k]), v = S.work[kind][k], [label, unit] = COST[k] || [full, ""], swap = typeof v === "object";
    return `<label class="rf${swap ? " swap" : ""}" data-tip="${full}"><span class="fl">${label}</span><input class="fld ${swap ? "" : "num"}" data-x="${kind}.${k}" ${swap ? 'data-swap="1" placeholder="EURUSD=-5.2, USDJPY=1"' : 'inputmode="decimal"'}
      value="${fmt.esc(swap ? swapText(v) : v ?? "")}" aria-label="${full}">${swap ? "" : `<span class="unit">${unit}</span>`}</label>`;       // "": an older per-lot profile
  }

  function renderDock() {
    const n = S.blocked.filter((r) => r.action === "blocked").length;
    $("tabs").innerHTML = Object.entries(TABS).map(([k, l]) => `<button type="button" class="zbtn" data-tab="${k}" data-tip="${fmt.esc(TAB_HINT[k])}" aria-pressed="${k === S.tab}">${l}${k === "blocked" && S.run ? ` ${n}` : ""}</button>`).join("") +
      `<span class="sub">${{ cfd: "Stocks only", fx: "Used on forex markets", metrics: "Shown in backtest results", blocked: S.run ? `Run ${fmt.esc(S.run)}` : "" }[S.tab] || ""}</span>`;
    const box = $("dock"), r = ruleOf(S.sel);
    if (S.tab === "rule") {
      box.innerHTML = `<div class="row dockhead"><h2>${fmt.esc(r.label)}</h2><span class="sub" id="rule-state"></span></div><div class="fields">${r.params.map((p) => field(r, p)).join("")}</div>`;
      box.querySelectorAll("[role=radiogroup]").forEach((g) => { g.stm = seg(g, (v) => setParam(g.dataset.p, v)); });
    } else if (S.tab === "metrics") {
      box.innerHTML = `<div class="fields">${S.schema.metrics.map((m) => `<label class="rf" data-tip="${fmt.esc(m.hint)}"><input type="checkbox" role="switch" class="sw" data-metric="${m.key}"${S.work.metrics[m.key] ? " checked" : ""}>${fmt.esc(m.label)}</label>`).join("")}</div>`;
    } else if (S.tab === "blocked") box.innerHTML = blockedHtml();
    else {
      const labels = Object.keys(S.schema[S.tab].labels);
      box.innerHTML = `<div class="fields${S.tab === "cfd" ? "" : " tight"}">${labels.filter((k) => k !== "commission_per_lot" || k in S.work.fx).map((k) => costField(S.tab, k)).join("")}</div>`;
    }
    syncDock();
  }

  /* current values into the controls of the picked rule, without rebuilding them (a drag or focus must survive) */
  function syncDock() {
    if (S.tab !== "rule") return;
    const c = conf(S.work), r = ruleOf(S.sel), on = c.on[r.key], bad = tiersBroken(c);
    const live = on || (r.key === "kelly" && c.v.sizing_method.method === "fractional_kelly");         // the engine reads these also when the rule is off
    $("rule-state").textContent = r.always_on ? "Always on" : live ? (r.params.length ? "" : "On: a gap past your stop fills at the open price") : "Off. Switch it on in the list to use it.";
    $("dock").querySelectorAll("[data-p]").forEach((el) => {
      const p = el.dataset.p, v = S.work.rules[r.key][p];
      el.closest(".rf").classList.toggle("off", !live || unused(c, r.key, p));
      el.closest(".rf").classList.toggle("bad", bad && ["tier1_dd", "tier2_dd", "kill_dd"].includes(p));
      if (el.stm) { el.stm.set(v); el.querySelectorAll("button").forEach((b) => { b.disabled = !live; }); return; }
      el.disabled = !live;
      if (el.type === "checkbox") el.checked = v;
      else if (el.type !== "range") { if (document.activeElement !== el) el.value = v; }
      else if (Number(el.value) !== Number(v)) {
        el.value = v;                                                  // a stored value off the slider's range or step is shown as is
        if (Number(el.value) !== Number(v)) { el.min = Math.min(el.min, v); el.max = Math.max(el.max, v); el.step = "any"; el.value = v; }
      }
    });
  }

  /* ---------- drawings ---------- */
  function renderDraws() {
    const c = conf(S.work), r = ruleOf(S.sel), act = drawing(S.sel), was = S.ghost && conf(S.ghost);
    if (!$("draws").children.length) {
      $("draws").innerHTML = DRAW.map(([l], i) => `<section class="dr"><button type="button" data-draw="${i}">${l}<b class="num"></b></button><div class="drbox"></div><div class="cap"><div data-now></div><div class="sub" data-note></div></div></section>`).join("");
    }
    DRAW.forEach(([l, fn], i) => {
      const el = $("draws").children[i], now = fn(c), old = was ? fn(was) : null, on = i === act, moved = old && old.fig !== now.fig;
      el.classList.toggle("act", on);
      el.querySelector("button").setAttribute("aria-pressed", String(on));
      el.querySelector("b").textContent = moved && !on ? `${old.fig} → ${now.fig}` : now.fig;
      const ghost = on && old ? old.paths.filter((p, j) => p.d && p.d !== now.paths[j].d).map((p) => P(p.d, 0, C.muted, 1, "4 3")) : [];
      show(el.querySelector(".drbox"), { w: 456, h: 240, paths: [...now.paths.filter((p, j) => on || l !== "Losing streak" || j !== 4), ...ghost], labels: on ? now.labels : [], aria: `${l}: ${now.fig}` });
      if (!on) return;
      const a = was ? value(was, r.key) : null, b = value(c, r.key);
      el.querySelector("[data-now]").innerHTML = `${fmt.esc(r.label)}: <b>${fmt.esc(a !== null && a !== b ? `${a} → ${b}` : b)}</b>`;
      el.querySelector("[data-note]").textContent = [moved ? "Before: " + old.fig : "", undrawn(c, r)].filter(Boolean).join(". ") || `Example on a ${"$" + S.cap.toLocaleString("en-US")} account`;
    });
  }

  function update() { renderHeader(); syncGrid(); syncDock(); renderDraws(); }
  function renderAll() { renderGrid(); renderDock(); update(); }

  /* the state before an edit stays on the drawing as a dashed shape until another rule is picked */
  function hold() { if (!S.ghost) S.ghost = snap(S.work); }
  function pick(k) {
    if (k !== S.sel) S.ghost = null;
    S.sel = k; S.tab = "rule";
    renderDock(); update();
  }
  function setParam(p, v) { hold(); S.work.rules[S.sel][p] = v; update(); }

  /* ---------- edits ---------- */
  function editCost(el) {
    const [kind, k] = el.dataset.x.split(".");
    if (k === "on") S.work[kind].on = el.checked ? 1 : 0;
    else if (el.dataset.swap) {
      const out = {};
      for (const part of el.value.split(",").map((x) => x.trim()).filter(Boolean)) {
        const [a, b] = part.split("=").map((x) => x.trim());
        if (!/^[A-Z]{6}$/.test(a || "") || !Number.isFinite(parseFloat(b))) { toast(`${part}: write PAIR=points, e.g. EURUSD=-5.2`, true); el.value = swapText(S.work[kind][k]); return; }
        out[a] = parseFloat(b);
      }
      S.work[kind][k] = out;
    } else {
      const v = parseFloat(el.value);
      if (!Number.isFinite(v) || v < 0 || v > 1000) { toast(`${k}: must be between 0 and 1000`, true); el.value = S.work[kind][k] ?? ""; return; }
      if (k === "leverage" && v !== 0 && (v < 1 || v > 30)) { toast("Leverage: 0 (off) or 1 to 30", true); el.value = S.work[kind][k]; return; }
      S.work[kind][k] = v;
      const bps = ["commission_bps", "min_commission"], perLot = "commission_per_lot";
      if (kind === "fx" && (bps.includes(k) || k === perLot)) {   // one commission model at a time
        if (k === perLot) bps.forEach((n) => delete S.work.fx[n]);
        else if (perLot in S.work.fx) {
          delete S.work.fx[perLot];
          bps.forEach((n) => { S.work.fx[n] ??= S.schema.fx.defaults[n]; });
        }
        // no re-render: it would drop keyboard focus and swallow the next click
        [...bps, perLot].forEach((n) => { const i = $("dock").querySelector(`[data-x="fx.${n}"]`); if (i) i.value = S.work.fx[n] ?? ""; });
      }
    }
    renderHeader();
  }

  function editNumber(el) {
    const p = ruleOf(S.sel).params.find((x) => x.name === el.dataset.p);
    const v = p.type === "int" ? Math.round(Number(el.value)) : Number(Number(el.value).toFixed(4)), lo = p.min ?? -Infinity, hi = p.max ?? Infinity;
    if (el.value.trim() === "" || !Number.isFinite(v) || v < lo || v > hi) { toast(`${el.getAttribute("aria-label")}: must be between ${lo} and ${hi}`, true); el.value = S.work.rules[S.sel][p.name]; return; }
    el.value = v;
    setParam(p.name, v);
  }

  function wire() {
    const dock = $("dock");
    $("rules").addEventListener("change", (e) => {
      const k = e.target.dataset.toggle, on = e.target.checked;
      if (!k) return;
      pick(k); hold();
      S.work.rules[k].on = on;
      update();
    });
    $("rules").addEventListener("click", (e) => { const b = e.target.closest("[data-pick]"); if (b) pick(b.dataset.pick); });
    $("draws").addEventListener("click", (e) => { const b = e.target.closest("[data-draw]"); if (b) pick(FIRST[b.dataset.draw]); });
    $("tabs").addEventListener("click", (e) => {
      const b = e.target.closest("[data-tab]");
      if (!b) return;
      S.tab = b.dataset.tab;
      renderDock();
      $("tabs").querySelector(`[data-tab="${S.tab}"]`).focus();
    });
    dock.addEventListener("input", (e) => { if (e.target.type === "range") editNumber(e.target); });
    dock.addEventListener("change", (e) => {
      const el = e.target;
      if (el.dataset.x) editCost(el);
      else if (el.dataset.metric) { S.work.metrics[el.dataset.metric] = el.checked; renderHeader(); }
      else if (el.type === "checkbox") setParam(el.dataset.p, el.checked);
      else if (el.dataset.p && el.type !== "range") editNumber(el);
    });
  }

  async function save() {
    if (!isModified()) { toast("No changes to save"); return null; }
    const r = await api.put(`/api/risk/profiles/${encodeURIComponent(S.name)}`, { rules: S.work.rules, metrics: S.work.metrics, cfd: S.work.cfd, fx: S.work.fx });
    toast(`Saved ${r.label}`);
    await loadProfiles(S.name);
    return r;
  }

  async function newProfile() {
    let name = "";
    const ok = await STM.ask({ title: "New risk profile", confirmLabel: "Create",
      fields: [{ name: "name", label: "Name (starts from the Normal defaults)", value: "my_profile" }],
      onConfirm: async (c) => {
        name = c.values().name;
        if (!name) throw new Error("Enter a name");
        if (S.profiles.some((p) => p.name === name)) throw new Error(`${name} already exists`);
        await api.put(`/api/risk/profiles/${encodeURIComponent(name)}`, { rules: {}, metrics: {}, description: "New profile", message: "created" });
        return true;
      } });
    if (ok) await loadProfiles(name);
  }

  async function duplicate() {
    let name = "";
    const ok = await STM.ask({ title: `Duplicate ${S.name}`, confirmLabel: "Duplicate",
      fields: [{ name: "name", label: "New name", value: S.name + "_copy" }],
      onConfirm: async (c) => {
        name = c.values().name;
        if (!name) throw new Error("Enter a name");
        await api.post(`/api/risk/profiles/${encodeURIComponent(S.name)}/duplicate`, { new_name: name });
        return true;
      } });
    if (ok) await loadProfiles(name);
  }

  /* the run of the link, else the newest saved one */
  async function loadBlocked(runId) {
    if (!runId) { const runs = await api.get("/api/runs"); if (!runs.length) return; runId = runs[runs.length - 1].run_id; }
    S.blocked = await api.get(`/api/runs/${encodeURIComponent(runId)}/blocked`);
    S.run = runId;
    if (S.tab === "blocked") renderDock();
    else $("tabs").querySelector('[data-tab="blocked"]').textContent = `Blocked ${S.blocked.filter((r) => r.action === "blocked").length}`;      // no rebuild: it would drop focus
  }

  function blockedHtml() {
    if (!S.run) return `<div class="sub">Run a backtest: trades the rules blocked or shrunk are listed here.</div>`;
    if (!S.blocked.length) return `<div class="sub">Nothing was blocked or shrunk.</div>`;
    const by = {}, label = (k) => fmt.esc((ruleOf(k) || { label: k }).label);
    S.blocked.forEach((r) => { const id = `${r.rule}|${r.action}`; by[id] = (by[id] || 0) + 1; });
    const top = Object.entries(by).sort((a, b) => b[1] - a[1]), max = top[0][1];
    return `<div class="blk"><div>${top.map(([id, n]) => { const [k, a] = id.split("|"); return `<div class="blbar"><span>${label(k)}</span><span><i style="width:${n / max * 100}%;background:var(--${a === "blocked" ? "negative" : "warning"})"></i></span><b class="num">${n}</b><span class="sub">${fmt.esc(a)}</span></div>`; }).join("")}</div>
      <div class="blrows"><table><thead><tr><th>Time</th><th>Symbol</th><th>Signal</th><th>Action</th><th>Rule</th><th>Requested</th><th>Final</th><th>Reason</th></tr></thead><tbody>${S.blocked.slice(0, 500).map((r) => `<tr><td class="num">${String(r.time).slice(0, 16).replace("T", " ").replace(" 00:00", "")}</td>
        <td>${fmt.esc(r.symbol)}</td><td>${fmt.esc(r.signal)}</td><td class="${r.action === "blocked" ? "neg" : "warn"}">${fmt.esc(r.action)}</td><td>${label(r.rule)}</td>
        <td class="num">${r.requested_qty === null ? "–" : Math.round(r.requested_qty)}</td><td class="num">${r.final_qty === null ? "–" : Math.round(r.final_qty)}</td><td class="muted">${fmt.esc(r.reason)}</td></tr>`).join("")}</tbody></table></div></div>`;
  }

  document.addEventListener("DOMContentLoaded", async () => {
    builtin = seg($("builtin"), (v) => switchTo(v).catch((e) => toast(e.message, true)));
    $("mine").addEventListener("change", () => switchTo($("mine").value).catch((e) => toast(e.message, true)));
    wire();
    try { await init(); } catch (e) { toast(e.message, true); }
    $("save").addEventListener("click", () => busy($("save"), save).then(renderHeader, () => {}));
    $("reset").addEventListener("click", () => { S.work = snap(S.saved); S.ghost = null; renderDock(); update(); });
    $("apply").addEventListener("click", () => busy($("apply"), async () => {
      if (isModified()) await save();
      nav.remember("profile", S.name);
      nav.go("backtest", { profile: S.name, run: "1" });       // re-run the current backtest with this profile
    }));
    $("new").addEventListener("click", () => newProfile().catch((e) => toast(e.message, true)));
    $("dup").addEventListener("click", () => duplicate().catch((e) => toast(e.message, true)));
    window.addEventListener("beforeunload", (e) => { if (isModified()) e.preventDefault(); });
  });
})();
