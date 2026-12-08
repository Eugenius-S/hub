// The hub's page measured in a phone's WebView (spec d3121706 §16-6): added by the stand (fakehub.py, while
// <dir>/perf exists) at the end of the page's own document, the same script for WKWebView and Android WebView. It runs
// what a person does — open the hub, open a long feed, scroll it, switch sessions, type — and records frames (from
// requestAnimationFrame), long tasks (where the engine reports them), and the time each step takes to settle; then posts
// everything to /__perf/result and writes "perf done" on the page for the UI test.
(() => {
  const T0 = performance.now();
  // a variant of the page to compare (the stand names it in the script's address, ?v=…): "cv" — the feed's rows
  // skip their layout and paint while off screen (content-visibility); nothing of the core changes
  const variant = new URL(document.currentScript.src).searchParams.get("v") || "";
  if (variant === "cv") {
    const s = document.createElement("style");
    s.textContent = ".feed > * { content-visibility: auto; contain-intrinsic-size: auto 160px; }";
    document.head.append(s);
  }
  const out = { variant, ua: navigator.userAgent, screen: [innerWidth, innerHeight, devicePixelRatio], steps: {}, longtasks: [] };
  try {
    new PerformanceObserver((l) => { for (const e of l.getEntries()) out.longtasks.push([Math.round(e.startTime), Math.round(e.duration)]); })
      .observe({ type: "longtask", buffered: true });
    out.longtaskApi = true;
  } catch { out.longtaskApi = false; }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  const pct = (a, p) => (a.length ? a.slice().sort((x, y) => x - y)[Math.min(a.length - 1, Math.floor(a.length * p))] : 0);
  const sum = (gaps) => ({ frames: gaps.length, p50: Math.round(pct(gaps, 0.5)), p95: Math.round(pct(gaps, 0.95)),
    max: Math.round(Math.max(0, ...gaps)), over33: gaps.filter((g) => g > 33.4).length, over50: gaps.filter((g) => g > 50).length });

  // the page settled: no change under #main for `quiet` ms (at most `max`)
  async function settled(quiet = 200, max = 15000) {
    const t = performance.now();
    let last = performance.now();
    const mo = new MutationObserver(() => { last = performance.now(); });
    mo.observe(document.getElementById("main") || document.body, { subtree: true, childList: true, characterData: true });
    while (performance.now() - last < quiet && performance.now() - t < max) await sleep(25);
    mo.disconnect();
    return Math.round(last - t);
  }

  // frames while `step` runs every frame for `n` frames
  async function frames(n, step) {
    const gaps = [];
    let prev = await frame();
    for (let i = 0; i < n; i++) {
      step?.(i);
      const now = await frame();
      gaps.push(now - prev);
      prev = now;
    }
    return sum(gaps);
  }

  const scroller = () => [...document.querySelectorAll("#main *")].filter((e) => e.scrollHeight > e.clientHeight + 50 &&
    /(auto|scroll)/.test(getComputedStyle(e).overflowY)).sort((a, b) => b.scrollHeight - a.scrollHeight)[0];

  async function run() {
    const nav = performance.getEntriesByType("navigation")[0];
    const paint = Object.fromEntries(performance.getEntriesByType("paint").map((p) => [p.name, Math.round(p.startTime)]));
    out.steps.open = { responseEnd: Math.round(nav?.responseEnd || 0), domContentLoaded: Math.round(nav?.domContentLoadedEventEnd || 0),
      load: Math.round(nav?.loadEventEnd || 0), ...paint, scriptAt: Math.round(T0) };
    const t = performance.now();
    while (!document.querySelector("#list li") && performance.now() - t < 20000) await sleep(25);
    out.steps.open.listAt = Math.round(performance.now());
    await settled(300);
    out.steps.open.settledAt = Math.round(performance.now());
    out.steps.idle = await frames(60);

    // the long feed
    let t1 = performance.now();
    location.hash = "#/s/long";
    await settled(300, 30000);
    const feed = scroller();
    out.steps.longFeed = { ms: Math.round(performance.now() - t1), nodes: document.querySelectorAll("#main *").length,
      height: feed?.scrollHeight || 0 };
    if (feed) {
      feed.scrollTop = feed.scrollHeight;
      await settled(200);
      out.steps.scrollUp = await frames(240, () => { feed.scrollTop -= 60; });
      out.steps.scrollUp.reached = feed.scrollTop;
      out.steps.scrollDown = await frames(120, () => { feed.scrollTop += 120; });
      out.steps.longFeed.nodesAfterScroll = document.querySelectorAll("#main *").length;
    }

    // switching sessions
    const switches = [];
    for (const n of ["maps-01", "maps-02", "long", "maps-03", "maps-04", "long", "maps-05", "maps-06", "long", "maps-07"]) {
      t1 = performance.now();
      location.hash = `#/s/${n}`;
      await settled(150);
      switches.push(Math.round(performance.now() - t1 - 150));
    }
    out.steps.switch = { each: switches, p50: pct(switches, 0.5), max: Math.max(...switches) };

    // typing into the composer of the long feed
    location.hash = "#/s/long";
    await settled(200);
    const ta = [...document.querySelectorAll("#main textarea")].find((e) => e.offsetParent);
    if (ta) {
      ta.focus();
      const word = "measure the frames while typing ";
      out.steps.typing = await frames(120, (i) => {
        ta.value += word[i % word.length];
        ta.dispatchEvent(new InputEvent("input", { bubbles: true, data: word[i % word.length], inputType: "insertText" }));
      });
      ta.value = "";
      ta.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "deleteContentBackward" }));
      ta.blur();
    } else {
      out.steps.typing = { missing: true };
    }
    out.heap = performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1048576) : null;
    out.domNodes = document.getElementsByTagName("*").length;
    out.total = Math.round(performance.now());
    await fetch("/__perf/result", { method: "POST", body: JSON.stringify(out) });
    const done = document.createElement("div");
    done.textContent = "perf done";
    done.style.cssText = "position:fixed;left:0;bottom:0;z-index:99999;background:#fff;color:#000;font:12px sans-serif";
    document.body.append(done);
  }
  addEventListener("load", () => setTimeout(() => run().catch((e) => fetch("/__perf/result",
    { method: "POST", body: JSON.stringify({ ...out, error: String(e?.stack || e) }) })), 0));
})();
