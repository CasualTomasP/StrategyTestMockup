/* Help clouds: one tooltip layer for every screen.
   Hover (when Hints is on, see Setup) or Ctrl held (always) shows the hint of the element under the pointer.
   Text source: data-tip, else title (moved into data-tip so the native tooltip never doubles), else the HINTS table below.
   One delegated listener per event type on document; mouseover only fires when the pointer enters a new element. */
(function () {
  "use strict";
  const KEY = "stm.hints";
  const own = (el) => [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.data).join("").trim() || el.textContent.trim().replace(/ [▲▼]$/, "");   // sorted headers

  /* [selector, text | {own text: text}] - first match walking up from the pointer wins; data-tip/title beat this table.
     Not covered on purpose: dynamic cells (KPI values, saved-market rows, table cells). */
  const COST = [
    ["#rprof", "Risk profile: sizing, limits, costs, and Shares or CFD."],
    ["#intrabar", "Decide on the forming bar, sub-bar by sub-bar, as a live bot does."],
    ["#dmode", "per_second: one decision per second. fast: one per price change."],
  ];
  const HINTS = {
    all: [
      [".tab", { Strategy: "Write, validate and export strategies.", Market: "Build the markets your strategies trade on.",
        Risk: "Rules that size, shrink or block trades, with drawings of what they do.",
        Backtest: "Run a strategy on a market and read profit, drawdown and trades.", Robustness: "Stress-test a strategy to see if the edge is real or luck.",
        Runs: "Compare, export or delete saved backtest runs.",
        Setup: "Download market data, manage saved markets and connect Claude." }],
      ["#hints-pill", "Hints on: help clouds show on hover. Hints off: hold Ctrl over anything to see its hint."],
    ],
    strategy: [
      ["#new", "Create a new strategy from a template."], ["#search", "Filter the lists by name."], ["#history", "Earlier saved versions: view or restore."],
      ["#mine", "Your strategies. Select one to edit; Delete removes it."],
      ["#library", "Built-in strategies. Read-only; use Save as to make an editable copy."],
      ["#save", "Save your changes as a new version. Changes are also saved by themselves after a short pause."],
      ["#saveas", "Copy this strategy under a new name so you can edit it."],
      ["#validate", "Check parameters, constraints, warm-up and code without running a backtest."],
      ["#probe", "Re-run on shortened data to catch code that peeks at future bars."],
      [".editor-tab", "Switch between the strategy's files."],
      ["#code-in", "Larger code. Ctrl and the mouse wheel work too."], ["#code-out", "Smaller code. Ctrl and the mouse wheel work too."],
      ["#freeze", "Pin the exported parameters to a saved preset or the current values."],
      ["#inclrisk", "Add the risk profile and sizing rules to the export."],
      ["#inclrep", "Add the latest robustness report to the export."], ["#incllog", "Add the trade log of the latest run."],
      ["#export", "Build the file with the options above."],
    ],
    market: [
      ["#seg-asset .zbtn", { Stocks: "Pick the asset class: US stocks.", Forex: "Pick the asset class: currency pairs." }],
      ["#seg-src .zbtn", { Real: "Use downloaded real prices.", Synthetic: "Generate artificial prices with chosen market behaviour." }],
      ["#len", "How much history to use. Longer gives more regimes and slower runs. Synthetic markets have ticks and quotes for the last 5 days only, earlier days run on bars."],
      ["#bars-line", "On: 5 minute bars of your ticker list. Off: daily bars of every downloaded stock."],
      ["#day", "Last session of the replay window. Only days with tick data are listed."],
      ["#day-retry", "Try loading the days again."],
      ["#preset", "Scenario that shapes the artificial market, such as calm, bull or crash-prone."],
      ["#syms", "How many symbols to generate. More is slower but a better test."],
      ["#rnd-shocks", "Add sudden, unexpected events on top of the scenario. Pick which ones below."],
      ["#sh-gap", "The whole market opens far from the last close, mostly lower. About once in 3 years. Stops fill at the worse price."],
      ["#sh-news", "One stock jumps overnight on news. About once in 2 years per stock."],
      ["#sh-halt", "Trading in one stock stops for hours or a day, then reopens at a new price. No order fills meanwhile."],
      ["#sh-thin", "In crashes and wild markets volume dries up, so spreads and slippage get wider."],
      ["#sh-corr", "In a crash all stocks fall together, so holding many of them protects less."],
      ["#gen", "Create the market with these settings."], ["#seed", "The same seed and settings build the same market."], ["#seed-new", "New random seed."],
      ["#sym", "Symbol shown in the chart."],
      ["#export", "Save the displayed prices as a CSV file."],
      ["[data-hours]", { All: "Show all loaded ticks.", "3H": "Show the last 3 hours of ticks.", "1H": "Show the last hour of ticks.",
        "15m": "Show the last 15 minutes of ticks.", "5m": "Show the last 5 minutes of ticks." }],
      ["[data-days]", { "1M": "Show the last month.", "3M": "Show the last 3 months.", "6M": "Show the last 6 months.", "1Y": "Show the last year.",
        "5Y": "Show the last 5 years.", All: "Show all data.", "1D": "Show the last day of ticks." }],
      ["#zoom-out", "Zoom out."], ["#zoom-in", "Zoom in."],
      ["#ind-btn", "Choose indicators and their settings."], ["#ind-on", "On / Off: show the chosen indicators on the chart."],
      ["[data-add]", "Add the same average with another length."], ["[data-del]", "Remove this length."],
      ["#zoom-info", "The candle size follows the zoom. Scroll to zoom, drag to move, double-click for everything. Hold Ctrl over a candle for its details."],
      [".yaxis", "Drag up to stretch the prices, down to squash them. Double-click to fit."],
      ["#strip, #strip-lbl", "Colour bar showing the market regime over time."],
      ["th", { Check: "A realism measure of the generated market.", Value: "What this market shows.", Target: "The range seen in real markets.",
        Status: "Whether the value is inside the real-market range.", Regime: "Calculated from the prices: bull, range, bear or crash.",
        Share: "Share of time spent in this regime.", Episodes: "How many separate stretches of this regime.", "Mean length": "Average length of one stretch." }],
    ],
    backtest: [
      ["#mkt", "Market to run on."], ["#strat", "Strategy to run."], ["#pre", "Saved set of parameter values."],
      ["#save-preset", "Save the current values as a named preset."],
      ...COST,
      ["#live", "Re-run automatically when you change a setting."], ["#run", "Run the backtest."], ["#from", "First day to test. Empty: the market's first day."], ["#to", "Last day to test. Empty: the market's last day."],
      ["#cancel-run", "Stop the running backtest."], ["#to-robust", "Run robustness tests on the saved run shown here."],
      ["#pin", "Keep this result as a ghost line to compare the next run."],
      ["#reset", "Undo changed parameters."],
      ["#tv-in", "Zoom in. You can also scroll on the chart and drag it."], ["#tv-out", "Zoom out."], ["#tv-reset", "Show the whole trade again."],
      ["#tv-prev", "Previous trade in the list. Left arrow key."], ["#tv-next", "Next trade in the list. Right arrow key."], ["#tv-back", "Show the equity chart again. Escape key."],
      ["#chat-send", "Saves this trade with the run and copies a short text. Paste it into Claude; it reads the rest over MCP."],
      ["#riskstrip > span", { Calmar: "CAGR divided by max drawdown.", Ulcer: "How deep and how long drawdowns last. Lower is calmer.",
        "CVaR 95 %": "Average loss in the worst 5 % of days.", "Longest DD": "Longest time spent below a previous peak.",
        "Max losing streak": "Most losing trades in a row.", "Risk of ruin": "Chance of hitting the drawdown that stops trading, estimated from the daily results.",
        "Avg / max heat": "Share of equity at risk across open trades.", "Time in market": "Share of time with an open position." }],
      [".legend > span", { Strategy: "Your equity.", Chart: "Holding the market from the start (buy and hold).", Pinned: "Your pinned earlier run." }],
      ["th", { Entry: "Date the trade opened.", "Entry day": "Weekday the trade opened, and the hour on intraday bars.", Side: "Long: bought first, earns when the price rises. Short: sold first, earns when it falls.", "Calculated regime": "What the price was doing at entry, calculated from the prices: bull, range, bear or crash.", Symbol: "Symbol traded.", R: "Result in units of the initial risk. 2 R means twice what you risked.",
        "P&L": "Profit or loss in money.", "MAE R": "Worst loss during the trade, in R.", "MFE R": "Best open profit during the trade, in R.",
        "Exit reason": "Why the trade closed: stop, trail, signal, time." }],
    ],
    robustness: [
      ["#rs", "Strategy to test."], ["#univ", "How many generated markets each test uses. More is slower and steadier."],
      ["#rp", "Market scenario for the tests, or all presets."], ...COST,
      ["#t_multiverse, [data-key=multiverse]", "Run on many different generated markets. Edge should survive most of them."],
      ["#t_null, [data-key=null]", "Run on random markets with no pattern. A good strategy should fail there."],
      ["#t_lookahead, [data-key=lookahead]", "Check the code does not use future data."], ["#t_sweep, [data-key=sweep]", "Vary parameters around yours. Results should stay similar."],
      ["#t_pbo, [data-key=pbo]", "Chance that the best parameter setting only looks best by luck."],
      ["#t_walkforward, [data-key=walkforward]", "Tune on one period, test on the next, repeatedly."], ["#t_montecarlo, [data-key=montecarlo]", "Reshuffle the trades to see the range of possible outcomes."],
      ["#t_costs, [data-key=costs]", "Raise costs to see when the edge disappears."], ["#t_stats, [data-key=stats]", "Sharpe corrected for how many things you tried."],
      ["#t_benchmark, [data-key=benchmark]", "Did it earn more than the same money held in the index?"],
      ["#t_risk_sweep, [data-key=risk_sweep]", "Vary risk settings to see how sensitive results are."], ["#t_adversarial, [data-key=adversarial]", "Search for the worst realistic market for this strategy."],
      ["#run", "Run the tests with a green dot."], ["#setup", "What is tested: defaults, a preset or a saved run's exact setup."], ["#cancel", "Stop the tests. No verdict is saved."], ["#vault-info", "Last step: judge one finished strategy on generated markets nobody has seen."],
      ["#vault-edit", "Change markets, symbols or years. New secret seeds are drawn; the opened count stays."],
      ["#vault", "One-shot final test. Each attempt is counted, so use it last."], ["#attempts", "Things tried so far: on this strategy, and on this data by any strategy."],
      ["[data-key=scenarios]", "The strategy run on every market scenario: calm, bull, crash and others."],
      ["#setup-view", "Show the parameters that are tested."], ["#batch-btn", "Early step: compare many strategies or settings on one market to find a candidate. Started from the command line."],
      ["#bt-sel", "Batch to show, newest first."], ["#bt-line", "Development: data used for tuning. Holdout: later data kept back for one honest check."],
      ["#mv-card", "One dot per generated market, by yearly result. The typical market decides, not the best one."],
      ["#adv-card .section-title", "The most harmful markets the search found that are still realistic."],
      ["#vault-card .section-title", "Result on the locked markets that were never used for tuning."],
      ["#score .Pass, #score .Watch, #score .Fail", { Pass: "The test found no problem.", Watch: "Borderline. Look at the result before you trust it.", Fail: "The test found a real weakness." }],
      ["#score .k", "The test could not run. The result says why."],
      ["#rb-meta", "Saved result: its id, date and how many backtests it took."], ["#reason", "The main reason for the verdict."], ["#tested", "The strategy version and setup this verdict belongs to."],
      ["#prog, #prog-msg", "Tests are running. You can leave this screen."],
      ["#counts", "Number of tests passed, on watch and failed."], ["#verdict", "Pass, Watch or Fail overall."],
      ["th", { Strategy: "Strategy tested in this row.", Parameters: "Parameter values that differ from the defaults.", Trades: "Closed trades in the development period.",
        "Dev CAGR": "Yearly growth in the development period, the data used for tuning.", "Dev max DD": "Largest fall from a peak in the development period.",
        "Holdout CAGR": "Yearly growth on the data kept back from tuning. This is the honest number.", "Holdout max DD": "Largest fall from a peak on the data kept back.",
        Test: "A robustness test.", Result: "What the test measured.", Status: "Pass / Watch / Fail rating.",
        Market: "A generated market where the strategy did worst.", CAGR: "Yearly growth in that market.", "Max DD": "Largest fall from a peak in that market." }],
    ],
    runs: [
      ["#q", "Filter runs by strategy, market or note."], ["#export-log", "Download the trade log of the selected runs as CSV."],
      ["#export-run", "Export the selected run with its settings."], ["#open", "Open the full report of the selected run."],
      ["#delete", "Delete the selected runs. Asks first."], ["#compare", "Compare the selected runs side by side. Select 2 or more."],
      ["[data-sel]", "Select this run."],
      ["th", { Select: "Select runs to compare, export or delete.", Run: "Run id.", Strategy: "Strategy and version tested.", Market: "Market it ran on.",
        CAGR: "Compound yearly growth rate.", "Max DD": "Largest fall from a peak to a low.", Sharpe: "Return per unit of volatility.",
        Trades: "Number of closed trades.", Verdict: "Robustness verdict, if tested.", Export: "Download this run's files.",
        Length: "Trading days (d) or years (y) the run covers.", "Net return": "Profit after costs over the whole run." }],
      ["#to-backtest", "Load this run's setup on the Backtest screen."],
    ],
    setup: [
      ["#setup-tab .zbtn", { Database: "Download real bar and tick data.", MCP: "Connect Claude Desktop and choose what it may do." }],
      ["#copy-cfg", "Copy the config to paste into Claude Desktop's settings file."],
      ["#restart, #restart2", "Restart the MCP server so Claude Desktop picks up changes."],
      ["#read-only", "Hide the tools that edit code or settings; Claude can only read and run."],
      ["#tools .chip", "Allow or block this tool for Claude. Applies after a restart."],
      ["#activity", "The latest actions Claude took through MCP."],
      ["#st-tf .zbtn", { Bars: "Daily and minute prices. Enough for most strategies.", Ticks: "Every single trade of a day. Needed only for real markets of 1 to 5 days, used by intraday strategies." }],
      ["#fx-tf .zbtn", { Minutes: "Minute prices by year. Enough for most strategies.", Ticks: "Every bid and ask change by month. Gives real spreads and is used by intraday strategies." }],
      ["#stock-new", "Type tickers, for example AMD, INTC, then Enter. Each one is checked at Alpaca and saved to your list."],
      ["#stocks-list .tk", "Green: downloaded. Amber: newer days are missing. Dashed: not downloaded yet. × removes it from the list."],
      ["#fill-line", "On: adds random US stocks to your ticker list, so 5 min and 1 to 5 day markets are not only stocks you picked. Off: removes them; your own tickers and all downloaded data stay. Turn it off and on for a new draw. New tickers still need a download, also for tick days."],
      ["#fill-n", "How many stocks the list has in total, your own included. The highest value is every listed stock the app knows. More stocks means a bigger download."],
      ["#st-min", "How far back the minute bars of your tickers go. Needed for 5 min markets. Daily bars always start in 2016."],
      ["#st-go", "Download what is missing or picked."], ["#st-cancel, #fx-cancel", "Stop. Finished files are kept."],
      ["#fx-older", "Show 5 more years back."], ["#fx-newer", "Show only the years since 2020 again."],
      ["#fx-go", "Download the picked cells and import them."], ["#fx-quality", "Gaps, duplicates and price checks of everything imported."],
      ["#fx-year", "Year shown in the grid."], ["#tick-older", "Show 10 more weeks back."],
      ["#fx-grid .sw", "On: this pair goes into the real forex markets you build in Market. Off: Market leaves it out. Downloaded data stays either way."],
      ["#fx-card", "What was imported for this cell. Spread by hour: the pair's typical spread measured from your tick months. It corrects the minute prices; what a trade pays is set in Risk."],
      ["#fx-ccy .zbtn", "Pairs of this currency. A blue dot: it has picked pairs that are not in view."],
      ["#saved .saved-row", "A saved market. Double-click opens it in Market, right-click shows more."],
      ["#mk-open", "Show the selected market in Market."], ["#mk-del", "Delete the selected markets. Asks first."],
      ["#data-info", "What is downloaded and what is missing."],
    ],
    risk: [
      ["#instr .zbtn", { Shares: "This profile trades stocks as shares.", "Shares CFD": "This profile trades stocks as CFDs: leverage, overnight financing and CFD costs.", Forex: "What forex markets use. They always do, so this only changes the view." }],
      ["#mine", "Your risk profiles."], ["#new", "Start a new profile from defaults."], ["#dup", "Copy the selected profile."], ["#del", "Delete the selected profile. Normal, the default, cannot be deleted."], ["#save", "Save as a new version."],
      ["#reset", "Undo edits and return to the saved profile."],
      ["[data-draw]", { Trade: "One sample trade: entry, stop, target and size.", "Open trades": "How many trades fit at once under your limits.",
        "Losing streak": "How equity falls when every trade loses.", Costs: "What one round trip costs." }],
    ],
  };

  HINTS.all.push(["#jobs-pill", "Running jobs. Click to see progress or cancel."], ["summary", "Click to collapse or expand this group."]);

  const screen = (document.getElementById("frame") || document.body).dataset.screen;
  const tables = [HINTS.all, HINTS[screen] || []];
  const cloud = document.createElement("div");
  cloud.className = "tipcloud"; cloud.id = "tipcloud"; cloud.setAttribute("role", "tooltip");
  document.body.appendChild(cloud);
  const pill = document.getElementById("hints-pill");
  let on = localStorage.getItem(KEY) !== "0", ctrl = false, cur = null, shown = null, byHover = false, timer = 0;
  let held = false;                            // a mouse button is down: a slider or list is in use, no hints

  function setOn(v) {
    on = v; localStorage.setItem(KEY, v ? "1" : "0");
    if (pill) { pill.classList.toggle("on", v); pill.setAttribute("aria-pressed", String(v)); }
  }

  /* the nearest element (itself, its ancestors, a label's control) with a hint: {el, text} */
  function find(t) {
    if (!(t instanceof Element) || t.closest(".chart-tip, #tipcloud")) return null;
    for (let a = t; a && a !== document.body; a = a.parentElement) {
      if (a.dataset.tip) return { el: a, text: a.dataset.tip };
      for (const n of a.control ? [a, a.control] : [a]) {
        for (const tbl of tables) for (const [sel, txt] of tbl) {
          if (!n.matches(sel)) continue;
          const s = typeof txt === "string" ? txt : txt[own(n)];
          if (s) return { el: a, text: s };
        }
      }
    }
    return null;
  }

  function hide() {
    clearTimeout(timer);
    if (shown) shown.removeAttribute("aria-describedby");
    shown = null; byHover = false;
    cloud.classList.remove("show");
  }

  function show(h, hover) {
    clearTimeout(timer);
    if (held) return;
    if (shown && shown !== h.el) shown.removeAttribute("aria-describedby");
    shown = h.el; byHover = hover;
    cloud.textContent = h.text;
    h.el.setAttribute("aria-describedby", "tipcloud");
    const r = h.el.getBoundingClientRect(), c = cloud.getBoundingClientRect(), W = innerWidth, H = innerHeight;
    let top = r.bottom + 6;
    if (top + c.height > H - 8) top = Math.max(8, r.top - 6 - c.height);        // flip above
    cloud.style.left = Math.max(8, Math.min(r.left, W - c.width - 8)) + "px";
    cloud.style.top = top + "px";
    cloud.classList.add("show");
  }

  /* hover / focus entry point: Ctrl shows at once, hints-on waits 400 ms */
  function enter(t, focus) {
    const h = find(t);
    if (h && shown === h.el) return;
    hide();
    if (!h) return;
    if (ctrl || focus) { if (on || ctrl) show(h, false); }
    else if (on) timer = setTimeout(() => show(h, true), 400);
  }

  /* title -> data-tip, so the native tooltip never doubles the cloud (an emptied title clears the tip) */
  function untitle(el) {
    const t = el.getAttribute("title");
    if (t === null) return;
    el.removeAttribute("title");
    if (t) el.dataset.tip = t; else delete el.dataset.tip;
  }
  const sweep = (root) => { if (root.nodeType === 1) { untitle(root); root.querySelectorAll("[title]").forEach(untitle); } };

  document.addEventListener("pointerdown", () => { held = true; hide(); }, true);
  ["pointerup", "pointercancel"].forEach((n) => document.addEventListener(n, () => { held = false; }, true));
  document.addEventListener("input", hide, true);                      // changed by keyboard or wheel
  document.addEventListener("mouseover", (e) => { held = e.buttons > 0; cur = e.target; enter(cur, false); });      // an open list can swallow pointerup
  document.addEventListener("mouseout", (e) => { if (!e.relatedTarget) { cur = null; hide(); } });
  document.addEventListener("focusin", (e) => enter(e.target, true));
  document.addEventListener("focusout", hide);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Control" && !ctrl) { ctrl = true; if (cur) { const h = find(cur); if (h && !shown) show(h, false); } }
    else if (e.key === "Escape") hide();
  });
  document.addEventListener("keyup", (e) => { if (e.key === "Control") { ctrl = false; if (!(on && byHover)) hide(); } });
  addEventListener("blur", () => { ctrl = false; hide(); });
  document.addEventListener("scroll", hide, true);
  document.addEventListener("click", (e) => {
    if (pill && pill.contains(e.target)) setOn(!on);
    hide();                                    // a click usually re-renders the target
  });

  new MutationObserver((recs) => {
    for (const r of recs) { if (r.type === "attributes") untitle(r.target); else r.addedNodes.forEach(sweep); }
  }).observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ["title"] });
  sweep(document.body);
  setOn(on);
})();
