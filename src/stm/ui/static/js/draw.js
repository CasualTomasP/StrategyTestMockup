/* Small drawings: svg paths stretched to their box, with html labels on top so text never stretches.
   A drawing is {w, h, paths: [P(...)], labels: [[text, x, y, "end" | "mid" | "chip" ...]], aria, fit}. */
(function () {
  "use strict";
  const C = { row: "#1f1f25", border: "#2a2a31", text: "#ececf0", muted: "#a1a1aa", accent: "#60a5fa", second: "#a78bfa", third: "#2dd4bf",
              good: "#4ade80", bad: "#f87171", warn: "#fbbf24", off: "#3f3f46" };
  const f1 = (x) => Math.round(x * 10) / 10;
  const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
  const zone = (c) => c + "29";                     // a light tint of a colour
  const P = (d, fill, stroke, width, dash, opacity) => ({ d: d || "", fill: fill || "none", stroke: stroke || "none", width: width || 1.5, dash: dash || "", opacity: opacity === undefined ? 1 : opacity });
  const box = (x, y, w, h) => (w > 0 && h > 0 ? `M${f1(x)} ${f1(y)}h${f1(w)}v${f1(h)}h${f1(-w)}z` : "");
  const hl = (y, a, b) => `M${f1(a)} ${f1(y)}H${f1(b)}`;
  const vl = (x, a, b) => `M${f1(x)} ${f1(a)}V${f1(b)}`;
  const poly = (pts) => (pts.length ? "M" + pts.map(([x, y]) => f1(x) + " " + f1(y)).join("L") : "");

  function show(el, g) {
    el.classList.add("gw");
    el.innerHTML = `<svg viewBox="0 0 ${g.w} ${g.h}" preserveAspectRatio="${g.fit || "none"}" role="img" aria-label="${STM.fmt.esc(g.aria)}">` +
      g.paths.filter((p) => p.d).map((p) => `<path d="${p.d}" fill="${p.fill}" stroke="${p.stroke}" stroke-width="${p.width}" stroke-dasharray="${p.dash}" opacity="${p.opacity}"
        stroke-linecap="${p.cap || "round"}" ${g.fit ? "" : 'vector-effect="non-scaling-stroke"'}/>`).join("") + "</svg>" +
      (g.labels || []).map(([t, x, y, c]) => `<span class="gl ${c || ""}" aria-hidden="true" style="left:${f1(x / g.w * 100)}%;top:${f1(y / g.h * 100)}%">${STM.fmt.esc(t)}</span>`).join("");
  }

  /* half-circle gauge with weak / average / good zones; at = 0..100, null = no needle */
  function gauge(at, aria) {
    const cx = 148, cy = 140, r = 118, w = 22;
    const pt = (rr, p) => { const a = Math.PI * (1 + p / 100); return `${f1(cx + rr * Math.cos(a))} ${f1(cy + rr * Math.sin(a))}`; };
    const paths = [C.bad, C.warn, C.good].map((c, i) => ({ ...P(`M${pt(r, i * 33.34 + (i ? 0.6 : 0))}A${r} ${r} 0 0 1 ${pt(r, Math.min(100, (i + 1) * 33.34) - (i < 2 ? 0.6 : 0))}`, 0, c, w, "", 0.85), cap: "butt" }));
    if (at !== null) paths.push(P(`M${pt(r - w * 1.7, at)}L${pt(r + w * 0.7, at)}`, 0, C.text, 3));
    return { w: 296, h: 145, paths, aria, fit: "xMidYMid meet" };
  }

  STM.draw = { C, f1, clamp, zone, P, box, hl, vl, poly, show, gauge };
})();
