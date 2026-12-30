/* Screen 4 · Robustness */
(function () {
  "use strict";
  const { api, runJob, follow, busy, toast, fmt, nav } = STM;
  const $ = (id) => document.getElementById(id);
  let needsIntraday = false;
  let setup = null;                 // setup of the chosen saved run (null: defaults or a preset)
  let jobId = null, lastMsg = "";
  const SHOWN = ["multiverse", "null", "lookahead", "sweep", "pbo", "walkforward", "montecarlo", "costs", "benchmark", "stats", "risk_sweep", "adversarial"];

  /* ---------- tested setup: defaults, a preset or a saved run ---------- */
  const isRun = () => $("setup").value.startsWith("r:");
  const setupKey = () => ($("setup").value.startsWith("r:") ? $("setup").value.slice(2) : $("setup").value.slice(2) && "@" + $("setup").value.slice(2));
  const strategyRef = () => ($("setup").value.startsWith("p:") ? `${$("rs").value}@${$("setup").value.slice(2)}` : $("rs").value);

  async function fillSetups(want) {
    const id = $("rs").value;
    const [presets, runs] = await Promise.all([id.includes("+") ? [] : api.get(`/api/strategies/${encodeURIComponent(id)}/presets`), api.get("/api/runs")]);
    const mine = runs.filter((r) => r.strategy.split("+").map((x) => x.split("@")[0]).join("+") === id).reverse();
    const ret = (r) => (r.return_pct ? fmt.pct(parseFloat(r.return_pct)) : "");
    $("setup").innerHTML = `<option value="">Strategy defaults</option>`
      + (presets.length ? `<optgroup label="Presets">${presets.map((p) => `<option value="p:${fmt.esc(p.label)}">@${fmt.esc(p.label)}</option>`).join("")}</optgroup>` : "")
      + (mine.length ? `<optgroup label="Saved runs">${mine.map((r) => r.has_setup
        ? `<option value="r:${fmt.esc(r.run_id)}">${fmt.esc(r.run_id)} · ${fmt.esc(r.market)} · ${ret(r)}</option>`
        : `<option disabled>${fmt.esc(r.run_id)} (setup not stored)</option>`).join("")}</optgroup>` : "");
    if (want && Array.from($("setup").options).some((o) => o.value === want)) $("setup").value = want;
  }

  async function onSetup() {
    batchView(false);                  // a new setup loads its result: it must be seen
    nav.remember("rb.setup." + $("rs").value, $("setup").value);
    setup = null;
    $("setup-info").hidden = $("setup-list").hidden = true;
    $("setup-view").setAttribute("aria-expanded", "false");
    const run = isRun();
    if (run) {
      try { setup = await api.get(`/api/runs/${encodeURIComponent($("setup").value.slice(2))}/setup`); }
      catch (e) { toast(e.message, true); $("setup").value = ""; return onSetup(); }
      if (!Array.from($("rprof").options).some((o) => o.value === setup.profile)) {
        const o = new Option(setup.profile, setup.profile);
        o.dataset.from = "run";
        $("rprof").add(o);
      }
      $("rprof").value = setup.profile;
      $("intrabar").checked = setup.intrabar;
      $("dmode").value = setup.decision_mode;
      const n = setup.differs.length;
      $("setup-info").firstElementChild.textContent = `From ${setup.run_id}${setup.instrument === "cfd" ? ", as CFD" : ""}. ${n ? `${n} parameter${n === 1 ? " differs" : "s differ"} from defaults.` : "Default parameters."}`;
      $("setup-view").hidden = !n;
      $("setup-info").hidden = false;
      $("setup-list").innerHTML = setup.differs.map(([k, v]) => `<div>${fmt.esc(k)} = ${fmt.esc(v)}</div>`).join("");
    } else {
      Array.from($("rprof").options).filter((o) => o.dataset.from === "run").forEach((o) => o.remove());
      $("rprof").value = nav.recall("profile", "Normal") || "Normal";
      if (!$("rprof").value) $("rprof").value = "Normal";
      $("intrabar").checked = false;             // the presets offered here are all stock markets
    }
    $("intrabar").parentElement.hidden = !(setup && setup.forex);
    ["rprof", "intrabar", "dmode", "rp"].forEach((id) => { $(id).disabled = run; });
    await Promise.all([tickRules(), loadLatest(), loadVault()]);
  }

  async function init() {
    const [ss, ps, profiles, tests] = await Promise.all([api.get("/api/strategies"), api.get("/api/presets"),
      api.get("/api/risk/profiles"), api.get("/api/robustness/tests")]);
    const opt = (s) => `<option value="${fmt.esc(s.id)}">${fmt.esc(s.id)}@${fmt.esc(s.version)}</option>`;
    const mine = ss.filter((s) => s.source === "mine"), lib = ss.filter((s) => s.source === "library");
    $("rs").innerHTML = (mine.length ? `<optgroup label="Mine">${mine.map(opt).join("")}</optgroup>` : "") + `<optgroup label="Library">${lib.map(opt).join("")}</optgroup>`;
    let want = (nav.param("strategy") || nav.recall("strategy", "") || "").split("@")[0];
    let wantSetup = "";
    const run = nav.param("run");
    if (run) {                                   // Backtest: "Test robustness"
      try { want = (await api.get(`/api/runs/${encodeURIComponent(run)}/setup`)).base; wantSetup = "r:" + run; }
      catch (e) { toast(e.message, true); }
    }
    const job = (await api.get("/api/jobs")).find((j) => j.kind === "robustness" && (j.status === "running" || j.status === "queued"));
    if (job && !run) {                           // a preset job runs "id@preset"
      const [id, preset] = job.strategy.split("@");
      want = job.strategy.includes("+") ? job.strategy : id;
      if (preset && !job.strategy.includes("+")) wantSetup = "p:" + preset;
    }
    if (want.includes("+")) $("rs").add(new Option(want, want));
    if (want.includes("+") || ss.some((s) => s.id === want)) $("rs").value = want;
    $("rp").innerHTML = ps.filter((p) => p.session !== "fx" && p.class !== "forex").map((p) => `<option>${fmt.esc(p.name)}</option>`).join("") + `<option value="__all">all presets</option>`;
    $("rp").value = "realistic";
    $("rprof").innerHTML = profiles.map((p) => `<option value="${fmt.esc(p.name)}" >${fmt.esc(p.name)}${p.instrument === "cfd" ? " · CFD" : ""}</option>`).join("");
    const wp = nav.recall("profile", "Normal");
    if (profiles.some((p) => p.name === wp)) $("rprof").value = wp;
    const byKey = Object.fromEntries(tests.tests.map((t) => [t.key, t]));
    $("tests").innerHTML = SHOWN.filter((k) => byKey[k]).map((k) => `<label for="t_${k}" class="chk"><input id="t_${k}" type="checkbox" role="switch" class="sw" data-test="${k}"${byKey[k].default ? " checked" : ""}>${fmt.esc(byKey[k].label)}</label>`).join("");
    onProfile();
    await fillSetups(wantSetup || nav.recall("rb.setup." + $("rs").value, ""));     // coming back shows what was chosen
    return { wantSetup, job };
  }

  /* the dmode tick note shows only for intraday strategies; they need an intraday market (these runs use daily presets) */
  async function tickRules() {
    try { needsIntraday = !!(await api.get(`/api/strategies/${encodeURIComponent($("rs").value)}`)).needs_intraday; } catch (e) { needsIntraday = false; }
    $("dmode-box").hidden = !$("intrabar").checked || !needsIntraday;
    $("tick-reason").textContent = needsIntraday ? "Intraday strategy: tested on intraday markets." : "";
    $("tick-reason").hidden = !needsIntraday;
  }

  function onProfile() {
    if ($("rprof").value) nav.remember("profile", $("rprof").value);
  }

  async function loadLatest() {
    const id = $("rs").value;
    nav.remember("strategy", id);
    const all = await api.get("/api/robustness");
    const key = setupKey();
    const mine = all.filter((r) => r.strategy.split("@")[0] === id && (r.run_id || r.setup || "") === key);
    if (!mine.length) { renderEmpty(); } else { render(await api.get(`/api/robustness/${mine[mine.length - 1].id}`)); }
    await loadAttempts();
  }

  async function loadAttempts() {
    const q = isRun() ? `run_id=${encodeURIComponent($("setup").value.slice(2))}`
      : `preset=${encodeURIComponent($("rp").value === "__all" ? "realistic" : $("rp").value)}`;
    const t = await api.get(`/api/trials/${encodeURIComponent($("rs").value)}?${q}`);
    $("attempts").textContent = t.data === null ? `Attempts: ${t.count} on this strategy`
      : `Attempts: ${t.count} on this strategy, ${t.data} on this market data. Deflated Sharpe uses ${Math.max(t.count, t.data)}.`;
  }

  /* one vault preset for the line, Edit and the button: a saved run disables the Preset box and brings its own */
  const vaultPreset = () => (isRun() ? (setup || {}).vault_preset : $("rp").value === "__all" ? "realistic" : $("rp").value);

  let vaultShown = null;            // the vault of that preset, as the server has it
  let vaultJob = false;             // a vault job is running: no edit meanwhile
  const editState = () => { $("vault-edit").disabled = vaultJob || !$("cancel").hidden; };

  /* a vault job started before this page was opened, or elsewhere */
  async function checkVaultJob() {
    if (vaultJob) return;
    const j = (await api.get("/api/jobs")).find((x) => x.kind === "vault" && (x.status === "running" || x.status === "queued"));
    if (!j || vaultJob) return;
    vaultJob = true; editState();
    const url = `/api/jobs/${j.id}`;
    follow({ url, events: `${url}/events` }).catch(() => {}).finally(() => { vaultJob = false; editState(); loadVault().catch(() => {}); });
  }

  function editVault() {
    const preset = vaultPreset(), vv = vaultShown;
    const num = (s) => (s !== "" && Number.isFinite(+s) ? +s : -1);      // the server names the field and its limit
    STM.dialog({ title: `Edit vault · ${preset}`, confirmLabel: "Replace vault", danger: false,
      fields: [{ name: "seeds", label: "Markets", value: String(vv.seeds) }, { name: "symbols", label: "Symbols", value: String(vv.symbols) },
        { name: "years", label: "Years", value: String(vv.years) }],
      onConfirm: async (c) => {
        const f = c.values();
        await api.put("/api/vault", { preset, seeds: num(f.seeds), symbols: num(f.symbols), years: num(f.years) });
        $("vault-card").hidden = true;            // that result belongs to the old seeds
        toast("Vault replaced");
        await loadVault();
      } });
  }

  async function loadVault() {
    const v = await api.get("/api/vault");
    const preset = vaultPreset();
    const vv = v.vaults[preset];
    vaultShown = vv;
    $("vault-edit").hidden = !vv;
    editState();
    checkVaultJob().catch(() => {});
    const fam = $("rs").value, opened = (v.openings || {})[fam] || 0;
    $("vault-info").textContent = vv ? `Vault: ${vv.seeds} locked seeds · opened ${opened}×` : `No vault for ${preset} yet`;
    $("vault").textContent = vv ? "Final verdict on vault" : "Create vault (20 locked seeds)";
    $("vault").dataset.mode = vv ? "evaluate" : "init";
  }

  function renderEmpty() {
    $("v").className = "v"; $("v").textContent = "–";
    $("reason").textContent = "No robustness run for this setup yet. Choose tests and press Run tests.";
    $("tested").textContent = "";
    $("counts").innerHTML = ""; $("score").innerHTML = ""; $("rb-meta").textContent = "";
    $("adv-card").hidden = $("mv-card").hidden = true;
  }

  /* one dot per market: the typical one decides, one huge winner must not flatten the rest */
  function multiverseCard(s) {
    const card = $("mv-card"), r = s.results.find((x) => x.key === "multiverse"), d = r && r.details;
    card.hidden = !d || !d.per_market || d.typical === undefined;
    if (card.hidden) return;
    const head = (right) => `<div class="between"><div class="section-title">Multiverse · ${d.markets} markets</div><span class="sub num">${right}</span></div>`;
    if (!d.ok) { card.innerHTML = head("") + `<div class="sub">No market ran: ${fmt.esc(d.errors[0] || r.result)}</div>`; return; }
    const share = `${Math.round(d.profitable_share * 100)} % profitable`, year = d.short ? "" : " a year";
    const rows = d.per_market.filter((m) => m[d.metric] !== null).sort((a, b) => a[d.metric] - b[d.metric]);
    const at = (q) => { const i = (rows.length - 1) * q, lo = Math.floor(i); return rows[lo][d.metric] + (rows[Math.ceil(i)][d.metric] - rows[lo][d.metric]) * (i - lo); };
    const lo = Math.min(at(0.05), 0, d.typical), hi = Math.max(at(0.95), 0, d.typical), span = hi - lo || 1;
    const left = (v) => Math.max(0, Math.min(100, (v - lo) / span * 100)).toFixed(2) + "%";
    const dots = rows.map((m, i) => {
      const v = m[d.metric], out = v < lo ? "◂" : v > hi ? "▸" : "", colour = v > 0 ? "var(--positive)" : "var(--negative)";
      const title = `<title>Market ${m.n} · ${fmt.pct(v)}${year} · max DD ${Math.round(Math.abs(m.max_dd_pct))} %</title>`;
      return `<svg width="${out ? 9 : 6}" height="${out ? 9 : 6}" viewBox="0 0 6 6" style="position:absolute;left:${left(v)};top:${7 + (i % 3) * 11}px;transform:translateX(-50%);overflow:visible">${title}`
        + (out ? `<text x="3" y="6" text-anchor="middle" font-size="9" fill="${colour}">${out}</text>` : `<circle cx="3" cy="3" r="3" fill="${colour}"/>`) + "</svg>";
    }).join("");
    const mark = (v, colour, width, words) => `<div style="position:absolute;left:${left(v)};top:0;height:40px;width:${width}px;background:${colour};transform:translateX(-50%)"></div>`
      + `<div class="num" style="position:absolute;left:${left(v)};top:41px;transform:translateX(-50%);font-size:10px;color:${colour};white-space:nowrap">${words}</div>`;
    const figure = (label, v, align) => `<div style="text-align:${align}"><div style="font-size:11px;color:var(--muted)">${label}</div><div class="num ${fmt.cls(v)}" style="font-size:15px;font-weight:600">${fmt.pct(v)}${year}</div></div>`;
    const label = `${d.markets} markets: worst ${fmt.pct(d.worst)}, typical ${fmt.pct(d.typical)}, best ${fmt.pct(d.best)}${year}, ${share}`;
    card.innerHTML = head(share)
      + `<div role="img" aria-label="${fmt.esc(label)}" style="position:relative;height:40px;margin:10px 8px 20px">`
      + `<div style="position:absolute;left:0;right:0;top:39px;height:1px;background:var(--border)"></div>`
      + mark(0, "var(--muted)", 1, "0") + mark(d.typical, "var(--text)", 2, "typical") + dots + "</div>"
      + `<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px">${figure("Worst", d.worst, "left")}${figure("Typical (median)", d.typical, "center")}${figure("Best", d.best, "right")}</div>`
      + (d.failed ? `<div class="sub" style="color:var(--warning);margin-top:8px">${d.failed} of ${d.markets} failed to run: ${fmt.esc(d.errors[0] || "")}</div>` : "");
  }

  function dot(st) { const c = st === "N/A" ? "Mute" : st; return `<span class="k ${c === "Mute" ? "muted" : c}"><span class="st-dot ${c}"></span>${st === "N/A" ? "Not run" : st}</span>`; }

  function render(s) {
    const v = s.verdict;
    $("v").className = "v " + v.verdict; $("v").textContent = v.verdict;
    $("reason").textContent = v.reason;
    const tested = s.meta.version, now = s.current_version;
    const changed = !!tested && !!now && tested !== now, older = !!s.outdated;      // a fresh run has no flag
    if (changed || older) $("v").className = "v muted";
    multiverseCard(s);
    $("tested").textContent = changed ? `Outdated: tested v${tested}, strategy is now v${now}. Run tests again.`
      : older ? "Outdated: older formulas. Run tests again."
      : `Tested: ${s.meta.run_id || (s.meta.setup ? s.meta.setup : "strategy defaults")}${tested ? ` (v${tested})` : ""}`;
    $("counts").innerHTML = `${dot("Pass")} ${v.pass} ${dot("Watch")} ${v.watch} ${dot("Fail")} ${v.fail}${v.na ? ` ${dot("N/A")} ${v.na}` : ""}`;
    $("score").innerHTML = s.results.map((r) => `<tr><td style="font-weight:500" data-key="${fmt.esc(r.key)}">${fmt.esc(r.name)}</td>
      <td class="num" style="color:#d4d4d8;white-space:normal">${fmt.esc(r.result)}</td><td>${dot(r.status)}</td></tr>`).join("");
    const id = s.id || (s.meta && s.meta.id);
    $("rb-meta").innerHTML = `${fmt.esc(id || "")} · ${fmt.esc(s.meta.created)} · ${s.meta.backtests} backtests` +
      (id ? ` · <a href="/api/robustness/${id}/report" target="_blank">Open report</a>` : "");
    const adv = s.results.find((r) => r.key === "adversarial");
    const worst = adv && adv.details && adv.details.worst;
    $("adv-card").hidden = !(worst && worst.length);
    if (worst) $("adv-ret").textContent = worst.some((w) => w.short) ? "Return" : "CAGR";   // under 60 days: plain return
    if (worst) $("adv").innerHTML = worst.map((w) => `<tr><td>${fmt.esc(w.preset)}</td><td class="num ${fmt.cls(w.cagr_pct)}">${fmt.upct(w.cagr_pct)}</td>
      <td class="num neg">${fmt.upct(w.max_dd_pct)}</td><td>${w.market_id ? `<a href="/market?market=${encodeURIComponent(w.market_id)}">Open in Market</a>` : `<span class="muted">Not run: ${fmt.esc(w.error || "")}</span>`}</td></tr>`).join("");
  }

  function selected() { return Array.from(document.querySelectorAll("[data-test]")).filter((i) => i.checked).map((i) => i.dataset.test); }

  /* ---------- running (the job lives on the server: a tab change reattaches it) ---------- */
  function running(on) {
    $("prog").hidden = !on;
    $("run").hidden = on;
    $("cancel").hidden = !on;
    $("cancel").disabled = false;
    $("vault").disabled = on;
    editState();
    if (on) { $("prog").querySelector(".progress > div").style.width = "0"; $("prog-msg").textContent = "Starting..."; lastMsg = ""; }
  }

  function onProgress(j) {
    jobId = j.id;
    lastMsg = j.message || "";
    $("prog").querySelector(".progress > div").style.width = (j.progress * 100).toFixed(0) + "%";
    $("prog-msg").textContent = j.status === "queued" ? "Waiting for a free slot" : lastMsg || "running ...";
  }

  async function watch(start, done) {
    jobId = null;
    running(true);
    try { await done(await start()); }
    catch (e) {
      $("v").className = "v"; $("v").textContent = "–"; $("tested").textContent = ""; $("counts").innerHTML = ""; $("score").innerHTML = "";
      $("mv-card").hidden = true;
      const opened = lastMsg.startsWith("holdout vault") ? " The vault opening is recorded: the next one is downgraded." : "";
      $("reason").textContent = e.message === "cancelled"
        ? `Cancelled${lastMsg ? ` during ${lastMsg}` : ""}. No verdict saved.${opened}` : `Tests failed: ${e.message}`;
      $("reason").setAttribute("role", "alert");
    } finally { running(false); }
  }

  async function finishedTests(res) {
    $("reason").removeAttribute("role");
    toast(`${res.verdict.verdict} · saved ${res.id}`);
    render(res);
    await loadLatest();
  }

  /* ---------- batch results: read only, started and opened from the command line ---------- */
  const BT = { batch: null, sort: { key: "dev_cagr", dir: -1 }, timer: null };
  const paramText = (r) => Object.entries(r.changed).map(([k, v]) => `${k}=${v}`).join(", ") || "defaults";
  const metric = (r, key, name) => (r[key] && !r[key].error ? r[key][name] : null);
  const BT_VALUE = {
    strategy: (r) => r.strategy, parameters: paramText, trades: (r) => r.dev?.trades ?? null,
    dev_cagr: (r) => metric(r, "dev", "cagr_pct"), dev_dd: (r) => metric(r, "dev", "max_dd_pct"),
    hold_cagr: (r) => metric(r, "holdout", "cagr_pct"), hold_dd: (r) => metric(r, "holdout", "max_dd_pct"),
  };

  function batchView(on) {
    document.querySelector("main.main").classList.toggle("batches", on);
    $("batch-view").hidden = !on;
    $("batch-btn").setAttribute("aria-pressed", String(on));
    clearTimeout(BT.timer);
    if (on) loadBatches();
  }

  function batchState(html) {
    $("bt-state").innerHTML = html;
    $("bt-state").hidden = !html;
  }

  function batchError(e) {
    batchState(`<span class="neg" role="alert">Could not load batches: ${fmt.esc(e.message)}</span> <button type="button" class="linkbtn" id="bt-retry">Retry</button>`);
    $("bt-retry").addEventListener("click", loadBatches);
  }

  async function loadBatches() {
    $("bt-pick").hidden = $("bt-box").hidden = true;
    $("bt-line").textContent = "";
    batchState("Loading batches…");
    try {
      const all = await api.get("/api/batches");
      if (!all.length) return batchState(`<div class="empty">No batches yet. Start one from the command line: stm batch --help</div>`);
      const keep = $("bt-sel").value;
      $("bt-sel").innerHTML = all.map((b) => `<option value="${fmt.esc(b.id)}">${fmt.esc(b.id)} · ${fmt.esc(b.created.slice(0, 10))}</option>`).join("");
      if (all.some((b) => b.id === keep)) $("bt-sel").value = keep;
      $("bt-pick").hidden = false;
      await loadBatch();
    } catch (e) { batchError(e); }
  }

  async function loadBatch() {
    clearTimeout(BT.timer);
    try { BT.batch = await api.get(`/api/batches/${encodeURIComponent($("bt-sel").value)}`); }
    catch (e) { return batchError(e); }
    const b = BT.batch;
    $("bt-line").textContent = `Development ${b.dev_start} to ${b.dev_end} · Holdout ${b.holdout_from} to ${b.holdout_end} · ${b.rows.length} attempts · holdout opened ${b.opened}×`;
    batchState(b.status === "running" ? `Running: ${b.done} of ${b.total}` : "");
    $("bt-box").hidden = false;
    drawBatch();
    if (b.status === "running" && !$("batch-view").hidden) BT.timer = setTimeout(loadBatch, 2000);
  }

  function drawBatch() {
    const { key, dir } = BT.sort;
    document.querySelectorAll("#bt-head th").forEach((th) => {
      const btn = th.querySelector("[data-sort]"), on = btn.dataset.sort === key;
      if (on) th.setAttribute("aria-sort", dir > 0 ? "ascending" : "descending"); else th.removeAttribute("aria-sort");
      btn.textContent = btn.textContent.replace(/ [▲▼]$/, "") + (on ? (dir > 0 ? " ▲" : " ▼") : "");
    });
    const rows = BT.batch.rows.slice().sort((a, b) => {
      const x = BT_VALUE[key](a), y = BT_VALUE[key](b);
      if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;       // empty values last, both ways
      return (x > y ? 1 : x < y ? -1 : 0) * dir;
    });
    const notRun = (n, why) => `<td colspan="${n}" class="muted" style="white-space:normal">Not run: ${fmt.esc(why)}</td>`;
    const pair = (m) => `<td class="num ${fmt.cls(m.cagr_pct)}">${fmt.upct(m.cagr_pct)}</td><td class="num">${fmt.upct(m.max_dd_pct)}</td>`;
    const cells = (r) => {
      if (r.dev && r.dev.error) return notRun(5, r.dev.error);
      const dev = r.dev ? `<td class="num">${r.dev.trades}</td>${pair(r.dev)}` : `<td colspan="3" class="muted">Waiting</td>`;
      const hold = !r.holdout ? `<td class="muted">Locked</td><td class="muted">Locked</td>` : r.holdout.error ? notRun(2, r.holdout.error) : pair(r.holdout);
      return dev + hold;
    };
    $("bt-rows").innerHTML = rows.map((r) => `<tr><td>${fmt.esc(r.strategy)}</td><td class="${Object.keys(r.changed).length ? "mono" : ""}">${fmt.esc(paramText(r))}</td>${cells(r)}</tr>`).join("");
  }

  async function runTests() {
    batchView(false);
    const tests = selected();
    if (!tests.length) return toast("Select at least one test", true);
    const all = !isRun() && $("rp").value === "__all";
    if (all && !tests.includes("scenarios")) tests.push("scenarios");
    const body = { strategy: strategyRef(), markets: parseInt($("univ").value, 10) || 50, tests };
    if (isRun()) body.run_id = setup.run_id;
    else Object.assign(body, { preset: all ? "realistic" : $("rp").value, profile: $("rprof").value });
    await watch(() => runJob("/api/robustness", body, onProgress), finishedTests);
  }

  async function vault() {
    const btn = $("vault");
    const preset = vaultPreset();
    if (btn.dataset.mode === "init") {
      await busy(btn, async () => { await api.post("/api/vault", { preset, seeds: 20 }); toast("Vault created: 20 seeds locked"); await loadVault(); });
      return;
    }
    const ok = await STM.ask({ title: "Open the holdout vault?", confirmLabel: "Open vault",
      body: "<div>Every opening is recorded and counted as an attempt; opening it again for the same strategy downgrades the result.</div>" });
    if (!ok) return;
    const body = { strategy: strategyRef(), preset, confirm: true };
    if (isRun()) body.run_id = setup.run_id;
    else Object.assign(body, { profile: $("rprof").value });
    await watch(() => runJob("/api/vault/evaluate", body, onProgress), async (r) => {
      $("vault-card").hidden = false;
      $("vault-result").innerHTML = `<div>${dot(r.vault.status)} ${fmt.esc(r.vault.result)}</div>`
        + (r.development ? `<div class="sub" style="margin-top:6px">Development multiverse: ${fmt.esc(r.development.result)}</div>` : "");
      await Promise.all([loadVault(), loadLatest()]);
    });
  }

  document.addEventListener("DOMContentLoaded", async () => {
    let got = {};
    try { got = await init(); await onSetup(); } catch (e) { toast(e.message, true); }
    if (got.job) {
      STM.owned.add(got.job.id);
      const url = `/api/jobs/${got.job.id}`;
      onProgress(got.job);
      watch(() => follow({ url, events: `${url}/events` }, onProgress), finishedTests);
    }
    $("rs").addEventListener("change", () => fillSetups(nav.recall("rb.setup." + $("rs").value, "")).then(onSetup).catch((e) => toast(e.message, true)));
    $("setup").addEventListener("change", () => onSetup().catch((e) => toast(e.message, true)));
    $("setup-view").addEventListener("click", () => {
      $("setup-list").hidden = !$("setup-list").hidden;
      $("setup-view").setAttribute("aria-expanded", String(!$("setup-list").hidden));
    });
    $("cancel").addEventListener("click", () => {
      if (!jobId) return;
      $("cancel").disabled = true;
      api.del(`/api/jobs/${jobId}`).catch((e) => toast(e.message, true));
    });
    $("rp").addEventListener("change", () => Promise.all([loadVault(), loadAttempts()]).catch((e) => toast(e.message, true)));
    $("rprof").addEventListener("change", onProfile);
    $("run").addEventListener("click", () => runTests().catch(() => {}));
    $("batch-btn").addEventListener("click", () => batchView($("batch-btn").getAttribute("aria-pressed") !== "true"));
    $("bt-sel").addEventListener("change", loadBatch);
    $("bt-head").addEventListener("click", (e) => {
      const b = e.target.closest("[data-sort]");
      if (!b || !BT.batch) return;
      BT.sort = { key: b.dataset.sort, dir: BT.sort.key === b.dataset.sort ? -BT.sort.dir : -1 };
      drawBatch();
    });
    $("vault").addEventListener("click", () => vault().catch(() => {}));
    $("vault-edit").addEventListener("click", editVault);
  });
})();
