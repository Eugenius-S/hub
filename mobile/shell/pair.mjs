// The links of the app (spec §3.3, §6): icons8-hub://pair?… from a hub's QR, icons8-hub://open?… — navigation only.
// Read here, without the screen; what the link asks is done only after the person confirms it on the screen.

const ROUTE = /^[a-z2-7]{26}$/;
const PIN = /^[A-Za-z0-9_-]{43}$/;
const TOKEN = /^[A-Za-z0-9_-]{16,64}$/;
const HOST = /^(?=.{1,200}$)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$/;
const DIAL = /^127\.0\.0\.1:\d{1,5}$/;

function params(link) {
  let u;
  try {
    u = new URL(String(link || "").trim());
  } catch {
    return null;
  }
  if (u.protocol !== "icons8-hub:") return null;
  // "icons8-hub://pair?…": the action is the host; some readers give "icons8-hub:pair?…"
  const action = (u.hostname || u.pathname.replace(/^\/+/, "")).toLowerCase();
  return { action, q: u.searchParams };
}

// a pairing link: {s, r, k, t, n[, dial]} or {error}
export function parsePair(link) {
  const p = params(link);
  if (!p || p.action !== "pair") return { error: "not_pair" };
  const q = p.q;
  if (q.get("v") !== "1") return { error: "version" };
  const s = (q.get("s") || "").toLowerCase();
  const r = q.get("r") || "";
  const k = q.get("k") || "";
  const t = q.get("t") || "";
  const n = (q.get("n") || "").replace(/[\u0000-\u001f\u007f]/g, " ").trim().slice(0, 64);
  if (!HOST.test(s) || !ROUTE.test(r) || !PIN.test(k) || !TOKEN.test(t)) return { error: "bad" };
  const out = { s, r, k, t, n: n || r.slice(0, 8) };
  const dial = q.get("dial");   // a test build's stand only (the native side refuses it in a release build)
  if (dial && DIAL.test(dial)) out.dial = dial;
  return out;
}

// a navigation link: {hub, to} — to is "s/<session>" or "s/<session>/qN", nothing else
export function parseOpen(link) {
  const p = params(link);
  if (!p || p.action !== "open") return null;
  const hub = p.q.get("hub") || "";
  const to = p.q.get("to") || "";
  if (!ROUTE.test(hub)) return null;
  if (to && !/^s\/[A-Za-z0-9._-]{1,80}(\/q\d{1,9})?$/.test(to)) return null;
  return { hub, to };
}

// A link is acted on once: a cold start from the recent apps hands the app the intent it was first opened with, and a
// pairing link used an hour ago must not come back over the screen. true — new (now recorded), false — seen.
export const LINKS = "links.v1";
export function firstTime(storage, url) {
  let seen;
  try {
    seen = JSON.parse(storage.getItem(LINKS) || "[]");
    if (!Array.isArray(seen)) seen = [];
  } catch {
    seen = [];
  }
  if (seen.includes(url)) return false;
  storage.setItem(LINKS, JSON.stringify([...seen, url].slice(-20)));
  return true;
}

// the hub as the list keeps it after pairing
export function pairedHub(link, answer) {
  return {
    id: link.r,
    name: (answer?.hub || link.n || link.r).slice(0, 64),
    channel: { s: link.s, k: link.k, ...(link.dial ? { dial: link.dial } : {}) },
    device: answer?.device || "",
    status: typeof answer?.status === "string" && answer.status.startsWith("https://") ? answer.status : null,
  };
}
