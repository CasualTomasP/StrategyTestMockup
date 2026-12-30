/* Setup > Database, Saved markets: select, open, export, delete. */
(function () {
  "use strict";
  const { api, toast, fmt, nav } = STM;
  const $ = (id) => document.getElementById(id);
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
  let rows = [], ms = null;

  function lengthText(m) {
    if (m.mode === "intraday") return m.hours ? `${+m.hours}h` : plural(m.n_days || 1, "day");
    const y = Number(m.years);
    return y < 1 ? `${Math.round(y * 12)}M` : `${+y.toFixed(1)}Y`;
  }
  const label = (id) => (rows.find((m) => m.id === id) || { label: id }).label;
  const open = (id) => nav.go("market", { market: id });

  function draw() {
    const row = (m) => (m.unsupported
      ? `<span class="saved-row" aria-disabled="true" style="opacity:.45;cursor:default" title="${m.kind === "hybrid" ? "Built with a removed feature (hybrid). Rebuild it." : "Built before forex support was removed. Rebuild it."}"><span class="name">${fmt.esc(m.label)}</span><span class="num muted">Unsupported</span></span>`
      : `<a role="option" class="saved-row" data-id="${fmt.esc(m.id)}"><span class="name">${fmt.esc(m.label)}</span><span class="num muted">${m.kind === "real" ? "Real" : "Synthetic"} · ${lengthText(m)}</span></a>`);
    const group = (name, asset) => {
      const list = rows.filter((m) => m.asset === asset).sort((a, b) => !!a.unsupported - !!b.unsupported);
      return list.length ? `<div role="group" aria-label="${name}"><div class="saved-head" aria-hidden="true">${name}</div>${list.map(row).join("")}</div>` : "";
    };
    $("saved").innerHTML = group("Stocks", "stocks") + group("Forex", "forex") || `<div class="empty">No saved markets.</div>`;
    ms.apply();
  }

  async function load() {
    try { rows = await api.get("/api/markets"); draw(); }
    catch (e) {
      $("saved").innerHTML = `<div class="empty">Could not load saved markets. <button class="linkbtn" type="button" id="saved-retry">Retry</button></div>`;
      $("saved-retry").addEventListener("click", load);
    }
  }

  function remove() {
    const ids = ms.ids();
    if (!ids.length) return;
    let failed = [];
    STM.dialog({
      title: ids.length === 1 ? `Delete market ${label(ids[0])}?` : `Delete ${ids.length} markets?`,
      body: "<div>Saved runs keep their results but can no longer be opened in Backtest.</div>",
      confirmLabel: ids.length === 1 ? "Delete market" : `Delete ${ids.length} markets`,
      onConfirm: async () => {
        failed = await STM.each(ids, (id) => api.del(`/api/markets/${encodeURIComponent(id)}`), label);
        if (failed.length === ids.length) throw new Error(failed[0]);
        return ids.length - failed.length;
      },
      onClosed: (n) => {
        if (!n) return;
        if (failed.length) toast(STM.partial("Deleted", ids.length, "markets", failed), true);
        else toast(`Deleted ${plural(n, "market")}`);
        ms.set([]);
        load();
      },
    });
  }

  async function exportCsv(ids) {
    const done = [];
    const failed = await STM.each(ids, async (id) => done.push(await api.post(`/api/markets/${encodeURIComponent(id)}/export`, {})), label);
    if (failed.length) toast(STM.partial("Exported", ids.length, "markets", failed), true);
    else toast(`Exported ${plural(ids.length, "market")} to ${done[0].folder}`);
  }

  function init() {
    ms = STM.multiSelect({
      root: $("saved"), rowSel: ".saved-row", selectable: (r) => !!r.dataset.id, scroller: $("mk-data"), onDelete: remove,
      onChange: (sel) => { $("mk-open").disabled = sel.size !== 1; $("mk-del").disabled = !sel.size; },
      menu: (ids, row, can) => (!can ? [] : [...(ids.length === 1 ? [{ label: "Open in Market", run: () => open(ids[0]) }] : []),
        { label: "Export CSV", run: () => exportCsv(ids) }, { label: "Delete", danger: true, run: remove }]),
    });
    $("saved").addEventListener("dblclick", (e) => { const r = e.target.closest("[data-id]"); if (r) open(r.dataset.id); });
    $("mk-open").addEventListener("click", () => open(ms.ids()[0]));
    $("mk-del").addEventListener("click", remove);
    load();
  }

  window.SavedMarkets = { init };
})();
