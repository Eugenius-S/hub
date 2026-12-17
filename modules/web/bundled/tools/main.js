// "Tools" (spec d3716993 §3.2): a panel next to the open session — the hub's advice, the session's skills and MCP with
// switches and how often each was used in 7 days, the tools every session has, and the hub's catalog with search to
// connect more. A bundled plugin, on by default; it draws nothing until asked: "More" → "Tools" (with the number of the
// hub's advice; no button of its own in the header, as "Files"), "All tools" on the band of the advice (the event
// hub-tools-open).
// Connect: POST /api/tools/grant — a safe tool at once; a risky one, or a one-for-all tool another session holds, first
// opens what will run and from whom it goes, the second press gives it; the press carries the catalog entry's `fp`, so
// the core grants only while what was shown holds. Off: POST /api/tools/revoke (a lead's tool goes from its executors
// too — named before). With agent-tools on (the team's plugin of the same panel), its panel stays the one: this one draws
// nothing, and "More" → "Tools" and "All tools" fall back to "Skills and MCP". The model of the tools and their uses
// comes from agent-tools (@ManyLattice, MIT — LICENSE-agent-tools).
// A GitHub link in the search of "Add" (link.js): the block of that repo's plugins takes the list's place; one press
// installs a plugin of Claude Code or Codex exactly as shown and connects it to this session.
import { createLink, isLink } from "./link.js";

let hub = null, canRevoke = null, link = null;
const linked = new Map();    // session -> tools a link's press connected: in "Connected" (connecting) until the snapshot has them
const pasted = new Set();    // sessions whose field just got a paste: its link is read at once
const fields = new Map();    // session -> its search field (emptied after a link's press)
const el = (...a) => hub.el(...a);
const FRESH = 30000;
const DAYS = 7;
const GONE = ["asleep", "parked", "retired", "removed", "closed", "failed"];
const want = new Set();      // sessions whose panel was asked for
const openNow = new Set();   // asked just now: the next draw opens the right panel once (closed by other means — stays closed)
const asides = new Map();    // session -> the panel's ctx of its last draw (open() from a trigger)
const kits = new Map();      // session -> { at, data, pending }
const busy = new Map();      // `${session}|${id}` -> "on" | "off": pressed, the snapshot has not shown it yet
const note = new Map();      // session -> the last answer, in words
const opened = new Map();    // session -> the id whose "what runs" is open
const query = new Map();     // session -> the search

// the plugin's own state changed: hub.redraw() draws only the session list, the panel redraws through its ctx
function again(name) {
  const ctx = asides.get(name);
  if (ctx?.redraw) ctx.redraw(); else hub.redraw();
}

const theirs = () => (hub.snapshot()?.extensions || []).some((e) => /(^|:)agent-tools$/.test(e.name) && !e.disabled);
const short = (id) => (id.startsWith("core:") ? id.slice(5) : id.split("@")[0]);

async function revokeKnown() {
  if (canRevoke !== null) return canRevoke;
  try {
    const r = await fetch("/api/marketplaces", { cache: "no-store" });
    canRevoke = r.ok && (await r.json()).revoke === true;
  } catch { canRevoke = false; }
  return canRevoke;
}

function loadKit(name) {
  const k = kits.get(name);
  if (k && (k.pending || Date.now() - k.at < FRESH)) return;
  kits.set(name, { ...(k || {}), pending: true, at: k?.at || 0 });
  fetch(`/api/session/kit?session=${encodeURIComponent(name)}&days=${DAYS}`, { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null)).catch(() => null)
    .then((data) => {   // 503 — the hub still reads the journal after its start: ask again in a couple of seconds
      kits.set(name, { at: data ? Date.now() : Date.now() - FRESH + 2000, data: data || k?.data || null, pending: false });
      again(name);
    });
}

// --- the model (after agent-tools pure.js): a use is counted for the entry whose skill or server it names -------------
const calls = (u) => (u ? (u.tool || 0) + (u.command || 0) + (u.file || 0) : 0);

