// Everything on the page a person can press, by the words on it: tabs, buttons, switches, lists of choices, the items of the
// menus (closed ones too). No list of allowed buttons: what a press may not do is decided by what it does. While a press by
// voice is under way, the page's writes to the hub go through only if they are on the short list of the reversible ones
// below; any other — an answer to a card, deleting, stopping a session, an install, a right, a secret, a message — is not
// sent, and the person is told that the press is theirs. A new button of the page or of a plugin is covered from its first day.
import { menus } from "/static/js/menu.js";

const GUARD = 2500;   // ms after a press in which what it started may still write
// the writes a press by voice may cause: what the page tells about itself, and what is taken back by the same control
const HARMLESS = new Set(["/api/seen", "/api/hold", "/api/dive/start", "/api/dive/ask", "/api/dive/stop", "/api/send/receipt", "/api/session/model", "/api/session/effort"]);
const SETTINGS = new Set(["language", "timezone", "sidebar.roles"]);

export function mayWrite(path, body) {
  let b = {};
  try { b = JSON.parse(body || "{}") || {}; } catch { return false; }
  if (path === "/api/send") return b.spoken === "sent";   // the sending by voice (send.js) has its own rules, here and in the core
  return HARMLESS.has(path) || (path === "/api/settings/set" && SETTINGS.has(b.key));
}

// --- the guard: one at a time, over every way a page sends something
let until = 0, blocked = false, real = null;
const guarded = () => performance.now() < until;
function guard() {
  until = performance.now() + GUARD; blocked = false;
  if (real) return;
  real = { fetch: window.fetch, open: XMLHttpRequest.prototype.open, beacon: navigator.sendBeacon, win: window.open };
  const refuse = () => { blocked = true; };
  window.fetch = function (input, init = {}) {
    const method = String(init?.method || input?.method || "GET").toUpperCase(), url = new URL(input?.url || input, location.href);
    if (!guarded() || ["GET", "HEAD"].includes(method) || (url.origin === location.origin && typeof init?.body === "string" && mayWrite(url.pathname, init.body))) return real.fetch.apply(window, arguments);
    refuse();
    return Promise.resolve(new Response(JSON.stringify({ error: guard.words }), { status: 403, headers: { "Content-Type": "application/json" } }));
  };
  XMLHttpRequest.prototype.open = function (method) {
    if (guarded() && !["GET", "HEAD"].includes(String(method).toUpperCase())) { refuse(); throw new DOMException("not by voice", "NotAllowedError"); }
    return real.open.apply(this, arguments);
  };
  navigator.sendBeacon = function (url) { if (guarded()) { refuse(); return false; } return real.beacon.apply(navigator, arguments); };
  window.open = function () { if (guarded()) { refuse(); return null; } return real.win.apply(window, arguments); };
}
export const release = () => { until = 0; };   // the person's own hand: what it starts is theirs

