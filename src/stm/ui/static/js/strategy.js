/* Screen 2 · Strategy (creation bench) */
(function () {
  "use strict";
  const { api, runJob, busy, toast, fmt, nav } = STM;
  const $ = (id) => document.getElementById(id);
  const S = { list: [], cur: null, file: null, dirty: false, savedText: "", autosave: null };
  let ed = null, ms = null;

  /* ---------- list ---------- */
  async function loadList(selectId) {
    S.list = await api.get("/api/strategies");
    renderList();
    const want = selectId || nav.param("strategy") || nav.recall("strategy", null);
    const pick = S.list.find((s) => s.id === (want || "").split("@")[0]) || S.list.find((s) => s.source === "mine") || S.list[0];
    if (pick) await open(pick.id);
  }

  function renderList() {
    const q = $("search").value.trim().toLowerCase();
    const a = document.activeElement, keepFocus = a && a.classList && a.classList.contains("list-item") ? a.dataset.id : null;   // innerHTML below drops focus
    const match = (s) => !q || s.id.toLowerCase().includes(q) || (s.description || "").toLowerCase().includes(q) || (s.family || "").includes(q);
    const item = (s, showVer) => `<a class="list-item${S.cur && S.cur.id === s.id ? " active" : ""}" role="option" tabindex="-1" data-src="${s.source}" data-id="${fmt.esc(s.id)}" title="${fmt.esc(s.description || "")}">
        <span class="name">${fmt.esc(s.id)}</span><span class="meta">${showVer ? fmt.esc(s.version) : ""}</span></a>`;
    const mine = S.list.filter((s) => s.source === "mine" && match(s));
    const lib = S.list.filter((s) => s.source === "library" && match(s));
    $("mine").innerHTML = mine.map((s) => item(s, true)).join("") || `<div class="sub">${S.list.some((s) => s.source === "mine") ? "No match." : "No strategies yet. Press New strategy to create one."}</div>`;
    const families = [...new Set(lib.map((s) => s.family || "other"))];
    $("library").innerHTML = families.map((fam) => `<details class="sec" data-family="${fmt.esc(fam)}"${q || nav.recall("family." + fam, true) ? " open" : ""}>
        <summary>${fmt.esc(fam)}</summary><div role="listbox" aria-label="${fmt.esc(fam)}" style="gap:0">${lib.filter((s) => (s.family || "other") === fam).map((s) => item(s, false)).join("")}</div></details>`).join("")
      || `<div class="sub">No match.</div>`;
    if (ms) { ms.apply(); if (keepFocus) ms.focusRow(keepFocus); }
  }

  /* ---------- delete (multi-select) ---------- */
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

  async function deleteSelected() {
    const ids = ms.ids();
    if (!ids.length) return;
    const pv = (await api.post("/api/strategies/delete-preview", { ids })).items.filter((i) => i.kind !== "library");
    const busyIds = pv.filter((i) => i.running), ok = pv.filter((i) => !i.running);
    const names = (arr) => arr.map((i) => fmt.esc(i.id)).join(", ");
    if (!ok.length) {
      STM.dialog({ title: "Can't delete right now", okOnly: true,
        body: busyIds.length === 1 ? `<div>${names(busyIds)} is running a job. Wait for it to finish, then try again.</div>`
          : `<div>${busyIds.length} strategies are running jobs: ${names(busyIds)}. Wait for them to finish, then try again.</div>`,
        onClosed: () => ms.focusRow(ids[0]) });
      return;
    }
    const n = ok.length, versions = ok.reduce((a, i) => a + i.versions, 0), runs = ok.reduce((a, i) => a + i.runs, 0), shared = ok.reduce((a, i) => a + i.shared, 0);
    const shown = ok.slice(0, 5).map((i) => `<div>${fmt.esc(i.id)}<span>v${fmt.esc(i.version)} · ${plural(i.versions, "version", "versions")}</span></div>`).join("")
      + (n > 5 ? `<div>+ ${n - 5} more</div>` : "");
    const what = n === 1 ? "strategy" : `${n} strategies`;
    const label = (withRuns) => `Delete ${n === 1 ? "strategy" : what}${withRuns ? ` and ${plural(runs, "run", "runs")}` : ""}`;
    const warn = busyIds.map((i) => `<div class="dlg-warn">${fmt.esc(i.id)} is running a job and is skipped. Try again when it has finished.</div>`).join("");
    const mineBefore = S.list.filter((x) => x.source === "mine").map((x) => x.id);
    const dlg = STM.dialog({
      title: n === 1 ? `Delete "${ok[0].id}"?` : `Delete ${n} strategies?`,
      body: (n === 1 ? "" : `<div class="dlg-names">${shown}</div>`)
        + `<div>${n === 1 ? `Its code, parameters, presets and ${plural(versions, "saved version", "saved versions")} are deleted.`
          : `Their code, presets and ${plural(versions, "saved version", "saved versions")} are deleted.`} This cannot be undone.</div>`
        + (runs ? `<div>${plural(runs, "saved run uses", "saved runs use")} ${n === 1 ? "this strategy" : "these strategies"}.</div>
          <label class="chk"><input type="checkbox" role="switch" class="sw" id="dl-runs" checked> Also delete ${runs === 1 ? "this run" : `these ${runs} runs`}${shared ? ` and ${plural(shared, "shared trade", "shared trades")}` : ""}</label>
          <div id="dl-keep" class="muted" hidden>The runs stay in the Runs list and their reports stay readable.</div>` : "") + warn,
      confirmLabel: label(runs > 0),
      onConfirm: async (c) => {
        const withRuns = runs > 0 && c.q("#dl-runs").checked;
        const r = await api.post("/api/strategies/delete", { ids: ok.map((i) => i.id), delete_runs: withRuns });
        if (!r.deleted.length && (r.failed.length || r.skipped_running.length)) {
          throw new Error(r.failed.length ? r.failed[0].reason : `${r.skipped_running[0]} is running a job`);
        }
        return r;
      },
      onClosed: async (r) => {
        if (!r) { ms.focusRow(ids[0]); return; }
        const total = ok.length;
        if (r.failed.length || r.skipped_running.length) {
          toast(STM.partial("Deleted", total, "strategies", r.failed.map((f) => `${f.id} (${f.reason})`)
            .concat(r.skipped_running.map((id) => `${id} (it is running a job)`))), true);
        } else toast(`Deleted ${plural(r.deleted.length, "strategy", "strategies")}${r.runs_deleted ? ` and ${plural(r.runs_deleted, "run", "runs")}` : ""}`);
        const left = r.failed.map((f) => f.id);
        const at = mineBefore.indexOf(S.cur && S.cur.id);
        let next = null;
        if (S.cur && r.deleted.includes(S.cur.id)) {           // the open one went: no autosave may recreate it
          clearTimeout(S.autosave); S.dirty = false;
          next = mineBefore.slice(at + 1).concat(mineBefore.slice(0, at).reverse()).find((id) => !r.deleted.includes(id)) || null;
          S.cur = null;
        }
        const keep = Math.max(0, Math.min(...ids.map((id) => mineBefore.indexOf(id))));
        await loadList(next || (S.cur && S.cur.id));
        ms.set(left);
        const mine = S.list.filter((x) => x.source === "mine");
        const f = left[0] || (mine[Math.max(0, Math.min(keep, mine.length - 1))] || {}).id;
        if (f) { ms.setFocus(f); ms.focusRow(f); } else $("mine").focus();
      },
    });
    const box = dlg.q("#dl-runs");
    if (box) box.addEventListener("change", () => {
      dlg.go.textContent = label(box.checked);
      dlg.q("#dl-keep").hidden = box.checked;
    });
  }

  /* ---------- open / files ---------- */
  /* before the editor shows something else. After the conflict warning reopening loads theirs; otherwise yours is
     saved, also over an outside change found only now (theirs stays in the history) */
  async function leave(reopen) {
    const warned = S.conflict;
    if (!S.dirty || (warned && reopen)) return;
    await save(!warned);
    if (S.dirty && S.conflict) await save(false);
  }

  async function open(id) {
    await leave(S.cur && S.cur.id === id);
    viewOff();
    S.dirty = S.conflict = false;
    S.cur = await api.get(`/api/strategies/${encodeURIComponent(id)}`);
    nav.remember("strategy", id);
    $("name").textContent = id;
    $("saveas").hidden = false;
    $("history").hidden = $("save").hidden = S.cur.readonly;
    $("saveas").textContent = S.cur.readonly ? "Save as mine" : "Save as";
    const files = S.cur.readonly ? ["strategy.py"] : S.cur.files.concat(["presets"]);
    $("tabs").innerHTML = files.map((f) => `<button type="button" class="editor-tab mono" data-file="${f}">${f}</button>`).join("");
    $("tabs").querySelectorAll(".editor-tab").forEach((b) => b.addEventListener("click", () => openFile(b.dataset.file)));
    renderMeta();
    $("freeze").value = ""; renderFreeze();               // a preset of the last strategy is not kept
    renderList();
    await openFile(files[0]);
  }

  function renderMeta() {
    const c = S.cur;
    $("save").disabled = S.file === "presets" || !!S.viewing;       // nothing editable is open
    $("saved").textContent = c.readonly ? `v${c.version} · library (read-only)` : `v${c.version}${S.dirty ? " · unsaved" : ""}`;
  }

  function timeAgo(iso) {
    const t = new Date(iso.replace(" ", "T")).getTime();
    const s = Math.max(0, (Date.now() - t) / 1000);
    if (s < 60) return "just now";
    if (s < 3600) return Math.round(s / 60) + " min ago";
    if (s < 86400) return Math.round(s / 3600) + " h ago";
    return Math.round(s / 86400) + " d ago";
  }

  async function openFile(file) {
    await leave(S.file === file);
    viewOff();
    S.file = file;
    $("tabs").querySelectorAll(".editor-tab").forEach((b) => b.classList.toggle("active", b.dataset.file === file));
    if (file === "presets") {
      const ps = await api.get(`/api/strategies/${encodeURIComponent(S.cur.id)}/presets`);
      const text = ps.length ? ps.map((p) => `${p.label}:\n` + Object.entries(p.values).map(([k, v]) => `  ${k}: ${v}`).join("\n")).join("\n\n")
        : "# no presets yet: save one from the Backtest screen (\"save as preset\")";
      ed.set(text, "yaml", true);
    } else {
      const f = await api.get(`/api/strategies/${encodeURIComponent(S.cur.id)}/files/${encodeURIComponent(file)}`);
      ed.set(f.content, file.endsWith(".yaml") ? "yaml" : "python", f.readonly);
      S.savedText = f.content;
    }
    S.dirty = S.conflict = false;
    renderMeta();
  }

  function onChange() {
    if (!S.cur || S.cur.readonly || S.file === "presets" || S.viewing) return;
    S.dirty = ed.get() !== S.savedText;
    renderMeta();
    clearTimeout(S.autosave);
    if (S.dirty && !S.conflict) S.autosave = setTimeout(() => save(true), 2500);     // auto-save after idle
  }

  async function save(quiet) {
    if (!S.cur || S.cur.readonly || S.file === "presets" || !S.dirty) return;
    clearTimeout(S.autosave);
    if (quiet) {                                     // never overwrite an outside change unasked
      await watchOutside();
      if (S.conflict || !S.dirty) return;
    }
    S.saving = true;
    const text = ed.get(), was = S.cur.id, file = S.file;
    const moved = () => !S.cur || S.cur.id !== was || S.file !== file || S.viewing;     // another file was opened meanwhile
    try {
      const r = await api.put(`/api/strategies/${encodeURIComponent(S.cur.id)}/files/${encodeURIComponent(S.file)}`, { content: text });
      if (moved()) return;
      S.savedText = text;
      S.conflict = false;
      S.dirty = ed.get() !== text;                   // typed on while it was saving
      const d = await api.get(`/api/strategies/${encodeURIComponent(was)}`);
      if (moved()) return;
      const bumped = d.version !== S.cur.version;
      S.cur = d;
      if (bumped && S.file !== "params.yaml") {      // the version line in the code was updated by the server
        const f = await api.get(`/api/strategies/${encodeURIComponent(S.cur.id)}/files/${encodeURIComponent(S.file)}`);
        if (moved()) return;
        if (ed.get() === text) {
          const pos = document.getElementById("code").selectionStart;
          ed.set(f.content, S.file.endsWith(".yaml") ? "yaml" : "python", false);
          document.getElementById("code").selectionStart = document.getElementById("code").selectionEnd = pos;
        }
        S.savedText = f.content;
        S.dirty = ed.get() !== f.content;
      }
      renderMeta(); renderFreeze();
      if (!quiet) toast(`Saved ${S.cur.id}/${S.file} · v${r.version}`);
      S.list = await api.get("/api/strategies"); renderList();
    } catch (e) { toast(e.message, true); }
    finally { S.saving = false; }
  }

  /* file changes made by Claude via MCP reload in the editor */
  async function watchOutside() {
    if (!S.cur || S.cur.readonly || S.file === "presets" || S.viewing || S.restoring || S.saving) return;
    const was = S.cur;
    try {
      const d = await api.get(`/api/strategies/${encodeURIComponent(S.cur.id)}`);
      if (S.restoring || S.saving || S.cur !== was) return;       // the app itself changed it meanwhile
      if (d.saved !== S.cur.saved || d.version !== S.cur.version) {
        const file = S.file;
        const f = await api.get(`/api/strategies/${encodeURIComponent(S.cur.id)}/files/${encodeURIComponent(file)}`);
        if (S.restoring || S.saving || S.cur !== was || S.file !== file || S.viewing) return;
        if (f.content !== S.savedText) {
          if (S.dirty) {
            S.conflict = true; clearTimeout(S.autosave);
            consoleLines([["warn", `${S.file} was changed outside the editor (Claude?). Autosave is paused: Save to keep yours, or reopen the file to load theirs.`]], true);
          }
          else { ed.set(f.content, S.file.endsWith(".yaml") ? "yaml" : "python", false); S.savedText = f.content; toast(`${S.file} updated (v${d.version})`); }
        }
        S.cur = d; renderMeta();
      }
    } catch (e) { /* ignore transient errors */ }
  }

  /* ---------- console: validate / probe ---------- */
  function consoleLines(lines, append) {
    const mark = { ok: ["ok", "✓"], warn: ["warn", "!"], error: ["err", "✗"] };
    const html = lines.map(([st, text]) => {
      const [cls, m] = mark[st] || ["", "·"];
      return `<div><span class="${cls}">${m}</span> <span${st === "warn" ? ' class="muted"' : ""}>${fmt.esc(text)}</span></div>`;
    }).join("");
    $("console").innerHTML = append ? $("console").innerHTML + html : html;
    $("console").scrollTop = $("console").scrollHeight;
  }

  async function check(kind, button) {
    if (!S.cur) return;
    if (S.dirty) await save(true);
    consoleLines([["ok", kind === "probe" ? "Running lookahead probe ..." : "Validating ..."]]);
    await busy(button, async () => {
      const rep = await runJob(`/api/strategies/${encodeURIComponent(S.cur.id)}/${kind}`, {});
      consoleLines(rep.lines.length ? rep.lines : [["ok", "no findings"]], kind === "probe" && !!S.lastValidate);
      if (kind === "validate") S.lastValidate = rep;
    });
  }

  /* ---------- history: view (read-only) or restore an earlier version ---------- */
  function viewOff() {
    S.viewing = null;
    $("viewing").hidden = true;
  }

  async function view(version) {
    await leave(false);
    const file = S.file !== "presets" ? S.file : S.cur.files.find((x) => x.startsWith("strategy."));
    const f = await api.get(`/api/strategies/${encodeURIComponent(S.cur.id)}/files/${encodeURIComponent(file)}?version=${encodeURIComponent(version)}`);
    S.viewing = version;
    S.file = file;
    $("tabs").querySelectorAll(".editor-tab").forEach((b) => b.classList.toggle("active", b.dataset.file === file));
    ed.set(f.content, file.endsWith(".yaml") ? "yaml" : "python", true);
    $("viewing").firstElementChild.textContent = `Viewing v${version}`;
    $("viewing").hidden = false;
    renderMeta();
  }

  async function showHistory() {
    await leave(false);
    const d = await api.get(`/api/strategies/${encodeURIComponent(S.cur.id)}`);
    const older = Object.entries(d.history_saved || {}).filter(([v]) => v !== d.version)
      .sort((a, b) => b[1].localeCompare(a[1]));
    const dlg = STM.dialog({ title: `History of ${S.cur.id}`, okOnly: true,
      body: older.length ? older.map(([v, when]) => `<div class="between"><span class="num">v${fmt.esc(v)} · ${timeAgo(when)}</span><span class="row">
          <button type="button" class="btn2" data-view="${fmt.esc(v)}" aria-label="View v${fmt.esc(v)}">View</button>
          <button type="button" class="btn2" data-restore="${fmt.esc(v)}" aria-label="Restore v${fmt.esc(v)}">Restore</button></span></div>`).join("")
        : "<div>No earlier versions.</div>" });
    dlg.el.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-view], [data-restore]");
      if (!b) return;
      dlg.el.close();
      try {
        if (b.dataset.view) return await view(b.dataset.view);
        S.restoring = true;
        const r = await api.post(`/api/strategies/${encodeURIComponent(S.cur.id)}/restore`, { version: b.dataset.restore });
        toast(`Restored v${b.dataset.restore} as v${r.version}`);
        S.list = await api.get("/api/strategies");
        await open(S.cur.id);
      } catch (err) { toast(err.message, true); }
      finally { S.restoring = false; }
    });
  }

  /* ---------- new / save as ---------- */
  async function newStrategy() {
    let id = "";
    const ok = await STM.ask({ title: "New strategy", confirmLabel: "Create",
      fields: [{ name: "id", label: "Id (lower_case, letters / digits / _)", value: "my_strategy" },
               { name: "kind", label: "Write it as", value: "python", options: [["python", "Python code"], ["yaml", "YAML rules (no code)"]] }],
      onConfirm: async (c) => {
        const v = c.values();
        id = v.id;
        if (!id) throw new Error("Enter an id");
        await api.post("/api/strategies", { id, kind: v.kind });
        return true;
      } });
    if (!ok) return;
    toast(`Created ${id}`);
    await loadList(id);
  }

  async function saveAs() {
    let id = "";
    const ok = await STM.ask({ title: `Copy ${S.cur.id} to Mine`, confirmLabel: "Copy",
      fields: [{ name: "id", label: "New strategy id", value: S.cur.id + "_v2" }],
      onConfirm: async (c) => {
        id = c.values().id;
        if (!id) throw new Error("Enter an id");
        await api.post(`/api/strategies/${encodeURIComponent(S.cur.id)}/save-as`, { new_id: id });
        return true;
      } });
    if (!ok) return;
    toast(`Saved as ${id}`);
    await loadList(id);
  }

  /* ---------- export (milestone 12) ---------- */
  function renderFreeze() {
    const c = S.cur, keep = $("freeze").value;
    $("freeze").innerHTML = `<option value="">${fmt.esc(c.id)}@${fmt.esc(c.version)} · current params</option>` +
      (c.presets || []).map((p) => `<option value="${fmt.esc(p)}">${fmt.esc(c.id)}@${fmt.esc(p)}</option>`).join("");
    $("freeze").value = (c.presets || []).includes(keep) ? keep : "";
  }

  async function exportStrategy() {
    await busy($("export"), async () => {
      const r = await api.post(`/api/strategies/${encodeURIComponent(S.cur.id)}/export`, {
        timeframe: $("tfx").value || null, preset: $("freeze").value || null, include_risk: $("inclrisk").checked,
        include_report: $("inclrep").checked, include_run_log: $("incllog").checked });
      toast(`Exported ${r.file}`);
    });
  }

  function strategyMenu(ids, row, mine) {
    const openRow = (id) => open(id).then(() => true, (e) => { toast(e.message, true); return false; });
    if (!mine) return [{ label: "Open", run: () => openRow(row.dataset.id) },
      { label: "Delete strategy", danger: true, disabled: true, hint: "Library strategies are read-only" }];
    const del = { label: ids.length > 1 ? `Delete ${ids.length} strategies` : "Delete strategy", danger: true,
                  run: () => deleteSelected().catch((e) => toast(e.message, true)) };
    if (ids.length > 1) return [del];
    return [{ label: "Open", run: () => openRow(ids[0]) },
      { label: "Export", run: async () => { if (await openRow(ids[0])) exportStrategy().catch(() => {}); } },   // the export options belong to the open one
      del];
  }

  /* ---------- wiring ---------- */
  document.addEventListener("DOMContentLoaded", async () => {
    ed = MiniEditor.create($("editor"), { onSave: () => save(false), onChange });
    const zoom = (n) => nav.remember("code.size", ed.zoom(n));
    zoom(nav.recall("code.size", 12));
    $("code-out").addEventListener("click", () => zoom(ed.zoom() - 1));
    $("code-in").addEventListener("click", () => zoom(ed.zoom() + 1));
    $("editor").addEventListener("wheel", (e) => { if (e.ctrlKey) { e.preventDefault(); zoom(ed.zoom() + (e.deltaY < 0 ? 1 : -1)); } }, { passive: false });
    ms = STM.multiSelect({
      root: document.querySelector("aside.side"), rowSel: ".list-item", selectable: (r) => r.dataset.src === "mine",
      onOpen: (id) => open(id).catch((e) => toast(e.message, true)), onDelete: () => deleteSelected().catch((e) => toast(e.message, true)),
      menu: strategyMenu,
    });
    $("mine").setAttribute("role", "listbox"); $("mine").setAttribute("aria-multiselectable", "true"); $("mine").tabIndex = -1;
    $("library").addEventListener("click", (e) => {
      const sum = e.target.closest("summary");
      if (sum) nav.remember("family." + sum.parentElement.dataset.family, !sum.parentElement.open);    // state before the toggle
    });
    $("history").addEventListener("click", () => showHistory().catch((e) => toast(e.message, true)));
    $("back-current").addEventListener("click", () => openFile(S.file).catch((e) => toast(e.message, true)));
    $("search").addEventListener("input", renderList);
    $("new").addEventListener("click", () => newStrategy().catch((e) => toast(e.message, true)));
    $("save").addEventListener("click", () => (S.dirty ? save(false) : toast(`Already saved · v${S.cur.version}`)));
    $("saveas").addEventListener("click", () => saveAs().catch((e) => toast(e.message, true)));
    $("validate").addEventListener("click", () => check("validate", $("validate")));
    $("probe").addEventListener("click", () => check("probe", $("probe")));
    $("export").addEventListener("click", () => exportStrategy().catch(() => {}));
    window.addEventListener("beforeunload", (e) => { if (S.dirty) { save(true); e.preventDefault(); } });
    try { await loadList(); } catch (e) { toast(e.message, true); }
    setInterval(watchOutside, 3000);
    setInterval(() => S.cur && renderMeta(), 30000);
  });
})();
