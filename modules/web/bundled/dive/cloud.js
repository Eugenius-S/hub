// The strip over the page: the cloud (microphone, a word, a sign) and the line next to it, the hub's own pointer and the
// light on its target. One root in the browser's top layer, clicks pass through it everywhere but the cloud and the line;
// while a modal window is open the root lives inside it: everything outside a modal window takes no presses.
import { parts } from "./words.js";

const SVG = "http://www.w3.org/2000/svg";
const AFTER = 1000;   // ms after an action when a press on the microphone does not turn it off: the late second press of a stop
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
const ARROW = "M3 2.5l18 10.5c.9.5.7 1.7-.3 1.9l-7 1.5-3.2 6.5c-.5.9-1.8.8-2-.3z";
const arrow = (cls) => drawing(cls, "0 0 24 26", [["path", { d: ARROW }]]);
const mic = () => drawing("dive-mic", "0 0 20 20", [["rect", { x: 7, y: 2, width: 6, height: 10.5, rx: 3, class: "fill" }],
  ["path", { d: "M4 9.5a6 6 0 0 0 12 0M10 15.5V18" }], ["path", { d: "M3 3l14 14", class: "slash" }]]);

// doc — another window's document (the small window over other programs): the cloud alone, no pointer over the page
export function createCloud({ el, t, onStop, onOff, onName, doc = null }) {
  const root = el("div", "dive"), cloud = el("div", "dive-cloud"), line = el("div", "dive-line");
  const pointer = arrow("dive-pointer"), light = el("div", "dive-light");
  const micBtn = el("button", "dive-off"), word = el("span", "dive-word"), sign = el("button", "dive-sign");
  const first = el("span", "dive-first"), more = el("small", "dive-more");
  if (!doc) root.popover = "manual";
  root.setAttribute("role", "region");
  root.setAttribute("aria-label", t("web.dive.strip"));
  line.setAttribute("role", "status");
  micBtn.type = sign.type = "button";
  micBtn.append(mic());
  for (const n of ["b1", "b2", "b3"]) cloud.append(el("i", n));
  cloud.append(micBtn, word, sign);
  line.append(first, more);
  root.append(light, pointer, cloud, line);

  let view = null, calmFrom = -Infinity, pressed = false, fade = 0, over = false, last = "";
  const acting = () => !!view?.act;

  // what a press means is decided when it begins: the finger went down on a stop, the action ended under it — still a stop
  cloud.addEventListener("pointerdown", (e) => {
    pressed = acting();
    if (pressed) { e.preventDefault(); onStop(); }
  });
  cloud.addEventListener("click", (e) => {
    if (pressed) { pressed = false; return; }
    if (e.detail === 0 && acting()) return onStop();   // the keyboard: no pointerdown came before
    if (e.target.closest(".dive-off") && !acting() && performance.now() - calmFrom > AFTER) onOff();
  });
  line.addEventListener("pointerdown", (e) => { if (acting()) { e.preventDefault(); onStop(); } });
  line.addEventListener("click", (e) => {
    const name = e.target.closest("button")?.dataset.name;
    if (name) return onName(name);
    if (e.target.closest(".dive-press")) return view.press?.();
    line.toggleAttribute("data-open", !line.hasAttribute("data-open"));   // a cut line unfolds whole until the next press
  });
  line.addEventListener("pointerenter", () => { over = true; });
  line.addEventListener("pointerleave", () => { over = false; });

  function put(node, text) {
    node.replaceChildren(...parts(text).map((p) => {
      if (typeof p === "string") return document.createTextNode(p);
      const b = el("button", "dive-name", p.name);
      b.type = "button"; b.dataset.name = p.name;
      return b;
    }));
    node.hidden = !text;
  }
  function away() {
    clearTimeout(fade);
    if (over) fade = setTimeout(away, 1000); else { put(first, ""); put(more, ""); }
  }

  function show(next) {
    if (acting() && !next.act) calmFrom = performance.now();
    view = next;
    root.dataset.mode = next.mode;
    root.dataset.sign = next.sign;
    root.toggleAttribute("data-hear", !!next.hear);
    cloud.toggleAttribute("data-act", !!next.act);
    word.textContent = next.word;
    sign.tabIndex = next.act ? 0 : -1;
    sign.setAttribute("aria-label", next.act ? t("web.dive.stop") : "");
    sign.toggleAttribute("aria-hidden", !next.act);
    if (sign.dataset.sign !== next.sign) {
      sign.dataset.sign = next.sign;
      sign.replaceChildren(...{ wave: [0, 1, 2, 3].map(() => el("b")), stop: [el("i", "dive-stop")], ring: [el("i", "dive-stop"), el("i", "dive-ring")],
        arrow: [arrow("dive-idle")] }[next.sign] || []);
    }
    micBtn.setAttribute("aria-label", next.act ? t("web.dive.stop") : t("web.dive.mic_off"));
    micBtn.title = next.act ? "" : t("web.dive.mic_off");
    const now = next.line + "\n" + next.more + "\n" + !!next.press;
    if (now !== last) {
      last = now; line.removeAttribute("data-open"); put(first, next.line); put(more, next.more);
      if (next.press) { const b = el("button", "dive-press", next.more); b.type = "button"; more.replaceChildren(b); }   // the second line is a press
    }
    clearTimeout(fade);
    if (next.mode === "answer" && !next.stay) fade = setTimeout(away, Math.min(10000, Math.max(5000, next.line.length * 90)));
    if (!next.act) aim(null);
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
  function place() {
    if (doc) { if (root.parentNode !== doc.body) doc.body.append(root); return; }
    const windows = [...document.querySelectorAll("dialog[open]")].filter((d) => d.matches(":modal"));
    const home = windows.at(-1) || document.body;
    if (root.parentNode !== home) home.append(root);
    if (root.showPopover && !root.matches(":popover-open")) root.showPopover();
  }
  const watch = new MutationObserver(place);

  return {
    root, show, aim, place,
    owns: (node) => cloud.contains(node) || line.contains(node),
    on() {
      place();
      if (doc) return;
      document.documentElement.classList.add("dive-on");
      watch.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["open"] });
    },
    off() {
      watch.disconnect(); clearTimeout(fade); aim(null);
      root.remove(); view = null; last = "";
      if (doc) return;
      document.documentElement.classList.remove("dive-on");
    },
  };
}
