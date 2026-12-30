/* Screen 1 · Market */
(function () {
  "use strict";
  const { api, runJob, busy, toast, fmt, nav, seg } = STM;
  const $ = (id) => document.getElementById(id);
  let current = null;            // market summary
  const firstVisit = !nav.recall("market.state", null);      // read before anything stores a state
  let seedTyped = false;         // a typed seed is kept; otherwise every build gets a new one
  const ORDER = ["bull", "range", "bear", "crash"];
  const REGIME_TIP = { bull: "Staircase up (higher highs, higher lows); close above a rising 200-day SMA.", range: "Sideways: ADX below 20, 50- and 200-day SMAs flat and tangled.",
    bear: "20 % or more below the recent peak; death cross (50-day SMA below the 200-day), both falling.", crash: "Near-vertical plunge with a red volume spike and RSI below 30." };
  const SPREAD_TIP = "HistData minutes are bid prices, so half the pair's typical spread (measured from your tick months) is added to get mid prices. This only corrects the prices: what a trade pays is the spread set in Risk, or the real quote where ticks exist.";
  const STOCK_TIP = "What this market is built from. Daily: every downloaded stock, delisted ones too; missing bars are filled. 5 min bars and lengths up to 1 week: your ticker list.";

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
  /* real forex: every imported pair that is on in Setup and covers the length up to the End day */
  const imported = () => ((realPreset() || {}).pairs || []).filter((x) => x.on);
  function weekdays(first, end) {
    const a = Date.parse(first), n = Math.round((Date.parse(end) - a) / 864e5) + 1, wd = new Date(a).getUTCDay();
    let k = Math.floor(n / 7) * 5;
    for (let i = 0; i < n % 7; i++) if ((wd + i) % 7 % 6) k++;
    return Math.max(0, k);
  }
  const fxNeed = () => (stop().y ? stop().y * 260 : stop().d || 1);
  const covering = (end) => imported().filter((x) => x.last >= end && weekdays(x.first, end) * 1.02 >= fxNeed());
  /* the newest day that the most pairs reach */
  const fxLast = () => imported().map((x) => x.last).sort().reverse()
    .reduce((a, d) => (covering(d).length > covering(a).length ? d : a), imported().map((x) => x.last).sort().pop() || "");
  const fxShort = () => !!$("end-day").value && !covering($("end-day").value).length;
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const dparts = (d) => { const [y, m, dd] = d.split("-").map(Number); return { y, m, dd, wd: new Date(Date.UTC(y, m - 1, dd)).getUTCDay() }; };
  const dayLong = (d) => { const p = dparts(d); return `${DAYS[p.wd]} ${p.dd} ${MONTHS[p.m - 1]} ${p.y}`; };
  const dayShort = (d) => { const p = dparts(d); return `${p.dd} ${MONTHS[p.m - 1]} ${p.y}`; };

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
    $("strip-lbl").parentElement.parentElement.hidden = fx;
    $("regimes-card").hidden = fx;
    drawInfo();
    if (fx && parseInt($("syms").value, 10) > 7) $("syms").value = 7;
    realInfo();
    drawDays();
    genState();
  }

  const yearsHave = (c) => (c.first && c.last ? (Date.parse(c.last) - Date.parse(c.first)) / (365.25 * 864e5) : 0);

  /* what the real market would be built from */
  function realInfo() {
    const p = realPreset(), hint = $("len-hint");
    hint.hidden = true;
    $("real-info").dataset.tip = isFx() ? "The pairs with a green dot in Setup that cover the length." : STOCK_TIP;
    $("real-none").hidden = !(isReal() && p && (isFx() ? !imported().length : isIntraweek() ? !dayRows.length : !p.coverage.first));
    $("real-none-txt").textContent = isFx() ? (((p || {}).pairs || []).length ? "All pairs are off." : "No forex data yet.") : isIntraweek() ? "No complete day yet." : "No real data yet.";
    if (!p || !isReal()) { $("real-info").innerHTML = ""; return; }
    if (isFx()) {
      const end = $("end-day").value, on = end ? covering(end) : [];
      if (on.some((x) => x.spread)) $("real-info").dataset.tip += ` ${SPREAD_TIP}`;
      $("real-info").innerHTML = !imported().length ? "" : statusCard(on.length ? "Pass" : "Mute", `${plural(on.length, "pair")}${end ? ` · to ${dayShort(end)}` : ""}`);
      if (fxShort()) {
        const n = Math.max(0, ...imported().filter((x) => x.last >= end).map((x) => weekdays(x.first, end)));
        hint.innerHTML = `Only ${n < 260 ? plural(n, "day") : `${Math.floor(n / 260)}Y`} up to the End day. <button class="linkbtn" type="button">Get more</button>`; hint.hidden = false;
      }
      return;
    }
    if (isIntraweek()) {
      const days = windowDays(), miss = missingDays();
      $("real-info").innerHTML = !days.length ? "" : statusCard(miss.length ? "Mute" : "Pass", `${days.length - miss.length} of ${plural(days.length, "day")} downloaded`)
        + (miss.length ? `<button class="linkbtn" type="button" id="day-get" style="align-self:flex-start">Get more</button>` : "");
      return;
    }
    const c = p.coverage, v = barCoverage(p), need = stop().y;
    const short = v.have + 0.02 < need;
    const behind = c.last && c.symbols.some((s) => s.symbol === p.benchmark && s.stale);
    $("real-info").innerHTML = statusCard(short || v.k < v.n ? "Mute" : behind ? "Watch" : "Pass", v.k && c.last ? `${v.k} of ${v.n} · to ${dayShort(c.last)}` : `${v.k} of ${v.n} downloaded`);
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
    const el = $("end-day"), all = imported();
    el.min = all.map((x) => x.first).sort()[0] || ""; el.max = all.map((x) => x.last).sort().pop() || ""; el.disabled = !all.length;
    if (!el.dataset.picked || !el.value || el.value < el.min || el.value > el.max) el.value = fxLast();
    if (stop().d === 5 && el.value) {                  // a week is Monday to Friday: show its Friday
      const t = Date.parse(el.value), iso = (add) => new Date(t + add * 864e5).toISOString().slice(0, 10);
      const off = 5 - (new Date(t).getUTCDay() || 7);
      el.value = iso(off) <= el.max ? iso(off) : iso(off - 7);
    }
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
      if (!imported().length) why = "Download or turn on a forex pair first.";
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
    if ($("gen-progress").hidden) $("gen-msg").textContent = badSeed ? "" : why;     // the button is hidden then
    $("gen").textContent = real ? "Build market" : "Generate market";
  }

  /* the market of the link, else the last one opened, else the first of this asset class */
  async function openLast() {
    const all = (await api.get("/api/markets")).filter((m) => !m.unsupported);
    const want = nav.param("market") || nav.recall("market", null), target = all.find((m) => m.id === want);
    if (target && target.asset !== ST.asset) {
      ST.asset = target.asset; ST.source = target.kind === "real" ? "real" : "synthetic";   // the switches follow the market that is opened
      saveState(); fillPresets(); drawSlider(true); panelState(); loadDays();
    }
    const pick = target || all.find((m) => m.asset === ST.asset);
    if (pick) await openMarket(pick.id);
  }

  async function openMarket(id) {
    current = await api.get(`/api/markets/${encodeURIComponent(id)}`);
    nav.remember("market", id);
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
    $("mkt-sub").title = current.spread_estimated ? SPREAD_TIP : "";
    rangeButtons();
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
  const Z = { sym: null, mid: null, win: null, geo: null, seq: 0, timer: null, drag: null, size: "",
              y: 1, ydrag: null, mouse: null };       // y: price axis stretch; mouse: the last move over the chart
  const MAX_CANDLES = 260;

  async function loadWindow(start, end) {
    if (!current || !Z.sym) return null;
    const seq = ++Z.seq;
    const range = start === undefined ? "" : `&start=${start}&end=${end}`;
    const unsaved = STM.indicators.unsaved();      // a choice the store refused to keep is still drawn
    const choice = unsaved ? `&choice=${encodeURIComponent(unsaved)}` : "";
    const ch = await api.get(`/api/markets/${encodeURIComponent(current.id)}/chart?symbol=${encodeURIComponent(Z.sym)}&max=${MAX_CANDLES}${range}${choice}`);
    if (seq !== Z.seq) return null;            // a newer zoom / pan already asked
    Z.win = ch;
    drawChart();
    return ch;
  }

  function drawChart() {
    const w = Z.win;
    if (!w) return;
    hideHover();                               // the candle under the mouse changed
    const box = $("chart");
    box.closest(".card").classList.toggle("paned", w.indicators.some((i) => i.pane === "own"));   // before measuring
    Z.geo = SVGCharts.candlesZoom(box, w, Z.y);
    Z.size = `${box.clientWidth}x${box.clientHeight}`;
    const lbl = Z.sym === "INDEX" ? "Index regime" : `${Z.sym} regime`;   // the strip follows the selected symbol
    $("strip-lbl").textContent = lbl;
    SVGCharts.regimeStrip($("strip"), w.regimes || [], { label: `${lbl} strip` });
    const all = w.start === 0 && w.end === w.bars;
    $("zoom-info").textContent = `${SIZE[w.size] || w.size} candles · ${w.first} – ${w.last}${all ? " · scroll to zoom" : " · double-click for all"}`;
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

  /* the plot ends where the y-axis gutter starts: ratios of the plot width, not of #chart */
  const plotWidth = () => { const ch = $("chart"); return ch.getBoundingClientRect().width * (ch.offsetWidth - SVGCharts.GUTTER) / ch.offsetWidth; };
  const rawFrac = (e) => (e.clientX - $("chart").getBoundingClientRect().left) / plotWidth();     // > 1: over the gutter
  const fracOf = (e) => Math.max(0, Math.min(1, rawFrac(e)));

  function hideHover() {
    $("chart-tip").hidden = true; $("chart-cross").hidden = true;
    if (Z.geo) Z.geo.label(Z.geo.candles.length - 1);
  }

  /* crosshair on every move; the candle's details only while Ctrl is held */
  function hover(e, ctrl) {
    const tip = $("chart-tip"), cross = $("chart-cross");
    const g = Z.geo;
    if (!g || Z.drag || Z.ydrag || rawFrac(e) > 1) return hideHover();
    const bar = g.start + fracOf(e) * g.span;
    let i = g.candles.findIndex((d) => bar >= d.a && bar < d.b);
    if (i < 0) i = g.candles.length - 1;
    const c = g.candles[i];
    g.label(i);
    const ch = $("chart"), card = ch.closest(".card"), main = card.closest("main");
    const x = ch.offsetLeft + g.X((c.a + c.b) / 2);                 // layout px: the frame is CSS-scaled
    cross.style.left = x + "px"; cross.style.top = ch.offsetTop + "px"; cross.style.height = (ch.offsetHeight - 20) + "px";
    cross.hidden = false;
    tip.hidden = !ctrl;
    if (!ctrl) return;
    const sq = (k) => `<span class="sq" style="background:${SVGCharts.REGIME[k] || "#3f3f46"}"></span>`;
    const f = (v) => (v === null || v === undefined ? "–" : Number(v).toFixed(Z.win.digits));
    const chg = c.o ? (c.c / c.o - 1) * 100 : 0;
    const bars = c.b - c.a > 1 ? ` <span class="muted">(${c.b - c.a} bars)</span>` : "";
    const rows = g.inds.map((ind) => {
      const first = ind.lines.find((l) => l.color !== null);
      const vals = g.values(ind, i).map(({ line, text }) => `${line.name ? fmt.esc(line.name) + " " : ""}${text}`).join(" · ");
      return `<div><span style="color:${SVGCharts.colourOf(first && first.color)}">${fmt.esc(ind.label)}</span>&ensp;${ind.error ? `<span class="neg">${fmt.esc(ind.error)}</span>` : vals}</div>`;
    }).join("");
    tip.innerHTML = `<div><b>${fmt.esc(c.t)}</b>${bars}</div>`
      + `<div>O ${f(c.o)} · H ${f(c.h)} · L ${f(c.l)} · C ${f(c.c)} <span class="${chg >= 0 ? "pos" : "neg"}">${chg >= 0 ? "+" : ""}${chg.toFixed(1)} %</span></div>`
      + (c.g ? `<div>${sq(c.g)} ${c.g[0].toUpperCase() + c.g.slice(1)}</div>` : "") + rows;
    /* at the top of what is visible; rows that do not fit continue in further columns */
    const seen = main.scrollTop - (card.offsetTop - main.offsetTop);       // visible top of <main>, in card px
    const top = Math.max(ch.offsetTop, seen) + 8;
    const room = Math.min(ch.offsetTop + ch.offsetHeight, seen + main.clientHeight) - top - 8;
    tip.style.left = "0px"; tip.style.top = top + "px";
    for (let n = 1; n <= 8; n++) {                  // never wider than the card: narrower columns wrap their rows
      tip.style.columnCount = n;
      tip.style.setProperty("--col", Math.min(340, Math.floor((card.offsetWidth - 32 - 16 * n) / n)) + "px");
      if (tip.offsetHeight <= room) break;
    }
    const tw = tip.offsetWidth;
    const left = x + 12 + tw <= card.offsetWidth - 8 ? x + 12 : x - 12 - tw;
    tip.style.left = Math.max(8, left) + "px";
  }

  function wireChart() {
    const ch = $("chart");
    ch.addEventListener("wheel", (e) => {
      if (!Z.win || rawFrac(e) > 1) return;               // over the y axis the wheel scrolls the page
      e.preventDefault();
      zoomAt(fracOf(e), e.deltaY > 0 ? 1.25 : 0.8);
    }, { passive: false });
    ch.addEventListener("mousedown", (e) => {
      if (!Z.win || e.button !== 0) return;
      if (e.target.closest(".yaxis")) {
        e.preventDefault();
        Z.ydrag = { at: e.clientY, y: Z.y, h: e.target.getBoundingClientRect().height };
        return;
      }
      if (rawFrac(e) > 1) return;
      const [s, en] = current_view();
      Z.drag = { x: e.clientX, start: s, end: en, w: plotWidth() };
      ch.classList.add("dragging");
      hideHover();
    });
    window.addEventListener("mousemove", (e) => {
      if (Z.ydrag) {                                       // up stretches, down squashes; the clamp keeps the numbers finite
        Z.y = Math.max(0.01, Math.min(100, Z.ydrag.y * Math.exp(3 * (Z.ydrag.at - e.clientY) / Z.ydrag.h)));
        cancelAnimationFrame(Z.frame);
        Z.frame = requestAnimationFrame(drawChart);
        return;
      }
      if (!Z.drag) return;
      const d = Z.drag, span = d.end - d.start;
      const shift = -Math.round((e.clientX - d.x) / d.w * span);
      setView(d.start + shift, d.end + shift);
    });
    window.addEventListener("mouseup", () => { Z.ydrag = null; if (Z.drag) { Z.drag = null; ch.classList.remove("dragging"); } });
    ch.addEventListener("mousemove", (e) => { Z.mouse = e; hover(e, e.ctrlKey); });
    ch.addEventListener("mouseleave", () => { Z.mouse = null; hideHover(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Control" && !e.repeat && Z.mouse) hover(Z.mouse, true); });
    document.addEventListener("keyup", (e) => { if (e.key === "Control") $("chart-tip").hidden = true; });
    window.addEventListener("blur", () => { $("chart-tip").hidden = true; });
    ch.addEventListener("dblclick", (e) => {
      if (!e.target.closest(".yaxis")) return showRange(0);
      Z.y = 1; drawChart();
    });
    document.querySelectorAll(".zbtn[data-days]").forEach((b) => b.addEventListener("click", () => showRange(Number(b.dataset.days))));
    document.querySelectorAll(".zbtn[data-hours]").forEach((b) => b.addEventListener("click", () => showHours(b.dataset.hours)));
    $("zoom-in").addEventListener("click", () => zoomAt(1, 0.5));
    $("zoom-out").addEventListener("click", () => zoomAt(1, 2));
    new ResizeObserver(() => { if (Z.geo && Z.size !== `${ch.clientWidth}x${ch.clientHeight}`) drawChart(); }).observe(ch);
    $("info-btn").addEventListener("click", () => { nav.remember("market.info", !nav.recall("market.info", false)); drawInfo(); });
    STM.indicators.init({
      market: () => (current && Z.sym ? { id: current.id, symbol: Z.sym } : null),
      redraw: () => { if (Z.win) { const [s, e] = current_view(); loadWindow(s, e).catch((x) => toast(x.message, true)); } },
    });
  }

  async function showSymbol(sym) {
    if (!current) return;
    $("sym-title").textContent = sym;
    // another symbol of the same market keeps the visible window
    const keep = Z.win && Z.mid === current.id ? [Z.win.start, Z.win.end] : null;
    Z.sym = sym;
    Z.mid = current.id;
    Z.target = null;
    Z.y = 1;
    const ch = keep ? await loadWindow(keep[0], keep[1]) : await loadWindow();
    renderChecks(sym);
    if (ch) renderRegimes(ch.summary || {});
    drawInfo();
  }

  /* Chart checks: the dot always shows the worst realism check; real data has no checks, so it stays green */
  function drawInfo() {
    const none = !current || ($("checks-card").hidden && $("regimes-card").hidden);
    const count = (st) => (none ? [] : (current.realism || {})[Z.sym] || []).filter((c) => c.status === st).length;
    const bad = ["Fail", "Watch"].filter(count), open = nav.recall("market.info", false), worst = bad[0] || "Pass";
    $("info-dot").className = `st-dot ${worst}`; $("info-dot").setAttribute("aria-label", worst);
    $("info-btn").classList.toggle("on", open); $("info-btn").setAttribute("aria-expanded", String(open));
    $("info-ctl").hidden = none;
    $("info-ctl").dataset.tip = `Show or hide the realism checks and regimes. The dot is the worst check${bad.length ? `: ${bad.map((st) => `${count(st)} ${st}`).join(", ")}.` : ", green when none is Watch or Fail."}`;
    $("info").hidden = none || !open;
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
    $("regimes").innerHTML = rows.map((k) => `<tr><td data-tip="${REGIME_TIP[k]}">${sw(k)}${name(k)}</td>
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
    if (real && fx) { body.day = $("end-day").value; body.pairs = covering(body.day).map((x) => x.symbol); }
    else if (real && t.d) { body.day = $("day").value; nav.remember("market.day", body.day); }
    if (fiveMin()) body.bars = "5Min";
    const bar = $("gen-progress"), err = $("gen-err");
    err.hidden = true;
    bar.hidden = false;
    $("gen").textContent = "Building...";
    $("gen-msg").textContent = "Starting...";
    await busy($("gen"), async () => {
      try {
        const res = await runJob("/api/markets", body, (j) => {
          bar.firstElementChild.style.width = (j.progress * 100) + "%";
          $("gen-msg").textContent = j.status === "queued" ? "Waiting for a free slot" : j.message || "Building...";
        });
        toast("Market built.");
        if (!seedTyped) newSeed();
        await openMarket(res.market_id);
      } catch (e) {
        if (e.message === "cancelled") return toast("Cancelled. No market was saved.");
        err.textContent = `Could not build: ${e.message}.`; err.hidden = false;
        toast(`Could not build: ${e.message}.`, true);
        throw e;
      }
    }).catch(() => {}).finally(() => { bar.hidden = true; $("gen-msg").textContent = ""; bar.firstElementChild.style.width = "0"; genState(); });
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
    $("export").addEventListener("click", () => {
      if (!current) return toast("No market selected", true);
      busy($("export"), async () => {
        const r = await api.post(`/api/markets/${encodeURIComponent(current.id)}/export`, {});
        toast(`Exported ${r.files.length} CSV file(s) to ${r.folder}`);
      }).catch(() => {});
    });
    $("sym").addEventListener("change", (e) => showSymbol(e.target.value));
    $("real-info").addEventListener("click", (e) => { if (e.target.id === "day-get") nav.go("setup", { data: "ticks", days: missingDays().join(",") }); });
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
    try { await loadPresets(); await loadDays(); await openLast(); } catch (e) { toast(e.message, true); }
  });
})();
