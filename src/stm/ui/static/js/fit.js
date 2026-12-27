/* Scale the 1280x720 design to the window; the stage (#frame) grows by whatever aspect the window adds. */
(function () {
  "use strict";
  function fit() {
    const bar = document.documentElement.classList.contains("app-window") ? 32 : 0;     // the title bar is outside the frame
    const w = window.innerWidth, h = window.innerHeight - bar;
    const s = Math.min(3, Math.max(0.5, Math.min(w / 1280, h / 720)));
    const st = document.documentElement.style;
    st.setProperty("--s", s);
    st.setProperty("--frame-w", Math.max(1280, Math.ceil(w / s)) + "px");
    st.setProperty("--frame-h", Math.max(720, Math.ceil(h / s)) + "px");
    window.STM = window.STM || {};
    window.STM.scale = s;
    window.STM.bar = bar;
  }
  fit();
  window.addEventListener("resize", fit);
})();
