// From a request to the steps of the page: a plain one read by the page itself (quick.js) and the calls of the small model
// (loop.js). The model only names things; whether they are here, whose words go into a field and what stays a press of the
// person is decided here.
import { acts, fieldFree } from "/static/js/pageacts.js";
import { S, sessionName } from "/static/js/state.js";
import { t } from "/static/js/i18n.js";
import { sectionNames } from "/static/js/settings.js";
import { alone, controls, press, theirs } from "./controls.js";
import { listOrder, own, screen, secrets, settled, typing } from "./look.js";
import { ending, plain, tail, without } from "./phrases.js";

export const live = () => (S.snap?.sessions || []).filter((s) => !["closed", "failed", "removed"].includes(s.state));
const has = (name) => live().some((s) => s.name === name);
export const ofWaiting = (s) => s.status === "waiting";
export const waiting = () => live().filter(ofWaiting).map((s) => s.name);
const cards = () => live().flatMap((s) => (s.pending || []).filter((r) => r.tool === "AskUserQuestion").map((r) => ({ id: r.qid || r.id, name: s.name }))).filter((c) => /^q\d+$/.test(c.id || ""));
const PAGES = { "to-settings": "#/settings", "to-schedule": "#/schedule", "to-sessions": "#/sessions" };
const pageOf = (id) => PAGES[id] || (id.startsWith("set-") && sectionNames().some((x) => `set-${x.id}` === id) ? `#/settings/${id.slice(4)}` : "");
// what can be pressed on the page now
export const pressable = () => controls();
export { theirs };
const byId = (id) => controls().find((x) => x.id === id);
const pressing = (id, want) => { const c = byId(id); return c ? { steps: [press(c, want, t("web.dive.press_only"), () => alone(id))] } : say("clarify"); };
const CONTROLS = 40;   // of them the model gets: the page's tabs, buttons and switches in sight
const MOST = 140;   // names the model gets: a big hub has hundreds of sleeping sessions, and each name costs time

// what is on the screen: a section by its id, else the session
export function here() {
  const section = /^#\/settings\/([\w-]+)/.exec(location.hash)?.[1];
  return section ? `set-${section}` : Object.keys(PAGES).find((id) => location.hash === PAGES[id]) || S.cur?.name || "";
}
// what the model sees with the phrase: names, never the words of a feed, of a card or of a message. The sessions named in
// the phrase, the hub with its agents, the rest from the newest
export function context(_, extra = {}, text = "") {
  const table = (rows, most) => Object.fromEntries(rows.slice(0, most).map(([id, title]) => [id, title.slice(0, 80)]));
  const said = ` ${plain(text)} `, rank = (s) => (said.includes(` ${plain(s.name)} `) || extra.near?.includes(s.name) ? 3 : s.name === S.cur?.name || s.kind === "hub" || s.system ? 2 : s.role === "agent" ? 1 : 0);
  const rows = live().map((x) => [rank(x), x.last_out || 0, x]).sort((a, b) => b[0] - a[0] || b[1] - a[1]).map(([, , x]) => [x.name, sessionName(x.name)]);
  return { sessions: table(rows, MOST), active: here(), focus: "", notes: false, list: listOrder(),
    places: Object.fromEntries([...Object.keys(PAGES).map((id) => [id, t(`web.dive.${id.replace("-", "_")}`)]), ...views().map((v) => [v.id, v.title]),
      ...sectionNames().map((x) => [`set-${x.id}`, `${t("web.dive.to_settings")}: ${x.title}`])]),
    screen: secrets() ? {} : table(own().filter((x) => x.option === undefined).map((c) => [c.id, c.title]), CONTROLS), cards: table(cards().map((c) => [c.id, c.name]), 20), ...extra };
}

// the views the ☰ menu leads to (Files, Flow, a plugin's own), open or closed; what else is there is not a place
const views = () => [...document.querySelectorAll("#nav-extra .srow.nav[data-view]")].map((node) => ({ id: `view-${node.dataset.view}`, title: node.querySelector(".nm")?.textContent.trim() || "", node })).filter((v) => v.title);
const viewStep = (v) => acts.view(`#/x/${v.node.dataset.view}`, v.title, () => v.node.click());

// every place that can be asked for by its name: { id, names, title }; two of one name — the first
export function places() {
  const known = new Set(), out = [];
  const put = (id, title, ...names) => { const p = plain(title); if (p && !known.has(p)) { known.add(p); out.push({ id, title, names: [title, ...names] }); } };
  for (const s of live()) put(s.name, sessionName(s.name), ...(sessionName(s.name) === s.name ? [] : [s.name]));
  // three days in one state: a session asleep, not one the person works with now. One that waits for them or works is not asleep
  const old = Date.now() / 1000 - 3 * 86_400, awake = (s) => s.role === "agent" || s.name === S.cur?.name || ["waiting", "working"].includes(s.status);
  const asleep = new Set(live().filter((s) => !awake(s) && s.since && s.since < old).map((s) => s.name));
  for (const p of out) { p.idle = asleep.has(p.id); p.session = true; }
  for (const id of Object.keys(PAGES)) put(id, t(`web.dive.${id.replace("-", "_")}`));
  for (const x of sectionNames()) put(`set-${x.id}`, x.title, `${t("web.dive.to_settings")} ${x.title}`);
  for (const v of views()) put(v.id, v.title);
  return out;
}
// what the recognizer is told to expect: the places, then the sessions from the newest. Names only
export function spoken(most = 80) {
  const rows = live().sort((a, b) => (b.name === S.cur?.name) - (a.name === S.cur?.name) || (b.role === "agent") - (a.role === "agent") || (b.last_out || 0) - (a.last_out || 0));
  return [...new Set([...Object.keys(PAGES).map((id) => t(`web.dive.${id.replace("-", "_")}`)), ...sectionNames().map((x) => x.title), ...views().map((v) => v.title), ...rows.map((s) => s.name)])].slice(0, most);
}

