// The viewer of "Files": the pictures and videos of the list shown large over the page, one after another — ← → and
// the buttons, a swipe on a phone, Esc, a tap beside the picture and the system Back close it (the viewer has its own
// step in the browser's history); "i of N" under it; a file gone from the disk or a video the browser cannot play says
// so, with the way to open it in a tab.
//
// Taken from the "Media" plugin by Eugenius-S, https://github.com/Eugenius-S/hub-plugin-media at 989e2103
// (web/main.js, the viewer: openLb, closeLb, lbStep, drawLb; web/media.css, .mp-lb), adapted to this plugin's list.
//
// MIT License — Copyright (c) 2026 Eugenius-S
//
// Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
// documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
// rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
// persons to whom the Software is furnished to do so, subject to the following conditions:
//
// The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
// Software.
//
// THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
// WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
// COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
// OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

const SWIPE = 48;   // px a finger moves sideways for the next one
let lb = null;      // { seq, i, err, hub, back, hist }

function close(popped = false) {
  if (!lb) return;
  const { back, hist } = lb;
  lb = null;
  document.getElementById("flib-viewer")?.remove();
  if (hist && !popped && history.state?.flibViewer) history.back();
  back?.focus?.({ preventScroll: true });
}

function step(d) {
  if (!lb) return;
  const j = lb.i + d;
  if (j >= 0 && j < lb.seq.length) { lb.i = j; lb.err = null; draw(); }
}

function button(hub, cls, label, icon, act) {
  const b = hub.el("button", `flib-vbtn ${cls}`);
  b.type = "button";
  b.dataset.act = act;
  b.setAttribute("aria-label", label);
  b.title = label;
  b.append(hub.icon(icon));
  return b;
}

function message(hub, text, it) {
  const m = hub.el("div", "flib-vmsg");
  m.setAttribute("role", "alert");
  m.append(hub.el("b", null, text));
  const a = hub.el("a", "flib-vact", hub.t("web.library.open_tab"));
  a.href = it.url;
  a.target = "_blank";
  a.rel = "noopener";
  m.append(a);
  return m;
}

function media(hub, it) {
  if (lb.err === "video") {
    const odd = /\.(mov|mkv)$/i.test(it.name);   // the formats a browser often does not play
    return message(hub, hub.t(odd ? "web.library.video_format" : "web.library.video_noplay"), it);
  }
  if (lb.err === "img") return message(hub, hub.t("web.library.gone"), it);
  const m = hub.el(it.video ? "video" : "img", "flib-vmedia");
  m.src = it.url;
  if (it.video) { m.controls = true; m.autoplay = true; m.playsInline = true; if (it.poster) m.poster = it.poster; }
  else m.alt = it.name;
  m.addEventListener("error", () => { if (lb && lb.seq[lb.i] === it) { lb.err = it.video ? "video" : "img"; draw(); } }, { once: true });
  return m;
}

function draw() {
  if (!lb) return;
  const { hub, seq, i } = lb, it = seq[i];
  let box = document.getElementById("flib-viewer");
  if (!box) {
    box = hub.el("div", "flib-viewer");
    box.id = "flib-viewer";
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    document.body.append(box);
    box.addEventListener("click", (e) => {
      if (e.target === box) return close();   // a tap on the dimmed area closes, as Esc
      const a = e.target.closest("[data-act]")?.dataset.act;
      if (a === "close") close(); else if (a === "prev") step(-1); else if (a === "next") step(1);
    });
    let x0 = null;
    box.addEventListener("touchstart", (e) => { x0 = e.touches[0].clientX; }, { passive: true });
    box.addEventListener("touchend", (e) => {
      if (x0 != null) { const dx = e.changedTouches[0].clientX - x0; if (Math.abs(dx) > SWIPE) step(dx < 0 ? 1 : -1); }
      x0 = null;
    });
  }
  box.setAttribute("aria-label", it.name);
  const prev = button(hub, "flib-vprev", hub.t("web.library.prev"), "back", "prev");
  const next = button(hub, "flib-vnext", hub.t("web.library.next"), "back", "next");
  prev.disabled = i <= 0;
  next.disabled = i >= seq.length - 1;
  const tab = hub.el("a", "flib-vbtn flib-vtab");
  tab.href = it.url;
  tab.target = "_blank";
  tab.rel = "noopener";
  tab.setAttribute("aria-label", hub.t("web.library.open_tab"));
  tab.title = hub.t("web.library.open_tab");
  tab.append(hub.icon("open"));
  const bar = hub.el("div", "flib-vbar");
  bar.append(hub.el("span", "flib-vname", it.name), hub.el("span", "flib-vn", hub.t("web.library.of", { i: i + 1, n: seq.length })));
  box.replaceChildren(media(hub, it), button(hub, "flib-vx", hub.t("web.library.close_viewer"), "close", "close"), tab, prev, next, bar);
  if (!box.contains(document.activeElement)) box.querySelector(".flib-vx").focus({ preventScroll: true });
}

// seq: [{name, url, video, poster?}]; i — the one to show first
export function view(hub, seq, i) {
  const hist = !lb?.hist;
  lb = { hub, seq, i: Math.max(0, i), err: null, back: document.activeElement, hist: lb?.hist || false };
  if (hist) { try { history.pushState({ ...(history.state || {}), flibViewer: 1 }, ""); lb.hist = true; } catch { /* a sandboxed page */ } }
  draw();
}

addEventListener("keydown", (e) => {   // ahead of the page's own keys: Esc closes the viewer, not the panel or the turn
  if (!lb) return;
  const rtl = document.documentElement.dir === "rtl";
  if (e.key === "Escape") close();
  else if (e.key === "ArrowLeft") step(rtl ? 1 : -1);
  else if (e.key === "ArrowRight") step(rtl ? -1 : 1);
  else return;
  e.preventDefault();
  e.stopImmediatePropagation();
}, true);
addEventListener("popstate", () => { if (lb) close(true); });   // Back, a phone's too
