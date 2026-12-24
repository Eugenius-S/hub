// The plate of voice control: a sign (the wave, "stop"), a short line, "?" and a cross; the hub's own pointer and the light
// on its target. It lies over the page and moves nothing there (spot.js finds it a place). One root in the browser's top
// layer, clicks pass through it everywhere but the plate; while a modal window is open the root lives inside it: everything
// outside a modal window takes no presses.
import { icon } from "/static/js/dom.js";
import { lay, spot } from "./spot.js";
import { parts } from "./words.js";

const SVG = "http://www.w3.org/2000/svg";
const SETTLE = 160;                  // ms after the last change of the page before the plate looks for its place again
const HINTED = "hub.dive.hinted";    // the examples were shown at the first start; later they are behind "?"
const calm = matchMedia("(prefers-reduced-motion: reduce)");

function drawing(cls, box, marks) {
  const s = document.createElementNS(SVG, "svg");
  s.setAttribute("viewBox", box); s.setAttribute("class", cls); s.setAttribute("aria-hidden", "true");
  for (const [tag, at] of marks) {
    const n = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(at)) n.setAttribute(k, v);
    s.append(n);
  }
  return s;
}
const arrow = () => drawing("dive-pointer", "0 0 24 26", [["path", { d: "M3 2.5l18 10.5c.9.5.7 1.7-.3 1.9l-7 1.5-3.2 6.5c-.5.9-1.8.8-2-.3z" }]]);
const mute = () => drawing("dive-mic", "0 0 20 20", [["rect", { x: 7, y: 2, width: 6, height: 10.5, rx: 3, class: "fill" }],
  ["path", { d: "M4 9.5a6 6 0 0 0 12 0M10 15.5V18M3 3l14 14" }]]);

