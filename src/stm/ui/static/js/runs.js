/* Screen 5 · Runs */
(function () {
  "use strict";
  const { api, busy, toast, fmt, nav } = STM;
  const $ = (id) => document.getElementById(id);
  let all = { backtests: [], robustness: [] }, view = "backtests", rows = [];      // rows: the list on screen
  let sort = { key: "run_id", dir: -1 };                  // newest first
  const SHORT = 60;
  let ms = null, mine = null;      // ms: selection (rows and checkboxes are one set); mine: ids of existing strategies

  const exportRuns = (ids) => busy($("export-run"), async () => {
    if (!ids.length) throw new Error("No run selected");
    const n = ids.length;
    const failed = await STM.each(ids, (id) => api.post(`/api/runs/${encodeURIComponent(id)}/export`, {}), (id) => id);
    if (failed.length) toast(STM.partial("Exported", n, n === 1 ? "run" : "runs", failed), true);
    else toast(`Exported ${n === 1 ? "1 run" : n + " runs"} to exports\\runs`);
    await load();
  }).catch(() => {});

  const compare = () => busy($("compare"), async () => {
    if (ms.sel.size < 2) throw new Error("Select at least two runs to compare");
    const r = await api.post("/api/runs/compare", { run_ids: ms.ids() });
    window.open(r.url, "_blank");
  }).catch(() => {});

  function runMenu(ids) {
    const n = ids.length, del = { label: n > 1 ? `Delete ${n} runs` : "Delete run", danger: true, run: deleteSelected };
    if (view === "robustness") return n > 1 ? [del] : [{ label: "Open report", run: () => openReport(ids[0]) }, del];
    if (n > 1) return [{ label: `Compare ${n} runs`, run: compare }, { label: `Export ${n} runs`, run: () => exportRuns(ids) }, del];
    const id = ids[0];
    return [{ label: "Open in Backtest", run: () => toBacktest(id) }, { label: "Open report", run: () => openReport(id) },
      { label: "Edit note", run: () => editNote(id) }, { label: "Export run", run: () => exportRuns([id]) }, del];
  }

  async function load() {
    const [runs, tests, strategies] = await Promise.all([api.get("/api/runs"),
      api.get("/api/robustness").catch((e) => { toast(e.message, true); return []; }), api.get("/api/strategies").catch(() => null)]);
    const versions = strategies && new Map(strategies.map((s) => [s.id, String(s.version)]));
    mine = versions && new Set(versions.keys());
    all = { backtests: runs.reverse(), robustness: tests.map((t) => testRow(t, versions)).reverse() };   // newest first (the order behind equal sort keys)
    show(view);
  }

  function show(v) {
    view = v; rows = all[v];
    $("export-log").hidden = v !== "backtests" || !rows.length;
    $("tbl").querySelector("th:last-child").hidden = v !== "backtests";       // tests are not exported
    render();
  }

  function testRow(t, versions) {
    const now = versions && t.strategy.split("+").map((s) => versions.get(s)).join("+");
    return { ...t, run_id: t.id, strategy: t.version && !t.strategy.includes("+") ? `${t.strategy}@${t.version}` : t.strategy,
      outdated: t.outdated || !!(t.version && now && now !== t.version), notes: "" };
  }

  function pctCell(v) {
    if (v === "" || v === null || v === undefined) return "–";
    const n = parseFloat(v);
    return (n < 0 ? "−" : "") + Math.abs(n).toFixed(1) + " %";
  }

  /* "realistic · 42 · CFD": the instrument shows as a small muted tag (Shares runs have none) */
  function tagged(market) {
    const m = /^(.*) · (CFD|FX)$/.exec(String(market));
    return m ? `${fmt.esc(m[1])}<span class="tag-mute" title="${m[2] === "FX" ? "Forex: spread and swap" : "CFD cost model"}">${m[2]}</span>` : fmt.esc(market);
  }

  const isShort = (r) => r.days !== "" && r.days !== undefined && Number(r.days) < SHORT;
  const NUMERIC = ["days", "return_pct", "cagr", "max_dd", "sharpe", "trades"];
  function sortValue(r, k) {
    if (isShort(r) && (k === "cagr" || k === "sharpe")) return null;
    const v = r[k];
    if (v === "" || v === undefined || v === null) return null;
    return NUMERIC.includes(k) ? parseFloat(v) : k === "run_id" ? Number(String(v).replace(/\D/g, "")) : String(v).toLowerCase();
  }
  function sorted(list) {
    return list.slice().sort((a, b) => {
      const x = sortValue(a, sort.key), y = sortValue(b, sort.key);
      if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;       // empty values last, both ways
      return (x > y ? 1 : x < y ? -1 : 0) * sort.dir;
    });
  }
  const length = (r) => (!r.days ? "–" : Number(r.days) < 252 ? `${r.days} d` : `${+(r.days / 252).toFixed(1)} y`);
  const NEEDS = `class="num" title="Needs ${SHORT}+ trading days">–`;

  function verdictCell(r) {
    if (!r.verdict) return "—";
    return fmt.esc(r.verdict) + (r.outdated ? " · outdated" : "");
  }

  function render() {
    const q = $("q").value.trim().toLowerCase();
    const shown = sorted(rows.filter((r) => !q || Object.values(r).some((v) => String(v).toLowerCase().includes(q))));
    const gone = (r) => mine && !r.strategy.includes("+") && !mine.has(r.strategy.split("@")[0]);   // strategy deleted since
    document.querySelectorAll("#tbl th").forEach((th) => {
      const b = th.querySelector("[data-sort]");
      if (!b) return;
      const on = b.dataset.sort === sort.key;
      if (on) th.setAttribute("aria-sort", sort.dir > 0 ? "ascending" : "descending"); else th.removeAttribute("aria-sort");
      b.textContent = b.textContent.replace(/ [▲▼]$/, "") + (on ? (sort.dir > 0 ? " ▲" : " ▼") : "");
    });
    $("rows").innerHTML = shown.map((r) => `<tr data-id="${fmt.esc(r.run_id)}" tabindex="-1" aria-selected="false" title="${fmt.esc(r.notes || "")}">
      <td><input type="checkbox" class="sw" aria-label="Select ${fmt.esc(r.run_id)}" data-sel="${fmt.esc(r.run_id)}"></td>
      <td class="num" style="color:var(--muted)">${fmt.esc(r.run_id)}${r.notes ? `<span class="tag-mute">note</span>` : ""}</td>
      <td style="font-weight:500${gone(r) ? ";color:var(--muted)" : ""}" title="${gone(r) ? "This strategy has been deleted." : ""}">${fmt.esc(r.strategy)}</td>
      <td>${tagged(r.market)}${r.used_ticks === "true" ? ` <span class="muted" style="font-size:11px" title="Replayed trade by trade on days with tick data">tick</span>` : ""}</td>
      <td class="num">${length(r)}</td><td class="num">${pctCell(r.return_pct)}</td>
      ${isShort(r) ? `<td ${NEEDS}</td>` : `<td class="num">${pctCell(r.cagr)}</td>`}<td class="num">${pctCell(r.max_dd)}</td>
      ${isShort(r) ? `<td ${NEEDS}</td>` : `<td class="num">${r.sharpe === "" || r.sharpe === null ? "–" : parseFloat(r.sharpe).toFixed(2)}</td>`}
      <td class="num" title="${fmt.esc(r.no_trades || "")}">${fmt.esc(r.trades)}</td>
      <td style="color:var(--muted)">${verdictCell(r)}</td>
      ${view === "backtests" ? `<td style="color:var(--accent)">${r.export_status ? "Exported" : ""}</td>` : ""}</tr>`).join("")
      || `<tr><td colspan="12" class="muted">${rows.length ? `No runs match. <button type="button" class="linkbtn" data-act="clear">Clear filter</button>`
        : !all.backtests.length && !all.robustness.length ? "No Backtest or Robustness test has run yet." : view === "backtests" ? "No Backtest has run yet." : "No Robustness test has run yet."}</td></tr>`;
    $("rows").querySelectorAll("tr[data-id]").forEach((tr) => tr.addEventListener("dblclick", () => openReport(tr.dataset.id)));
    const clear = $("rows").querySelector('[data-act="clear"]');
    if (clear) clear.addEventListener("click", () => { $("q").value = ""; render(); $("q").focus(); });
    ms.apply();                                              // hidden rows drop out of the selection
  }

  async function editNote(id) {
    const row = rows.find((r) => r.run_id === id);
    const saved = await STM.ask({ title: `Note for ${id}`, confirmLabel: "Save", fields: [{ name: "notes", label: "Note", value: row.notes }],
      onConfirm: async (c) => { const v = c.values(); await api.patch(`/api/runs/${encodeURIComponent(id)}`, v); return v; } });
    if (saved) { row.notes = saved.notes; render(); }
    ms.setFocus(id); ms.focusRow(id);
  }

  const toBacktest = (id) => nav.go("backtest", { restore: id });

  function onSelect(sel) {
    $("compare").textContent = `Compare ${sel.size} selected`;
    $("delete").hidden = !sel.size;
    $("delete").textContent = `Delete ${sel.size}`;
    $("open").hidden = sel.size !== 1;
    $("export-run").hidden = view !== "backtests" || !sel.size;
    $("compare").hidden = view !== "backtests" || sel.size < 2;
  }

  /* ---------- delete ---------- */
  function deleteSelected() {
    const ids = ms.ids().sort().reverse();
    if (!ids.length) return;
    const n = ids.length, label = n === 1 ? "Delete run" : `Delete ${n} runs`;
    const exported = rows.filter((r) => ms.sel.has(r.run_id) && r.export_status).length;
    const shared = rows.filter((r) => ms.sel.has(r.run_id)).reduce((a, r) => a + (r.shared || 0), 0);
    const list = ids.slice(0, 5).join(", ") + (n > 5 ? ` + ${n - 5} more` : "");
    const at = Math.max(0, Math.min(...ids.map((id) => rows.findIndex((r) => r.run_id === id))));
    STM.dialog({
      title: n === 1 ? `Delete run ${ids[0]}?` : `Delete ${n} runs?`,
      body: `${n === 1 ? "" : `<div class="dlg-names">${fmt.esc(list)}</div>`}<div>${view === "robustness" ? "Their reports and results" : "Their reports, trades and risk logs"} are deleted. This cannot be undone.</div>`
        + (shared ? `<div>${shared} shared ${shared === 1 ? "trade is" : "trades are"} deleted too.</div>` : "")
        + (exported ? `<div>${exported} ${exported === 1 ? "was" : "were"} exported; the files in exports\\runs are kept.</div>` : ""),
      confirmLabel: label,
      onConfirm: async () => {
        const r = await api.post("/api/runs/delete", { ids });
        if (!r.deleted.length && r.failed.length) throw new Error(r.failed[0].reason);
        return r;
      },
      onClosed: async (r) => {
        if (!r) { ms.focusRow(ids[0]); return; }
        if (r.failed.length) toast(STM.partial("Deleted", n, "runs", r.failed.map((f) => `${f.id} (${f.reason})`)), true);
        else toast(`Deleted ${n === 1 ? "1 run" : n + " runs"}`);
        await load();
        ms.set(r.failed.map((f) => f.id));
        const f = r.failed.length ? r.failed[0].id : (rows[Math.min(at, rows.length - 1)] || {}).run_id;
        if (f) { ms.setFocus(f); ms.focusRow(f); } else $("tbl").focus();
      },
    });
  }

  function openReport(id) {
    window.open(`/api/${view === "robustness" ? "robustness" : "runs"}/${encodeURIComponent(id)}/report`, "_blank");
  }

  document.addEventListener("DOMContentLoaded", async () => {
    ms = STM.multiSelect({
      root: $("tbl"), rowSel: "tbody tr[data-id]", scroller: $("scr"), onChange: onSelect, onDelete: deleteSelected,
      menu: runMenu,
    });
    $("tbl").tabIndex = -1;
    const tab = STM.seg($("view"), (v) => { history.replaceState(null, "", `#${v}`); show(v); });     // a reload keeps the list
    if (location.hash === "#robustness") { view = "robustness"; tab.set(view); }
    $("delete").addEventListener("click", deleteSelected);
    $("q").addEventListener("input", render);
    $("tbl").querySelector("thead").addEventListener("click", (e) => {
      const b = e.target.closest("[data-sort]");
      if (!b) return;
      sort = { key: b.dataset.sort, dir: sort.key === b.dataset.sort ? -sort.dir : 1 };
      render();
    });
    $("tbl").addEventListener("keydown", (e) => {
      const tr = e.target.closest("tr[data-id]");
      if (e.key === "F2" && tr && view === "backtests") { e.preventDefault(); editNote(tr.dataset.id); }
    });
    $("open").addEventListener("click", () => openReport(ms.ids()[0]));
    $("export-log").addEventListener("click", () => busy($("export-log"), async () => {
      const r = await api.post("/api/runs/export-log", { filter: $("q").value.trim() });
      toast(`Run log exported to ${r.file}`);
    }));
    $("export-run").addEventListener("click", () => exportRuns(ms.ids()));
    $("compare").addEventListener("click", compare);
    try { await load(); } catch (e) { toast(e.message, true); }
  });
})();