function hits(id, info) {
  if (info.kind === "mcp") return (k) => k.startsWith(`mcp:${id}/`);
  const p = short(id), skills = new Set(info.skills || []);
  // two entries with one plugin name (two catalogs): a skill decides; with no skill names known — by the plugin name
  return (k) => (k.startsWith(`skill:${p}:`) && (!skills.size || skills.has(k.slice(`skill:${p}:`.length))))
    || k.startsWith(`mcp:plugin:${p}:`);
}

function usage(id, info, own) {
  let count = 0, last = 0;
  const hit = hits(id, info);
  for (const [k, u] of Object.entries(own || {})) {
    if (!hit(k)) continue;
    count += calls(u);
    last = Math.max(last, u?.last || 0);
  }
  return { count, last };
}

// --- what a row says it gives: the description's first sentence (two, when the first is short), without the owner's
// service notes — a lead in capitals ("ONLY FOR …") and "risk: …" (the risk has its own label)
const CAPS = /^\s*(?:[\p{Lu}\d][\p{Lu}\d-]+[\s,:]+){2,}/u;
const SENTENCE = /(?<=[.!?])\s+(?=[\p{Lu}«"(])/u;
const ABOUT_MIN = 40;
const expanded = new Set();   // `${session}|${id}` whose whole description is open

function clean(text) {
  let t = String(text || "").replace(/\s*[([]?\brisk:[^)\].;]*[)\]]?[.;]?/giu, " ").replace(/\s+/g, " ").trim();
  if (CAPS.test(t)) t = t.replace(/^.*?[.!?](?:\s+|$)/su, "");
  return t;
}

function brief(text) {
  const parts = clean(text).split(SENTENCE);
  let out = parts[0] || "";
  if (out.length < ABOUT_MIN && parts[1]) out += " " + parts[1];
  return out;
}

// no description: what is inside it, not an empty line
function fallback(c) {
  if ((c.skills || []).length) return hub.t("web.tools.about_skills", { list: c.skills.slice(0, 4).join(", ") + (c.skills.length > 4 ? "…" : "") });
  return c.kind === "mcp" ? hub.t("web.tools.about_mcp") : "";
}

// the groups of "Add": the hub's own (its plugins and modules), the services of the settings (MCP), then each skill
// set in the settings' order. A server of an older core gives no `source`: an MCP id without ":" is the settings' one
function groupOf(id, c) {
  if (c.source === "config" || (!c.source && c.kind === "mcp" && !id.includes(":"))) return "svc";
  return id.includes("@") ? "set:" + id.slice(id.indexOf("@") + 1) : "hub";
}

function model(s, catalog, kit) {
  const own = kit?.used?.own || {};
  const mine = new Set([...(s.tools || []), ...(linked.get(s.name) || [])].filter((id) => id in catalog || (s.tools || []).includes(id)));
  const advised = new Set((s.suggest || []).map((a) => a.tool));
  const names = {};
  for (const id of Object.keys(catalog)) names[short(id)] = (names[short(id)] || 0) + 1;
  const row = (id) => {
    const c = catalog[id] || {};
    return { id, name: names[short(id)] > 1 ? id : short(id), kind: c.kind === "mcp" ? "mcp" : "skill", info: c,
             about: brief(c.description) || fallback(c), full: c.description || "", group: groupOf(id, c),
             ...usage(id, c, own) };
  };
  const byName = (a, b) => a.name.localeCompare(b.name);
  const allowed = (c) => !c.only || c.only.includes(s.name);
  const rest = Object.keys(catalog).filter((id) => !mine.has(id) && allowed(catalog[id])).map(row);
  return {
    advice: (s.suggest || []).map((a) => ({ ...row(a.tool), advice: a })),
    granted: [...mine].map(row).sort((a, b) => b.count - a.count || byName(a, b)),
    base: rest.filter((r) => r.info.base).sort(byName),
    add: rest.filter((r) => !r.info.base && !advised.has(r.id)),
    repo: (kit?.kit?.skills || []).filter((x) => x.source === "repo").length,
  };
}

