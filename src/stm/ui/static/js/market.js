/* Screen 1 · Market */
(function () {
  "use strict";
  const { api, runJob, busy, toast, fmt, nav, seg } = STM;
  const $ = (id) => document.getElementById(id);
  let current = null;            // market summary
  const firstVisit = !nav.recall("market.state", null);      // read before anything stores a state
  let ms = null;                 // saved markets: multi-select
  let seedTyped = false;         // a typed seed is kept; otherwise every build gets a new one
  const ORDER = ["bull", "range", "bear", "crash"];
  const SPREAD_TIP = "HistData has bid prices only. Spread is the pair's typical one for that hour, measured from tick months.";

  let presets = [];
  /* what the panel shows: asset class, real / synthetic; the length slider decides the rest (docs/knowledge.md section 19) */
  const ST = Object.assign({ asset: "stocks", source: "real", bars: "1Day" }, nav.recall("market.state", {}));
  const isFx = () => ST.asset === "forex";
  const isReal = () => ST.source === "real";
  /* slider stops: d = sessions (Intraweek), h = hours (Intraday), y = years (Daily) */
  const STOCK_STOPS = [{ d: 1 }, { d: 2 }, { d: 3 }, { d: 4 }, { d: 5 }, { d: 10 }, { d: 21 }, { d: 63 }, { y: 1 / 12 }, { y: 0.25 }, { y: 0.5 }, { y: 1 }, { y: 2 }, { y: 3 }, { y: 5 }, { y: 10 }];
  const FX_STOPS = [1, 2, 4, 8, 12, 24].map((h) => ({ h })).concat([5, 10, 21, 63].map((d) => ({ d })));
  const FX_YEARS = [0.5, 1, 2, 3, 5, 10].map((y) => ({ y }));       // real forex: daily history from the imported bars
  /* Real stocks: the day picker holds up to 5 downloaded sessions, so the longer session stops are hidden */
  const stops = () => (isFx() ? (isReal() ? FX_STOPS.concat(FX_YEARS) : FX_STOPS) : STOCK_STOPS.filter((t) => !isReal() || !t.d || t.d <= 5));
  const stop = () => stops()[parseInt($("len").value, 10)];
  let lastStop = null;
  const span = (t) => t.d || (t.h ? t.h / 24 : t.y * 252);       // length in sessions
  const defaultStop = (st) => (isFx() ? st.findIndex((t) => t.h === 24) : st.length - 1);
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
  function stopWords(t) {
    if (t.d) return [{ 5: "1 week", 10: "2 weeks", 21: "1 month", 63: "3 months" }[t.d] || plural(t.d, "day"), isFx() ? "Sessions" : "Intraweek"];
    if (t.h) return [plural(t.h, "hour"), "Intraday"];
    return [t.y < 1 ? plural(Math.round(t.y * 12), "month") : plural(t.y, "year"), "Daily"];
  }
  const isIntraweek = () => !!stop().d;
  const sessions = () => stop().d || 1;
  const hasBars = () => isReal() && !!stop().y;                        // real data with a length in years
  const fiveMin = () => hasBars() && ST.bars === "5Min";
  /* what a years build would use: downloaded symbols and their range, of daily bars (all stocks) or minute bars (the ticker list) */
  function barCoverage(p) {
    const c = p.coverage;
    if (!fiveMin()) return { n: c.symbols.length, k: c.symbols.length - c.missing.length, have: yearsHave(c) };
    const mine = StockData.rows(), index = c.symbols.find((s) => s.symbol === p.benchmark);
    return { n: mine.length, k: mine.filter((s) => !StockData.lacks(s, stop().y)).length, have: yearsHave((index && index.timeframes["1Min"]) || {}) };
  }
  /* no picking: forex has one set; stocks use everything, or the ticker list for single sessions (ticks are downloaded for it only) */
  const realPreset = () => presets.find((x) => x.kind === "real" && (isFx() ? x.class === "forex" : x.class !== "forex" && x.coverage.broad === !isIntraweek()));
  /* real forex: the imported pairs, the picked ones (default: those with USD) and the days they share */
  const imported = () => (realPreset() || {}).pairs || [];
  const picked = () => {
    const usd = imported().filter((x) => x.symbol.includes("USD"));
    const on = ST.pairs || (usd.length ? usd : imported()).map((x) => x.symbol);
    return imported().filter((x) => on.includes(x.symbol));
  };
  function fxRange() {
    const ps = picked(), first = ps.map((x) => x.first).sort().pop(), last = ps.map((x) => x.last).sort()[0];
    return ps.length && first <= last ? { first, last } : {};
  }
  /* sessions from the first shared day to the End day, and whether the length asks for more */
  function fxSessions() {
    const r = fxRange(), end = $("end-day").value || r.last;
    let n = 0;
    for (let t = Date.parse(r.first); t <= Date.parse(end); t += 864e5) if (new Date(t).getUTCDay() % 6) n++;
    return n;
  }
  const fxShort = () => !!fxRange().first && fxSessions() * 1.02 < (stop().y ? stop().y * 260 : stop().d || 1);
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const dparts = (d) => { const [y, m, dd] = d.split("-").map(Number); return { y, m, dd, wd: new Date(Date.UTC(y, m - 1, dd)).getUTCDay() }; };
  const dayLong = (d) => { const p = dparts(d); return `${DAYS[p.wd]} ${p.dd} ${MONTHS[p.m - 1]} ${p.y}`; };
  const dayShort = (d) => { const p = dparts(d); return `${p.dd} ${MONTHS[p.m - 1]} ${p.y}`; };
  const dayNoYear = (d) => { const p = dparts(d); return `${p.dd} ${MONTHS[p.m - 1]}`; };

  function saveState() { nav.remember("market.state", ST); }

  function loadingState() {
    $("preset").innerHTML = `<option>Loading</option>`; $("preset").disabled = true;
  }

  async function loadPresets() {
    try { presets = await api.get("/api/presets"); }
    catch (e) { $("preset").innerHTML = ""; throw e; }
    // first visit with no real data: start where Generate works
    if (firstVisit && !presets.some((x) => x.kind === "real" && (x.coverage.first || (x.pairs || []).length))) ST.source = "synthetic";
    fillPresets();
    $("preset").disabled = false;
    panelState();
  }

  /* the picker holds only what fits the asset class */
  function fillPresets() {
    const opt = (p, text) => `<option value="${fmt.esc(p.name)}" title="${fmt.esc(p.description)}">${fmt.esc(text)}</option>`;
    const keep = $("preset").value;
    const syn = presets.filter((p) => p.kind === "synthetic" && (isFx() ? p.session === "fx" : p.session !== "fx"));
    $("preset").innerHTML = syn.map((p) => opt(p, p.name + (p.builtin ? "" : " (custom)"))).join("");
    $("preset").value = syn.some((p) => p.name === keep) ? keep : isFx() ? "fx_majors" : "realistic";
  }

  /* the slider: stops of the asset class, text value, spelled-out aria-valuetext */
  function drawSlider(reset) {
    const st = stops(), len = $("len");
    if (reset || !lastStop) { len.max = st.length - 1; len.value = defaultStop(st); }
    else if (len.max !== String(st.length - 1) || !st.includes(stop())) {
      /* the list changed (Real hides the long stops): keep the stop, else the nearest shorter one, never a longer one */
      let i = st.findIndex((t) => t === lastStop || (t.d && t.d === lastStop.d) || (t.h && t.h === lastStop.h) || (t.y && t.y === lastStop.y));
      if (i < 0) { i = 0; st.forEach((t, j) => { if (span(t) <= span(lastStop)) i = j; }); }
      len.max = st.length - 1; len.value = i;
    }
    lastStop = stop();
    const [w, type] = stopWords(stop());
    $("len-val").textContent = `${w} · ${fiveMin() ? "5 min" : type}`;
    len.setAttribute("aria-valuetext", `${w}, ${type}`);
  }

  /* one function decides which controls show (the per-state table in docs/knowledge.md section 19) */
  function panelState() {
    seg_asset.set(ST.asset);
    seg_src.set(ST.source);
    $("five-min").checked = ST.bars === "5Min";
    drawSlider(false);                 // first: the slider may still sit on a stop this source hides
    $("bars-line").hidden = !hasBars();
    const real = isReal(), fx = isFx(), week = isIntraweek(), p = realPreset();
    $("real-box").hidden = !(real && p);
    $("day-box").hidden = !(real && (fx || week));
    $("day").hidden = fx;
    $("end-day").hidden = !fx;
    $("syn-box").hidden = real;
    $("f-syms").hidden = real;
    $("shock-box").hidden = real || fx || week;
    $("legend").hidden = $("strip-lbl").parentElement.parentElement.hidden = fx;
    $("regimes-card").hidden = fx;
    if (fx && parseInt($("syms").value, 10) > 7) $("syms").value = 7;
    realInfo();
    drawDays();
    genState();
    savedFilter();
    $("chart").querySelector(".empty") && ($("chart").querySelector(".empty").textContent = "Generate a market or pick a saved one.");
  }

  const yearsHave = (c) => (c.first && c.last ? (Date.parse(c.last) - Date.parse(c.first)) / (365.25 * 864e5) : 0);

  /* what the real market would be built from */
  function realInfo() {
    const p = realPreset(), hint = $("len-hint");
    hint.hidden = true;
    $("real-none").hidden = !(isReal() && p && (isFx() ? !imported().length : isIntraweek() ? !dayRows.length : !p.coverage.first));
    $("real-none-txt").textContent = isFx() ? "No forex data yet." : isIntraweek() ? "No complete day yet." : "No real data yet.";
    if (!isReal() && stop().d > 5) {
      hint.textContent = "Length sets how many trading sessions of minute bars are generated. Ticks and quotes are generated only for the last 5 sessions, so earlier sessions are tested on bars alone. Longer lengths take longer to generate.";
      hint.hidden = false;
    }
    if (!p) { $("real-info").innerHTML = ""; return; }
    if (isFx()) {
      const on = new Set(picked().map((x) => x.symbol)), r = fxRange();
      const tag = picked().some((x) => x.spread) ? `<span class="tag-mute" title="${SPREAD_TIP}">Spread estimated</span>` : "";
      const held = document.activeElement && document.activeElement.dataset.fx;
      $("real-info").innerHTML = !imported().length ? "" : statusCard(r.first ? "Pass" : "Mute", r.first ? `${dayShort(r.first)} – ${dayShort(r.last)}` : on.size ? "No shared days" : "No pair picked")
        + `<div class="tk-grid">${imported().map((x) => `<label class="chk" title="${dayShort(x.first)} – ${dayShort(x.last)}"><input type="checkbox" role="switch" class="sw" data-fx="${x.symbol}"${on.has(x.symbol) ? " checked" : ""}>${x.symbol}</label>`).join("")}</div>${tag}`;
      const back = held && $("real-info").querySelector(`[data-fx="${held}"]`);
      if (back) back.focus({ preventScroll: true });
      if (fxShort()) {
        const n = fxSessions();
        hint.innerHTML = `Only ${n < 260 ? plural(n, "day") : `${Math.floor(n / 260)}Y`} up to the End day. <button class="linkbtn" type="button">Get more</button>`; hint.hidden = false;
      }
      return;
    }
    if (isIntraweek()) {
      const days = windowDays(), miss = missingDays();
      $("real-info").innerHTML = !days.length ? "" : `<div class="tk-grid" role="list">${days.map((d) => {
        const no = miss.includes(d), word = `${dayLong(d)}, ${no ? "not downloaded" : "downloaded"}`;
        return `<div class="tk" role="listitem" data-state="${no ? "none" : "ok"}" title="${word}" aria-label="${word}"><span>${no ? "" : "✓ "}${dayNoYear(d)}</span></div>`; }).join("")}</div>`
        + (miss.length ? `<button class="btn2" type="button" id="day-get">Download ${plural(miss.length, "day")}</button>` : "");
      return;
    }
    const c = p.coverage, v = barCoverage(p), need = stop().y;
    const short = v.have + 0.02 < need;
    const behind = c.last && c.symbols.some((s) => s.symbol === p.benchmark && s.stale);
    $("real-info").innerHTML = statusCard(short || v.k < v.n ? "Mute" : behind ? "Watch" : "Pass", v.k && c.last ? `${v.k} of ${v.n} · to ${dayShort(c.last)}` : `${v.k} of ${v.n} downloaded`)
      + (!fiveMin() ? `<div class="sub">${v.n - 1} symbols, ${c.delisted} delisted. Missing bars are filled.</div>` : "");
    if (short && (fiveMin() || v.have)) {
      hint.innerHTML = `Only ${Math.floor(v.have) || "&lt;1"}Y of ${fiveMin() ? "minute " : ""}data downloaded. <button class="linkbtn" type="button">Get more</button>`; hint.hidden = false;
    }
  }

  function statusCard(dot, label) {
    return `<div class="status-line"><span class="st-dot ${dot}" role="img" aria-label="${label}"></span><span class="sub">${label}</span></div>`;
  }

  /* ---------- End day (real intraweek and forex): the days that are downloaded ---------- */
  let dayRows = [];
  async function loadDays() {
    if (isFx()) { dayRows = []; $("day-err").hidden = true; drawDays(); return; }
    const sel = $("day");
    sel.innerHTML = `<option>Loading days...</option>`; sel.disabled = true;
    $("day-err").hidden = true;
    try { dayRows = await api.get("/api/data/fine?asset=stocks"); }
    catch (e) { dayRows = []; sel.innerHTML = ""; $("day-err").hidden = false; genState(); return; }
    const need = StockData.tickers().length;
    dayRows = dayRows.filter((r) => r.symbols >= need);          // days every listed symbol has
    drawDays();
  }
  /* real forex: any day of the imported range, the newest unless the user picked one */
  function endDay() {
    const el = $("end-day"), c = fxRange();
    el.min = c.first || ""; el.max = c.last || ""; el.disabled = !c.first;
    if (!el.dataset.picked || !el.value || el.value < el.min || el.value > el.max) el.value = c.last || "";
  }
  function drawDays() {
    if (isFx()) {
      if (isReal()) endDay();
      realInfo(); genState(); return;
    }
    const sel = $("day"), rows = dayRows;
    if (!$("day-err").hidden) return;
    if (!rows.length) {
      sel.innerHTML = `<option value="">No days downloaded</option>`; sel.disabled = true;
    } else {
      const keep = sel.value || nav.recall("market.day", null);
      sel.innerHTML = rows.map((r) => `<option value="${fmt.esc(r.day)}">${dayLong(r.day)}</option>`).join("");
      sel.disabled = false;
      if (keep && rows.some((r) => r.day === keep)) sel.value = keep;
    }
    realInfo(); genState();
  }
  /* the sessions of an intraweek market (the server's session calendar), and those not downloaded */
  function windowDays() {
    if (isFx() || !isReal() || !isIntraweek() || !$("day").value) return [];
    const row = dayRows.find((r) => r.day === $("day").value);
    return ((row && row.sessions) || []).slice(-sessions());
  }
  function missingDays() {
    const have = new Set(dayRows.map((r) => r.day));
    return windowDays().filter((d) => !have.has(d));
  }

  const seedOk = () => /^\d+$/.test($("seed").value.trim()) && Number($("seed").value) <= Number.MAX_SAFE_INTEGER;
  const newSeed = () => { $("seed").value = Math.floor(Math.random() * 2 ** 31); seedTyped = false; };

  function genState() {
    const real = isReal(), p = realPreset();
    let why = "";
    const badSeed = !real && !seedOk();
    const bad = "Seed must be a whole number";
    if (badSeed) { why = bad; $("gen-err").textContent = bad; $("gen-err").hidden = false; }
    else if ($("gen-err").textContent === bad) { $("gen-err").textContent = ""; $("gen-err").hidden = true; }
    if (real && isFx()) {
      const day = $("end-day");
      if (!imported().length) why = "Download forex data first.";
      else if (!fxRange().first) why = picked().length ? "These pairs share no days." : "Pick a pair.";
      else if (!day.value || !day.checkValidity()) why = "Pick a day inside the imported range.";
      else if (fxShort()) why = "Download more data first.";
    } else if (real && isIntraweek()) {
      if (!$("day").value) why = "Download the missing days first.";
      else if (missingDays().length) why = "Download the missing days first.";
    } else if (real) {
      const v = p && barCoverage(p);
      if (!v || !v.have) why = "Download the data first.";
      else if (v.have + 0.02 < stop().y) why = "Download more data first.";
    }
    $("gen").disabled = !!why;
    $("gen").title = why;
    $("gen").textContent = real ? "Build market" : "Generate market";
  }

  /* ---------- saved markets: filter by asset class only ---------- */
  let savedAll = [];
  function lengthText(m) {
    if (m.mode === "intraday") return m.hours ? `${+m.hours}h` : plural(m.n_days || 1, "day");
    const y = Number(m.years);
    return y < 1 ? `${Math.round(y * 12)}M` : `${+y.toFixed(1)}Y`;
  }
  function metaText(m) {
    const src = m.kind === "real" ? "Real" : "Synthetic";
    return `${src} · ${lengthText(m)}${m.kind === "real" && m.mode === "intraday" && m.day ? ` · ${dayShort(m.day)}` : ""}`;
  }
  function savedFilter() {
    const rows = savedAll.filter((m) => m.asset === ST.asset);
    const row = (m) => m.unsupported
      ? `<span class="saved-row" aria-disabled="true" style="opacity:.45;cursor:default" title="${m.kind === "hybrid" ? "Built with a removed feature (hybrid). Rebuild it." : "Built before forex support was removed. Rebuild it."}"><span class="name">${fmt.esc(m.label)}</span><span class="num muted">Unsupported</span></span>`
      : `<a role="option" class="saved-row${current && current.id === m.id ? " active" : ""}" data-id="${fmt.esc(m.id)}" title="${fmt.esc(m.id)}">
         <span class="name">${fmt.esc(m.label)}</span><span class="num muted">${fmt.esc(metaText(m))}</span></a>`;
    const group = (name, list) => (list.length
      ? `<div role="group" aria-label="${name}"><div class="saved-head" aria-hidden="true">${name}</div>${list.map(row).join("")}</div>` : "");
    const usable = rows.filter((m) => !m.unsupported);
    $("saved").innerHTML = rows.length
      ? group("Real", usable.filter((m) => m.kind === "real")) + group("Synthetic", usable.filter((m) => m.kind !== "real"))
        + rows.filter((m) => m.unsupported).map(row).join("")
      : `<div class="empty">No saved ${isFx() ? "Forex" : "Stocks"} markets. Build one above.</div>`;
    if (ms) ms.apply();
  }

  const marketLabel = (id) => (savedAll.find((m) => m.id === id) || { label: id }).label;

  function deleteMarkets() {
    const ids = ms.ids();
    if (!ids.length) return;
    let failed = [];
    STM.dialog({
      title: ids.length === 1 ? `Delete market ${marketLabel(ids[0])}?` : `Delete ${ids.length} markets?`,
      body: "<div>Saved runs keep their results but can no longer be opened in Backtest.</div>",
      confirmLabel: ids.length === 1 ? "Delete market" : `Delete ${ids.length} markets`,
      onConfirm: async () => {
        failed = await STM.each(ids, (id) => api.del(`/api/markets/${encodeURIComponent(id)}`), marketLabel);
        if (failed.length === ids.length) throw new Error(failed[0]);
        return ids.length - failed.length;
      },
      onClosed: async (n) => {
        if (!n) return;
        if (failed.length) toast(STM.partial("Deleted", ids.length, "markets", failed), true);
        else toast(`Deleted ${plural(n, "market")}`);
        ms.set([]);
        savedAll = await api.get("/api/markets");
        if (current && !savedAll.some((m) => m.id === current.id)) {
          current = null; Z.win = null; Z.geo = null;
          $("use").href = "/backtest";
          ["strip", "checks", "regimes"].forEach((id) => { $(id).innerHTML = ""; });
          ["mkt-sub", "character", "zoom-info"].forEach((id) => { $(id).textContent = ""; });
          $("sym").innerHTML = ""; $("sym-title").textContent = "–";
          $("chart").innerHTML = `<div class="empty">Generate a market or pick a saved one.</div>`;
        }
        await loadSaved();
      },
    });
  }

  async function loadSaved(selectId) {
    try { savedAll = await api.get("/api/markets"); }
    catch (e) {
      $("saved").innerHTML = `<div class="empty">Could not load saved markets. <button class="linkbtn" type="button" id="saved-retry">Retry</button></div>`;
      $("saved-retry").addEventListener("click", () => loadSaved(selectId));
      return;
    }
    const want = selectId || nav.param("market") || nav.recall("market", null);
    const target = savedAll.find((m) => m.id === want);
    if (target && !target.unsupported && target.asset !== ST.asset) {
      ST.asset = target.asset; ST.source = target.kind === "real" ? "real" : "synthetic";   // the switches follow the market that is opened
      saveState(); fillPresets(); drawSlider(true); panelState(); loadDays();
    } else savedFilter();
    const inAsset = savedAll.filter((m) => m.asset === ST.asset && !m.unsupported);
    const pick = (target && !target.unsupported ? target : null) || inAsset[0];
    if (pick && (!current || current.id !== pick.id)) await openMarket(pick.id);
  }

  async function openMarket(id) {
    current = await api.get(`/api/markets/${encodeURIComponent(id)}`);
    nav.remember("market", id);
    $("use").href = `/backtest?market=${encodeURIComponent(id)}`;
    const fx = current.asset === "forex";
    const syms = [...current.symbols].sort((a, b) => (b === "INDEX") - (a === "INDEX"));   // INDEX first
    const asked = nav.param("symbol");
    const prefer = asked && syms.includes(asked) ? asked : syms.includes("INDEX") ? "INDEX" : syms[0];
    $("sym").innerHTML = syms.map((s) => `<option${s === prefer ? " selected" : ""}>${s}</option>`).join("");
    const sp = current.spec, name = current.name;
    $("mkt-sub").textContent = current.mode === "intraday"
      ? `${name} · ${current.day ? dayShort(current.day) : `seed ${sp.seed}`} · ${sp.symbols} sym · ${current.hours ? `${current.hours}h` : plural(current.n_days || 1, "day")} · ${current.timeframe}`
      : `${name} · seed ${sp.seed} · ${sp.symbols} sym · ${sp.years}y · ${current.timeframe}`;
    if (current.generator) $("mkt-sub").textContent += ` · generator ${current.generator}`;
    if (current.spread_estimated) $("mkt-sub").insertAdjacentHTML("beforeend", `<span class="tag-mute" title="${SPREAD_TIP}">Spread estimated</span>`);
    document.querySelectorAll("#saved [data-id]").forEach((a) => a.classList.toggle("active", a.dataset.id === id));
    rangeButtons();
    $("legend").hidden = fx;
    $("strip-lbl").parentElement.parentElement.hidden = fx;
    $("regimes-card").hidden = fx;
    renderRegimes();
    await showSymbol(prefer);
  }

  const TF_MIN = { "1Hour": 60, "15Min": 15, "5Min": 5, "1Min": 1 };
  /* intraday markets: All 1D 3H 1H 15m 5m (1D only with several sessions); daily: 1M ... All */
  function rangeButtons() {
    const intra = current && current.mode === "intraday";
    document.querySelectorAll(".zbtn[data-days]").forEach((b) => { b.hidden = b.id === "r-1d" ? !(intra && current.n_days > 1) : intra; });
    document.querySelectorAll(".zbtn[data-hours]").forEach((b) => { b.hidden = !intra; });
  }

  /* ---------- zoomable chart: candles follow the visible range (monthly ... daily ... native bars) ---------- */
  const SIZE = { "1Min": "1-minute", "5Min": "5-minute", "10Min": "10-minute", "15Min": "15-minute", "30Min": "30-minute",
                 "1Hour": "Hourly", "1Day": "Daily",
                 "1Week": "Weekly", "1Month": "Monthly", "1Quarter": "Quarterly", "1Year": "Yearly" };
  const minBars = () => (Z.win && Z.win.timeframe === "1Min" ? 5 : 20);   // 5m must fit on 1-minute bars
  const Z = { sym: null, mid: null, win: null, geo: null, seq: 0, timer: null, drag: null, ma: nav.recall("market.ma", true),
             size: "auto" };
  const MAX_CANDLES = 260;

  async function loadWindow(start, end) {
    if (!current || !Z.sym) return null;
    const seq = ++Z.seq;
    const range = start === undefined ? "" : `&start=${start}&end=${end}`;
    const size = Z.size !== "auto" ? `&size=${Z.size}` : "";
    const ch = await api.get(`/api/markets/${encodeURIComponent(current.id)}/chart?symbol=${encodeURIComponent(Z.sym)}&max=${MAX_CANDLES}${range}${size}`);
    if (seq !== Z.seq) return null;            // a newer zoom / pan already asked
    Z.win = ch;
    drawChart();
    return ch;
  }

  const maName = (i, k) => (i ? `MA ${i[k]}${i.unit === "d" ? "d" : " bars"}` : "MA");

  function drawChart() {
    const w = Z.win;
    if (!w) return;
    $("ma-fast").textContent = maName(w.ma_info, "fast");
    $("ma-slow").textContent = maName(w.ma_info, "slow");
    hideHover();                               // the candle under the mouse changed
    Z.geo = SVGCharts.candlesZoom($("chart"), w, { ma: Z.ma });
    const lbl = Z.sym === "INDEX" ? "Index regime" : `${Z.sym} regime`;   // the strip follows the selected symbol
    $("strip-lbl").textContent = lbl;
    SVGCharts.regimeStrip($("strip"), w.regimes || [], { label: `${lbl} strip` });
    const all = w.start === 0 && w.end === w.bars;
    const stepped = Z.size !== "auto" && w.size !== Z.size ? ` (${SIZE[Z.size] || Z.size}: zoom in)` : "";
    $("zoom-info").textContent = `${SIZE[w.size] || w.size} candles${stepped} · ${w.first} – ${w.last}${all ? " · scroll to zoom" : " · double-click for all"}`;
    const can = new Set((w.sizes || []).map((x) => x.size));
    document.querySelectorAll(".zbtn[data-size]").forEach((b) => {
      const sz = b.dataset.size;
      b.disabled = sz !== "auto" && !can.has(sz);
      b.title = b.disabled ? `This market has ${w.timeframe} bars; generate a market of 1 year or less with finer bars` : (sz === "auto" ? "The finest size that fits the visible range" : "");
      b.classList.toggle("on", sz === Z.size);
    });
    const days = (w.end - w.start) / Math.max(w.bars_per_day, 1e-9);
    document.querySelectorAll(".zbtn[data-days]").forEach((b) => {
      const d = Number(b.dataset.days);
      b.classList.toggle("on", d === 0 ? all : !all && Math.abs(days - d) <= Math.max(2, d * 0.03));
    });
    const hrs = (w.end - w.start) * (TF_MIN[w.timeframe] || 5) / 60;       // one session: hours in view
    document.querySelectorAll(".zbtn[data-hours]").forEach((b) => {
      const h = Number(b.dataset.hours);
      b.classList.toggle("on", !h || b.dataset.hours === "all" ? all : !all && Math.abs(hrs - h) <= Math.max(0.1, h * 0.05));
    });
  }

  function setView(start, end, now) {
    const w = Z.win;
    if (!w) return;
    const n = w.bars;
    const span = Math.max(Math.min(Math.round(end - start), n), Math.min(minBars(), n));
    start = Math.round(Math.max(0, Math.min(start, n - span)));
    if (start === w.start && start + span === w.end) return;
    Z.target = [start, start + span];
    clearTimeout(Z.timer);
    Z.timer = setTimeout(() => loadWindow(start, start + span).catch((e) => toast(e.message, true)), now ? 0 : 60);
  }

  function current_view() {
    const w = Z.win;
    return Z.target && Z.timer && Z.target[0] !== undefined ? Z.target : [w.start, w.end];
  }

  function zoomAt(frac, factor) {
    const w = Z.win;
    if (!w) return;
    const [s, e] = current_view();
    const span = e - s, anchor = s + frac * span;
    const ns = Math.max(minBars(), Math.min(w.bars, Math.round(span * factor)));
    setView(anchor - frac * ns, anchor - frac * ns + ns);
  }

  function showRange(days) {
    const w = Z.win;
    if (!w) return;
    if (!days) return setView(0, w.bars, true);
    const span = Math.round(days * w.bars_per_day);
    const e = current_view()[1];
    setView(e - span, e, true);
  }

  function showHours(h) {
    const w = Z.win;
    if (!w) return;
    if (h === "all" || h === "0") return setView(0, w.bars, true);
    const span = Math.max(1, Math.round(Number(h) * 60 / (TF_MIN[w.timeframe] || 5)));
    const e = current_view()[1];
    setView(e - span, e, true);
  }

  function pickSize(size) {
    /* a chosen candle size: zoom in (around the middle of the view) until it fits; it steps up by itself
       when zooming out past what fits */
    Z.size = size;
    const w = Z.win;
    if (!w) return;
    const info = (w.sizes || []).find((x) => x.size === size);
    const [s, e] = current_view();
    if (info && (e - s) / info.bars > MAX_CANDLES) {
      const span = Math.max(minBars(), Math.floor(MAX_CANDLES * info.bars));
      const mid = (s + e) / 2;
      setView(mid - span / 2, mid + span / 2, true);
    } else {
      clearTimeout(Z.timer);
      loadWindow(s, e).catch((err) => toast(err.message, true));
    }
  }

  function fracOf(e) {
    const r = $("chart").getBoundingClientRect();
    return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
  }

  function hideHover() { $("chart-tip").hidden = true; $("chart-cross").hidden = true; }

  function hover(e) {
    const tip = $("chart-tip"), cross = $("chart-cross");
    const g = Z.geo;
    if (!g || Z.drag) return hideHover();
    const bar = g.start + fracOf(e) * g.span;
    const c = g.candles.find((d) => bar >= d.a && bar < d.b) || g.candles[g.candles.length - 1];
    const ch = $("chart"), cardW = ch.closest(".card").offsetWidth; // layout px: the frame is CSS-scaled
    const x = ch.offsetLeft + g.X((c.a + c.b) / 2) / 1000 * ch.offsetWidth;
    cross.style.left = x + "px"; cross.style.top = ch.offsetTop + "px"; cross.style.height = ch.offsetHeight + "px";
    const sq = (k) => `<span class="sq" style="background:${SVGCharts.REGIME[k] || "#3f3f46"}"></span>`;
    const f = (v) => (v === null || v === undefined ? "–" : Number(v).toFixed(2));
    const chg = c.o ? (c.c / c.o - 1) * 100 : 0;
    const bars = c.b - c.a > 1 ? ` <span class="muted">(${c.b - c.a} bars)</span>` : "";
    const ma = Z.ma ? ` · ${maName(Z.win.ma_info, "fast")} ${f(c.ma_fast)} · ${maName(Z.win.ma_info, "slow")} ${f(c.ma_slow)}` : "";
    tip.innerHTML = `<b>${fmt.esc(c.t)}</b>${bars}<br>`
      + `O ${f(c.o)} · H ${f(c.h)} · L ${f(c.l)} · C ${f(c.c)} <span class="${chg >= 0 ? "pos" : "neg"}">${chg >= 0 ? "+" : ""}${chg.toFixed(1)} %</span><br>`
      + `${c.g ? sq(c.g) + " " + c.g[0].toUpperCase() + c.g.slice(1) : ""}${ma}`;
    tip.hidden = false; cross.hidden = false;
    const tw = tip.offsetWidth;
    tip.style.left = Math.min(Math.max(8, x + 12), cardW - tw - 8) + "px";
    tip.style.top = (ch.offsetTop + 8) + "px";
  }

  function wireChart() {
    const ch = $("chart");
    ch.addEventListener("wheel", (e) => {
      if (!Z.win) return;
      e.preventDefault();
      zoomAt(fracOf(e), e.deltaY > 0 ? 1.25 : 0.8);
    }, { passive: false });
    ch.addEventListener("mousedown", (e) => {
      if (!Z.win || e.button !== 0) return;
      const [s, en] = current_view();
      Z.drag = { x: e.clientX, start: s, end: en, w: ch.getBoundingClientRect().width };
      ch.classList.add("dragging");
      hideHover();
    });
    window.addEventListener("mousemove", (e) => {
      if (!Z.drag) return;
      const d = Z.drag, span = d.end - d.start;
      const shift = -Math.round((e.clientX - d.x) / d.w * span);
      setView(d.start + shift, d.end + shift);
    });
    window.addEventListener("mouseup", () => { if (Z.drag) { Z.drag = null; ch.classList.remove("dragging"); } });
    ch.addEventListener("mousemove", hover);
    ch.addEventListener("mouseleave", hideHover);
    ch.addEventListener("dblclick", () => showRange(0));
    document.querySelectorAll(".zbtn[data-days]").forEach((b) => b.addEventListener("click", () => showRange(Number(b.dataset.days))));
    document.querySelectorAll(".zbtn[data-hours]").forEach((b) => b.addEventListener("click", () => showHours(b.dataset.hours)));
    document.querySelectorAll(".zbtn[data-size]").forEach((b) => b.addEventListener("click", () => pickSize(b.dataset.size)));
    $("zoom-in").addEventListener("click", () => zoomAt(1, 0.5));
    $("zoom-out").addEventListener("click", () => zoomAt(1, 2));
    $("show-ma").checked = Z.ma;
    $("show-ma").addEventListener("change", (e) => { Z.ma = e.target.checked; nav.remember("market.ma", Z.ma); drawChart(); });
  }

  async function showSymbol(sym) {
    if (!current) return;
    $("sym-title").textContent = sym;
    // another symbol of the same market keeps the visible window
    const keep = Z.win && Z.mid === current.id ? [Z.win.start, Z.win.end] : null;
    Z.sym = sym;
    Z.mid = current.id;
    Z.target = null;
    const ch = keep ? await loadWindow(keep[0], keep[1]) : await loadWindow();
    renderChecks(sym);
    if (ch) renderRegimes(ch.summary || {});
  }

  function renderChecks(sym) {
    const checks = (current.realism || {})[sym] || [];
    $("checks-card").hidden = !checks.some((c) => c.status !== "N/A");        // real data, or too short to judge
    $("checks").innerHTML = checks.map((c) => {
      const v = c.value === null ? "–" : c.key === "annual_vol" ? (c.value * 100).toFixed(1) + " %" : Number(c.value).toFixed(2);
      const tip = (c.hint || "") + (c.note ? " " + c.note : "");
      return `<tr><td data-tip="${fmt.esc(tip)}">${fmt.esc(c.name)}</td><td class="num">${v}</td><td class="num" style="color:var(--muted)">${fmt.esc(c.target)}</td>
              <td class="${c.status === "N/A" ? "na" : c.status}">${c.status}</td></tr>`;
    }).join("");
  }

  function renderRegimes(rg) {
    /* true regimes of the selected symbol (what its price did; see docs/knowledge.md section 7) */
    rg = rg || {};
    const name = (k) => k[0].toUpperCase() + k.slice(1);
    const short = !!rg.too_short;
    $("strip").hidden = $("strip-lbl").hidden = short;            // too short: no strip (like forex)
    $("regimes-title").dataset.tip = short || !rg.windows ? "" : `Labelled with MA ${rg.windows.fast}/${rg.windows.slow} days, scaled to ${rg.days} trading days of history.`;
    const rows = short ? [] : ORDER.filter((k) => rg[k] && rg[k].episodes);
    const sw = (k) => `<span class="sq" style="background:${SVGCharts.REGIME[k]}"></span> `;
    $("regimes").innerHTML = rows.map((k) => `<tr><td>${sw(k)}${name(k)}</td>
      <td class="num">${Math.round(rg[k].share * 100)} %</td><td class="num">${rg[k].episodes}</td>
      <td class="num">${Math.round(rg[k].mean_len_days)} days</td></tr>`).join("")
      || `<tr><td colspan="4" class="sub">${short ? `Too short for regimes: needs 60+ trading days (has ${rg.days}).` : "No regimes."}</td></tr>`;
    const p = current.personality || {};
    const sh = current.shocks || {};
    const bits = [];
    if (p.vol_level) bits.push(`character: volatility ×${p.vol_level.toFixed(2)}`);
    if (p.bull) bits.push(`bull drift ${fmt.pct(p.bull.drift * 100, 0)}`);
    if (sh.halts || sh.crunch_days) bits.push(`${sh.halts || 0} halts · ${sh.crunch_days || 0} thin-liquidity days`);
    $("character").textContent = bits.join(" · ");
  }


  /* the picked shocks as process options; an unpicked one is switched off */
  function shockOptions() {
    const off = { gap: { gap_shock_rate: 0 }, news: { news_gap_rate: 0 }, halt: { halt_rate: 0 }, thin: { liquidity_crunch: false }, corr: { crash_corr: 0 } };
    const skip = Object.keys(off).filter((k) => !$("sh-" + k).checked);
    if (!$("rnd-shocks").checked || skip.length === 5) return { shocks: false };
    return Object.assign({ shocks: true }, ...skip.map((k) => off[k]));
  }

  async function generate() {
    const real = isReal(), fx = isFx(), t = stop();
    const body = { preset: real ? realPreset().name : $("preset").value, symbols: parseInt($("syms").value, 10),
                   seed: real ? Math.floor(Math.random() * 2 ** 31) : Number($("seed").value), years: t.y || 1, options: {}, shocks: [] };
    if (fx) { if (t.d) body.days = t.d; else if (t.h) body.hours = t.h; }
    else if (t.d) body.days = t.d;
    else if (!real) body.options = shockOptions();
    if (real && fx) { body.day = $("end-day").value; body.pairs = picked().map((x) => x.symbol); }
    else if (real && t.d) { body.day = $("day").value; nav.remember("market.day", body.day); }
    if (fiveMin()) body.bars = "5Min";
    const bar = $("gen-progress"), err = $("gen-err");
    err.hidden = true;
    bar.hidden = false;
    $("gen").textContent = "Building...";
    await busy($("gen"), async () => {
      try {
        const res = await runJob("/api/markets", body, (j) => { bar.firstElementChild.style.width = (j.progress * 100) + "%"; });
        toast("Market built.");
        if (!seedTyped) newSeed();
        current = null;
        await loadSaved(res.market_id);
      } catch (e) {
        if (e.message === "cancelled") return toast("Cancelled. No market was saved.");
        err.textContent = `Could not build: ${e.message}.`; err.hidden = false;
        toast(`Could not build: ${e.message}.`, true);
        throw e;
      }
    }).catch(() => {}).finally(() => { bar.hidden = true; bar.firstElementChild.style.width = "0"; genState(); });
  }

  async function exportMarkets(ids) {
    if (!ids.length) return toast("No market selected", true);
    await busy($("export"), async () => {
      const done = [];
      const failed = await STM.each(ids, async (id) => done.push(await api.post(`/api/markets/${encodeURIComponent(id)}/export`, {})), marketLabel);
      if (failed.length) toast(STM.partial("Exported", ids.length, "markets", failed), true);
      else if (ids.length === 1) toast(`Exported ${done[0].files.length} CSV file(s) to ${done[0].folder}`);
      else toast(`Exported ${ids.length} markets to ${done[0].folder}`);
    });
  }

  function marketMenu(ids, row, can) {
    if (!can) return [];                                  // unsupported markets have no menu
    if (ids.length > 1) return [{ label: `Export ${ids.length} markets as CSV`, run: () => exportMarkets(ids) },
      { label: `Delete ${ids.length} markets`, danger: true, run: deleteMarkets }];
    const id = ids[0];
    return [{ label: "Open", run: () => openMarket(id).catch((e) => toast(e.message, true)) },
      { label: "Use in Backtest", run: () => nav.go("backtest", { market: id }) },
      { label: "Export CSV", run: () => exportMarkets([id]) },
      { label: "Delete market", danger: true, run: deleteMarkets }];
  }

  let seg_asset, seg_src;
  function onAsset() {
    saveState();
    fillPresets();
    $("syms").value = isFx() ? 7 : 10;
    drawSlider(true);
    $("gen-err").hidden = true;
    panelState();
    loadDays();
  }

  document.addEventListener("DOMContentLoaded", async () => {
    seg_asset = seg($("seg-asset"), (v) => { if (v !== ST.asset) { ST.asset = v; onAsset(); } });
    seg_src = seg($("seg-src"), (v) => { ST.source = v; saveState(); panelState(); });
    $("five-min").addEventListener("change", (e) => { ST.bars = e.target.checked ? "5Min" : "1Day"; saveState(); panelState(); });
    $("len").addEventListener("input", panelState);          // another length can need other controls
    $("gen").addEventListener("click", generate);
    newSeed();
    $("seed").addEventListener("input", () => { seedTyped = true; genState(); });
    $("seed-new").addEventListener("click", () => { newSeed(); genState(); });
    $("real-go").addEventListener("click", () => nav.go("setup", !isFx() && isIntraweek() ? { data: "ticks" } : null));
    ms = STM.multiSelect({
      root: $("saved"), rowSel: ".saved-row", selectable: (r) => !!r.dataset.id, scroller: document.querySelector(".side"),
      onOpen: (id, row) => { if (id) openMarket(id).catch((e) => toast(e.message, true)); },
      onDelete: deleteMarkets,
      menu: marketMenu,
    });
    $("saved").setAttribute("role", "listbox"); $("saved").setAttribute("aria-multiselectable", "true"); $("saved").tabIndex = -1;
    $("export").addEventListener("click", () => exportMarkets(current ? [current.id] : []).catch(() => {}));
    $("sym").addEventListener("change", (e) => showSymbol(e.target.value));
    $("real-info").addEventListener("click", (e) => { if (e.target.id === "day-get") nav.go("setup", { data: "ticks", days: missingDays().join(",") }); });
    $("real-info").addEventListener("change", (e) => {
      const on = new Set(picked().map((x) => x.symbol)), s = e.target.dataset.fx;
      if (e.target.checked) on.add(s); else on.delete(s);
      ST.pairs = [...on]; saveState(); drawDays();
    });
    $("len-hint").addEventListener("click", (e) => { if (e.target.closest("button")) nav.go("setup", isFx() ? null : { data: "bars", years: stop().y }); });
    $("day").addEventListener("change", () => { nav.remember("market.day", $("day").value); drawDays(); });
    $("day-retry").addEventListener("click", loadDays);
    $("rnd-shocks").addEventListener("change", () => { $("shock-list").hidden = !$("rnd-shocks").checked; });
    $("end-day").addEventListener("change", () => { $("end-day").dataset.picked = "1"; drawDays(); });
    StockData.init(() => presets);
    loadingState();
    seg_asset.set(ST.asset); seg_src.set(ST.source);
    drawSlider(true);
    wireChart();
    try { await loadPresets(); await loadDays(); await loadSaved(); } catch (e) { toast(e.message, true); }
  });
})();
