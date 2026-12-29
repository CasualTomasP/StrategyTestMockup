/* Shared UI helpers: API client, background jobs (SSE), toast, MCP pill. No framework. */
(function () {
  "use strict";

  async function request(method, url, body) {
    const opts = { method, headers: {} };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
    if (!res.ok) {
      const msg = data && data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail))
                                       : res.status + " " + res.statusText;
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  const api = {
    get: (u) => request("GET", u),
    post: (u, b) => request("POST", u, b === undefined ? {} : b),
    put: (u, b) => request("PUT", u, b),
    patch: (u, b) => request("PATCH", u, b),
    del: (u) => request("DELETE", u),
  };

  /* Start a job (POST returns {job, events}); resolves with the job result.
     onProgress(job) is called on every update. Falls back to polling if SSE fails. */
  async function runJob(url, body, onProgress) {
    const ref = await api.post(url, body);
    owned.add(ref.job);                    // this page reports the outcome itself
    refreshJobs();
    return follow(ref, onProgress);
  }

  /* Watch a job (ref = {url, events}) to its end; also used to reattach after a tab change. */
  function follow(ref, onProgress) {
    return new Promise((resolve, reject) => {
      let settled = false;
      const finish = (job) => {
        if (settled) return;
        settled = true;
        if (job.status === "done") resolve(job.result);
        else reject(new Error(job.error || job.status));
      };
      let es = null;
      try {
        es = new EventSource(ref.events);
        const handler = (ev) => {
          const job = JSON.parse(ev.data);
          if (onProgress) onProgress(job);
          if (ev.type !== "progress") { es.close(); finish(job); }
        };
        ["progress", "done", "error", "cancelled"].forEach((t) => es.addEventListener(t, handler));
        es.onerror = () => { es.close(); poll(); };
      } catch (e) { poll(); }

      async function poll() {
        while (!settled) {
          try {
            const job = await api.get(ref.url);
            if (onProgress) onProgress(job);
            if (["done", "error", "cancelled"].includes(job.status)) { finish(job); return; }
          } catch (e) { reject(e); return; }
          await new Promise((r) => setTimeout(r, 400));
        }
      }
    });
  }

  /* Button busy state around an async action. */
  async function busy(button, fn) {
    if (button) { button.disabled = true; button.classList.add("busy"); }
    try { return await fn(); }
    catch (e) { if (e.message !== "cancelled") toast(e.message || String(e), true); throw e; }
    finally { if (button) { button.disabled = false; button.classList.remove("busy"); } }
  }

  let toastTimer = null;
  function toast(text, isError) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = text;
    el.classList.toggle("error", !!isError);
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), isError ? 7000 : 3500);
  }

  /* Formatting */
  const fmt = {
    num(v, d = 2) { return v === null || v === undefined || Number.isNaN(v) ? "–" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }); },
    pct(v, d = 1) { return v === null || v === undefined ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d) + " %"; },
    upct(v, d = 1) { return v === null || v === undefined ? "–" : (v < 0 ? "−" : "") + Math.abs(v).toFixed(d) + " %"; },
    money(v, cur = "$") { return v === null || v === undefined ? "–" : (v >= 0 ? "+" : "−") + cur + Math.abs(Math.round(v)).toLocaleString("en-US"); },
    r(v) { return v === null || v === undefined || Number.isNaN(v) ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(1) + " R"; },
    cls(v) { return v > 0 ? "pos" : v < 0 ? "neg" : ""; },
    esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); },
  };

  /* MCP pill: green when Claude Desktop's stdio server is connected (register + heartbeat). */
  async function refreshPill() {
    const pill = document.getElementById("mcp-pill");
    if (!pill) return;
    try {
      const st = await api.get("/api/mcp/status");
      pill.classList.toggle("connected", !!st.connected);
      el("mcp-text").textContent = st.connected ? "MCP connected" : "MCP not connected";
      pill.title = st.connected ? "MCP connected (" + st.tools_registered.length + " tools)." : "MCP not connected.";
      document.dispatchEvent(new CustomEvent("mcp-status", { detail: st }));
    } catch (e) { pill.classList.remove("connected"); el("mcp-text").textContent = "MCP not connected"; }
  }
  /* the number inside a slider: focus selects it, Enter applies, Escape puts the old value back */
  document.addEventListener("focusin", (e) => { const el = e.target; if (el.matches(".pill .fld")) { el.dataset.was = el.value; setTimeout(() => el.select()); } });
  document.addEventListener("keydown", (e) => {
    const el = e.target;
    if (!el.matches || !el.matches(".pill .fld") || (e.key !== "Enter" && e.key !== "Escape")) return;
    if (e.key === "Escape") el.value = el.dataset.was;
    el.blur();
  });

  document.addEventListener("DOMContentLoaded", () => { refreshPill(); setInterval(refreshPill, 5000); });

  /* A click that needs Claude while it is not connected: flash the pill in gold. */
  function flashMcp() {
    const pill = document.getElementById("mcp-pill"), text = el("mcp-text");
    pill.classList.remove("flash");
    text.removeAttribute("role");
    void pill.offsetWidth;                                   // restart the animation on a second click
    pill.classList.add("flash");
    text.setAttribute("role", "alert");
    clearTimeout(flashMcp.timer);
    flashMcp.timer = setTimeout(() => { pill.classList.remove("flash"); text.removeAttribute("role"); }, 2400);
  }

  /* Cross-screen hand-over (e.g. "Use in backtest" -> Backtest with this market). */
  const nav = {
    go(screen, params) {
      const q = params ? "?" + new URLSearchParams(params).toString() : "";
      location.href = "/" + screen + q;
    },
    param(name) { return new URLSearchParams(location.search).get(name); },
    remember(key, value) { try { localStorage.setItem("stm." + key, JSON.stringify(value)); } catch (e) { /* ignore */ } },
    recall(key, fallback) {
      try { const v = localStorage.getItem("stm." + key); return v === null ? fallback : JSON.parse(v); }
      catch (e) { return fallback; }
    },
  };

  /* Segmented switch = radiogroup: one tab stop (roving tabindex), arrows / Home / End move and select.
     Buttons: role="radio" data-v="<value>". Returns {set(value), get()}; onChange(value) fires on user input only. */
  function seg(group, onChange) {
    const all = () => Array.from(group.querySelectorAll('[role="radio"]')).filter((b) => !b.hidden && !b.disabled);
    const paint = (v) => group.querySelectorAll('[role="radio"]').forEach((b) => {
      const on = b.dataset.v === String(v);
      b.setAttribute("aria-checked", on ? "true" : "false");
      b.classList.toggle("on", on);
      b.tabIndex = on ? 0 : -1;
    });
    const pick = (b) => { paint(b.dataset.v); onChange && onChange(b.dataset.v); };
    group.addEventListener("click", (e) => { const b = e.target.closest('[role="radio"]'); if (b && !b.disabled) pick(b); });
    group.addEventListener("keydown", (e) => {
      const bs = all(), i = bs.indexOf(document.activeElement);
      if (i < 0) return;
      const n = bs.length;
      const j = { ArrowRight: (i + 1) % n, ArrowDown: (i + 1) % n, ArrowLeft: (i + n - 1) % n, ArrowUp: (i + n - 1) % n, Home: 0, End: n - 1 }[e.key];
      if (j === undefined) return;
      e.preventDefault();
      bs[j].focus();
      pick(bs[j]);
    });
    return { set: paint, get: () => { const b = group.querySelector('[aria-checked="true"]'); return b ? b.dataset.v : null; } };
  }

  /* ---------- running-jobs pill: jobs live on the server, so tab changes and reloads keep them ---------- */
  const owned = new Set();
  const active = new Map();              // id -> job, as last seen running / queued
  let polling = false;
  const el = (id) => document.getElementById(id);
  const isActive = (j) => j.status === "queued" || j.status === "running";

  async function refreshJobs() {
    const pill = el("jobs-pill");
    if (!pill || polling) return;
    polling = true;
    try {
      const all = await api.get("/api/jobs");
      const now = all.filter((j) => isActive(j) && j.kind !== "preview");     // previews replace each other: not listed
      const ids = new Set(now.map((j) => j.id));
      for (const [id] of active) if (!ids.has(id)) { active.delete(id); finished(all.find((j) => j.id === id)); }
      now.forEach((j) => { if (!active.has(j.id)) announceJob(`${j.title} started`); active.set(j.id, j); });
      drawJobs(now);
    } catch (e) { /* server gone: keep the last state */ }
    finally { polling = false; }
  }

  async function finished(j) {
    if (!j) return;
    announceJob(`${j.title} ${j.status === "done" ? "finished" : j.status}`);
    if (owned.has(j.id) || j.status === "cancelled") return;
    if (j.status === "error") return toast(`${j.title} failed: ${j.error}`, true);
    let extra = "finished";
    if (j.kind === "robustness") { try { extra = (await api.get(`/api/jobs/${j.id}`)).result.verdict.verdict; } catch (e) { /* plain */ } }
    toast(`${j.title}: ${extra}`);
  }

  function announceJob(text) { const live = el("jobs-live"); if (live) live.textContent = text; }

  function drawJobs(list) {
    const pill = el("jobs-pill"), pop = el("jobs-pop");
    pill.hidden = !list.length;
    if (!list.length) return closeJobs(false);
    el("jobs-text").textContent = list.length > 1 ? `${list.length} jobs`
      : list[0].status === "queued" ? "Queued" : `Running · ${Math.round(list[0].progress * 100)} %`;
    if (pop.hidden) return;
    const have = new Map(Array.from(pop.children).map((c) => [c.dataset.job, c]));
    list.slice().reverse().forEach((j) => {             // oldest first; update in place so focus stays
      let box = have.get(j.id);
      if (!box) {
        box = document.createElement("div");
        box.dataset.job = j.id;
        box.innerHTML = `<div class="between"><span style="font-weight:500">${fmt.esc(j.title)}</span>
          <button type="button" class="btn2" style="height:24px" aria-label="Cancel ${fmt.esc(j.title)}">Cancel</button></div>
          <div class="sub"></div><div class="progress"><div></div></div>`;
        box.querySelector("button").addEventListener("click", async (e) => {
          e.target.disabled = true; e.target.textContent = "Cancelling…";
          try { await api.del(`/api/jobs/${j.id}`); } catch (err) { toast(err.message, true); }
          refreshJobs();
        });
        pop.appendChild(box);
      }
      have.delete(j.id);
      box.querySelector(".sub").textContent = j.status === "queued" ? "Waiting for a free slot" : j.message || "Running";
      box.querySelector(".progress > div").style.width = (j.progress * 100).toFixed(0) + "%";
    });
    have.forEach((c) => c.remove());
  }

  function closeJobs(refocus) {
    const pop = el("jobs-pop"), pill = el("jobs-pill");
    if (!pop || pop.hidden) return;
    pop.hidden = true; pop.innerHTML = "";
    pill.setAttribute("aria-expanded", "false");
    if (refocus) pill.focus();
  }

  document.addEventListener("DOMContentLoaded", () => {
    const pill = el("jobs-pill");
    if (!pill) return;
    pill.addEventListener("click", () => {
      if (!el("jobs-pop").hidden) return closeJobs(true);
      el("jobs-pop").hidden = false; pill.setAttribute("aria-expanded", "true");
      drawJobs(Array.from(active.values()).sort((a, b) => b.created - a.created));
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeJobs(true); });
    document.addEventListener("mousedown", (e) => { if (!el("jobs-pop").contains(e.target) && !pill.contains(e.target)) closeJobs(false); });
    refreshJobs();
    setInterval(refreshJobs, 1000);
  });

  window.STM = Object.assign(window.STM || {}, { api, runJob, follow, owned, busy, toast, fmt, nav, refreshPill, flashMcp, refreshJobs, seg });
})();