// "Add" by group: the hub, the services, the sets of two plugins or more as the catalog lists them (the set's name is
// the title, so a row says only the plugin's), then the one-plugin sets together, each row naming its set; within a
// group by name
function addGroups(rows) {
  const sets = new Map();
  for (const r of rows) if (r.group.startsWith("set:")) sets.set(r.group, (sets.get(r.group) || 0) + 1);
  const home = (r) => (sets.get(r.group) === 1 ? "other" : r.group);
  const order = ["hub", "svc", ...[...sets.keys()].filter((g) => sets.get(g) > 1), "other"];
  return order.map((g) => ({ g, rows: rows.filter((r) => home(r) === g).map((r) => (g.startsWith("set:") ? { ...r, name: short(r.id) } : r))
    .sort((a, b) => a.name.localeCompare(b.name)) })).filter((x) => x.rows.length);
}

function groupTitle(g) {
  if (g === "hub") return hub.t("web.tools.grp_hub");
  if (g === "svc") return hub.t("web.tools.grp_svc");
  if (g === "other") return hub.t("web.tools.grp_other");
  return hub.t("web.tools.grp_set", { name: g.slice(4) });
}

// the small line of a row in "Add": what kind among the hub's own, the set among the one-plugin ones
function addMeta(g, r) {
  if (g === "hub") return kindOf(r);
  return g === "other" && r.group.startsWith("set:") ? hub.t("web.tools.from_set", { name: r.group.slice(4) }) : "";
}

const match = (r, q) => !q || [r.id, r.full, ...(r.info.skills || [])].join(" ").toLowerCase().includes(q.toLowerCase());

// --- presses ----------------------------------------------------------------------------------------------------------
function holderOf(id, me) {
  return (hub.snapshot()?.sessions || []).find((x) => x.name !== me && (x.tools || []).includes(id) && !GONE.includes(x.state))?.name || "";
}

async function connect(s, r) {
  const key = `${s.name}|${r.id}`, careful = (r.info.risk || []).length > 0 || (r.info.exclusive && holderOf(r.id, s.name));
  if (careful && opened.get(s.name) !== r.id) { opened.set(s.name, r.id); again(s.name); return; }
  opened.delete(s.name);
  busy.set(key, "on");
  again(s.name);
  const got = await hub.post("/api/tools/grant", { session: s.name, tool: r.id, ...(r.info.fp ? { fp: r.info.fp } : {}) });
  if (got.error) busy.delete(key);
  note.set(s.name, got.error ? hub.t("web.tools.not_connected", { tool: r.name, why: got.error })
    : got.data?.text || hub.t("web.tools.restart_note"));
  kits.delete(s.name);
  again(s.name);
}

async function disconnect(s, r) {
  const key = `${s.name}|${r.id}`;
  if (!(await revokeKnown())) {
    note.set(s.name, hub.t("web.tools.revoke_old", { cmd: `hub tools revoke ${s.name} ${r.id}` }));
    again(s.name);
    return;
  }
  const kids = executorsWith(s, r.id);
  if (kids.length && opened.get(s.name) !== `off:${r.id}`) { opened.set(s.name, `off:${r.id}`); again(s.name); return; }
  opened.delete(s.name);
  busy.set(key, "off");
  again(s.name);
  const got = await hub.post("/api/tools/revoke", { session: s.name, tool: r.id });
  if (got.error) busy.delete(key);
  note.set(s.name, got.error ? hub.t("web.tools.not_disconnected", { tool: r.name, why: got.error }) : got.data?.text || "");
  kits.delete(s.name);
  again(s.name);
}

const executorsWith = (s, id) => (hub.snapshot()?.sessions || [])
  .filter((x) => x.raised_by === s.name && (x.tools || []).includes(id) && !GONE.includes(x.state)).map((x) => x.name);

async function dismiss(s, r) {
  const got = await hub.post("/api/tools/suggest", { session: s.name, tool: r.id, action: "dismiss" });
  if (got.error) { note.set(s.name, got.error); again(s.name); }
}

