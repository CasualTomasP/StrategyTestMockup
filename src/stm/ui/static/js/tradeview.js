/* One trade on the Backtest screen: candles with zoom and the reasons behind each mark, in place of the equity chart;
   and the panel that sends the trade to Claude. backtest.js opens it and marks the picked row and groups. */
(function () {
  "use strict";
  const { api, toast, fmt } = STM, { P, C, hl, clamp } = STM.draw;
  const $ = (id) => document.getElementById(id);
  const W = 1000, H = 300, MIN = 10, MAX = 400;             // drawing size; fewest bars and most candles on screen
  const CLOSED = { stop: "The price hit the stop.", trail: "The price hit the trailing stop.", target: "The price reached the target.",
    exit_signal: "The strategy sent an exit signal.", session_close: "The trading session ended.", margin_call: "Margin call: the account fell below half the margin in use.",
    end_of_data: "The market data ended.", delisted: "The stock was delisted." };
  const TOOL = "get_shared_trade";
  let hooks = null, T = null, asked = 0, timer = null, drag = null, mcp = null;
  const notes = {}, sent = {};                              // the typed note per trade (kept when a re-run has the same trade), the last send per run and trade

  const key = () => `${T.run}/${T.index}`;
  const noteKey = () => `${T.w.trade.symbol} ${T.w.trade.side} ${T.w.why.entry.time}`;
  const day = (s) => { const d = new Date(String(s).slice(0, 10) + "T00:00Z"); return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }); };
  const when = (s) => { const hm = String(s).slice(11, 16); return day(s) + (hm && hm !== "00:00" && !(T.w && T.w.daily) ? ` ${hm}` : ""); };
  const px = (v) => fmt.num(v, T.w.digits);
  const money = (v) => fmt.money(v);

  /* ---------- open, step, close ---------- */
  async function open(run, index) {
    const mine = ++asked;
    clearTimeout(timer);
    let w = null;
    hooks.mark(index);
    try { w = await api.get(`/api/runs/${encodeURIComponent(run)}/candles?trade=${index}`); } catch (e) { /* the market is gone: said in the view */ }
    if (mine !== asked) return;
    T = { run, index, w };
    if (w) { w.daily = !String(w.candles[0][0]).includes(":"); T.home = [w.from, w.to]; [T.a, T.b] = T.home; }
    $("eq-card").hidden = $("run-facts").hidden = true;
    $("trade-card").hidden = false;
    const order = hooks.order(), at = order.indexOf(index), stuck = document.activeElement;
    $("tv-prev").disabled = at <= 0;
    $("tv-next").disabled = at < 0 || at >= order.length - 1;
    if (stuck && stuck.disabled) (stuck === $("tv-prev") ? $("tv-next") : $("tv-prev")).focus();     // a disabled button drops the focus
    ["tv-in", "tv-out", "tv-reset"].forEach((id) => { $(id).disabled = !w; });
    if (w) {
      const t = w.trade;
      $("tv-title").textContent = `${t.symbol} ${t.side}`;
      explain();
    } else {
      $("tv-title").textContent = "Trade";
      $("tv-line").textContent = "";
      $("tv-chart").innerHTML = `<div class="empty">Candles not available for this run.</div>`;
      $("about").innerHTML = `<div class="empty">The market of this run was deleted.</div>`;
    }
    chat();
  }

  function step(n) {
    const order = hooks.order(), next = order[order.indexOf(T.index) + n];
    if (next === undefined) return;
    const row = document.activeElement && document.activeElement.closest("#trades");
    open(T.run, next).then(() => { if (row) hooks.focus(next); });
  }

  /* back to the equity chart; returns false when it was already there */
  function close(quiet) {
    asked++;
    clearTimeout(timer);
    if (!T) { if (hooks) hooks.mark(null); return false; }
    const index = T.index, inside = $("trade-card").contains(document.activeElement);
    T = drag = null;
    $("trade-card").hidden = true;
    $("eq-card").hidden = $("run-facts").hidden = false;
    hooks.mark(null);
    chat();
    if (!quiet) { hooks.closed(); if (inside) hooks.focus(index); }
    return true;
  }

  /* ---------- the drawing: one scene, shown as SVG with html marks, or painted for the picture ---------- */
  function scene() {
    const { w, a, b } = T, t = w.trade, why = w.why, per = w.bars_per_candle, X = (bar) => (bar + 0.5 - a) / (b - a) * W;
    const seen = w.candles.map((c, k) => [w.from + k * per + (per - 1) / 2, c]).filter(([x]) => x + 0.5 >= a && x + 0.5 <= b);
    const inTrade = w.entry_bar <= b && w.exit_bar >= a, at = (bar) => bar + 1 > a && bar < b;
    const entry = why.entry.price, exit = Number(t.exit_price), stop = why.entry.stop, late = why.exit.stop;
    const marks = [["entry", w.entry_bar, entry], ...w.adds.map((x, i) => [`add${i}`, x.bar, x.price]), ["exit", w.exit_bar, exit]].filter(([, bar]) => at(bar));
    const levels = [...marks.map((m) => m[2]), ...(inTrade && stop !== null ? [stop] : [])];
    let lo = Math.min(...seen.map(([, c]) => c[3]), ...levels), hi = Math.max(...seen.map(([, c]) => c[2]), ...levels);
    if (!Number.isFinite(lo)) { lo = 0; hi = 1; }
    const target = why.entry.target, room = hi - lo;
    if (inTrade && target !== null && target > lo - room && target < hi + room) { lo = Math.min(lo, target); hi = Math.max(hi, target); }     // a far target would flatten the candles
    if (hi === lo) { hi += 1; lo -= 1; }
    const y = (v) => 14 + (hi - v) / (hi - lo) * (H - 44), bw = Math.max(1, per / (b - a) * W * 0.64);
    let wicks = "", up = "", down = "";
    seen.forEach(([bar, [, o, h, l, c]]) => {
      const x = X(bar), top = y(Math.max(o, c));
      wicks += `M${x.toFixed(1)} ${y(h).toFixed(1)}V${y(l).toFixed(1)}`;
      const r = `M${(x - bw / 2).toFixed(1)} ${top.toFixed(1)}h${bw.toFixed(1)}v${Math.max(1, y(Math.min(o, c)) - top).toFixed(1)}h-${bw.toFixed(1)}z`;
      if (c >= o) up += r; else down += r;
    });
    const x0 = X(w.entry_bar), x1 = X(w.exit_bar), avg = Number(t.entry_price), moved = late !== null && (stop === null || Math.abs(late - stop) > 1e-9);
    const span = (v) => (v !== null && v >= lo && v <= hi ? hl(y(v), x0, Math.max(x1, x0 + 1)) : "");
    const paths = [P(wicks, 0, "#71717a", 1), P(up, "#ececf0"), P(down, "#0f0f12", "#ececf0", 1),
      P(span(stop), 0, C.bad, 1.5, "6 4"), P(moved ? span(late) : "", 0, C.bad, 1.5, "2 4"), P(span(target), 0, C.good, 1.5, "6 4"), P(w.adds.length ? span(avg) : "", 0, C.accent, 1.5, "2 4"),
      P(`M${x0.toFixed(1)} ${y(entry).toFixed(1)}L${x1.toFixed(1)} ${y(exit).toFixed(1)}`, 0, C.muted, 1, "2 3")];
    const labels = [], used = [], narrow = x1 - x0 < 170 && x0 > 200, left = narrow ? x0 - 24 : clamp(x0 + 6, 6, W - 130);     // a short trade: its marks would cover a label inside it
    [[stop, "stop", "bad"], [target, "target", "good"], [moved ? late : null, "stop at exit", "bad"], [w.adds.length ? avg : null, "average", "blue"]].forEach(([v, name, cls]) => {
      if (!span(v) || x1 < 0 || x0 > W || used.some((u) => Math.abs(u - y(v)) < 15)) return;
      used.push(y(v));
      const by = y(v) - y(entry), ly = !narrow ? y(v) + (y(v) < 24 ? 9 : -9) : Math.abs(by) < 18 ? y(entry) + (by < 0 ? -18 : 18) : y(v);     // clear of the entry price
      labels.push([`${name} ${px(v)}`, left, clamp(ly, 8, H - 34), narrow ? `${cls} end` : cls]);
    });
    if (seen.length) [0, 0.5, 1].forEach((f) => labels.push([when(seen[Math.round(f * (seen.length - 1))][1][0]), f * W, H - 8, `muted ${f === 0 ? "" : f === 1 ? "end" : "mid"}`]));
    const long = t.side !== "short", wide = $("tv-chart").clientWidth || W, tall = $("tv-chart").clientHeight || H, placed = [];
    const size = clamp(bw * wide / W * 1.6, 10, 18), gap = size + 1;                 // the marks grow and shrink with the candles
    const pins = marks.map(([k, bar, price]) => {
      let x = X(bar);
      const yy = clamp(y(price), 12, H - 34);
      while (placed.some((q) => Math.abs(q.x - x) * wide / W < size && Math.abs(q.y - yy) * tall / H < size)) x += gap * W / wide;      // entry and exit in one candle
      placed.push({ x, y: yy });
      const outside = k === "exit" ? x < W * 0.86 : x < W * 0.14;                                  // label on the side away from the trade
      return { k, x: Math.min(x, W - 12 * W / wide), y: yy, glyph: k === "exit" ? "●" : long ? "▲" : "▼", text: k.startsWith("add") ? "" : px(price), right: outside,
        color: k === "exit" ? C.second : C.accent };
    });
    return { paths, labels, pins, size, count: seen.length };
  }

  function draw() {
    const g = scene(), w = T.w, t = w.trade, el = $("tv-chart");
    STM.draw.show(el, { w: W, h: H, paths: g.paths, labels: g.labels, aria: `${t.symbol} ${t.side} trade, entry ${px(w.why.entry.price)}, exit ${px(t.exit_price)}, ${fmt.r(t.r)}` });
    el.insertAdjacentHTML("beforeend", g.pins.map((m) => `<span class="mk" data-mk="${m.k}" aria-hidden="true"
      style="left:${m.x / W * 100}%;top:${m.y / H * 100}%;color:${m.color};font-size:${g.size.toFixed(1)}px">${m.glyph}${m.text ? `<span class="num${m.right ? " r" : ""}">${m.text}</span>` : ""}</span>`).join(""));
    el.dataset.candles = g.count;
    $("tv-line").textContent = `${g.count} candles${w.bars_per_candle > 1 ? `, ${w.bars_per_candle} bars each` : ""}`;
  }

  /* the same scene as a PNG, base64 without its prefix; null when the browser cannot make one */
  function picture() {
    try {
      const c = document.createElement("canvas"), g = scene(), t = T.w.trade, top = 44, k = 1.2;
      c.width = W * k; c.height = (H * 1.6 + top) * k;
      const q = c.getContext("2d");
      q.scale(k, k);
      q.fillStyle = "#0f0f12"; q.fillRect(0, 0, W, H * 1.6 + top);
      q.fillStyle = C.text; q.font = "600 16px Inter, sans-serif"; q.textBaseline = "middle";
      q.fillText(`${t.symbol} ${t.side}  ${fmt.r(t.r)}  ${when(T.w.why.entry.time)} to ${when(T.w.why.exit.time)}`, 12, 22);
      q.save();
      q.translate(0, top); q.scale(1, 1.6);
      g.paths.filter((p) => p.d).forEach((p) => {
        const d = new Path2D(p.d);
        q.setLineDash(p.dash ? p.dash.split(" ").map(Number) : []);
        if (p.fill !== "none") { q.fillStyle = p.fill; q.fill(d); }
        if (p.stroke !== "none") { q.strokeStyle = p.stroke; q.lineWidth = p.width; q.stroke(d); }
      });
      q.restore();
      const write = (text, x, y, color, align) => {
        q.font = "13px Inter, sans-serif"; q.textAlign = align; q.lineWidth = 4; q.strokeStyle = "#0f0f12";
        q.strokeText(text, x, y); q.fillStyle = color; q.fillText(text, x, y);
      };
      g.labels.forEach(([text, x, y, cls]) => write(text, clamp(x, 6, W - 6), top + y * 1.6, cls.includes("bad") ? C.bad : cls.includes("good") ? C.good : cls.includes("blue") ? C.accent : C.muted,
        cls.includes("end") ? "right" : cls.includes("mid") ? "center" : "left"));
      g.pins.forEach((m) => { write(m.glyph, m.x, top + m.y * 1.6, m.color, "center"); if (m.text) write(`${m.k} ${m.text}`, m.x + (m.right ? 12 : -12), top + m.y * 1.6, m.color, m.right ? "left" : "right"); });
      return c.toDataURL("image/png").split(",")[1] || null;
    } catch (e) { return null; }
  }

  /* ---------- zoom and pan, in bars of the market ---------- */
  function setView(a, b) {
    const total = T.w.total, span = clamp(b - a, Math.min(MIN, total), total);
    T.a = clamp(a, 0, total - span);
    T.b = T.a + span;
    draw();
    clearTimeout(timer);
    timer = setTimeout(refine, 120);
  }

  /* load the bars of the view when they are missing or finer candles exist */
  async function refine() {
    const w = T.w, lo = Math.floor(T.a), hi = Math.min(w.total, Math.ceil(T.b)), best = Math.max(1, Math.ceil((hi - lo) / MAX));
    if (lo >= w.from && hi <= w.to && w.bars_per_candle <= best) return;
    const pad = (hi - lo) * 2 <= MAX ? Math.ceil((hi - lo) / 2) : 0, mine = asked, trade = T;
    try {
      const n = await api.get(`/api/runs/${encodeURIComponent(T.run)}/candles?trade=${T.index}&from=${Math.max(0, lo - pad)}&to=${Math.min(w.total, hi + pad)}`);
      if (mine !== asked || trade !== T) return;
      Object.assign(w, { candles: n.candles, from: n.from, to: n.to, bars_per_candle: n.bars_per_candle });
      draw();
    } catch (e) { toast(e.message, true); }
  }

  function zoom(frac, k) {
    const span = T.b - T.a, next = clamp(span * k, MIN, T.w.total), at = T.a + frac * span;
    setView(at - frac * next, at + (1 - frac) * next);
  }

  /* ---------- the reasons, in the right panel ---------- */
  const row = (label, value, cls) => (value === null || value === undefined || value === "" ? "" : `<span>${label} <b class="num ${cls || ""}">${fmt.esc(value)}</b></span>`);
  const value = (v) => (Math.abs(v) >= 1e6 ? Math.round(v).toLocaleString("en-US") : String(Number(v.toPrecision(7))));
  /* what fired the signal: a condition can be long, so it wraps under its label */
  const rule = (d) => (d.trigger ? `<span class="trig">Trigger <b>${fmt.esc(d.trigger)}</b></span>` : "");
  const signal = (d) => (d ? rule(d) + row("Decided", when(d.time)) : "");
  const indicators = (d) => {
    const all = d ? Object.entries(d.indicators) : [];
    return all.map(([k, v]) => `<span><span class="cut" data-tip="${fmt.esc(k)}">${fmt.esc(k)}</span> <b class="num">${value(v)}</b></span>`).join("");
  };

  function explain() {
    const w = T.w, t = w.trade, why = w.why, c = why.context, name = (x) => x[0].toUpperCase() + x.slice(1), size = (q) => (w.digits === 2 ? `${fmt.num(q, q % 1 ? 2 : 0)} shares` : `${fmt.num(q / 1e5, 2)} lots`);
    const old = why.older ? `<p class="sub">Older run: the signal behind it was not stored. Run it again to see it.</p>` : "";
    const part = (id, title, html) => `<section data-why="${id}"><h2>${title}</h2>${html}</section>`;
    const filled = (id, title, e) => {
      const d = e.decision, first = id === "entry", limit = [d && d.text ? `${d.rule_label ? d.rule_label + ": " : ""}${d.text}` : "", e.partial].filter(Boolean).join("; ");
      return part(id, title, `<div class="facts">${indicators(d)}${signal(d)}${row("Filled", when(e.time))}${row("Price", px(e.price))}
        ${row("Size", d ? size(d.qty) : "")}${first ? row("Stop", e.stop === null ? "none, so no R" : px(e.stop)) + row("Target", e.target === null ? "" : px(e.target)) : ""}</div>
        ${limit ? `<p class="sub">Size limited. ${fmt.esc(limit)}</p>` : ""}${first ? old : ""}`);
    };
    const x = why.exit, d = x.decision, level = x.reason === "target" ? row("Target", x.target === null ? "" : px(x.target)) : row(x.reason === "trail" ? "Trailing stop" : "Stop then", x.stop === null ? "" : px(x.stop));
    const html = filled("entry", "Open", why.entry) + why.adds.map((a, i) => filled(`add${i}`, `Add ${i + 1}`, a)).join("")
      + part("exit", "Close", `<div class="facts">${indicators(d)}</div><p class="sub">${CLOSED[x.reason] || fmt.esc(x.reason)}</p><div class="facts">${d ? signal(d) : row("Trigger", x.tag.replace(/_/g, " "))}${row("Closed", when(x.time))}${row("Price", px(x.price))}${level}
        ${row("Result", t.r === null ? money(t.pnl) : `${fmt.r(t.r)}, ${money(t.pnl)}`, fmt.cls(t.pnl))}${row("Worst on the way", t.mae_r === null ? "" : fmt.r(t.mae_r))}${row("Best on the way", t.mfe_r === null ? "" : fmt.r(t.mfe_r))}</div>`);
    $("about").innerHTML = `<h2>${fmt.esc(t.symbol)} ${fmt.esc(t.side)}</h2><div class="big num ${fmt.cls(t.pnl)}">${t.r === null ? money(t.pnl) : fmt.r(t.r)}</div>
      <div class="sub">${[t.r !== null && money(t.pnl), c.regime && `${name(c.regime)} market`, [c.weekday, c.session || c.hour].filter(Boolean).join(" ")].filter(Boolean).map(fmt.esc).join(", ")}</div><div id="tv-why" aria-live="polite">${html}</div>`;
    draw();
  }

  /* ---------- send to Claude ---------- */
  function problem() {
    if (!mcp || !mcp.connected) return "";                  // not connected: said by the pill, see send()
    const tool = mcp.tools.find((x) => x.name === TOOL), fix = `<a href="/setup#mcp">Setup, MCP</a>`;
    if (!tool || !tool.enabled) return `The tool ${TOOL} is off. Switch it on and restart the server: ${fix}.`;
    return mcp.tools_registered.includes(TOOL) ? "" : `Claude has not loaded the tool ${TOOL} yet. Restart the server: ${fix}.`;
  }

  function status() {
    const s = T && T.w && sent[key()], el = $("chat-state"), warn = T && T.w ? problem() : "";
    const html = (s ? `<div class="pos">Saved as ${fmt.esc(s.id)}. ${s.copied ? "Copied: paste it into Claude." : "Copy this into Claude:"}</div>${s.copied ? "" : `<input class="fld" id="chat-prompt" readonly aria-label="Text for Claude" value="${fmt.esc(s.prompt)}">`}` : "")
      + (warn ? `<div class="sub warn">${warn}</div>` : "");
    if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }     // unchanged every 5 s: a selection survives
  }

  function chat() {
    const on = !!(T && T.w), note = $("chat-note");
    note.disabled = $("chat-send").disabled = !on;
    note.placeholder = on ? "Your question (optional)" : "Pick a trade first";
    note.value = on ? notes[noteKey()] || "" : "";
    status();
  }

  async function send() {
    if (mcp && !mcp.connected) return STM.flashMcp();
    if (T.run.startsWith("preview")) return toast("Run the backtest first: only trades of saved runs can be sent", true);
    const id = key(), run = T.run, body = { trade: T.index, note: $("chat-note").value, picture: picture() };
    await STM.busy($("chat-send"), async () => {
      const r = await api.post(`/api/runs/${encodeURIComponent(run)}/share`, body);
      let copied = true;
      try { await navigator.clipboard.writeText(r.prompt); } catch (e) { copied = false; }
      sent[id] = { ...r, copied };
      if (!T || key() !== id) return;
      status();
      if (!copied) { $("chat-prompt").focus(); $("chat-prompt").select(); }
    }).catch(() => {});                                     // busy() has shown the error
  }

  /* ---------- wiring ---------- */
  function init(h) {
    hooks = h;
    const ch = $("tv-chart"), frac = (e) => { const r = ch.getBoundingClientRect(); return clamp((e.clientX - r.left) / r.width, 0, 1); };   // a share of the box: right at every STM.scale
    ch.addEventListener("wheel", (e) => { if (!T || !T.w) return; e.preventDefault(); zoom(frac(e), e.deltaY > 0 ? 1.25 : 0.8); }, { passive: false });
    ch.addEventListener("pointerdown", (e) => {
      if (!T || !T.w || e.button !== 0) return;
      drag = { at: frac(e), a: T.a, b: T.b };
      ch.setPointerCapture(e.pointerId);
      ch.classList.add("dragging");
    });
    ch.addEventListener("pointermove", (e) => {
      if (!drag || !T) return;
      const r = ch.getBoundingClientRect(), by = (drag.at - (e.clientX - r.left) / r.width) * (drag.b - drag.a);
      setView(drag.a + by, drag.b + by);
    });
    ["pointerup", "pointercancel"].forEach((n) => ch.addEventListener(n, () => { drag = null; ch.classList.remove("dragging"); }));
    $("tv-in").addEventListener("click", () => zoom(0.5, 0.5));
    $("tv-out").addEventListener("click", () => zoom(0.5, 2));
    $("tv-reset").addEventListener("click", () => setView(...T.home));
    $("tv-prev").addEventListener("click", () => step(-1));
    $("tv-next").addEventListener("click", () => step(1));
    $("tv-back").addEventListener("click", () => close());
    document.addEventListener("keydown", (e) => {
      if (!T || e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey || document.querySelector("dialog[open]")) return;
      if (e.key === "Escape") close();
      else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && !e.target.closest("input, textarea, select, [role=radio]")) { e.preventDefault(); step(e.key === "ArrowLeft" ? -1 : 1); }
    });
    window.addEventListener("resize", () => { if (T && T.w) draw(); });
    $("chat-note").addEventListener("input", () => { if (T && T.w) notes[noteKey()] = $("chat-note").value; });
    $("chat-form").addEventListener("submit", (e) => { e.preventDefault(); send(); });
  }
  document.addEventListener("mcp-status", (e) => { mcp = e.detail; if (T && T.w) status(); });

  STM.tradeView = { init, open, close };
})();