const title = (id) => sectionNames().find((x) => `set-${x.id}` === id)?.title || t(`web.dive.${id.replace("-", "_")}`);
const say = (key, args) => ({ say: key, args });
const oneOf = {
  open(id) {
    if (has(id)) return { steps: [acts.open(id)], about: id };
    const card = cards().find((c) => c.id === id);
    if (card) return { steps: [acts.card(card.name, card.id)], about: card.name };
    if (pageOf(id)) return { steps: [acts.view(pageOf(id), title(id))] };
    if (/^c\d+$/.test(id)) return pressing(id, null);
    const view = views().find((v) => v.id === id);
    if (view) return { steps: [viewStep(view)] };
    return say("clarify");
  },
  back() { const step = acts.close() || acts.back(); return step ? { steps: [step] } : say("nothing"); },
  draft(id, words, focus) {
    if (id === "?" || !has(id)) return { whom: words, names: [...new Set([focus, S.cur?.name, ...live().map((s) => s.name)])].filter((n) => has(n) && fieldFree(n)).slice(0, 3) };
    if (!fieldFree(id)) return say("field_busy", { name: id });
    return { steps: S.cur?.name === id ? [acts.write(id, words)] : [acts.open(id), acts.write(id, words)], about: id, draft: id };
  },
};

// a plain request (quick.js) → the same kind of answer as the model's; the words of a search are the end of the text itself
// a phone hides the whole list while a session is open: its order still holds
const beside = (n) => { const shown = !!document.getElementById("list")?.getClientRects().length, rows = [...document.querySelectorAll("#list li[data-s]")].filter((r) => !shown || r.getClientRects().length).map((r) => r.dataset.s), at = rows.indexOf(S.cur?.name); return at < 0 ? "" : rows[at + n] || ""; };
const plainOne = {
  open: (got, text, state) => oneOf.open(got.id),
  home() { const hub = live().find((s) => s.kind === "hub" || s.system && s.name === "hub"); return hub ? { steps: [acts.open(hub.name)], about: hub.name } : plainOne.list(); },
  list: () => ({ steps: [acts.view("#/sessions", t("web.dive.to_sessions"))] }),
  close() { const step = acts.close() || (/^#\/s\/|^(#\/?)?$/.test(location.hash) ? null : acts.back()); return step ? { steps: [step] } : say("nothing"); },
  back: () => oneOf.back(),
  press: (got) => pressing(got.id, got.want),
  theirs: (got) => ({ ...say("press_only"), aim: theirs().find((c) => c.id === got.id)?.node }),
  next: () => { const name = beside(1); return name ? { steps: [acts.open(name)], about: name } : say("nothing"); },
  prev: () => { const name = beside(-1); return name ? { steps: [acts.open(name)], about: name } : say("nothing"); },
  find: (got, text) => ({ steps: [acts.find(ending(got.after ? without(text, got.after) : text, got.words))] }),
};
export const obey = (got, text, state) => (["down", "up", "end", "top"].includes(got.do) ? { steps: [acts.scroll(got.do)] } : plainOne[got.do](got, text, state));

// a call of the model → the same kind of answer; `bad` — it goes back to the model alone, the person is told nothing
const wrong = (bad) => ({ bad });
const calls = {
  open: ({ id = "", asked }, text, { then }) => {
    // a place is opened, a button is pressed: the phrase that only asks to find and open does not come to a button this way
    if (then === "open" && /^c\d+$/.test(id)) return wrong("That is a control, not a place: it is not pressed for this phrase.");
    if (asked !== undefined && !plain(text).includes(plain(asked) || "?")) return wrong("These words are not in the phrase: it does not ask to open anything. A question is read and answered."); if (id === here()) return wrong("It is on the screen already. Go on with the rest, or finish."); const got = oneOf.open(id); return got.say === "clarify" ? wrong("There is nothing with this id. Look again.") : got; },
  press: ({ id, on }) => (byId(id) ? pressing(id, typeof on === "boolean" ? on : null) : wrong("There is no such control on the screen now. Look again.")),
  type: ({ id, text = "" }) => { const step = typing(id, text); return step ? { steps: [step] } : wrong("There is no such field on the screen now. Look again."); },
  scroll: ({ where }) => (["down", "up", "end", "top"].includes(where) ? { steps: [acts.scroll(where)] } : wrong("Say where: down, up, end or top.")),
  back: () => { const got = oneOf.back(); return got.steps ? got : wrong("There is nowhere to go back to."); },
  undo: () => ({ undo: true }),
  // the person's own words, cut from the phrase: the model gives only where they begin
  draft: ({ id, from = "" }, text, { focus }) => { const words = tail(text, from); return words ? oneOf.draft(id, words, focus) : wrong("These words are not in the phrase, or stand there twice. Give the first words of the message exactly."); },
  show({ id }) { const c = theirs().find((x) => x.id === id); return c ? { ...say("press_only"), aim: c.node } : wrong("There is no such button on the screen now. Look again."); },
};
export const called = (tool, args, text, state) => (Object.hasOwn(calls, tool) ? calls[tool](args, text, state) : wrong("There is no such tool."));
export async function after() { await settled(); return screen(); }
