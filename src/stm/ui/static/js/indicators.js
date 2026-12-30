/* Market chart indicators: the choice (kept by the server), the global green dot and the popup.
   STM.indicators.init({market: () => ({id, symbol}) | null, redraw()}); unsaved() = the choice the server did not keep. */
(function () {
  "use strict";
  const { api, toast, fmt } = STM;
  const $ = (id) => document.getElementById(id);
  const COLUMNS = [["Moving averages", "Levels"], ["Trend", "Statistics"], ["Momentum"], ["Volatility"], ["Volume"]];
  let host = null, on = true, items = [], catalog = [], uid = 0, unsaved = false;
  let queue = Promise.resolve();          // saves run one after the other, each with the newest choice
  let pop = null;                         // the open popup
  let wrong = {};                         // item uid -> {key, text, field, message}: refused input, dropped on close

  const payload = (list) => ({ on, items: list.map((it) => Object.assign({ id: it.id, params: it.params }, it.colors ? { colors: it.colors } : {})) });
  const withUid = (it) => ({ uid: ++uid, id: it.id, params: it.params, colors: it.colors });

  function refusal(e) {
    try { const d = e.status === 400 && JSON.parse(e.message); return d && d.message ? d : null; } catch (x) { return null; }
  }

  /* apply `change` to a copy of the choice and save it; a refused value leaves the choice as it was and returns why */
  function commit(change) {
    const run = queue.then(async () => {
      const next = change(items.map((it) => Object.assign({}, it, { params: Object.assign({}, it.params) })));
      try {
        const got = await api.put("/api/chart/indicators", payload(next));
        items = next.map((it, i) => Object.assign(it, { params: got.items[i].params, colors: got.items[i].colors }));
        unsaved = false;
      } catch (e) {
        const why = refusal(e);
        if (why) return why;
        items = next; unsaved = true;
        toast(`Could not save the indicators: ${e.message}.`, true);
      }
      drawFields();
      host.redraw();
      return null;
    });
    queue = run.catch((e) => toast(e.message, true));
    return run;
  }

  /* ---------- popup ---------- */
  const rowOf = (id) => pop && pop.querySelector(`[data-row="${id}"]`);

  function fieldsHtml(row) {
    const mine = items.filter((it) => it.id === row.id);
    if (!row.fields.length) return "";
    return mine.map((it, n) => {
      const bad = wrong[it.uid];
      const inputs = row.fields.map((f) => {
        const text = bad && bad.key === f.key ? bad.text : it.params[f.key];
        const invalid = bad && (bad.field === f.key || bad.key === f.key);
        return `<label>${fmt.esc(f.label)}<input class="fld num" inputmode="decimal" data-uid="${it.uid}" data-key="${f.key}" value="${fmt.esc(text)}"${invalid ? ' aria-invalid="true"' : ""}></label>`;
      }).join("");
      const more = !row.multi ? "" : n === 0 ? `<button type="button" data-add="${row.id}" aria-label="Add ${fmt.esc(row.short)}">+</button>`
        : `<button type="button" data-del="${it.uid}" aria-label="Remove ${fmt.esc(row.short)}">×</button>`;
      return `<div class="ind-line">${inputs}${more}${bad ? `<div class="ind-err" role="alert">${fmt.esc(bad.message)}</div>` : ""}</div>`;
    }).join("");
  }

  /* only the fields are redrawn, so the focused switch stays; a field keeps its focus and typed text */
  function drawFields() {
    if (!pop) return;
    catalog.forEach((row) => {
      const el = rowOf(row.id);
      if (!el) return;
      const at = document.activeElement, box = el.querySelector(".ind-fields");
      el.querySelector(".sw").checked = items.some((it) => it.id === row.id);
      const html = fieldsHtml(row);
      if (box.dataset.html === html) return;
      const keep = box.contains(at) && at.dataset.uid ? { sel: `[data-uid="${at.dataset.uid}"][data-key="${at.dataset.key}"]`, value: at.value, typed: at.value !== at.defaultValue } : null;
      box.innerHTML = html; box.dataset.html = html;
      const again = keep && box.querySelector(keep.sel);
      if (again) { if (keep.typed) again.value = keep.value; again.focus(); }
    });
  }

  function search() {
    const q = pop.querySelector("#ind-search").value.trim().toLowerCase();
    let hits = 0;
    catalog.forEach((row) => {
      const el = rowOf(row.id);
      if (!el) return;
      el.hidden = !!q && !`${row.name} ${row.short} ${row.id}`.toLowerCase().includes(q);
      if (!el.hidden) hits++;
    });
    pop.querySelectorAll(".ind-group").forEach((g) => { g.hidden = !g.querySelector("[data-row]:not([hidden])"); });
    pop.querySelectorAll(".ind-col").forEach((c) => { c.hidden = !c.querySelector(".ind-group:not([hidden])"); });
    const none = pop.querySelector("#ind-none");
    if (none) none.hidden = hits > 0;
  }

  async function load() {
    const body = pop.querySelector(".ind-body"), m = host.market();
    body.innerHTML = "";
    try {
      const got = await api.get("/api/chart/indicators" + (m ? `?market_id=${encodeURIComponent(m.id)}&symbol=${encodeURIComponent(m.symbol)}` : ""));
      catalog = got.catalog;
      if (!unsaved) { on = got.on; items = got.items.map(withUid); $("ind-on").checked = on; }
    } catch (e) {
      if (!pop) return;
      body.innerHTML = `<div class="sub" role="alert">Could not load indicators. <button type="button" class="linkbtn" data-retry>Retry</button></div>`;
      return;
    }
    if (!pop) return;
    const group = (name) => {
      const rows = catalog.filter((r) => r.group === name && r.available);       // not offered here: absent
      if (!rows.length) return "";
      return `<div class="ind-group"><h3>${fmt.esc(name)}</h3>${rows.map((r) =>
        `<div data-row="${r.id}"><label class="ind-name"><input type="checkbox" role="switch" class="sw" data-on="${r.id}">${fmt.esc(name === "Moving averages" ? r.short : r.name)}</label><div class="ind-fields"></div></div>`).join("")}</div>`;
    };
    body.innerHTML = `<div class="ind-cols">${COLUMNS.map((c) => `<div class="ind-col">${c.map(group).join("")}</div>`).join("")}</div><div class="sub" id="ind-none" hidden>No match</div>`;
    drawFields();
    search();
  }

  const background = () => Array.from($("frame").children).filter((c) => c !== pop && c.id !== "toast");

  function open() {
    pop = document.createElement("div");
    pop.className = "ind-scrim";
    pop.innerHTML = `<div class="ind-pop" role="dialog" aria-modal="true" aria-labelledby="ind-title">
      <div class="ind-head"><h2 id="ind-title">Indicators</h2><input class="fld" id="ind-search" placeholder="Search" aria-label="Search indicators" autocomplete="off">
        <button type="button" class="zbtn" data-close aria-label="Close">×</button></div><div class="ind-body"></div></div>`;
    $("frame").appendChild(pop);
    background().forEach((c) => { c.inert = true; });
    $("ind-btn").classList.add("on"); $("ind-btn").setAttribute("aria-expanded", "true");
    pop.addEventListener("mousedown", (e) => { if (e.target === pop) { e.preventDefault(); close(); } });
    pop.addEventListener("click", (e) => {
      if (e.target.closest("[data-close]")) return close();
      if (e.target.closest("[data-retry]")) return load();
      const add = e.target.closest("[data-add]"), del = e.target.closest("[data-del]");
      if (add) commit((list) => list.concat(fresh(add.dataset.add)));
      if (del) commit((list) => list.filter((it) => it.uid !== +del.dataset.del));
    });
    pop.addEventListener("input", (e) => { if (e.target.id === "ind-search") search(); });
    pop.addEventListener("change", (e) => {
      const t = e.target;
      if (t.dataset.on) {
        const id = t.dataset.on, checked = t.checked;
        if (checked) { on = true; $("ind-on").checked = true; }      // switching one on also shows them
        commit((list) => (checked ? list.concat(fresh(id)) : list.filter((it) => it.id !== id)));
      } else if (t.dataset.uid) edit(t);
    });
    pop.querySelector("#ind-search").focus();
    load();
  }

  function fresh(id) {
    const row = catalog.find((r) => r.id === id);
    return { uid: ++uid, id, params: Object.fromEntries(row.fields.map((f) => [f.key, f.default])), colors: null };
  }

  async function edit(input) {
    const key = input.dataset.key, n = +input.dataset.uid, text = input.value.trim();
    const value = text === "" ? null : Number(text.replace(",", "."));     // NaN is sent as null: refused
    delete wrong[n];
    const why = await commit((list) => list.map((it) => (it.uid === n ? Object.assign(it, { params: Object.assign(it.params, { [key]: value }) }) : it)));
    if (why) wrong[n] = { key, text, field: why.field || key, message: why.message };
    drawFields();
  }

  function close() {
    background().forEach((c) => { c.inert = false; });
    pop.remove(); pop = null; wrong = {};
    $("ind-btn").classList.remove("on"); $("ind-btn").setAttribute("aria-expanded", "false");
    $("ind-btn").focus();
  }

  function init(h) {
    host = h;
    $("ind-btn").addEventListener("click", open);
    $("ind-on").addEventListener("change", (e) => { on = e.target.checked; commit((list) => list); });
    document.addEventListener("keydown", (e) => { if (pop && e.key === "Escape") { e.preventDefault(); close(); } });
    queue = api.get("/api/chart/indicators").then((got) => { on = got.on; items = got.items.map(withUid); $("ind-on").checked = on; })
      .catch((e) => toast(`Could not load indicators: ${e.message}`, true));
  }

  STM.indicators = { init, unsaved: () => (unsaved ? JSON.stringify(payload(items)) : "") };
})();
