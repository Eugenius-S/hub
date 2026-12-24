// From the plan of the small model to the steps of the page. The model only names things; whether they are here, whose words
// go into a field and what stays a press of the person is decided here.
import { acts, fieldFree } from "/static/js/pageacts.js";
import { S, sessionName } from "/static/js/state.js";
import { t } from "/static/js/i18n.js";
import { sectionNames } from "/static/js/settings.js";
import { controls, press, theirs } from "./controls.js";
import { ending, plain, tail, without } from "./phrases.js";

const live = () => (S.snap?.sessions || []).filter((s) => !["closed", "failed", "removed"].includes(s.state));
const has = (name) => live().some((s) => s.name === name);
export const waiting = () => live().filter((s) => s.status === "waiting").map((s) => s.name);
const cards = () => live().flatMap((s) => (s.pending || []).filter((r) => r.tool === "AskUserQuestion").map((r) => ({ id: r.qid || r.id, name: s.name,
  title: r.input?.questions?.[0]?.question || "" }))).filter((c) => /^q\d+$/.test(c.id || ""));
const PAGES = { "to-settings": "#/settings", "to-schedule": "#/schedule", "to-sessions": "#/sessions" };
const pageOf = (id) => PAGES[id] || (id.startsWith("set-") && sectionNames().some((x) => `set-${x.id}` === id) ? `#/settings/${id.slice(4)}` : "");
// what can be pressed on the page now
export const pressable = () => controls();
export { theirs };
const byId = (id) => controls().find((x) => x.id === id);
const pressing = (id, want) => { const c = byId(id); return c ? { steps: [press(c, want, t("web.dive.press_only"))] } : say("clarify"); };
const CONTROLS = 40;   // of them the model gets: the page's tabs, buttons and switches in sight
const MOST = 140;   // names the model gets: a big hub has hundreds of sleeping sessions, and each name costs time

// what the model sees: names, never the words of a feed. The page's own places first, then the cards, the sessions named in
// the phrase, the hub with its agents, the rest from the newest
export function context(_, extra = {}, text = "") {
  const out = {}, put = (id, title) => { if (!(id in out) && Object.keys(out).length < MOST) out[id] = title.slice(0, 80); };
  for (const id of extra.near || []) if (has(id)) put(id, sessionName(id));
  for (const id of Object.keys(PAGES)) put(id, t(`web.dive.${id.replace("-", "_")}`));
  for (const v of views()) put(v.id, v.title);
  for (const x of sectionNames()) put(`set-${x.id}`, `${t("web.dive.to_settings")}: ${x.title}`);
  for (const c of pressable().filter((x) => x.option === undefined).slice(0, CONTROLS)) put(c.id, c.title);
  for (const c of cards().slice(0, 12)) put(c.id, `${t("web.dive.card_of", { name: c.name })}: ${c.title}`);
  const said = ` ${plain(text)} `, rank = (s) => (said.includes(` ${plain(s.name)} `) ? 3 : s.name === S.cur?.name || s.kind === "hub" || s.system ? 2 : s.role === "agent" ? 1 : 0);
  for (const s of live().map((x) => [rank(x), x.last_out || 0, x]).sort((a, b) => b[0] - a[0] || b[1] - a[1])) put(s[2].name, sessionName(s[2].name));
  const open = document.querySelector("#main .ask-card:not([hidden])");
  return { objects: out, active: S.cur?.name || "", focus: "", notes: false, card: open ? cards().find((c) => c.name === S.cur?.name)?.id || "" : "", ...extra };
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
  for (const p of out) p.idle = asleep.has(p.id);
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
  open([, id]) {
    if (has(id)) return { steps: [acts.open(id)], about: id };
    const card = cards().find((c) => c.id === id);
    if (card) return { steps: [acts.card(card.name, card.id)], about: card.name };
    if (pageOf(id)) return { steps: [acts.view(pageOf(id), title(id))] };
    if (/^c\d+$/.test(id)) return pressing(id, null);
    const view = views().find((v) => v.id === id);
    if (view) return { steps: [viewStep(view)] };
    return say("clarify");
  },
  next([, n]) {
    const row = [...document.querySelectorAll('#list li[data-s] > .srow[data-search-match="true"]')][n - 1] || [...document.querySelectorAll("#list li[data-s] > .srow")][n - 1];
    const name = row?.parentNode.dataset.s;
    return name ? { steps: [acts.open(name)], about: name } : say("clarify");
  },
  scroll: ([, to]) => ({ steps: [acts.scroll(to === "home" ? "top" : to)] }),
  back() { const step = acts.close() || acts.back(); return step ? { steps: [step] } : say("nothing"); },
  search([, , anchor], text) { const words = tail(text, anchor); return words ? { steps: [acts.find(words.replace(/[.!?]+$/, ""))] } : say("clarify"); },
  waiting() { const names = waiting(); return names.length ? { answer: "waiting", names } : say("nobody"); },
  status([, id]) {
    const s = live().find((x) => x.name === id);
    const last = s && (s.gist?.text || s.out_head || "");
    return !s ? say("clarify") : last ? { answer: "status", names: [id], text: last, about: id } : say("no_result", { name: id });
  },
  repeat: () => ({ repeat: true }),
  undo: () => ({ undo: true }),
  draft([, id, anchor], text, { focus }) {
    const words = tail(text, anchor);
    if (!words) return say("clarify");
    if (id === "?" || !has(id)) return { whom: words, names: [...new Set([focus, S.cur?.name, ...live().map((s) => s.name)])].filter((n) => has(n) && fieldFree(n)).slice(0, 3) };
    if (!fieldFree(id)) return say("field_busy", { name: id });
    return { steps: S.cur?.name === id ? [acts.write(id, words)] : [acts.open(id), acts.write(id, words)], about: id, draft: id };
  },
  toggle: ([, id, want]) => pressing(id, want === "on"),
  press() {   // a card on the screen: shown, never pressed
    return { ...say("press_only"), aim: document.querySelector("#main .ask-card:not([hidden])") };
  },
  ignore: () => ({ ignore: true }),
  clarify: () => say("clarify"),
};

