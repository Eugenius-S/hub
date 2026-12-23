// What the hub can do on its own page for the person, step by step, and take back: open a session or a section, search the
// list, scroll the feed, go back, put words into a session's field. Every act is a step of the runner in
// modules/web/bundled/dive/plan.js: run it, ask the page whether it is done, undo it unless the person has changed it since.
// Nothing here sends, answers a card, deletes or saves: those acts do not exist, so no caller can ask for them.
import { $ } from "./dom.js";
import { S } from "./state.js";
import { boxes } from "./boxes.js";
import { go, goCard } from "./dialogs.js";

const session = (name) => (S.snap?.sessions || []).find((s) => s.name === name);
const seen = (n) => (n && n.getClientRects().length ? n : null);
const feedOf = () => document.querySelector("#main .feed:not(.boards-body)");
const rowOf = (name) => seen(document.querySelector(`#list li[data-s="${CSS.escape(name)}"] > .srow`));
// the page draws a new address a few frames later (a view transition): a step ends when what it asked for is there
async function until(ok, ms = 3000) {
  const end = performance.now() + ms;
  while (!ok()) {
    if (performance.now() > end) return;
    await new Promise((r) => setTimeout(r, 20));
  }
}

// the places of this page the person has been to, the present one last: the browser's own history may lead out of the hub
const trail = [location.hash];
addEventListener("hashchange", () => {
  if (trail.at(-2) === location.hash) trail.pop(); else if (trail.at(-1) !== location.hash) trail.push(location.hash);
  if (trail.length > 100) trail.shift();
});
const SETTINGS = /^#\/(settings|browsers|theme)\b/;
const before = () => trail.slice(0, -1).findLast((h) => h !== location.hash && !(SETTINGS.test(location.hash) && SETTINGS.test(h))) ?? null;
const over = () => [...document.querySelectorAll("dialog[open]")].at(-1) || document.querySelector('.menu-btn[aria-expanded="true"]') || seen(document.querySelector('.navmenu[aria-expanded="true"]'));
const stillOver = (n) => (n.matches("dialog") ? n.open : n.isConnected ? n.getAttribute("aria-expanded") === "true" : !!document.querySelector('.menu-btn[aria-expanded="true"]'));

const shown = (name) => S.cur?.name === name && $("main").dataset.for === name;

function move(id, to, ok, more = {}) {
  const from = location.hash;
  let at = null;
  return { id, ...more,
    async run() { to(); await until(ok); at = location.hash; },
    check: ok,
    // gone somewhere else since: that is the person's own move, it stays
    undo() { if (at === null || location.hash !== at) return "kept"; location.hash = from || "#/"; return "undone"; } };
}

export const acts = {
  open: (name) => move("open", () => go(name), () => shown(name),
    { name, target: () => rowOf(name), guard: () => !!session(name) }),
  // a session at its question card
  card: (name, id) => move("open", () => goCard(name, id), () => shown(name), { name, target: () => rowOf(name), guard: () => !!session(name) }),
  // a section by its address: "#/schedule", "#/settings/general", "#/x/flow"
  view: (hash, title) => move("view", () => { location.hash = hash; }, () => location.hash.startsWith(hash), { name: title }),
  // where the person was before this place, by the page's own trail; from any section of Settings — the place they were opened at
  back() {
    const to = before();
    // the trail ends there again: the next "back" goes further, not to and fro
    return to === null ? null : move("back", () => { trail.length = trail.lastIndexOf(to, -2) + 1; location.hash = to; }, () => location.hash === to);
  },
  // what lies over the page: a dialog (as its "Keep"), an open menu; null — nothing is open
  close() {
    const top = over();
    if (!top) return null;
    return { id: "close", target: () => (top.matches("dialog") ? null : top), check: () => !stillOver(top),
      async run() {
        if (top.matches("dialog")) { if (top.dispatchEvent(new Event("cancel", { cancelable: true }))) top.close(""); } else top.click();
        await until(() => !stillOver(top), 1000);
      } };
  },
  // the list's own search: the words stay in its field, where the person can go on typing
  find(text) {
    let was = "";
    const put = (v) => { const f = $("filter"); f.value = v; f.dispatchEvent(new Event("input", { bubbles: true })); };
    return { id: "find", text, target: () => seen($("filter")?.closest(".search")),
      run() { was = $("filter").value; put(text); },
      check: () => $("filter").value === text,
      undo() { if ($("filter").value !== text) return "kept"; put(was); return "undone"; } };
  },
  // to: "top" | "end" | "up" | "down" (most of a screen)
  scroll(to) {
    let from = null, at = null;
    return { id: "scroll", to, guard: () => !!feedOf(),
      run() {
        const f = feedOf(), page = f.clientHeight * 0.8;
        from = f.scrollTop;
        f.scrollTop = { top: 0, end: f.scrollHeight, up: from - page, down: from + page }[to];
        at = f.scrollTop;
      },
      check: () => at !== null,
      undo() { const f = feedOf(); if (!f || Math.abs(f.scrollTop - at) > 2) return "kept"; f.scrollTop = from; return "undone"; } };
  },
  // the person's words into the open session's field, whole or not at all; a field with something in it is not touched
  write(name, text) {
    const box = () => boxes.get(name), put = (v) => { S.drafts[name] = v; box().refresh(); };
    return { id: "write", name, text, target: () => seen(document.querySelector("#main form.composer")),
      guard: () => shown(name) && !!box() && fieldFree(name),
      run() { put(text); S.dictated[name] = text; },
      check: () => S.drafts[name] === text && box()?.ta.value === text,
      undo() { if (S.drafts[name] !== text) return "kept"; put(""); delete S.dictated[name]; return "undone"; } };
  },
};

// nothing typed, attached or quoted in the session's field, and it is not aimed at a question card: words put there are a
// message of their own, not a tail of the person's text and not an answer
export function fieldFree(name) {
  return !(S.drafts[name] || "").trim() && !(S.pending[name] || []).length
    && S.replyTarget?.view !== name && S.cardAim?.view !== name;
}
