/* Setup > Database, Forex: one grid that is picker, progress and quality result. */
(function () {
  "use strict";
  const { api, toast, fmt, seg } = STM;
  const $ = (id) => document.getElementById(id);
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const WORDS = { none: "not downloaded", raw: "downloaded, not imported", queued: "queued", busy: "working", ok: "imported",
                  check: "imported, check", part: "partly imported", failed: "failed", future: "not available yet" };
  const GLYPH = { sel: "■", raw: "↓", queued: "·", ok: "✓", part: "◐", check: "!", failed: "×" };
  const TITLE = { ok: ["Pass", "Looks good"], check: ["Watch", "Check prices"], failed: ["Fail", "Failed"] };

  const CCY = ["USD", "EUR", "GBP", "JPY", "CHF", "AUD", "CAD", "NZD"];

  let st = null;                       // /api/data/forex
  let ccy = "USD";                     // the grid shows this currency against the 7 others
  let tf = "M1", year = null, first = 2020, focus = [1, 1], selected = new Set(), shown = null;
  let job = null;                      // { id, cells, index }

  const pairOf = (other) => (st ? st.pairs.find((p) => p.includes(ccy) && p.includes(other)) : ccy + other);
  const others = () => CCY.filter((c) => c !== ccy);
  const rows = () => (tf === "M1" ? Array.from({ length: st.year - first + 1 }, (_, i) => ({ y: st.year - i, name: String(st.year - i) }))
    : MONTHS.map((m, i) => ({ y: year, m: i + 1, name: m })));
  const key = (pair, row) => `${pair}:${tf}:${row.y}${tf === "T" ? `-${row.m}` : ""}`;
  const cellName = (pair, row) => `${pair} ${tf === "T" ? `${row.name} ` : ""}${row.y}`;
  const future = (row) => (tf === "M1" ? row.y === st.year && st.month === 1 : row.y > st.year || (row.y === st.year && row.m >= st.month));

  function cell(pair, row) {
    if (!st) return { state: "future", open: false };
    const k = key(pair, row), c = st.cells[k];
    if (job) {
      const at = job.cells.indexOf(k, job.index);
      if (at >= 0) return { ...c, state: at === job.index ? "busy" : "queued", open: false };
    }
    if (future(row)) return { state: "future", open: false };
    return c ? { ...c, open: c.open && !job } : { state: "none", open: !job };
  }

  /* ---------- the grid: one tab stop, arrows move, Space selects, Enter shows details ---------- */
  const useDot = (p) => (st && st.rows.some((r) => r.pair === p && r.tf === "M1" && r.status !== "failed")
    ? `<input type="checkbox" role="switch" class="sw" data-use="${p}" aria-label="Use ${p} in Market"${st.off.includes(p) ? "" : " checked"}>` : "");

  function draw() {
    const g = $("fx-grid"), use = (document.activeElement.dataset || {}).use;
    const had = g.contains(document.activeElement);
    const pairs = others().map(pairOf);
    const busy = [...selected, ...(job ? job.cells.slice(job.index) : [])];              // a dot on every currency with picked or running pairs that this view hides
    $("fx-ccy").querySelectorAll("button").forEach((b) => b.classList.toggle("has", busy.some((k) => k.slice(0, 6).includes(b.dataset.v) && !k.slice(0, 6).includes(ccy))));
    const list = st ? rows() : [2025, 2024, 2023].map((y) => ({ y, name: String(y) }));
    g.setAttribute("aria-label", `Forex data by pair and ${tf === "M1" ? "year" : "month"}`);
    const openKeys = (cells) => cells.filter(([p, r]) => cell(p, r).open).map(([p, r]) => key(p, r));
    const head = (ks, text, full, r, c) => `<button type="button" data-r="${r}" data-c="${c}" data-head="${ks.join(" ")}"
      aria-pressed="${ks.length > 0 && ks.every((k) => selected.has(k))}" aria-label="${full}" title="${full}">${text}</button>`;
    let html = `<div class="fx-row" role="row"><span role="columnheader"></span>${pairs.map((p, i) =>
      `<span role="columnheader">${useDot(p)}${head(openKeys(list.map((r) => [p, r])), p.replace(ccy, ""), p, 0, i + 1)}</span>`).join("")}</div>`;
    list.forEach((row, ri) => {
      html += `<div class="fx-row" role="row"><span role="rowheader">${head(openKeys(pairs.map((p) => [p, row])), row.name, tf === "M1" ? row.name : `${row.name} ${row.y}`, ri + 1, 0)}</span>`;
      pairs.forEach((p, ci) => {
        const c = cell(p, row), k = key(p, row), on = selected.has(k), now = c.files && TITLE[c.state] && c.state !== "failed" ? "part" : c.state, state = on ? "sel" : now;
        const word = WORDS[now] + (on ? ", selected" : "");
        html += `<span role="gridcell"><button type="button" data-r="${ri + 1}" data-c="${ci + 1}" data-state="${state}" data-pair="${p}" data-row="${ri}"
          aria-label="${cellName(p, row)}, ${word}" title="${cellName(p, row)} · ${word}"${c.state === "future" ? " disabled" : ""}>${GLYPH[state] || ""}</button></span>`;
      });
      html += "</div>";
    });
    g.innerHTML = html;
    g.querySelectorAll("button").forEach((b) => { b.style.width = b.previousElementSibling ? "auto" : "100%"; b.tabIndex = -1; });
    const at = g.querySelector(`[data-r="${focus[0]}"][data-c="${focus[1]}"]:not(:disabled)`) || g.querySelector("button:not(:disabled)");
    if (at) { at.tabIndex = 0; if (had && !use) at.focus({ preventScroll: true }); }
    const sw = use && g.querySelector(`[data-use="${use}"]`);
    if (sw) sw.focus({ preventScroll: true });
    foot();
  }

  function toggle(keys) {
    const all = keys.every((k) => selected.has(k));
    keys.forEach((k) => (all ? selected.delete(k) : selected.add(k)));
    draw();
  }

  function card(b) {
    const el = $("fx-card");
    shown = b ? [b.dataset.pair, Number(b.dataset.row)] : null;
    const row = shown && st && rows()[shown[1]], c = row && cell(shown[0], row);
    if (!c || !TITLE[c.state]) { el.innerHTML = ""; return; }
    const [dot, word] = TITLE[c.state];
    const fact = (l, v) => `<div class="fx-fact"><span class="muted">${l}</span><span class="num">${v}</span></div>`;
    const n = (v) => (v === null || v === undefined ? "–" : v.toLocaleString("en-US"));
    let html = `<div class="status-line"><span class="st-dot ${dot}" aria-hidden="true"></span><span>${cellName(shown[0], row)}</span><span class="sub" style="margin-left:auto;padding-left:8px">${word}</span></div>`;
    if (c.state === "failed") {
      html += `<div class="sub">${fmt.esc(c.error || "")}</div>${c.open ? `<button class="linkbtn" type="button" id="fx-again">Try again</button>` : ""}`;
    } else {
      html += fact("Bars", n(c.rows)) + fact("Duplicates removed", n(c.duplicates)) + fact("Gaps outside weekends", n(c.gaps))
        + fact("Over 5 % off ECB", n(c.over5)) + fact("Outside session", n(c.outside))
        + fact("Median gap to ECB", c.median_ecb === null ? "–" : `${(c.median_ecb * 100).toFixed(2)} %`)
        + fact(tf === "M1" ? "Spread by hour, estimated" : "Spread by hour", c.spread ? `${c.typical} pips` : "not measured");
      if (c.spread) {
        const max = Math.max(...c.spread) || 1;
        html += `<div class="fx-strip" role="img" aria-label="Typical spread by hour, ${Math.min(...c.spread)} to ${Math.max(...c.spread)} pips">${c.spread.map((v, h) =>
          `<span style="height:${(v / max) * 100}%" title="${String(h).padStart(2, "0")}:00 market time · ${v} pips"></span>`).join("")}</div>`;
      }
    }
    el.innerHTML = html;
    const again = $("fx-again");
    if (again) again.addEventListener("click", () => { selected.add(key(shown[0], row)); draw(); });
  }

  /* ---------- one primary action ---------- */
  const cellsOf = () => [...selected].map((k) => {
    const [pair, kind, when] = k.split(":"), [y, m] = when.split("-").map(Number);
    return m ? { pair, tf: kind, year: y, month: m } : { pair, tf: kind, year: y };
  });

  function foot() {
    const go = $("fx-go"), msg = $("fx-msg");
    $("fx-cancel").hidden = !job; go.hidden = !!job; $("fx-progress").hidden = !job;
    if (job) return;
    if (selected.size) {
      let files = 0, mb = 0;
      cellsOf().forEach((c) => {
        const byMonth = c.tf === "M1" && c.year === st.year;                          // the running year comes by month
        const known = st.cells[key(c.pair, { y: c.year, m: c.month })];
        const n = known ? known.files : byMonth ? st.month - 1 : 1;                   // only what is still missing
        files += n;
        mb += n * (c.tf === "T" ? 10 : byMonth ? 3.5 / 12 : 3.5);
      });
      msg.textContent = `${files} file${files === 1 ? "" : "s"} · about ${Math.max(1, Math.round(mb))} MB · ${files * 12 < 60 ? "under 1" : Math.round(files / 5)} min`;
      go.textContent = `Download ${files} file${files === 1 ? "" : "s"}`; go.disabled = false;
    } else if (st && st.waiting) {
      msg.textContent = `${st.waiting} file${st.waiting === 1 ? "" : "s"} already on this PC`;
      go.textContent = `Import ${st.waiting} file${st.waiting === 1 ? "" : "s"}`; go.disabled = false;
    } else {
      msg.textContent = st ? "Pick cells to download" : "";
      go.textContent = "Download"; go.disabled = true;
    }
  }

  function error(text) { $("fx-err").textContent = text; $("fx-err").hidden = !text; }

  async function follow(ref) {
    job = { id: ref.job, cells: ref.cells, index: 0 };
    selected.clear(); error(""); draw();
    const bar = $("fx-progress");
    try {
      const res = await STM.follow(ref, (j) => {
        bar.firstElementChild.style.width = `${(j.progress * 100).toFixed(0)}%`;
        bar.setAttribute("aria-valuenow", (j.progress * 100).toFixed(0));
        if (j.status !== "running") return;
        $("fx-msg").textContent = j.message || "";
        const i = (parseInt(j.message, 10) || 1) - 1;
        if (i !== job.index) { job.index = i; refresh(); } else if (!job.drawn) { job.drawn = true; draw(); }
      });
      job = null;
      if (res.done) toast(`${res.done} file${res.done === 1 ? "" : "s"} imported`);
      if (res.warning) toast(res.warning, true);
      if (res.failed.length) error(`${res.failed.length} file${res.failed.length === 1 ? "" : "s"} failed. Download again to retry.`);
    } catch (e) {
      job = null;
      if (e.message === "cancelled") toast("Cancelled. Finished files are kept.");
      else error(e.message.replace(/^\w+: /, ""));
    }
    bar.firstElementChild.style.width = "0";
    await refresh();
  }

  async function start() {
    $("fx-go").disabled = true;
    const cells = cellsOf();
    try {
      const ref = await api.post("/api/data/forex", { cells });
      STM.owned.add(ref.job); STM.refreshJobs();
      const now = await api.get("/api/data/forex");
      st = now;
      follow(now.job && now.job.job === ref.job ? now.job : { ...ref, cells: [] });
    } catch (e) { error(e.message); foot(); }
  }

  /* reads the status and redraws (no reattach) */
  async function refresh() {
    try { st = await api.get("/api/data/forex"); } catch (e) { return false; }
    selected.forEach((k) => { if (st.cells[k] && !st.cells[k].open) selected.delete(k); });
    $("fx-empty").hidden = !(!st.rows.length && !st.waiting && !job);
    $("fx-quality").disabled = !st.rows.some((r) => r.status !== "failed");
    $("fx-older").hidden = tf !== "M1" || first <= 2000;
    $("fx-newer").hidden = tf !== "M1" || first >= 2020;
    $("fx-year").hidden = tf !== "T";
    if (year === null) year = st.year - 1;
    $("fx-year").innerHTML = Array.from({ length: st.year - 1999 }, (_, i) => st.year - i)
      .map((y) => `<option${y === year ? " selected" : ""}>${y}</option>`).join("");
    draw();
    card(shown && $("fx-grid").querySelector(`[data-pair="${shown[0]}"][data-row="${shown[1]}"]`));
    return true;
  }

  async function load() {
    const note = $("fx-load");
    if (!st) { note.textContent = "Loading..."; draw(); }
    if (!await refresh()) {
      note.innerHTML = `Could not load forex data. <button class="linkbtn" type="button" id="fx-retry">Retry</button>`;
      $("fx-retry").addEventListener("click", load);
      return;
    }
    note.textContent = "";
    if (st.job && !job) follow(st.job);
  }

  function quality() {
    const n = (v) => (v === null || v === undefined ? "–" : v.toLocaleString("en-US"));
    const body = st.rows.map((r) => `<tr><td><span class="st-dot ${TITLE[r.status][0]}" aria-hidden="true"></span>${TITLE[r.status][1]}</td>
      <td>${r.pair}</td><td>${r.label.split(" ")[1]}</td><td>${r.tf === "T" ? "Ticks" : "Minutes"}</td>`
      + (r.status === "failed" ? `<td colspan="7">${fmt.esc(r.error)}</td></tr>`
        : `<td class="num">${n(r.rows)}</td><td class="num">${n(r.duplicates)}</td><td class="num">${n(r.gaps)}</td><td class="num">${n(r.over5)}</td>
           <td class="num">${n(r.outside)}</td><td class="num">${r.median_ecb === null ? "–" : `${(r.median_ecb * 100).toFixed(2)} %`}</td>
           <td class="num">${r.typical === null ? "–" : `${r.typical} pips`}</td></tr>`)).join("");
    STM.dialog({
      title: "Forex data quality", wide: true, okOnly: true,
      body: `<div style="max-height:60vh;overflow:auto"><table><thead><tr>${["Status", "Pair", "Period", "Data", "Bars", "Duplicates removed",
        "Gaps outside weekends", "Over 5 % off ECB", "Outside session", "Median gap to ECB", "Spread, estimated"].map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>`,
    });
    const close = document.querySelector("dialog.dlg [data-cancel]");
    if (close) close.textContent = "Close";
  }

  function init() {
    $("fx-ccy").innerHTML = CCY.map((c) => `<button class="zbtn" type="button" role="radio" data-v="${c}">${c}</button>`).join("");
    seg($("fx-ccy"), (v) => { ccy = v; shown = null; focus = [1, 1]; draw(); card(null); }).set(ccy);
    seg($("fx-tf"), (v) => { tf = v; selected.clear(); shown = null; focus = [1, 1]; if (st) refresh(); }).set(tf);
    $("fx-year").addEventListener("change", (e) => { year = Number(e.target.value); selected.clear(); draw(); card(null); });
    $("fx-older").addEventListener("click", () => { first = Math.max(2000, first - 5); refresh(); });
    $("fx-newer").addEventListener("click", () => {
      first = 2020; shown = null;
      selected.forEach((k) => { if (Number(k.split(":")[2].slice(0, 4)) < first) selected.delete(k); });      // nothing hidden stays picked
      refresh();
    });
    $("fx-grid").addEventListener("change", async (e) => {
      const p = e.target.dataset.use, was = st.off;
      st.off = e.target.checked ? was.filter((x) => x !== p) : [...was, p];
      try { await api.put("/api/data/forex", { off: st.off }); }
      catch (err) { st.off = was; draw(); toast(err.message, true); }
    });
    $("fx-quality").addEventListener("click", quality);
    $("fx-go").addEventListener("click", start);
    $("fx-cancel").addEventListener("click", () => { if (job) api.del(`/api/jobs/${job.id}`).catch((e) => toast(e.message, true)); });
    const g = $("fx-grid");
    g.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      focus = [Number(b.dataset.r), Number(b.dataset.c)];
      if (b.dataset.head !== undefined) { if (b.dataset.head) toggle(b.dataset.head.split(" ")); return; }
      const row = rows()[Number(b.dataset.row)];
      card(b);
      if (cell(b.dataset.pair, row).open) toggle([key(b.dataset.pair, row)]);
    });
    g.addEventListener("focusin", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      g.querySelectorAll("button").forEach((x) => { x.tabIndex = x === b ? 0 : -1; });
      focus = [Number(b.dataset.r), Number(b.dataset.c)];
      card(b.dataset.pair ? b : null);
    });
    g.addEventListener("keydown", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (e.key === "Enter" && b.dataset.pair) { e.preventDefault(); card(b); return; }
      const step = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[e.key];
      if (!step) return;
      e.preventDefault();
      let r = Number(b.dataset.r), c = Number(b.dataset.c), next = null;
      do { r += step[0]; c += step[1]; next = g.querySelector(`[data-r="${r}"][data-c="${c}"]`); } while (next && next.disabled);
      if (next) next.focus();
    });
  }

  window.FxGrid = { init, load };
})();
