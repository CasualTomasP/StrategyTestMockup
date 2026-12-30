/* Hand-drawn SVG charts with the design's geometry (docs/knowledge.md section 19):
   candlesticks (wicks #71717a, up = filled #ececf0, down = hollow), regime strips 1000 x 8. */
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const REGIME = { bull: "#3b82f6", range: "#71717a", bear: "#f59e0b", crash: "#ef4444" };
  const HIGH_VOL = "#c084fc";

  function el(name, attrs, parent) {
    const e = document.createElementNS(NS, name);
    for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
    if (parent) parent.appendChild(e);
    return e;
  }

  function svg(w, h, heightPx, label, extraStyle) {
    return el("svg", { viewBox: `0 0 ${w} ${h}`, preserveAspectRatio: "none", role: "img", "aria-label": label,
      style: `width: 100%; height: ${typeof heightPx === "number" ? heightPx + "px" : heightPx}; display: block;${extraStyle || ""}` });
  }

  /* ---------- the Market chart: price plot, one pane per oscillator, time axis; all share one x range ---------- */
  const GUTTER = 56;                 // every y axis sits right of the plot
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const INTRADAY = /Min$|Hour$/;
  const colourOf = (n) => (n === null || n === undefined ? "var(--text)" : `var(--s${(n % 10) + 1})`);
  const dashStyle = (n) => ["solid", "dashed", "dotted"][Math.min(2, Math.floor((n || 0) / 10))];   // colours repeat after ten
  const DASH = { dashed: "6 3", dotted: "2 3" };
  const esc = (s) => window.STM.fmt.esc(s);

  function div(cls, parent, html, style) {
    const e = document.createElement("div");
    e.className = cls;
    if (html) e.innerHTML = html;
    if (style) e.style.cssText = style;
    if (parent) parent.appendChild(e);
    return e;
  }

  /* values of an own pane: decimals from their size, large ones as 340k / 1.2M */
  function paneFormat(scale) {
    const d = Math.max(0, Math.min(7, 2 - Math.floor(Math.log10(scale || 1))));
    return (v) => {
      if (v === null || v === undefined) return "–";
      const a = Math.abs(v);
      if (a >= 1e9) return (v / 1e9).toFixed(1) + "B";
      if (a >= 1e6) return (v / 1e6).toFixed(1) + "M";
      if (a >= 1e4) return (v / 1e3).toFixed(0) + "k";
      return v.toFixed(d);
    };
  }

  /* round price steps (1, 2, 2.5 or 5 x 10^n) at least 28 px apart, writable with the instrument's decimals */
  function priceStep(pxPerUnit, digits) {
    const min = 28 / pxPerUnit, unit = Math.pow(10, -digits);
    for (let mag = Math.pow(10, Math.floor(Math.log10(Math.max(min, unit)))); ; mag *= 10) {
      for (const m of [1, 2, 2.5, 5]) {
        const s = m * mag, n = s / unit;
        if (s >= min && n > 0.999 && Math.abs(n - Math.round(n)) < 1e-6) return s;
      }
    }
  }

  /* time labels: the biggest units first, at least 64 px apart, none cut at an edge */
  function timeLabels(win, X, width) {
    const data = win.candles, intra = INTRADAY.test(win.size), coarse = win.size !== "1Day" && !intra;
    const ctx = document.createElement("canvas").getContext("2d");
    ctx.font = "11px Inter, system-ui, sans-serif";
    const all = data.map((c, i) => {
      // without the bar before the window only the first bar of the data is known to start something
      const prev = i ? data[i - 1].t : win.start === 0 ? "0000-00-00 00:00" : c.t;
      const y = +c.t.slice(0, 4), m = +c.t.slice(5, 7), dd = +c.t.slice(8, 10);
      const newY = prev.slice(0, 4) !== c.t.slice(0, 4), newM = prev.slice(0, 7) !== c.t.slice(0, 7), newD = prev.slice(0, 10) !== c.t.slice(0, 10);
      const day = `${dd} ${MONTHS[m - 1]}`;
      let rank = -1, text = "";
      if (intra) {
        const min = +c.t.slice(11, 13) * 60 + +c.t.slice(14, 16);
        if (newD) { rank = newM ? 6 : 5; text = day; }
        else {
          text = c.t.slice(11, 16);
          rank = [360, 180, 120, 60, 30, 15, 5].findIndex((s) => min % s === 0);
          rank = rank < 0 ? 0 : [2.8, 2.6, 2.4, 2, 1.5, 1, 0.5][rank];
        }
      } else if (newY) { rank = y % 10 === 0 ? 5 : y % 5 === 0 ? 4.5 : 4; text = String(y); }
      else if (newM && win.size !== "1Quarter" && win.size !== "1Year") { rank = m % 3 === 1 ? 2.5 : 2; text = MONTHS[m - 1]; }
      else if (!coarse) { rank = new Date(c.t).getUTCDay() < new Date(prev).getUTCDay() ? 1 : 0; text = day; }
      return { rank, text, x: X((c.a + c.b) / 2) };
    }).filter((l) => l.rank >= 0).sort((a, b) => b.rank - a.rank || a.x - b.x);
    const out = [];
    const place = (list) => list.forEach((l) => {
      const half = ctx.measureText(l.text).width / 2;
      if (l.x - half >= 0 && l.x + half <= width && out.every((o) => Math.abs(o.x - l.x) >= 64)) out.push(l);
    });
    place(all.filter((l) => l.rank > 0));
    if (out.length < 2 || width / data.length >= 32) place(all.filter((l) => l.rank === 0));
    return out;
  }

  /* one indicator's lines; x(i) is the candle's centre, y(v) the pane's scale */
  function drawLines(s, ind, data, x, y, barWidth) {
    const p = (d, attrs, style) => { if (d) el("path", Object.assign({ d, "vector-effect": "non-scaling-stroke", style }, attrs), s); };
    if (ind.fill.length === 2) {                                     // Ichimoku cloud
      const [a, b] = ind.fill.map((k) => ind.lines.find((l) => l.key === k));
      let top = [], bottom = [], d = "";
      const close = () => { if (top.length > 1) d += `M${top.join("L")}L${bottom.reverse().join("L")}Z`; top = []; bottom = []; };
      data.forEach((c, i) => {
        if (a.values[i] === null || b.values[i] === null) return close();
        top.push(`${x(i)} ${y(a.values[i])}`); bottom.push(`${x(i)} ${y(b.values[i])}`);
      });
      close();
      p(d, { "fill-opacity": 0.1 }, `fill: ${colourOf(a.color)}`);
    }
    ind.lines.forEach((l) => {
      if (l.style === "hist" || l.style === "volume") {
        let up = "", down = "";
        l.values.forEach((v, i) => {
          if (v === null) return;
          const w = barWidth(i), top = Math.min(+y(v), +y(0)), h = Math.max(1, Math.abs(y(v) - y(0)));
          const rect = `M${(x(i) - w / 2).toFixed(1)} ${top.toFixed(1)}h${w.toFixed(1)}v${h.toFixed(1)}h-${w.toFixed(1)}z`;
          if (l.style === "volume" ? data[i].c >= data[i].o : v >= 0) up += rect; else down += rect;
        });
        p(up, { "fill-opacity": 0.45 }, "fill: var(--positive)");
        p(down, { "fill-opacity": 0.45 }, "fill: var(--negative)");
        return;
      }
      const dots = l.style === "dots";
      let d = "", pen = false;
      l.values.forEach((v, i) => {
        if (v === null) { pen = false; return; }              // warmup and missing values are gaps
        d += dots ? `M${x(i)} ${y(v)}h0` : `${pen ? "L" : "M"}${x(i)} ${y(v)}${pen ? "" : "h0"}`;
        pen = true;
      });
      const dash = DASH[dashStyle(l.color)];
      p(d, Object.assign({ fill: "none", "stroke-width": dots ? 2.5 : 1.25, "stroke-linecap": "round", "stroke-linejoin": "round" },
        dash && !dots ? { "stroke-dasharray": dash } : {}), `stroke: ${colourOf(l.color)}`);
    });
  }

  const gridLine = (s, y, w, colour, dash) => el("path", Object.assign({ d: `M0 ${y}H${w}`, "stroke-width": 1, "vector-effect": "non-scaling-stroke",
    fill: "none", style: `stroke: ${colour}` }, dash ? { "stroke-dasharray": dash } : {}), s);

  function plotSvg(parent, w, h, label) {
    const s = svg(w, h, h, label);
    s.style.width = w + "px";
    parent.appendChild(s);
    return s;
  }

  function candlesZoom(container, win, yScale) {
    /* win: {candles: [{a, b, t, o, h, l, c}], start, end, size, digits, indicators} from /api/markets/{id}/chart.
       x is the bar position inside [start, end) over the plot width, so the regime strip below lines up at every zoom level.
       yScale: 1 = the candles fill the height, above stretches, below squashes around the middle.
       Returns {X, width, span, start, end, candles, values(indicator), label(i)}. */
    container.innerHTML = "";
    const data = (win && win.candles) || [];
    if (!data.length) return null;
    const inds = win.indicators || [];
    const own = inds.filter((i) => i.pane === "own");
    container.style.minHeight = 220 + 80 * own.length + "px";
    const price = div("pplot", container);
    const panes = own.map(() => div("cpane", container));
    const axis = div("taxis", container);
    const width = container.clientWidth - GUTTER;
    const span = Math.max(1, win.end - win.start);
    const X = (bar) => (bar - win.start) / span * width;
    const x = (i) => +X((data[i].a + data[i].b) / 2).toFixed(1);
    const barWidth = (i) => Math.max(1, (data[i].b - data[i].a) / span * width * 0.64);
    const label = (parent, y, text) => div("ax", parent, esc(text), `left:${width + 6}px;top:${y}px`);

    /* price: the scale fits the candles only, overlays outside it are clipped */
    const H = price.clientHeight, pad = 8;
    let lo = Infinity, hi = -Infinity;
    data.forEach((d) => { lo = Math.min(lo, d.l); hi = Math.max(hi, d.h); });
    if (hi === lo) { hi += 1; lo -= 1; }
    const mid = (hi + lo) / 2, half = (hi - lo) / 2 / (yScale || 1);
    hi = mid + half; lo = mid - half;
    const perUnit = (H - 2 * pad) / (hi - lo);
    const y = (v) => (pad + (hi - v) * perUnit).toFixed(1);
    const s = plotSvg(price, width, H, "Candlestick chart of the market");
    const step = priceStep(perUnit, win.digits);
    for (let k = Math.ceil((lo - pad / perUnit) / step); k * step <= hi + pad / perUnit; k++) {
      const at = +y(k * step);
      if (k < 0 || at < 7 || at > H - 7) continue;           // squashed: no prices below zero
      gridLine(s, at, width, "var(--row)");
      label(price, at, (k * step).toFixed(win.digits));
    }
    div("yaxis", price, "", `left:${width}px`);              // the handle to stretch / squash
    let wicks = "", up = "", down = "";
    data.forEach((d, i) => {
      const bw = barWidth(i), top = y(Math.max(d.o, d.c)), bot = y(Math.min(d.o, d.c));
      wicks += `M${x(i)} ${y(d.h)}V${y(d.l)}`;
      const rect = `M${(x(i) - bw / 2).toFixed(1)} ${top}h${bw.toFixed(1)}v${Math.max(1, bot - top).toFixed(1)}h-${bw.toFixed(1)}z`;
      if (d.c >= d.o) up += rect; else down += rect;
    });
    el("path", { d: wicks, stroke: "#71717a", "stroke-width": 1, "vector-effect": "non-scaling-stroke", fill: "none" }, s);
    el("path", { d: up, fill: "#ececf0" }, s);
    el("path", { d: down, fill: "#0f0f12", stroke: "#ececf0", "stroke-width": 1, "vector-effect": "non-scaling-stroke" }, s);
    const overlays = inds.filter((i) => i.pane === "price");
    overlays.forEach((ind) => drawLines(s, ind, data, x, y, barWidth));
    const err = (ind) => (ind.error ? ` <span class="neg">${esc(ind.error)}</span>` : "");
    if (overlays.length) div("plegend", price, overlays.map((ind) => {
      const c = ind.lines.length ? ind.lines[0].color : null;
      return `<span><i class="line-sw" style="height:0;border-top:2px ${dashStyle(c)} ${colourOf(c)}"></i>${esc(ind.label)}${err(ind)}</span>`;
    }).join(""), `right:${GUTTER + 4}px`);

    /* one value formatter per indicator, for the pane label and the hover box */
    const formats = new Map(overlays.map((ind) => [ind, (v) => (v === null ? "–" : v.toFixed(win.digits))]));
    const values = (ind, i) => ind.lines.map((l) => {
      const v = l.values[i];
      if (ind.id === "ttm_squeeze" && l.key === "on") return { line: l, text: v === null ? "–" : "on" };
      return { line: l, text: formats.get(ind)(v) };
    });

    const paneLabels = own.map((ind, k) => {
      const box = panes[k], h = box.clientHeight, top = 17, bottom = 5;
      const nums = ind.lines.flatMap((l) => l.values).filter((v) => v !== null);
      const bars = ind.lines.some((l) => l.style === "hist" || l.style === "volume");
      const all = nums.concat(ind.guides, bars ? [0] : []);
      let plo = all.length ? Math.min(...all) : 0, phi = all.length ? Math.max(...all) : 1;
      if (phi === plo) { phi += Math.abs(phi) * 0.1 || 1; plo -= Math.abs(plo) * 0.1 || 1; }
      formats.set(ind, paneFormat(Math.max(Math.abs(plo), Math.abs(phi))));
      const py = (v) => (top + (phi - v) / (phi - plo) * (h - top - bottom)).toFixed(1);
      const ps = plotSvg(box, width, h, ind.name);
      const placed = [];
      const mark = (v, text) => {
        const at = Math.max(7, Math.min(h - 7, +py(v)));
        if (placed.some((p) => Math.abs(p - at) < 11)) return;
        placed.push(at); label(box, at, text);
      };
      ind.guides.forEach((g) => { gridLine(ps, py(g), width, "var(--border)", "3 3"); mark(g, String(g)); });
      if (!ind.guides.length && nums.length) { mark(phi, formats.get(ind)(phi)); mark(plo, formats.get(ind)(plo)); }
      drawLines(ps, ind, data, x, py, barWidth);
      return div("plabel", box, "", `max-width:${width - 8}px`);
    });
    const show = (i) => own.forEach((ind, k) => {
      paneLabels[k].innerHTML = esc(ind.label) + values(ind, i).map(({ line, text }) =>
        ` <span style="color:${line.color === null ? "var(--text)" : colourOf(line.color)}">${text}</span>`).join("") + err(ind);
    });
    show(data.length - 1);

    timeLabels(win, X, width).forEach((l) => div("tl", axis, esc(l.text), `left:${l.x.toFixed(1)}px`));
    return { X, width, span, start: win.start, end: win.end, candles: data, inds, values, label: show };
  }

  function regimeStrip(container, segments, opts) {
    /* segments: [{from: 0..1, to: 0..1, regime}]; opts.highVol: [{from, to}] drawn as a thin band on top */
    const o = Object.assign({ opacity: 1, label: "Regime strip" }, opts || {});
    container.innerHTML = "";
    const band = Array.isArray(o.highVol);
    const top = band ? 4 : 0;
    const s = svg(1000, 8 + top, 8 + top, o.label, ` border-radius: 2px;${o.opacity < 1 ? " opacity: " + o.opacity + ";" : ""}`);
    if (band) {
      o.highVol.forEach((g) => {
        el("rect", { x: (g.from * 1000).toFixed(1), y: 0, width: Math.max(1, (g.to - g.from) * 1000).toFixed(1), height: 3,
          fill: HIGH_VOL }, s);
      });
    }
    (segments || []).forEach((g) => {
      el("rect", { x: (g.from * 1000).toFixed(1), y: top, width: Math.max(0.5, (g.to - g.from) * 1000).toFixed(1), height: 8,
        fill: REGIME[g.regime] || "#3f3f46" }, s);
    });
    container.appendChild(s);
    return s;
  }

  window.SVGCharts = { candlesZoom, regimeStrip, REGIME, HIGH_VOL, GUTTER, colourOf };
})();
