// The phone app's keeper of the hub's stream (spec d3626933 §2.2): in a window marked "AgentsHubData/1" the page's
// stream asks kept=1, and the app's proxy answers it from the phone — first what it kept of its last connection to the
// hub, then the live frames:
//   kept            {"gen": N} — a generation follows (0: none kept)
//   kept-snapshot   the snapshot of that connection, as the hub sent it
//   kept-patch      each patch after it, as the hub sent it
//   kept-end        {"live": true|false} — true: what was kept is the connection still open, the page is live at once;
//                   false: it is the hub as last seen — shown with "connecting" until the next live `snapshot`
// then the ordinary `snapshot` and `patch` of the connection. The kept frames go through the same applyPatch as the live
// ones; one it cannot apply (a frame lost on the phone) — the page asks kept=fresh: the app drops what it kept and
// starts a new connection. Elsewhere nothing changes: the stream is the hub's, kept=1 is never sent.
import { on as appData } from "./appdata.js";
import { applyPatch } from "./stream-delta.js";

export const keeping = appData;

// A hub that names `stream.lean` in its features takes lean=thin: its first snapshot carries the quiet retired sessions
// thin and the rest follows as the next patch (modules/web/stream_lean.py). It is asked only when nothing is drawn yet:
// a page's first connect goes out before its first snapshot, so what a snapshot said is kept for the next start (the
// same origin is the same hub). A page with a snapshot in hand (a reconnect, a reroute, the first screen kept on the
// phone) asks the plain stream: a thin frame would replace the whole list and take its rows' second lines off until the
// rest. Nothing kept: the plain address too; a server that does not know the parameter ignores it
const LEAN = "hub.stream.lean";
const names = (snap) => Array.isArray(snap?.features) && snap.features.includes("stream.lean");
const kept = () => { try { return localStorage.getItem(LEAN) === "1"; } catch { return false; } };
export function learnLean(snap) {
  if (!Array.isArray(snap?.features)) return;
  try { if (names(snap)) localStorage.setItem(LEAN, "1"); else localStorage.removeItem(LEAN); } catch { /* storage refused: the next start asks for the plain stream */ }
}

// the page's stream: the hub's, or the keeper's (fresh — what it kept could not be used); snap — the page's snapshot, if any
export const streamUrl = (fresh = false, snap = null) =>
  "/api/stream?delta=2" + (!snap && kept() ? "&lean=thin" : "") + (keeping ? `&kept=${fresh ? "fresh" : "1"}` : "");

const parse = (text) => { try { return JSON.parse(text); } catch { return null; } };

// The kept frames of one stream, applied apart from the page's state until kept-end: then on.kept(snap, live, gen) —
// snap null when nothing was kept — or on.fresh() when a kept frame did not apply. A stream that got `kept` is the
// keeper's (me.__keeper): the app moves its connection itself when the way to the hub changes
export function followKept(me, on) {
  let snap = null, gen = 0, broken = false;
  me.addEventListener("kept", (e) => { me.__keeper = true; snap = null; broken = false; gen = parse(e.data)?.gen || 0; });
  me.addEventListener("kept-snapshot", (e) => { snap = parse(e.data); broken = !snap; });
  me.addEventListener("kept-patch", (e) => {
    if (broken || !snap) { broken = true; return; }
    const p = parse(e.data);
    const next = p && applyPatch(snap, p);
    if (next) snap = next;
    else broken = true;
  });
  me.addEventListener("kept-end", (e) => {
    if (broken) return on.fresh();
    on.kept(snap, !!parse(e.data)?.live && !!snap, gen);
  });
}
