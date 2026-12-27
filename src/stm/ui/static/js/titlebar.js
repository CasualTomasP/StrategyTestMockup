/* Own title bar of the app window (shell.html renders it; a browser never shows it). */
(function () {
  "use strict";
  const root = document.documentElement, bar = document.getElementById("titlebar");
  if (!bar || !root.classList.contains("app-window")) return;
  const call = (name, ...args) => {
    const api = window.pywebview && window.pywebview.api;
    return api && api[name] ? api[name](...args) : Promise.resolve();
  };
  const toggle = bar.querySelector('[data-win="toggle_maximize"]');

  async function sync() {
    const max = !!(await call("is_maximized"));
    root.classList.toggle("maximized", max);
    const text = max ? "Restore" : "Maximize";
    toggle.setAttribute("aria-label", text);
    toggle.title = text;
  }
  window.addEventListener("resize", sync);
  window.addEventListener("pywebviewready", sync);
  sync();

  bar.querySelectorAll("[data-win]").forEach((b) => b.addEventListener("click", () => call(b.dataset.win)));

  /* the drag starts only when the pointer moves, so a double click stays a double click */
  let down = null;
  bar.addEventListener("mousedown", (e) => {
    if (e.button !== 0 || e.target.closest("button")) return;
    e.preventDefault();
    if (e.target.dataset.ht) call("start_drag", Number(e.target.dataset.ht));       // edge or corner: size
    else down = { x: e.clientX, y: e.clientY };
  });
  window.addEventListener("mousemove", (e) => {
    if (!down || !(e.buttons & 1) || Math.hypot(e.clientX - down.x, e.clientY - down.y) < 4) return;
    down = null;
    call("start_drag", 2);
  });
  window.addEventListener("mouseup", () => { down = null; });
  bar.addEventListener("dblclick", (e) => { if (!e.target.closest("button") && !e.target.dataset.ht) call("toggle_maximize"); });

  /* a modal dialog makes the rest of the page inert: the bar moves into it and back */
  const place = () => {
    const open = document.querySelectorAll("dialog[open]");
    if (open.length) open[open.length - 1].appendChild(bar); else document.body.prepend(bar);
  };
  const showModal = HTMLDialogElement.prototype.showModal;
  HTMLDialogElement.prototype.showModal = function () {
    showModal.call(this);
    this.appendChild(bar);
    this.addEventListener("close", place, { once: true });
  };
})();
