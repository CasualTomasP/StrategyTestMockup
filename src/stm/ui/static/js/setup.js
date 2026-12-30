/* Setup: Database (downloads: stockdata.js, fxgrid.js; saved markets: savedmarkets.js) | MCP; the Hints switch is wired in tips.js. */
(function () {
  "use strict";
  const { api, toast, fmt, nav } = STM;
  const $ = (id) => document.getElementById(id);
  let presets = [], mcp = null;

  async function loadPresets() { presets = await api.get("/api/presets"); StockData.show(); }

  function showTab(v) { $("pane-database").hidden = v !== "database"; $("pane-mcp").hidden = v !== "mcp"; }

  /* ---------- MCP panel ---------- */
  function renderMcp(st) {
    mcp = st;
    $("mcp-dot").style.background = st.connected ? "var(--positive)" : "var(--faint)";
    $("mcp-state").textContent = st.connected ? `Connected · ${st.enabled_count} of ${st.total} tools` : "Not connected";
    const cfg = JSON.stringify(st.config, null, 2);
    $("cfg").innerHTML = fmt.esc(cfg).replace(/(&quot;[^&]*?&quot;)/g, '<span style="color:#86efac">$1</span>');
    $("tool-count").textContent = `${st.enabled_count} of ${st.total} on`;
    const tools = $("tools");
    if (!tools.dataset.built || tools.children.length !== st.tools.length) {
      tools.innerHTML = st.tools.map((t) => `<label class="chip"><input type="checkbox" role="switch" class="sw" data-tool="${t.name}"${t.enabled ? " checked" : ""}><span>${t.name}</span></label>`).join("");
      tools.querySelectorAll("input").forEach((i) => i.addEventListener("change", () => setTools({ [i.checked ? "enable" : "disable"]: [i.dataset.tool] })));
      tools.dataset.built = "1";
    } else {
      st.tools.forEach((t) => { const i = tools.querySelector(`[data-tool="${t.name}"]`); if (i && i.checked !== t.enabled) i.checked = t.enabled; });
    }
    $("pending").hidden = !st.pending_change;
    $("activity").innerHTML = (st.activity || []).map((a) => `<div><span class="num muted">${a.time.slice(11, 16)}</span> ${fmt.esc(a.message)}</div>`).join("")
      || `<div class="sub">Nothing yet.</div>`;
  }

  async function setTools(body) {
    try { await api.put("/api/mcp/tools", body); renderMcp(await api.get("/api/mcp/status")); }
    catch (e) { toast(e.message, true); }
  }

  async function restart() {
    const r = await api.post("/api/mcp/restart", {});
    if (!r.connected) return STM.flashMcp();
    toast("Asked the MCP server to restart; Claude Desktop reconnects with the new tool set.");
  }

  document.addEventListener("DOMContentLoaded", async () => {
    const tab = STM.seg($("setup-tab"), (v) => { showTab(v); history.replaceState(null, "", `#${v}`); });     // a reload keeps the section
    if (location.hash === "#mcp") { tab.set("mcp"); showTab("mcp"); }
    $("copy-cfg").addEventListener("click", async () => {
      const text = JSON.stringify(mcp ? mcp.config : {}, null, 2);
      try { await navigator.clipboard.writeText(text); toast("Config copied: paste it into Claude Desktop's claude_desktop_config.json"); }
      catch (e) {
        getSelection().selectAllChildren($("cfg"));
        toast("Press Ctrl+C to copy");
      }
    });
    $("restart").addEventListener("click", () => restart().catch((e) => toast(e.message, true)));
    $("restart2").addEventListener("click", () => restart().catch((e) => toast(e.message, true)));
    $("read-only").addEventListener("click", () => setTools({ read_only: true }));
    document.addEventListener("mcp-status", (e) => renderMcp(e.detail));
    StockData.init(() => presets, loadPresets);
    FxGrid.init();
    SavedMarkets.init();
    if (nav.param("data")) StockData.pick(nav.param("data"), Number(nav.param("years")), nav.param("days"));      // sent by Market: what a build is missing
    FxGrid.load();
    try { await loadPresets(); await StockData.load(); } catch (e) { toast(e.message, true); }
  });
})();