// --- drawing ----------------------------------------------------------------------------------------------------------
function when(ts) {
  const d = new Date(ts * 1000), now = new Date();
  if (d.toDateString() === now.toDateString()) return hub.t("web.tools.today");
  const y = new Date(now);
  y.setDate(now.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return hub.t("web.tools.yesterday");
  return d.toLocaleDateString(hub.locale, { day: "2-digit", month: "2-digit" });
}

function used(r, kit) {
  if (!kit) return "";
  if (r.count) return hub.t("web.tools.used", { count: r.count, when: when(r.last) });
  return r.last ? hub.t("web.tools.unused_since", { days: DAYS, when: when(r.last) }) : hub.t("web.tools.unused");
}

function kindOf(r) {
  return r.kind === "mcp" ? hub.t("web.tools.kind_mcp") : hub.t("web.tools.kind_skills");
}

// the risk in the page's words (the core's own risk labels, js/dom.js RISKS), a word it does not know as it is
const RISK_KEYS = { money: "web.dom.risk_money", prod: "web.dom.risk_prod", external: "web.dom.risk_external",
  "owner-data": "web.dom.risk_owner_data", code: "web.dom.risk_code" };
function riskTag(r) {
  const words = (r.info.risk || []).map((x) => (RISK_KEYS[x] ? hub.t(RISK_KEYS[x]) : x));
  return words.length ? [el("span", "tl-risk", words.join(", "))] : [];
}

function details(s, r) {
  const d = el("div", "tl-open");
  const runs = r.info.runs || [];
  if (runs.length) d.append(el("p", null, hub.t("web.tools.runs", { list: runs.join("; ") })));
  const holder = r.info.exclusive ? holderOf(r.id, s.name) : "";
  if (holder) d.append(el("p", null, hub.t("web.tools.holder", { name: holder })));
  d.append(el("p", "tl-sub", hub.t("web.tools.restart_note")));
  const yes = el("button", "btn primary", hub.t("web.tools.connect"));
  yes.type = "button";
  yes.addEventListener("click", () => connect(s, r));
  const no = el("button", "btn", hub.t("web.tools.cancel"));
  no.type = "button";
  no.addEventListener("click", () => { opened.delete(s.name); again(s.name); });
  const b = el("div", "tl-btns");
  b.append(yes, no);
  d.append(b);
  return d;
}

function sw(s, r, on, locked) {
  const b = el("button", "tl-sw" + (on ? " on" : ""));
  b.type = "button";
  b.setAttribute("role", "switch");
  b.setAttribute("aria-checked", String(on));
  b.setAttribute("aria-label", hub.t(on ? "web.tools.switch_off" : "web.tools.switch_on", { tool: r.name }));
  b.disabled = !!locked;
  if (!locked) b.addEventListener("click", () => (on ? disconnect(s, r) : connect(s, r)));
  return b;
}

// what it gives, in two lines at most; "more" (next to the row's small line) opens the whole description as the owner
// wrote it — offered when the description has more than the row shows: more sentences, or lines the clamp hides
function aboutOf(s, r) {
  const key = `${s.name}|${r.id}`, whole = expanded.has(key);
  const p = el("span", "tl-about" + (whole ? " tl-whole" : ""), whole ? r.full : r.about);
  if (!r.full) return [p, null];
  const more = el("button", "tl-more", hub.t(whole ? "web.tools.less" : "web.tools.more"));
  more.type = "button";
  more.setAttribute("aria-expanded", String(whole));
  more.addEventListener("click", () => { if (whole) expanded.delete(key); else expanded.add(key); again(s.name); });
  if (!whole && r.full.replace(/\s+/g, " ").trim() === r.about) {   // the same text: only the clamp can hide some of it
    requestAnimationFrame(() => { if (p.isConnected && p.scrollHeight <= p.clientHeight + 1) more.remove(); });
  }
  return [p, more];
}

function line(s, r, { on, locked, sub, add, idle }) {
  const st = busy.get(`${s.name}|${r.id}`);
  const row = el("div", "tl-row" + (st ? " tl-wait" : ""));
  row.dataset.tool = r.id;
  row.title = r.id;
  const n = el("div", "tl-n");
  const b = el("b");
  b.append(el("span", "tl-name", r.name), ...riskTag(r));
  const [about, more] = r.about ? aboutOf(s, r) : [null, null];
  n.append(b, ...(about ? [about] : []));
  const meta = st ? hub.t(st === "on" ? "web.tools.connecting" : "web.tools.disconnecting") : sub;
  if (meta || more) {
    const small = el("small", null, meta || "");
    if (!st && idle) small.classList.add("tl-idle");   // connected and not used in the period: a hint it may go
    if (more) small.append(...(meta ? [" "] : []), more);
    n.append(small);
  }
  row.append(n);
  if (add) {
    const go = el("button", "btn", hub.t("web.tools.connect"));
    go.type = "button";
    go.disabled = !!st;
    go.addEventListener("click", () => connect(s, r));
    row.append(go);
  } else row.append(sw(s, r, st ? st === "on" : on, locked || !!st));
  const box = el("div", "tl-item");
  box.append(row);
  if (opened.get(s.name) === r.id) box.append(details(s, r));
  if (opened.get(s.name) === `off:${r.id}`) box.append(offDetails(s, r));
  return box;
}

function offDetails(s, r) {
  const d = el("div", "tl-open");
  d.append(el("p", null, hub.t("web.tools.off_kids", { list: executorsWith(s, r.id).join(", ") })));
  const yes = el("button", "btn", hub.t("web.tools.disconnect"));
  yes.type = "button";
  yes.addEventListener("click", () => disconnect(s, r));
  const no = el("button", "btn quiet", hub.t("web.tools.cancel"));
  no.type = "button";
  no.addEventListener("click", () => { opened.delete(s.name); again(s.name); });
  const b = el("div", "tl-btns");
  b.append(yes, no);
  d.append(b);
  return d;
}

function advice(s, r) {
  const box = line(s, r, { add: true, sub: `${kindOf(r)}${(r.info.skills || []).length ? ": " + r.info.skills.slice(0, 3).join(", ") : ""}` });
  box.classList.add("tl-advice");
  const why = el("p", "tl-sub", r.advice.why === "owner_named" && r.advice.quote ? hub.t("web.tools.why_named", { quote: r.advice.quote })
    : hub.t("web.tools.why_file"));
  const no = el("button", "btn quiet", hub.t("web.tools.dismiss"));
  no.type = "button";
  no.addEventListener("click", () => dismiss(s, r));
  const foot = el("div", "tl-btns");
  foot.append(why, no);
  box.append(foot);
  return box;
}

function group(title, rows) {
  if (!rows.length) return [];
  return [el("div", "tl-grp", title), ...rows];
}

// the search field and the catalog fold live across snapshots: a new field loses the focus and the caret
function parts(root, name) {
  if (root._tl && root._tl.name === name) return root._tl;
  const top = el("div", "tl-top"), fold = el("details", "tl-add"), sum = el("summary"), list = el("div");
  const q = el("input", "tl-q");
  q.type = "search";
  q.placeholder = hub.t("web.tools.search_link");
  q.setAttribute("aria-label", hub.t("web.tools.search_link"));
  q.value = query.get(name) || "";
  q.addEventListener("input", (e) => {
    if (e.inputType === "insertFromPaste") pasted.add(name);
    query.set(name, q.value);
    again(name);
  });
  fold.open = true;
  fold.append(sum, q, list);
  const box = el("div", "tl");
  box.append(top, fold);
  root.replaceChildren(box);
  root._tl = { name, top, sum, list, q };
  fields.set(name, q);
  return root._tl;
}

function render(root, snap, ctx) {
  const s = ctx.session;
  if (!s) return;
  asides.set(s.name, ctx);
  if (!want.has(s.name) || theirs()) { root.replaceChildren(); root._tl = null; return; }
  loadKit(s.name);
  const kit = kits.get(s.name)?.data || null;
  for (const [key, st] of busy) {   // the snapshot shows the press's outcome: the wait is over
    const [n, id] = key.split("|");
    if (n === s.name && (s.tools || []).includes(id) === (st === "on")) busy.delete(key);
  }
  for (const id of linked.get(s.name) || []) if ((s.tools || []).includes(id)) linked.get(s.name).delete(id);
  const m = model(s, snap.catalog || {}, kit);
  const p = parts(root, s.name);
  const head = el("div", "tl-head");
  const x = el("button", "tl-x", "×");
  x.type = "button";
  x.title = x.ariaLabel = hub.t("web.tools.close");
  x.addEventListener("click", () => { want.delete(s.name); ctx.close(); });
  head.append(el("h3", null, hub.t("web.tools.panel_title")), x);
  const sub = el("div", "tl-sub", hub.t("web.tools.panel_sub", { count: m.granted.length })
    + (kit ? ` (${hub.t("web.tools.panel_used", { days: DAYS, count: m.granted.filter((r) => r.count > 0).length })})` : ""));
  const kitLink = el("a", "tl-link", hub.t("web.tools.details"));
  kitLink.href = "#/kit/" + encodeURIComponent(s.name);
  sub.append(" ", kitLink);
  p.top.replaceChildren(head, sub, ...(note.get(s.name) ? [el("div", "tl-note", note.get(s.name))] : []),
    ...group(hub.t("web.tools.grp_advice"), m.advice.map((r) => advice(s, r))),
    ...group(hub.t("web.tools.grp_on"), m.granted.map((r) => line(s, r, { on: true, idle: !!kit && r.count === 0,
      sub: [kindOf(r), used(r, kit)].filter(Boolean).join(", ") }))),
    ...(m.granted.length ? [] : [el("div", "tl-sub", hub.t("web.tools.none_own"))]),
    ...group(hub.t("web.tools.grp_base"), m.base.map((r) => line(s, r, { on: true, locked: true, sub: hub.t("web.tools.base") }))),
    ...(m.repo ? [el("div", "tl-sub", hub.t("web.tools.repo", { count: m.repo }))] : []));
  const q = query.get(s.name) || "";
  p.sum.textContent = hub.t("web.tools.grp_add", { count: m.add.length });
  if (isLink(q)) {   // a GitHub link: its repo's plugins in place of the list (link.js)
    p.list.replaceChildren(link.view(s, q, pasted.delete(s.name)));
    if (openNow.delete(s.name) && !ctx.isOpen()) ctx.open();
    return;
  }
  const found = m.add.filter((r) => match(r, q));
  p.list.replaceChildren(...addGroups(found).flatMap(({ g, rows }) => [el("div", "tl-grp tl-grp2", groupTitle(g)),
    ...rows.map((r) => line(s, r, { add: true, sub: addMeta(g, r) }))]),
    ...(q && !found.length ? [el("div", "tl-sub", hub.t("web.tools.search_none", { query: q }))] : []));
  if (openNow.delete(s.name) && !ctx.isOpen()) ctx.open();
}

function open(name) {
  want.add(name);
  const ctx = asides.get(name);
  if (ctx) openNow.add(name);   // only a drawn session's panel opens: a stale mark would pop it open on a later visit
  // the panel may count as open already (a wide screen keeps it open) while its slot was empty: draw it now as well
  if (ctx) { ctx.open(); ctx.redraw?.(); } else hub.redraw();
}

// the hooks link.js works through: the panel's field, note, "connecting" mark and its own "Connect" of a catalog row
function linkHooks() {
  const clear = (s) => {
    query.delete(s.name);
    const field = fields.get(s.name);
    if (field) field.value = "";
  };
  const say = (s, text) => { if (text) note.set(s.name, text); else note.delete(s.name); };
  const pending = (s, tool) => {
    if (!linked.has(s.name)) linked.set(s.name, new Set());
    linked.get(s.name).add(tool);
    busy.set(`${s.name}|${tool}`, "on");
    kits.delete(s.name);
    again(s.name);
  };
  const connectId = (s, id) => {
    const m = model(s, hub.snapshot()?.catalog || {}, kits.get(s.name)?.data || null);
    const r = [...m.add, ...m.advice].find((x) => x.id === id);
    clear(s);
    if (r) connect(s, r); else again(s.name);
  };
  return { again, clear, say, pending, connect: connectId };
}

export default function register(h) {
  hub = h;
  link = createLink(hub, linkHooks());
  hub.addStyle("tools.css");
  hub.addSlot("session.aside", { id: "tools", title: hub.t("web.tools.panel_title"), opener: false, render });
  // "More" → "Tools" and the band's "All tools" (js/toolsuggest.js): taken here, so the page does not fall back to
  // "Skills and MCP"
  // With agent-tools on, the page goes on to "Skills and MCP" (its panel has its own button in the header)
  addEventListener("hub-tools-open", (e) => { if (!theirs()) { e.preventDefault(); open(e.detail); } });
}