// doc — another window's document (the small window over other programs): the plate alone, as large as that window
export function createCloud({ el, t, onStop, onClose, onName, doc = null }) {
  const root = el("div", "dive"), cloud = el("div", "dive-cloud"), line = el("div", "dive-line");
  const pointer = arrow(), light = el("div", "dive-light");
  const sign = el("button", "dive-sign"), first = el("span", "dive-first"), more = el("small", "dive-more");
  const help = el("button", "dive-help", "?"), close = el("button", "dive-off"), hint = el("p", "dive-hint", t("web.dive.hint"));
  if (!doc) root.popover = "manual";
  root.setAttribute("role", "region");
  root.setAttribute("aria-label", t("web.dive.strip"));
  line.setAttribute("role", "status");
  sign.type = help.type = close.type = "button";
  close.append(icon("close"));
  for (const [b, name] of [[help, t("web.dive.help")], [close, t("web.dive.close")]]) { b.title = name; b.setAttribute("aria-label", name); }
  hint.hidden = true;
  line.append(first, more);
  cloud.append(sign, line, ...(doc ? [] : [help]), close, ...(doc ? [] : [hint]));
  root.append(light, pointer, cloud);

  let view = null, pressed = false, fade = 0, over = false, last = "", at = null, page = "", settling = 0, frame = 0;
  const acting = () => !!view?.act;

  // what a press means is decided when it begins: the finger went down on a stop, the action ended under it — still a stop
  cloud.addEventListener("pointerdown", (e) => {
    pressed = acting() && !e.target.closest(".dive-off");
    if (pressed) { e.preventDefault(); onStop(); }
  });
  cloud.addEventListener("click", (e) => {
    if (pressed) { pressed = false; return; }
    const on = (cls) => e.target.closest(cls);
    if (on(".dive-off")) return onClose();
    if (e.detail === 0 && acting()) return onStop();   // the keyboard: no pointerdown came before
    if (on(".dive-help")) return examples(hint.hidden);
    const name = on(".dive-name")?.dataset.name;
    if (name) return onName(name);
    if (on(".dive-press")) return view.press?.();
    if (on(".dive-line")) { line.toggleAttribute("data-open", !line.hasAttribute("data-open")); settle(); }   // a cut line unfolds whole until the next press
  });
  cloud.addEventListener("pointerenter", () => { over = true; });
  cloud.addEventListener("pointerleave", () => { over = false; settle(); });

  function examples(show) {
    hint.hidden = !show;
    help.setAttribute("aria-expanded", String(show));
    settle();
  }
  function put(node, text) {
    node.replaceChildren(...parts(text).map((p) => {
      if (typeof p === "string") return document.createTextNode(p);
      const b = el("button", "dive-name", p.name);
      b.type = "button"; b.dataset.name = p.name;
      return b;
    }));
    node.hidden = !text;
  }
  // an answer has been read: the plate says again that it listens
  function away() {
    clearTimeout(fade);
    if (over) { fade = setTimeout(away, 1000); return; }
    put(first, t("web.dive.listening")); put(more, "");
    last = "";   // the same answer once more is a new one
    settle();
  }

  const SIGNS = { wave: () => [0, 1, 2, 3].map(() => el("b")), dots: () => [0, 1, 2].map(() => el("i", "dive-dot")), stop: () => [el("i", "dive-stop")],
    ring: () => [el("i", "dive-stop"), el("i", "dive-ring")], mute: () => [mute()] };
  function draw(next) {
    const kind = next.mode === "off" ? "mute" : next.sign === "none" ? "dots" : next.sign;   // nothing to press, but it is at work
    if (sign.dataset.sign !== kind) { sign.dataset.sign = kind; sign.replaceChildren(...(SIGNS[kind] || SIGNS.wave)()); }
    sign.tabIndex = next.act ? 0 : -1;
    sign.setAttribute("aria-label", next.act ? t("web.dive.stop") : "");
    sign.toggleAttribute("aria-hidden", !next.act);
  }
  function show(next) {
    view = next;
    root.dataset.mode = next.mode;
    root.dataset.sign = next.sign;
    root.toggleAttribute("data-long", !!next.long);
    cloud.toggleAttribute("data-act", !!next.act);
    draw(next);
    const text = next.line || next.word, now = [text, next.more, !!next.press, next.label].join("\n");
    if (now !== last) {
      last = now; line.removeAttribute("data-open"); put(first, text); put(more, next.more);
      if (next.press) {   // the second line is a press, or it stands after that line
        const b = el("button", "dive-press", next.label || next.more);
        b.type = "button";
        b.toggleAttribute("data-apart", !!next.label && !!next.more);
        if (next.label) more.append(...(next.more ? [" ", b] : [b])); else more.replaceChildren(b);
        more.hidden = false;
      }
    }
    if (next.mode !== "listening" && !hint.hidden) examples(false);
    clearTimeout(fade);
    if (next.mode === "answer" && !next.stay) fade = setTimeout(away, next.long ? Math.min(60_000, Math.max(15_000, next.line.length * 150)) : Math.min(10_000, Math.max(5000, next.line.length * 90)));   // long — an answer to read, perhaps after a look at the page
    if (!next.act) aim(null);
    settle(0);
  }

  // the light on the target and the pointer over it; null — both gone. Resolves when the pointer has come
  function aim(target) {
    const r = target?.getBoundingClientRect();
    root.toggleAttribute("data-aim", !!r);
    if (!r) return Promise.resolve();
    Object.assign(light.style, { left: `${r.x}px`, top: `${r.y}px`, width: `${r.width}px`, height: `${r.height}px`,
      borderRadius: getComputedStyle(target).borderRadius });
    const from = sign.getBoundingClientRect(), to = `translate(${r.x + r.width * 0.55}px, ${r.y + r.height * 0.55}px)`;
    pointer.style.transform = to;
    if (calm.matches || !pointer.animate) return Promise.resolve();
    // a tab behind another window draws no frames: the animation would never end there
    const flight = pointer.animate([{ transform: `translate(${from.x + 8}px, ${from.y + 8}px)`, opacity: 0.4 }, { transform: to, opacity: 1 }],
      { duration: 280, easing: "cubic-bezier(.23,1,.32,1)" });
    return Promise.race([flight.finished.catch(() => {}), new Promise((r) => setTimeout(r, 400))]);
  }

  // into the window on top of the page, or back to the page; the top layer again after each move
  const top = () => [...document.querySelectorAll("dialog[open]")].filter((d) => d.matches(":modal")).at(-1);
  function place() {
    if (doc) { if (root.parentNode !== doc.body) doc.body.append(root); return; }
    const home = top() || document.body;
    if (root.parentNode !== home) home.append(root);
    if (root.showPopover && !root.matches(":popover-open")) root.showPopover();
    settle();
  }
  // the page has changed: a free place again, once it is still; under the mouse the plate does not move
  function settle(ms = SETTLE) {
    if (doc || (settling && ms)) return;   // a feed that never stops writing does not put it off for ever
    clearTimeout(settling);
    settling = setTimeout(() => {
      settling = 0;
      if (!root.isConnected || (over && at)) return;
      const next = spot({ ...lay(top()), size: { width: cloud.offsetWidth, height: cloud.offsetHeight }, was: page === location.hash ? at : null });   // another page: from the start
      if (page !== location.hash) {   // a page drawn in steps, or in a frame of its own whose changes are not seen from here
        page = location.hash;
        for (const later of [600, 1500, 3000]) setTimeout(moved, later);
      }
      if (at && Math.abs(at.x - next.x) < 1 && at.y === next.y) return;
      cloud.toggleAttribute("data-new", !at);   // the first place is taken at once, the next ones are moved to
      at = next;
      cloud.toggleAttribute("data-placed", true);
      cloud.style.transform = `translate(calc(${at.x}px - 50%), ${at.y}px)`;
    }, ms);
  }
  // the wave: four bars, each a little behind the voice
  const REACH = [0.55, 1, 0.75, 0.4];
  let loud = 0, heard = 0;
  function wave() {
    frame = requestAnimationFrame(wave);
    if (view?.sign !== "wave") return;
    heard = loud > heard ? loud : heard * 0.86 + loud * 0.14;
    root.toggleAttribute("data-hear", heard > 0.08);
    if (!calm.matches) [...sign.children].forEach((b, i) => b.style.setProperty("--v", (heard * REACH[i]).toFixed(2)));
  }

  const watch = new MutationObserver((all) => { if (all.some((m) => !root.contains(m.target))) place(); });
  const moved = () => settle();
  return {
    root, show, aim, place,
    // how loud it is now, as the ears measure it (the root mean square of the sound: a voice is some 0.02…0.2)
    level(rms) { loud = Math.min(1, Math.sqrt(Math.max(0, rms - 0.008) / 0.12)); },
    owns: (node) => cloud.contains(node),
    on() {
      place();
      if (doc) return;
      watch.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["open", "hidden"] });
      addEventListener("resize", moved);
      addEventListener("scrollend", moved, true);
      if (!frame) wave();
      let shown = false;
      try { shown = localStorage.getItem(HINTED) === "1"; localStorage.setItem(HINTED, "1"); } catch {}
      examples(!shown);
    },
    off() {
      watch.disconnect(); clearTimeout(fade); clearTimeout(settling); cancelAnimationFrame(frame); aim(null);
      removeEventListener("resize", moved); removeEventListener("scrollend", moved, true);
      root.remove(); cloud.removeAttribute("data-placed"); view = null; last = ""; at = null; over = false; frame = settling = loud = heard = 0;
    },
  };
}
