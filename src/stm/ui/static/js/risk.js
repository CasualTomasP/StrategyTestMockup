/* Risk screen: every rule in one grid, the settings of the picked one below, drawings of their effect on the right */
(function () {
  "use strict";
  const { api, busy, toast, fmt, nav, seg } = STM;
  const { FIELDS, EXTRA, CHOICES, DRAW, value, method, unused, tiersBroken, undrawn } = STM.risk;
  const { P, C, show } = STM.draw;
  const $ = (id) => document.getElementById(id);
  const S = { schema: null, profiles: [], name: null, saved: null, work: null, sel: "sizing_method", tab: "rule", instr: null, ghost: null, cap: 10000, run: null, blocked: [] };
  let instr = null;                                       // Shares | Shares CFD | Forex: the rows below are the ones that apply to it
  let builtin = null;                                     // the segmented switch of the built-in profiles
  const BUILTIN = ["Conservative", "Normal", "Aggressive"];

  // group -> [name on this screen, column, drawing]
  const GROUPS = { sizing: ["Sizing", 0, 0], per_trade: ["Per trade", 0, 0], portfolio: ["Open trades", 0, 1], loss_limits: ["Losing streaks", 1, 2], execution: ["Costs", 1, 3], volatility: ["Volatility", 1, 0] };
  const FIRST = ["sizing_method", "max_open_positions", "daily_loss", "commission"];      // rule opened by a drawing's title
  const TABS = { rule: "Rule", metrics: "Metrics", blocked: "Blocked" };
  const TAB_HINT = { rule: "Settings of the rule picked above.",
    metrics: "Which risk figures a backtest shows.", blocked: "Trades the rules blocked or shrunk, with the reason." };

  const ruleOf = (k) => S.schema.rules.find((r) => r.key === k) || EXTRA.find((x) => x.key === k);
  const bag = (k, p) => { const x = ruleOf(k), own = x.params.find((q) => q.name === p && q.rule); return x.kind ? S.work[x.kind] : S.work.rules[own ? own.rule : k]; };      // where a setting of a row is stored
  /* the row that applies to the chosen instrument in place of row k */
  function shown(k) {
    const x = EXTRA.find((e) => e.key === k);
    if (x && x.kind === S.instr) return k;
    const base = x ? x.replaces : k, mine = EXTRA.find((e) => e.kind === S.instr && e.replaces === base);      // base "": the leverage rows
    return mine ? mine.key : base || "sizing_method";
  }
  const isOn = (rules, r) => r.always_on || rules[r.key].on;
  const conf = (w) => ({ instr: S.instr, v: { ...w.rules, ...Object.fromEntries(EXTRA.map((x) => [x.key, w[x.kind]])) },
    on: Object.fromEntries([...S.schema.rules, ...EXTRA].map((r) => [r.key, isOn(w.rules, r)])), cap: S.cap });
  const drawing = (k) => (GROUPS[ruleOf(k).group] || ["", 0, 0])[2];

  async function init() {
    let status;
    [S.schema, status] = await Promise.all([api.get("/api/risk/schema"), api.get("/api/status")]);
    S.cap = status.account.starting_capital;
    const method = ruleOf("sizing_method");                     // risk per trade is a setting of the sizing row, not a row of its own
    method.params.splice(1, 0, { ...ruleOf("risk_per_trade").params[0], rule: "risk_per_trade" });
    S.schema.groups.forEach((g) => { g.rules = g.rules.filter((k) => k !== "risk_per_trade"); });
    const g = nav.param("group"), run = nav.param("run");       // links on Backtest
    if (g === "fx") S.instr = g;
    if (run) S.tab = "blocked";
    await loadProfiles(nav.param("profile") || nav.recall("profile", "Normal"));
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
    $("del").disabled = !own;
    $("mine").innerHTML = `<option value="" disabled${own ? "" : " selected"}>My profiles</option>` + mine.map((p) => `<option${p.name === S.name ? " selected" : ""}>${fmt.esc(p.name)}</option>`).join("");
  }

  async function switchTo(name) {
    if (isModified() && !await STM.ask({ title: `Discard unsaved changes to ${S.name}?`, confirmLabel: "Discard", danger: true })) return renderProfiles();
    await openProfile(name);
  }

  async function openProfile(name) {
    S.saved = await api.get(`/api/risk/profiles/${encodeURIComponent(name)}`);
    S.name = name;
    nav.remember("profile", name);
    renderProfiles();
    revert();
  }

  function revert() {
    S.work = snap(S.saved);
    S.ghost = null;
    if (S.instr !== "fx") S.instr = S.work.cfd.on ? "cfd" : "shares";
    S.sel = shown(S.sel);
    renderAll();
  }

  /* Shares / CFD is stored in the profile. Forex is only a view: a forex market always uses those rows */
  function setInstr(v) {
    S.instr = v;
    if (v !== "fx") S.work.cfd.on = v === "cfd" ? 1 : 0;
    S.ghost = null;
    S.sel = shown(S.sel);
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
      : n ? `${n} changed` : "";
    $("subtitle").title = bad ? $("subtitle").textContent : "";      // cut off when the bar is full
    $("subtitle").classList.toggle("neg", bad);
    $("save").disabled = $("apply").disabled = bad;
  }

  /* ---------- grid ---------- */
  function renderGrid() {
    const cols = ["", ""];
    S.schema.groups.slice().sort((a, b) => Object.keys(GROUPS).indexOf(a.key) - Object.keys(GROUPS).indexOf(b.key)).forEach((g) => {
      const [label, col] = GROUPS[g.key] || [g.label, 1];
      cols[col] += `<h2>${fmt.esc(label)}</h2>` + [...g.rules.map(shown), ...EXTRA.filter((x) => x.kind === S.instr && !x.replaces && x.group === g.key).map((x) => x.key)].map((k) => {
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
    const v = bag(r.key, p.name)[p.name], aria = `aria-label="${fmt.esc(`${r.label}: ${label}`)}"`, name = `<span class="fl">${fmt.esc(label)}</span>`;
    if (p.type === "choice") {
      return `<div class="rf wide">${name}<div class="row seg bar" role="radiogroup" ${at} ${aria}>${p.options.map((o) =>
        `<button type="button" class="zbtn" role="radio" data-v="${o}">${fmt.esc(CHOICES[o] || o)}</button>`).join("")}</div></div>`;
    }
    if (p.type === "swap") return `<label class="rf wide">${name}<input class="fld grow1" data-swap="1" ${at} ${aria} placeholder="EURUSD=-5.2, USDJPY=1" value="${fmt.esc(swapText(v))}"></label>`;
    if (p.type === "bool") return `<label class="rf">${name}<input type="checkbox" role="switch" class="sw" ${at}${v ? " checked" : ""}></label>`;
    return `<div class="rf${step ? " pill" : ""}">${step ? `<input type="range" class="rng" ${at} ${aria} min="${from}" max="${to}" step="${step}">` : ""}${name}
      <input class="fld num" inputmode="decimal" ${at} ${aria}><span class="unit">${unit || ""}</span></div>`;
  }

  const swapText = (v) => Object.entries(v).map(([a, b]) => `${a}=${b}`).join(", ");

  function renderDock() {
    const n = S.blocked.filter((r) => r.action === "blocked").length;
    $("tabs").innerHTML = Object.entries(TABS).map(([k, l]) => `<button type="button" class="zbtn" data-tab="${k}" data-tip="${fmt.esc(TAB_HINT[k])}" aria-pressed="${k === S.tab}">${l}${k === "blocked" && S.run ? ` ${n}` : ""}</button>`).join("") +
      `<span class="sub">${{ metrics: "Shown in backtest results", blocked: S.run ? `Run ${fmt.esc(S.run)}` : "" }[S.tab] || ""}</span>`;
    const box = $("dock"), r = ruleOf(S.sel);
    if (S.tab === "rule") {
      box.innerHTML = `<div class="row dockhead"><h2>${fmt.esc(r.label)}</h2><span class="sub" id="rule-state"></span></div><div class="fields">${r.params.filter((p) => p.name in bag(r.key) || p.name !== "commission_per_lot").map((p) => field(r, p)).join("")}</div>`;
      box.querySelectorAll("[role=radiogroup]").forEach((g) => { g.stm = seg(g, (v) => setParam(g.dataset.p, v)); });
    } else if (S.tab === "metrics") {
      box.innerHTML = `<div class="fields">${S.schema.metrics.map((m) => `<label class="rf" data-tip="${fmt.esc(m.hint)}"><input type="checkbox" role="switch" class="sw" data-metric="${m.key}"${S.work.metrics[m.key] ? " checked" : ""}>${fmt.esc(m.label)}</label>`).join("")}</div>`;
    } else box.innerHTML = blockedHtml();
    syncDock();
  }

  /* current values into the controls of the picked rule, without rebuilding them (a drag or focus must survive) */
  function syncDock() {
    if (S.tab !== "rule") return;
    const c = conf(S.work), r = ruleOf(S.sel), on = c.on[r.key], bad = tiersBroken(c);
    const live = on || (r.key === "kelly" && c.v.sizing_method.method === "fractional_kelly");         // the engine reads these also when the rule is off
    $("rule-state").textContent = bad && r.key === "drawdown_tiers" ? "Each level must be deeper than the one before" : r.kind ? "" : r.always_on ? "Always on" : live ? (r.params.length ? "" : "On: a gap past your stop fills at the open price") : "Off. Switch it on in the list to use it.";
    $("dock").querySelectorAll("[data-p]").forEach((el) => {
      const p = el.dataset.p, v = p === "method" ? method(c) : bag(r.key, p)[p];
      el.closest(".rf").classList.toggle("off", !live || unused(c, r.key, p));
      el.closest(".rf").classList.toggle("bad", bad && ["tier1_dd", "tier2_dd", "kill_dd"].includes(p));
      if (el.stm) { el.stm.set(v); el.querySelectorAll("button").forEach((b) => { b.disabled = !live; }); return; }
      el.disabled = !live;
      if (el.dataset.swap) return;
      if (el.type === "checkbox") el.checked = v;
      else if (el.type !== "range") { if (document.activeElement !== el) el.value = v ?? ""; }      // "": the forex commission model not in use
      else if (v !== undefined && Number(el.value) !== Number(v)) {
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
  function renderAll() { instr.set(S.instr); renderGrid(); renderDock(); update(); }

  /* the state before an edit stays on the drawing as a dashed shape until another rule is picked */
  function hold() { if (!S.ghost) S.ghost = snap(S.work); }
  function pick(k) {
    if (k !== S.sel) S.ghost = null;
    S.sel = k; S.tab = "rule";
    renderDock(); update();
  }
  function setParam(p, v) {
    hold();
    bag(S.sel, p)[p] = v;
    if (S.sel === "sizing_method" && (p === "pct" || v === "fixed_fractional" || v === "fractional_kelly")) S.work.rules.risk_per_trade.on = true;
    if (S.sel === "fx_commission") {                       // one commission model at a time
      const fx = S.work.fx, bps = ["commission_bps", "min_commission"], perLot = "commission_per_lot";
      if (p === perLot) bps.forEach((n) => delete fx[n]);
      else if (perLot in fx) { delete fx[perLot]; bps.forEach((n) => { fx[n] ??= S.schema.fx.defaults[n]; }); }
    }
    update();
  }

  /* ---------- edits ---------- */
  function editSwap(el) {
    const out = {};
    for (const part of el.value.split(",").map((x) => x.trim()).filter(Boolean)) {
      const [a, b] = part.split("=").map((x) => x.trim());
      if (!/^[A-Z]{6}$/.test(a || "") || !Number.isFinite(parseFloat(b))) { toast(`${part}: write PAIR=points, e.g. EURUSD=-5.2`, true); el.value = swapText(bag(S.sel)[el.dataset.p]); return; }
      out[a] = parseFloat(b);
    }
    setParam(el.dataset.p, out);
  }

  function editNumber(el) {
    const p = ruleOf(S.sel).params.find((x) => x.name === el.dataset.p);
    const v = p.type === "int" ? Math.round(Number(el.value)) : Number(Number(el.value).toFixed(4)), lo = p.min ?? -Infinity, hi = p.max ?? Infinity;
    if (el.value.trim() === "" || !Number.isFinite(v) || v < lo || v > hi) { toast(`${el.getAttribute("aria-label")}: must be between ${lo} and ${hi}`, true); el.value = bag(S.sel, p.name)[p.name] ?? ""; return; }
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
    $("draws").addEventListener("click", (e) => { const b = e.target.closest("[data-draw]"); if (b) pick(shown(FIRST[b.dataset.draw])); });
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
      if (el.dataset.swap) editSwap(el);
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

  async function remove() {
    const ok = await STM.ask({ title: `Delete ${S.name}?`, body: "<div>Runs made with it are kept.</div>", confirmLabel: "Delete", danger: true,
      onConfirm: async () => { await api.del(`/api/risk/profiles/${encodeURIComponent(S.name)}`); return true; } });
    if (ok) await loadProfiles("Normal");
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
    const by = {}, label = (k) => fmt.esc((ruleOf(k) || { label: { leverage_cap: "Buying power", margin: "Margin" }[k] || k }).label);
    const size = (r, q) => (q === null ? "–" : /^[A-Z]{6}$/.test(r.symbol) ? (q / 1e5).toFixed(2) + " lots" : Math.round(q));      // six letters: a currency pair
    S.blocked.forEach((r) => { const id = `${r.rule}|${r.action}`; by[id] = (by[id] || 0) + 1; });
    const top = Object.entries(by).sort((a, b) => b[1] - a[1]), max = top[0][1];
    return `<div class="blk"><div>${top.map(([id, n]) => { const [k, a] = id.split("|"); return `<div class="blbar"><span>${label(k)}</span><span><i style="width:${n / max * 100}%;background:var(--${a === "blocked" ? "negative" : "warning"})"></i></span><b class="num">${n}</b><span class="sub">${fmt.esc(a)}</span></div>`; }).join("")}</div>
      <div class="blrows"><table><thead><tr><th>Time</th><th>Symbol</th><th>Signal</th><th>Action</th><th>Rule</th><th>Requested</th><th>Final</th><th>Reason</th></tr></thead><tbody>${S.blocked.slice(0, 500).map((r) => `<tr><td class="num">${String(r.time).slice(0, 16).replace("T", " ").replace(" 00:00", "")}</td>
        <td>${fmt.esc(r.symbol)}</td><td>${fmt.esc(r.signal)}</td><td class="${r.action === "blocked" ? "neg" : "warn"}">${fmt.esc(r.action)}</td><td>${label(r.rule)}</td>
        <td class="num">${size(r, r.requested_qty)}</td><td class="num">${size(r, r.final_qty)}</td><td class="muted">${fmt.esc(r.reason)}</td></tr>`).join("")}</tbody></table></div></div>`;
  }

  document.addEventListener("DOMContentLoaded", async () => {
    builtin = seg($("builtin"), (v) => switchTo(v).catch((e) => toast(e.message, true)));
    $("mine").addEventListener("change", () => switchTo($("mine").value).catch((e) => toast(e.message, true)));
    instr = seg($("instr"), setInstr);
    wire();
    try { await init(); } catch (e) { toast(e.message, true); }
    $("save").addEventListener("click", () => busy($("save"), save).then(renderHeader, () => {}));
    $("reset").addEventListener("click", revert);
    $("apply").addEventListener("click", () => busy($("apply"), async () => {
      if (isModified()) await save();
      nav.remember("profile", S.name);
      nav.go("backtest", { profile: S.name, run: "1" });       // re-run the current backtest with this profile
    }));
    $("new").addEventListener("click", () => newProfile().catch((e) => toast(e.message, true)));
    $("dup").addEventListener("click", () => duplicate().catch((e) => toast(e.message, true)));
    $("del").addEventListener("click", () => remove().catch((e) => toast(e.message, true)));
    window.addEventListener("beforeunload", (e) => { if (isModified()) e.preventDefault(); });
  });
})();