// a plain request (quick.js) → the same kind of answer as the model's; the words of a search are the end of the text itself
// a phone hides the whole list while a session is open: its order still holds
const beside = (n) => { const shown = !!document.getElementById("list")?.getClientRects().length, rows = [...document.querySelectorAll("#list li[data-s]")].filter((r) => !shown || r.getClientRects().length).map((r) => r.dataset.s), at = rows.indexOf(S.cur?.name); return at < 0 ? "" : rows[at + n] || ""; };
const plainOne = {
  open: (got, text, state) => oneOf.open(["open", got.id, ""], text, state),
  home() { const hub = live().find((s) => s.kind === "hub" || s.system && s.name === "hub"); return hub ? { steps: [acts.open(hub.name)], about: hub.name } : plainOne.list(); },
  list: () => ({ steps: [acts.view("#/sessions", t("web.dive.to_sessions"))] }),
  close() { const step = acts.close() || (/^#\/s\/|^(#\/?)?$/.test(location.hash) ? null : acts.back()); return step ? { steps: [step] } : say("nothing"); },
  back: () => oneOf.back(),
  press: (got) => pressing(got.id, got.want),
  theirs: (got) => ({ ...say("press_only"), aim: theirs().find((c) => c.id === got.id)?.node }),
  next: () => { const name = beside(1); return name ? { steps: [acts.open(name)], about: name } : say("nothing"); },
  prev: () => { const name = beside(-1); return name ? { steps: [acts.open(name)], about: name } : say("nothing"); },
  waiting: () => oneOf.waiting(),
  find: (got, text) => ({ steps: [acts.find(ending(got.after ? without(text, got.after) : text, got.words))] }),
};
export const obey = (got, text, state) => (["down", "up", "end", "top"].includes(got.do) ? { steps: [acts.scroll(got.do)] } : plainOne[got.do](got, text, state));

// the plan's steps for the page, or what to say instead; several steps go only if each has become one
export function intend(steps, text, state) {
  const got = steps.map((s) => (oneOf[s[0]] || oneOf.clarify)(s, text, state));
  if (got.length === 1) return got[0];
  if (!got.every((g) => g.steps)) return say("clarify");
  return { steps: got.flatMap((g) => g.steps), about: got.map((g) => g.about).filter(Boolean).at(-1), draft: got.at(-1).draft };
}
