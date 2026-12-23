// From the plan of the small model to the steps of the page. The model only names things; whether they are here, whose words
// go into a field and what stays a press of the person is decided here.
import { acts, fieldFree } from "/static/js/pageacts.js";
import { goCard } from "/static/js/dialogs.js";
import { S, sessionName } from "/static/js/state.js";
import { tail } from "./phrases.js";

const live = () => (S.snap?.sessions || []).filter((s) => !["closed", "failed", "removed"].includes(s.state));
const has = (name) => live().some((s) => s.name === name);
export const waiting = () => live().filter((s) => s.state === "dialog" || (s.requests || []).some((r) => r.state === "needs-owner")).map((s) => s.name);
const cards = () => live().flatMap((s) => (s.asks || []).map((a) => ({ id: a.id || a.qid, name: s.name, title: a.title || a.header || "" }))).filter((c) => c.id);
const SECTIONS = { "to-schedule": "#/schedule", "to-settings": "#/settings/about", "to-sessions": "#/sessions" };

// what the model sees: names, never the words of a feed
export function context(t, extra = {}) {
  const objects = Object.fromEntries(live().map((s) => [s.name, sessionName(s.name)]));
  for (const c of cards()) objects[c.id] = `${t("web.dive.card_of", { name: c.name })}: ${c.title}`.slice(0, 80);
  for (const id of Object.keys(SECTIONS)) objects[id] = t(`web.dive.${id.replace("-", "_")}`);
  const open = document.querySelector("#main .ask-card:not([hidden])");
  return { objects, active: S.cur?.name || "", focus: "", notes: false, card: open ? cards().find((c) => c.name === S.cur?.name)?.id || "" : "", ...extra };
}

const say = (key, args) => ({ say: key, args });
const oneOf = {
  open([, id]) {
    if (has(id)) return { steps: [acts.open(id)], about: id };
    const card = cards().find((c) => c.id === id);
    if (card) return { steps: [{ ...acts.open(card.name), run: async () => goCard(card.name, card.id) }], about: card.name };
    if (SECTIONS[id]) return { steps: [acts.view(SECTIONS[id], id)] };
    return say("clarify");
  },
  next([, n]) {
    const row = [...document.querySelectorAll('#list li[data-s] > .srow[data-search-match="true"]')][n - 1] || [...document.querySelectorAll("#list li[data-s] > .srow")][n - 1];
    const name = row?.parentNode.dataset.s;
    return name ? { steps: [acts.open(name)], about: name } : say("clarify");
  },
  scroll: ([, to]) => ({ steps: [acts.scroll(to === "home" ? "top" : to)] }),
  back: () => ({ steps: [acts.back()] }),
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
