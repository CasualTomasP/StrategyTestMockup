/* Setup > Database, Stocks: the ticker list (bars) and a grid of days (ticks), with one download button. */
(function () {
  "use strict";
  const { api, runJob, toast, fmt, seg, nav } = STM;
  const $ = (id) => document.getElementById(id);
  const LIST = "real-us-stocks";                             // the preset that holds the user's tickers
  const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"];
  const dayText = (d) => new Date(d + "T00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;

  let presets = () => [], reload = null, tf = "bars", tfSeg = null;
  let checking = new Map();                                  // ticker -> "" while it is checked, else why it was refused
  let saving = Promise.resolve();                            // list changes run one after the other
  let rows = [], open = [], picked = new Set(), shown = null; // tick days: downloaded, downloadable, picked, in the card
  let weeksBack = 5;                                         // tick grid: the newest weeks shown even when nothing is downloaded
  let job = null;                                            // { id, at } while a download runs; at = the day or ticker in work

  /* ---------- bars: the ticker list ---------- */
  const list = () => presets().find((p) => p.name === LIST);
  const listed = () => (list() ? list().coverage.symbols : []);
  const tickers = () => (list() ? list().symbols.filter((s) => s !== list().benchmark) : []);
  const all = () => presets().find((p) => p.kind === "real" && p.coverage.broad);      // the tickers and every other stock the app knows
  const years = () => Number($("st-min").value);
  /* minute bars that start later than asked, although the stock already traded then (10 days of slack for holidays) */
  function lacks(r, y) {
    const day = r.timeframes["1Day"], min = r.timeframes["1Min"];
    return !day || !min || Date.parse(min.first) > Math.max(Date.parse(day.first), Date.now() - y * 365.25 * 864e5) + 10 * 864e5;
  }
  /* what to download: minute (and daily) bars for the tickers, daily bars for the rest, the new days of what is behind */
  function todo() {
    const min = listed().filter((r) => lacks(r, years())).map((r) => r.symbol), day = all().coverage.missing.filter((s) => !min.includes(s));
    const stale = [...new Set([...listed(), ...all().coverage.symbols].filter((r) => r.stale).map((r) => r.symbol))].filter((s) => !min.includes(s));
    return { min, day, stale };
  }

  function drawTickers() {
    const p = list();
    if (!p) return;
    const t = todo(), missing = new Set(t.min), stale = new Set(t.stale), busy = job && tf === "bars", chip = (t, state, tip, fixed) => `<div class="tk" role="listitem" data-state="${state}"${tip ? ` data-tip="${fmt.esc(tip)}"` : ""}>
      <span>${fmt.esc(t)}</span>${fixed ? "" : `<button type="button" data-rm="${fmt.esc(t)}" aria-label="Remove ${fmt.esc(t)}">×</button>`}</div>`;
    $("stocks-list").innerHTML = p.symbols.map((t) => chip(t, busy && job.at === t ? "busy" : missing.has(t) ? "none" : stale.has(t) ? "check" : "ok", t === p.benchmark ? "The index your results are compared with. Always in the list." : "", t === p.benchmark)).join("")
      + [...checking].map(([t, why]) => chip(t, why ? "bad" : "busy", why || "Checking", !why)).join("");
    const own = tickers().filter((t) => !p.fill.picked.includes(t)), top = own.length + p.fill.pool.filter((t) => !own.includes(t)).length, s = $("fill-n");
    $("fill").checked = p.fill.picked.length > 0; $("fill").disabled = top === own.length;
    $("fill-box").hidden = !$("fill").checked;
    s.min = own.length + 1; s.max = top; s.value = $("fill-val").textContent = tickers().length;
    const c = all().coverage, n = c.symbols.length, k = n - c.missing.length, m = listed().length;
    const until = (day) => (day ? `, to ${dayText(day)}` : "");
    const minTo = listed().map((r) => (r.timeframes["1Min"] || {}).last).filter(Boolean).sort()[0];
    const line = (ok, old, text) => `<div class="status-line"><span class="st-dot ${!ok ? "Mute" : old ? "Watch" : "Pass"}" aria-hidden="true"></span><span class="sub">${text}</span></div>`;
    $("data-info").innerHTML = line(k === n, c.symbols.some((r) => r.stale), `Daily: ${k} of ${n}${until(c.last)}`)
      + line(!missing.size, listed().some((r) => r.stale), `Minutes: ${m - missing.size} of ${m}, ${years()} years${until(minTo)}`);
  }

  /* change the saved list; `edit` gets the list as it is when its turn comes and returns the new one, or { symbols, random } */
  function save(edit) {
    saving = saving.then(async () => {
      const got = edit(tickers());
      try { await api.put("/api/data/stocks", Array.isArray(got) ? { symbols: got } : got); await reload(); }
      catch (e) { error("stock-err", e.message); drawTickers(); }
    });
    return saving;
  }

  /* random tickers up to `total` stocks (0 = none): the drawn ones stay when the number changes */
  function fill(total) {
    error("stock-err", "");
    return save((now) => {
      const { picked, pool } = list().fill, own = now.filter((t) => !picked.includes(t)), n = Math.max(0, total - own.length);
      const fresh = pool.filter((t) => !now.includes(t)).map((t) => [Math.random(), t]).sort((a, b) => a[0] - b[0]).map((x) => x[1]);
      const random = [...picked, ...fresh].slice(0, n);
      return { symbols: [...own, ...random], random };
    });
  }

  function add() {
    const names = [...new Set($("stock-new").value.toUpperCase().split(/[\s,;]+/).filter(Boolean))];
    $("stock-new").value = "";
    const have = names.filter((t) => list().symbols.includes(t)), fresh = names.filter((t) => !have.includes(t) && checking.get(t) !== "");
    error("stock-err", have.length ? `Already in the list: ${have.join(", ")}` : "");
    fresh.forEach(async (t) => {
      checking.set(t, "");
      try {
        const r = await api.post("/api/data/stocks/check", { symbol: t });
        await save((now) => [...now.filter((x) => x !== r.symbol), r.symbol]);
        checking.delete(t);
      } catch (e) { checking.set(t, e.message); error("stock-err", e.message); }
      drawTickers();
    });
    drawTickers();
  }

  function remove(t) {
    error("stock-err", "");
    if (checking.delete(t)) drawTickers(); else save((now) => now.filter((x) => x !== t));
  }

  /* ---------- ticks: weeks down, weekdays across ---------- */
  const monday = (d) => { const t = new Date(d + "T00:00Z"); t.setUTCDate(t.getUTCDate() - (t.getUTCDay() + 6) % 7); return t; };
  const iso = (t) => t.toISOString().slice(0, 10);

  function drawDays() {
    const have = new Map(rows.map((r) => [r.day, r])), want = tickers().length, free = new Set(open);
    const week = (d) => iso(monday(d)), full = (r) => r && r.symbols >= want;
    const newest = [...new Set([...open, ...rows.map((r) => r.day)].map(week))].sort().reverse();
    const weeks = [...new Set([...newest.slice(0, weeksBack), ...rows.flatMap((r) => [r.day, ...r.sessions]).map(week), ...[...picked].map(week)])].sort().reverse();
    $("tick-older").hidden = newest.length <= weeksBack;
    let html = `<div class="fx-row days"><span></span>${DAYS.map((d) => `<span>${d}</span>`).join("")}</div>`;
    weeks.forEach((w) => {
      html += `<div class="fx-row days"><span>${dayText(w).replace(/ \d+$/, "")}</span>`;
      DAYS.forEach((name, i) => {
        const t = new Date(w + "T00:00Z"); t.setUTCDate(t.getUTCDate() + i);
        const d = iso(t), r = have.get(d), done = full(r), can = free.has(d);
        const work = job && tf === "ticks" && picked.has(d) && !done;
        const state = done ? "ok" : work ? (job.at === d ? "busy" : "queued") : picked.has(d) ? "sel" : r ? "check" : can ? "none" : "future";
        const word = done ? "downloaded" : r ? `${r.symbols} of ${want} stocks` : can ? "not downloaded" : "not available";
        html += `<button type="button" data-day="${d}" data-state="${state}" aria-pressed="${picked.has(d)}" aria-label="${name} ${dayText(d)}, ${word}" title="${name} ${dayText(d)}, ${word}"${
          state === "future" || job ? " disabled" : ""}>${{ sel: "■", ok: "✓", check: "!", queued: "·", none: t.getUTCDate() }[state] || ""}</button>`;
      });
      html += "</div>";
    });
    const held = document.activeElement && document.activeElement.dataset.day;
    $("tick-grid").innerHTML = weeks.length ? html : `<div class="empty">No days to download.</div>`;
    const back = held && $("tick-grid").querySelector(`[data-day="${held}"]`);
    if (back) back.focus({ preventScroll: true });
    const r = have.get(shown);
    $("tick-card").innerHTML = r ? `<div class="status-line"><span class="st-dot ${full(r) ? "Pass" : "Watch"}" aria-hidden="true"></span><span>${dayText(r.day)}</span>
      <span class="sub" style="padding-left:8px">${r.symbols} of ${plural(want, "stock")}</span>${job ? "" : `<button class="linkbtn" type="button" id="tick-del">Delete</button>`}</div>` : "";
    if ($("tick-del")) $("tick-del").addEventListener("click", () => del(r.day));
  }

  async function del(day) {
    if (!await STM.ask({ title: `Delete tick data for ${dayText(day)}?`, body: "<div>Bar data stays.</div>", confirmLabel: "Delete", danger: true })) return;
    try { await api.del(`/api/data/fine?asset=stocks&day=${day}`); } catch (e) { toast(e.message, true); }
    await load();
  }

  async function load() {
    try { [rows, open] = await Promise.all([api.get("/api/data/fine?asset=stocks"), api.get("/api/data/fine/options")]); error("st-err", ""); picked.forEach((d) => { if (!job && !open.includes(d)) picked.delete(d); }); }
    catch (e) { error("st-err", `Could not load tick days: ${e.message}`); }
    show();
  }

  /* ---------- one download button ---------- */
  function error(id, text) { $(id).textContent = text; $(id).hidden = !text; }

  function foot() {
    const go = $("st-go"), t = todo(), missing = new Set([...t.min, ...t.day, ...t.stale]).size, n = tickers().length;
    const word = t.min.length + t.day.length ? "Download" : "Update";
    go.hidden = !!job; $("st-cancel").hidden = $("st-progress").hidden = !job;
    if (job) return;
    const count = tf === "bars" ? missing : picked.size;
    go.disabled = !count;
    go.textContent = !count ? "Download" : tf === "bars" ? `${word} ${plural(count, "ticker")}` : `Download ${plural(count, "day")}`;
    $("st-msg").textContent = tf === "bars" ? (missing ? `Up to ${Math.ceil(t.min.length * years() * 4 + (t.day.length + t.stale.length) * 0.2)} MB` : "Everything is up to date") : !count ? "Pick days to download" : `About ${count * n * 10} to ${count * n * 30} MB`;
  }

  function show() {
    if (!list()) return;
    $("st-bars").hidden = tf !== "bars"; $("st-ticks").hidden = tf !== "ticks";
    drawTickers(); drawDays(); foot();
  }

  async function download() {
    const days = [...picked].sort(), bars = tf === "bars", bar = $("st-progress");
    const t = todo(), parts = !bars ? [{ symbols: tickers(), fine: true, day_list: days }]
      : [{ symbols: t.min, years: years() }, { symbols: t.day, timeframes: ["1Day"] }, { symbols: t.stale, update: true }].filter((b) => b.symbols.length);
    job = { id: null, at: null }; error("st-err", ""); $("st-msg").textContent = "Starting..."; show();
    try {
      const res = { fetched: [], failed: [] };
      for (const body of parts) {
        const r = await runJob("/api/data/fetch", body, (j) => {
          job.id = j.id;
          bar.firstElementChild.style.width = `${(j.progress * 100).toFixed(0)}%`;
          bar.setAttribute("aria-valuenow", (j.progress * 100).toFixed(0));
          $("st-msg").textContent = j.message || "Downloading...";
          const m = /^Downloading (\S+) (\d{4}-\d\d-\d\d)?/.exec(j.message || ""), at = m && (bars ? m[1] : m[2]);
          if (at && at !== job.at) { job.at = at; (bars ? reload() : load()).catch(() => {}); }      // what is finished turns green now
        });
        res.failed.push(...r.failed); res.fetched.push(...(r.fetched || []));
      }
      picked.clear();
      if (res.failed.length) error("st-err", `Failed: ${res.failed.slice(0, 5).join(", ")}${res.failed.length > 5 ? ` and ${res.failed.length - 5} more` : ""}. Download again to retry.`);
      else toast(bars ? `${plural(res.fetched.length, "ticker")} downloaded` : `${plural(days.length, "day")} downloaded`);
    } catch (e) {
      if (e.message === "cancelled") toast("Cancelled. Finished files are kept.");
      else error("st-err", /Alpaca keys|rejected/i.test(e.message) ? "Check APCA_API_KEY_ID and APCA_API_SECRET_KEY." : e.message);
    }
    job = null; bar.firstElementChild.style.width = "0";
    const failed = $("st-err").textContent;
    await reload(); await load();
    if (failed) error("st-err", failed);
  }

  /* `y`: the minute history a build asked for; `days`: the tick days it lacks */
  function pick(v, y, days) {
    if (y) $("st-min").value = [3, 5, 10].find((n) => n >= y);
    if (days) days.split(",").forEach((d) => picked.add(d));
    tf = v; tfSeg.set(v); show();
  }

  function init(getPresets, reloadPresets) {
    presets = getPresets; reload = reloadPresets;
    if (!reload) return;                                     // Market only asks what is downloaded
    tfSeg = seg($("st-tf"), (v) => pick(v));
    $("st-min").value = nav.recall("market.minutes", 3);
    $("st-min").addEventListener("change", () => { nav.remember("market.minutes", years()); show(); });
    $("fill").addEventListener("change", (e) => fill(e.target.checked ? tickers().length + 10 : 0));
    $("fill-n").addEventListener("input", (e) => { $("fill-val").textContent = e.target.value; });
    $("fill-n").addEventListener("change", (e) => fill(Number(e.target.value)));
    $("stock-new").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
    $("stocks-list").addEventListener("click", (e) => { const b = e.target.closest("[data-rm]"); if (b) remove(b.dataset.rm); });
    $("tick-grid").addEventListener("click", (e) => {
      const b = e.target.closest("[data-day]"), d = b && b.dataset.day;
      if (!d) return;
      shown = d;
      if (b.dataset.state !== "ok" && !picked.delete(d)) picked.add(d);
      show();
    });
    $("tick-older").addEventListener("click", () => { weeksBack += 10; drawDays(); });
    $("st-go").addEventListener("click", download);
    $("st-cancel").addEventListener("click", () => { if (job && job.id) api.del(`/api/jobs/${job.id}`).catch((e) => toast(e.message, true)); });
  }

  window.StockData = { init, load, show, pick, tickers, lacks, rows: listed };
})();
