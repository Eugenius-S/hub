// From the plan of the small model to the steps of the page. The model only names things; whether they are here, whose words
// go into a field and what stays a press of the person is decided here.
import { acts, fieldFree } from "/static/js/pageacts.js";
import { S, sessionName } from "/static/js/state.js";
import { t } from "/static/js/i18n.js";
import { sectionNames } from "/static/js/settings.js";
import { plain, tail } from "./phrases.js";

const live = () => (S.snap?.sessions || []).filter((s) => !["closed", "failed", "removed"].includes(s.state));
const has = (name) => live().some((s) => s.name === name);
export const waiting = () => live().filter((s) => s.status === "waiting").map((s) => s.name);
const cards = () => live().flatMap((s) => (s.pending || []).filter((r) => r.tool === "AskUserQuestion").map((r) => ({ id: r.qid || r.id, name: s.name,
  title: r.input?.questions?.[0]?.question || "" }))).filter((c) => /^q\d+$/.test(c.id || ""));
const PAGES = { "to-schedule": "#/schedule", "to-sessions": "#/sessions" };
const pageOf = (id) => PAGES[id] || (id.startsWith("set-") && sectionNames().some((x) => `set-${x.id}` === id) ? `#/settings/${id.slice(4)}` : "");
const MOST = 100;   // names the model gets: a big hub has hundreds of sleeping sessions, and each name costs time

// what the model sees: names, never the words of a feed. The page's own places first, then the cards, the sessions named in
// the phrase, the hub with its agents, the rest from the newest
export function context(_, extra = {}, text = "") {
  const out = {}, put = (id, title) => { if (!(id in out) && Object.keys(out).length < MOST) out[id] = title.slice(0, 80); };
  for (const id of Object.keys(PAGES)) put(id, t(`web.dive.${id.replace("-", "_")}`));
  put("set-about", t("web.dive.to_settings"));
  for (const x of sectionNames()) put(`set-${x.id}`, `${t("web.dive.to_settings")}: ${x.title}`);
  for (const c of cards().slice(0, 12)) put(c.id, `${t("web.dive.card_of", { name: c.name })}: ${c.title}`);
  const said = ` ${plain(text)} `, rank = (s) => (said.includes(` ${plain(s.name)} `) ? 3 : s.name === S.cur?.name || s.kind === "hub" || s.system ? 2 : s.role === "agent" ? 1 : 0);
  for (const s of live().map((x) => [rank(x), x.last_out || 0, x]).sort((a, b) => b[0] - a[0] || b[1] - a[1])) put(s[2].name, sessionName(s[2].name));
  const open = document.querySelector("#main .ask-card:not([hidden])");
  return { objects: out, active: S.cur?.name || "", focus: "", notes: false, card: open ? cards().find((c) => c.name === S.cur?.name)?.id || "" : "", ...extra };
}

const title = (id) => sectionNames().find((x) => `set-${x.id}` === id)?.title || t(`web.dive.${id.replace("-", "_")}`);
const say = (key, args) => ({ say: key, args });
const oneOf = {
  open([, id]) {
    if (has(id)) return { steps: [acts.open(id)], about: id };
    const card = cards().find((c) => c.id === id);
    if (card) return { steps: [acts.card(card.name, card.id)], about: card.name };
    if (pageOf(id)) return { steps: [acts.view(pageOf(id), title(id))] };
    return say("clarify");
  },
  next([, n]) {
    const row = [...document.querySelectorAll('#list li[data-s] > .srow[data-search-match="true"]')][n - 1] || [...document.querySelectorAll("#list li[data-s] > .srow")][n - 1];
    const name = row?.parentNode.dataset.s;
    return name ? { steps: [acts.open(name)], about: name } : say("clarify");
  },
  scroll: ([, to]) => ({ steps: [acts.scroll(to === "home" ? "top" : to)] }),
  // the page before this one may be another site: the hub does not leave itself
  back: () => (window.navigation?.canGoBack === false ? say("nothing") : { steps: [acts.back()] }),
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
    if (id === "?" || !has(id)) return { whom: words, names: [...new Set([focus, S.cur?.name, ...live().map((s) => s.name)])].filter(has).slice(0, 3) };
    if (!fieldFree(id)) return say("field_busy", { name: id });
    return { steps: S.cur?.name === id ? [acts.write(id, words)] : [acts.open(id), acts.write(id, words)], about: id, draft: id };
  },
  press() {
    const node = document.querySelector("#main .ask-card:not([hidden])");   // a card on the screen: shown, never pressed
    return node ? { ...say("press_only"), aim: node } : { ignore: true };
  },
  ignore: () => ({ ignore: true }),
  clarify: () => say("clarify"),
};

// the plan's steps for the page, or what to say instead; several steps go only if each has become one
export function intend(steps, text, state) {
  const got = steps.map((s) => (oneOf[s[0]] || oneOf.clarify)(s, text, state));
  if (got.length === 1) return got[0];
  if (!got.every((g) => g.steps)) return say("clarify");
  return { steps: got.flatMap((g) => g.steps), about: got.map((g) => g.about).filter(Boolean).at(-1), draft: got.at(-1).draft };
}
