// What stands on the screen, for a request that has several steps: its title, what can be pressed and in what state, the
// fields and the buttons that are only the person's. And typing into a field. The secrets are not looked at at all.
import { S } from "/static/js/state.js";
import { controls, guardedly, refusedNow, stateOf, theirs } from "./controls.js";

const MOST = 80, TEXT = 6000;
const FIELD = 'input:not([type]), input[type="text"], input[type="search"], input[type="number"], input[type="time"], input[type="date"], input[type="url"], input[type="email"], textarea';
// an answer to a card, a message (that is `draft`), a password, a code, a secret: no field of the voice
const NOT_FIELD = '.dive, .ask-card, form.composer, .sec-dlg, [data-secret], [aria-hidden="true"], [inert], [autocomplete*="password"], [autocomplete="one-time-code"]';
const SECRET = '.sec-dlg, [data-secret], input[type="password"]';
const short = (s) => (s || "").replace(/\s+/g, " ").trim().slice(0, 80);
const seen = (n) => n.getClientRects().length > 0;
const top = () => [...document.querySelectorAll("dialog[open]")].at(-1) || document;
export const secrets = () => /^#\/settings\/secrets\b/.test(location.hash) || !!document.querySelector(".sec-dlg[open]") || !!document.querySelector('[data-settings-tab="secrets"][aria-selected="true"]');
const CLOSED = "This is the screen of the secrets: it is not read by voice.";

const numbers = new Map();
const idOf = (name) => { if (!numbers.has(name)) numbers.set(name, `f${numbers.size + 1}`); return numbers.get(name); };
// a label's words without its key ("⌘K")
const caption = (label) => [...(label?.childNodes || [])].filter((n) => n.nodeName !== "KBD").map((n) => n.textContent).join(" ").trim();
export function fields() {
  const out = new Map();
  for (const node of top().querySelectorAll(FIELD)) {
    if (!seen(node) || node.disabled || node.readOnly || node.closest(NOT_FIELD)) continue;
    const name = short(node.getAttribute("aria-label") || caption(node.labels?.[0]) || node.placeholder || node.name);
    if (name && !out.has(name)) out.set(name, { id: idOf(name), name, node });
  }
  return [...out.values()];
}

function title() {
  const h = [...top().querySelectorAll(top() === document ? "#main h1, #main h2" : "h1, h2, h3")].find(seen);
  return short(h?.textContent) || S.cur?.name || document.title;
}
const listed = () => [...document.querySelectorAll("#list li[data-s]")].filter(seen).map((r) => r.dataset.s);
// words inside a message are its author's, a link there too: not a control of the page
export const own = () => controls().filter((c) => !c.node.closest(".md, .ask-card"));
export function screen() {
  if (secrets()) return CLOSED;
  const all = own(), here = all.filter((c) => c.node.closest("#main, dialog")), rest = all.filter((c) => !here.includes(c));
  const say = (c) => { const on = stateOf(c); return c.title + (on === null ? "" : on ? " (on)" : " (off)"); };
  return { title: title(), address: location.hash, "to press": Object.fromEntries([...here, ...rest].slice(0, MOST).map((c) => [c.id, say(c)])),
    fields: Object.fromEntries(fields().map((f) => [f.id, f.name])), "only the person may press": Object.fromEntries(theirs().slice(0, 20).map((c) => [c.id, c.names[0]])),
    list: listed().slice(0, 15) };
}
export const listOrder = () => listed().slice(0, 15);

export function screenText() {
  if (secrets()) return CLOSED;
  const from = top() === document ? document.getElementById("main") : top();
  if (!from) return "Nothing.";
  // what is drawn, without what is typed in the fields; a secret inside a page of another kind is taken out
  let text = from.innerText || "";
  for (const n of from.querySelectorAll(SECRET)) if (n.innerText) text = text.replace(n.innerText, "");
  // of a conversation the end is on the screen, of anything else the beginning
  text = text.replace(/\n\s*\n+/g, "\n").trim();
  return `${title()}\n${S.cur && top() === document ? text.slice(-TEXT) : text.slice(0, TEXT)}`;
}

// after a step: the page draws in steps of its own, a list comes from the server
export async function settled(ms = 700) {
  const now = () => own().length + fields().length * 1000;
  for (let was = -1, end = performance.now() + ms; performance.now() < end;) {
    await new Promise((r) => setTimeout(r, 70));
    const is = now();
    if (is === was) return;
    was = is;
  }
}

export function typing(id, text) {
  const f = fields().find((x) => x.id === id);
  if (!f) return null;
  const was = f.node.value, put = (v) => guardedly(() => {
    f.node.value = v;
    for (const kind of ["input", "change"]) f.node.dispatchEvent(new Event(kind, { bubbles: true }));
  });
  const step = { id: "type", name: f.name, text, target: () => f.node, guard: () => f.node.isConnected && !secrets(),
    async run() {
      f.node.focus({ preventScroll: true }); put(text);
      for (let i = 0; i < 10 && !refusedNow(); i++) await new Promise((r) => setTimeout(r, 20));   // a field that saves by itself
      step.refused = refusedNow();
      if (step.refused || f.node.value !== text) put(was);   // the page shows what the hub has; a number or a time the field did not take left it empty
    },
    check: () => f.node.value === text && !step.refused,
    undo() { if (f.node.value !== text) return "kept"; put(was); return "undone"; } };
  return step;
}