// --- what there is to press
const PRESS = 'button, a[href], summary, select, input[type="checkbox"], input[type="radio"], [role="tab"], [role="switch"], [role="menuitem"], [role="radio"]';
// not by voice whatever it does: the voice's own plate, the list's rows (they are sessions), a card's answers, the field's
// send, a form's own button, a dialog's "yes" and the secrets
const NEVER = '.dive, #list, .ask-card, form.composer .send, #confirm-ok, .danger, .sec-dlg, [data-secret], [aria-hidden="true"], [inert]';
const THEIRS = ".ask-card, form.composer .send, #confirm-ok, .danger, .sec-dlg, [data-secret]";
const short = (s) => (s || "").replace(/\s+/g, " ").trim();
// the caption proper: the first words of the control, without the hint and the counter that stand after them
function first(node) {
  const walk = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) if (/\p{L}/u.test(n.data) && !n.parentElement.closest("option, .sr")) return short(n.data);
  return "";
}
const head = (s) => short(short(s).split(/[,:;(\u2014\u2013]/)[0]);
function namesOf(node) {
  const label = node.matches("input, select") ? node.closest("label") : null;
  const all = [first(label || node), node.matches("select") ? "" : head(node.getAttribute("aria-label")), head(node.title)];
  if (node.matches("input, select") && node.getAttribute("aria-label")) all.unshift(short(node.getAttribute("aria-label")));
  return [...new Set(all.filter((x) => x && x.length <= 60))];
}
const link = (a) => { const u = new URL(a.href, location.href); return !a.download && !a.target && u.origin === location.origin && u.pathname === location.pathname; };
function usable(node) {
  if (node.disabled || node.getAttribute("aria-disabled") === "true" || node.closest(NEVER) || node.matches(".live-nav")) return false;
  if (node.matches("a") && !link(node)) return false;
  if (node.type === "submit" && node.form && node.form.method !== "dialog") return false;
  return node.getClientRects().length > 0 || !!node.closest("#nav-extra") || (node.matches("input") && !!node.closest("label")?.getClientRects().length);
}
const isOn = (node) => (node.matches("input") ? node.checked : ["aria-checked", "aria-pressed", "aria-selected", "aria-expanded"].map((a) => node.getAttribute(a)).find((v) => v !== null) === "true" || (node.matches("summary") && node.parentElement.open));
const inView = (node) => { const r = node.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; };

// → [{ id, names, title, node, … }]; of several with one name (a "Copy" under every message) — the last one in sight
export function controls(root = document) {
  const by = new Map(), put = (names, more) => {
    if (!names.length) return;
    const key = names[0].toLowerCase(), was = by.get(key);
    if (was && !(more.node && inView(more.node))) return;
    by.set(key, { names, title: names[0], ...more });
  };
  const top = [...root.querySelectorAll("dialog[open]")].at(-1) || root;   // under an open dialog nothing is within reach
  for (const node of top.querySelectorAll(PRESS)) {
    if (!usable(node)) continue;
    const names = namesOf(node);
    if (!node.matches("select")) { put(names, { node }); continue; }
    for (const o of node.options.length <= 40 ? node.options : []) if (short(o.textContent)) put(names.slice(0, 1).map((n) => `${n} ${short(o.textContent)}`).concat(names.length ? [] : [short(o.textContent)]), { node, option: o.value });
  }
  if (top === root) for (const btn of root.querySelectorAll('.menu-btn[data-key][aria-expanded="false"]')) {
    if (!btn.getClientRects().length) continue;
    for (const it of menus.get(btn.dataset.key) || []) {
      if (!it.label || !it.onClick || it.disabled) continue;
      put([short(it.label)], { node: btn, item: it });
      for (const s of it.sub?.items || []) if (s.label && s.onClick && !s.disabled) put([`${short(it.label)} ${short(s.label)}`], { node: btn, item: s });
    }
  }
  return [...by.values()].map((c, i) => ({ id: `c${i + 1}`, ...c }));
}
// a control the person asks for that is never pressed by voice: shown to them, for their own press
export const theirs = () => [...document.querySelectorAll(PRESS)].filter((n) => n.closest(THEIRS) && !n.closest(".dive") && n.getClientRects().length)
  .map((node, i) => ({ id: `t${i + 1}`, names: namesOf(node), node })).filter((c) => c.names.length);

// the press as a step of the runner; want — true or false for a switch, null — a plain press. `refused` — what it does is not
// for the voice
export function press(c, want, words) {
  const from = location.hash, was = isOn(c.node), before = c.node.matches("select") ? c.node.value : null;
  const group = c.node.parentElement?.querySelectorAll('[aria-pressed="true"], [aria-selected="true"], [aria-checked="true"]') || [];
  const other = [...group].find((n) => n !== c.node && n.matches(PRESS)) || null;
  let ran = false;
  const act = () => {
    guard.words = words;
    guard();
    if (c.item) c.item.onClick();
    else if (c.option !== undefined) { c.node.value = c.option; c.node.dispatchEvent(new Event("change", { bubbles: true })); }
    else c.node.click();
  };
  const step = { id: "press", name: c.title, target: () => (c.node.getClientRects().length ? c.node : null), guard: () => c.node.isConnected,
    async run() {
      if (want === null || want === undefined || want !== was) act();
      ran = true;
      for (let i = 0; i < 15 && !blocked; i++) await new Promise((r) => setTimeout(r, 20));
      // it asks the person first: that answer is theirs
      step.refused = blocked || !!document.querySelector("#confirm-dlg[open]");
    },
    check: () => ran && !step.refused,
    undo() {
      if (location.hash !== from) { location.hash = from || "#/"; return "undone"; }
      guard();
      if (before !== null) { c.node.value = before; c.node.dispatchEvent(new Event("change", { bubbles: true })); return "undone"; }
      const back = other?.isConnected ? other : c.node.isConnected && !c.item && isOn(c.node) !== was ? c.node : null;
      back?.click();
      return back ? "undone" : "kept";
    } };
  return step;
}
