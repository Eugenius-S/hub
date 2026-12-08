// "Hide/Show" questions: one client-side state per session for the cards in the feed (dock.js) and the rows in the
// "Waiting for you" strip (strip.js). Hidden, the strip is one compact panel (counter, arrows, one short row) and the
// question cards leave the feed, but for the one the panel's "To the question" brought back. Available only while there
// are 2+ open questions; the core and localStorage don't need it.
import { btn } from "./dom.js";
import { render } from "./state.js";
import { t, CLOSED } from "./i18n.js";

const folded = new Set();   // names of sessions with hidden questions
const shown = new Map();    // session name → request_id of the one question card brought back with the panel's "To the question"

// questions are AskUserQuestion and those shown to the hub; a permission or tool-connection request is not a question:
// it blocks the turn, so it is never hidden
export const openAsks = (s) => (s.pending || []).filter((q) => q.tool === "AskUserQuestion").length + (s.shown || []).length;
export const foldable = (s) => openAsks(s) >= 2;
// fewer than two questions left — "Hide" is cleared: otherwise the next pair of questions would appear already hidden
export function isFolded(s) {
  if (!foldable(s)) { folded.delete(s.name); shown.delete(s.name); return false; }
  return folded.has(s.name);
}

// the card that stays in the feed while the questions are hidden: request_id, or null (none, or that question is gone)
export function shownAsk(s) {
  const id = shown.get(s.name);
  if (id === undefined) return null;
  if (!isFolded(s) || !(s.pending || []).some((q) => q.tool === "AskUserQuestion" && q.request_id === id)) { shown.delete(s.name); return null; }
  return id;
}
// bring the card of this question into the feed (and the earlier one out); the caller redraws
export function showAsk(name, id) { shown.set(name, id); }

// open the hidden questions of a session (a link to one of them was followed)
export function unfold(name) { folded.delete(name); shown.delete(name); }

// toggle in the top-right corner of the "Waiting for you" strip (strip.js): an ordinary small button, like "To the question"
export function foldToggle(s) {
  const hidden = isFolded(s);
  const b = btn(`${hidden ? t("web.fold.show") : t("web.fold.hide")} ${hidden ? CLOSED : "▾"}`,
    () => { if (hidden) folded.delete(s.name); else folded.add(s.name); shown.delete(s.name); render(); });
  b.classList.add("fold-toggle-btn");   // red border matching the "Waiting for you" strip (dock.css)
  return b;
}
