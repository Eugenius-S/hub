// A chat's "Files" panel: the files of this chat — what the agent sent, wrote, named in its answers (and its executors'
// answers in its feed), and what you attached to it. Opened by the item "Files" of the chat's "More" menu (Plugin API
// 1.48, hub.addSessionAction), closed by its ×, Esc or the same item; an open panel stays open from chat to chat on a
// wide screen (the browser remembers it) and shows the chat's own files. A document opens in the panel itself — the
// embedded "Files" window; an html report, a phone app's file, a picture — the way the section opens them.
import * as lib from "./lib.js";

const KEY = "hub.files.panel";
const GATHER_MS = 3000, GATHER_TRIES = 40;   // while the history is gathered: again every 3 s, two minutes at most
const wide = matchMedia("(min-width: 761px)");   // a narrow screen opens the panel over the feed, only by the item
let hub = null;
const el = (...a) => hub.el(...a);
const ctxs = new Map();   // session -> the panel's ctx of its last draw (open, close, isOpen, redraw)
const boxes = new Map();  // session -> its panel {root, q, data, items, file}

const flag = () => localStorage.getItem(KEY) === "1";
const inApp = () => document.documentElement.classList.contains("in-app");
const shown = (name) => flag() && !!ctxs.get(name)?.isOpen?.() && boxes.has(name);   // on the screen now

function drop(name) {
  const b = boxes.get(name);
  if (b) clearTimeout(b.again);
  boxes.delete(name);
}

function setOpen(name, on) {
  localStorage.setItem(KEY, on ? "1" : "0");
  const ctx = ctxs.get(name);
  if (on) ctx?.open();
  else {
    const root = boxes.get(name)?.root;
    drop(name);
    root?.replaceChildren();
    // another element of the panel was behind "Files": it comes back; nothing else there — the panel closes
    const others = [...(root?.parentElement?.children || [])].some((n) => n !== root && n.childNodes.length);
    if (!others) ctx?.close();
  }
  ctx?.redraw?.();
  hub.redraw();   // the "More" menu shows the item checked or not
}

async function load(b, name, page = 0) {
  const mine = (b.asked = (b.asked || 0) + 1);
  const got = await lib.load({ session: name, type: b.q.type, q: b.q.q, sort: b.q.sort, snap: page ? b.data?.snap : null, page });
  if (mine !== b.asked || boxes.get(name) !== b || !flag()) return;   // a newer question, or the panel was closed
  if (got.expired) return load(b, name);
  b.data = got;
  b.items = page ? b.items.concat(got.items || []) : got.items || [];
  if (!b.file) paint(b, name);   // an open document stays: its list waits behind it
  const p = got.progress, more = got.building || (p && (!p.live || p.done < p.total));
  clearTimeout(b.again);
  // the server's own read (no tiles at all yet) is not counted: the tries are for a gathering that shows what it has
  if (more && !page && (got.building || (b.tries = (b.tries || 0) + 1) < GATHER_TRIES)) {
    b.again = setTimeout(() => boxes.get(name) === b && flag() && load(b, name), GATHER_MS);
  }
}

function openFile(b, it, name) {
  const html = /\.html?$/i.test(it.name);   // its /render page is not framed under the hub page (EXTENDING.md)
  if (it.kind === "image" || it.kind === "media" || !it.files || html || inApp()) return lib.open(it, b.items, hub);
  b.file = it;   // a document: the embedded "Files" window right in the panel
  paint(b, name);
}

function fileView(b, name) {
  const wrap = el("div", "flib-pfile");
  const bar = el("div", "flib-ptop");
  const back = el("button", "flib-ib");
  back.type = "button";
  back.setAttribute("aria-label", hub.t("web.library.back"));
  back.append(hub.icon("back"));
  back.addEventListener("click", () => { b.file = null; paint(b, name); });
  const out = el("a", "flib-ib");
  out.href = lib.openInFiles(b.file, name);
  out.target = "_blank";
  out.rel = "noopener";
  out.setAttribute("aria-label", hub.t("web.library.open_in_files"));
  out.title = hub.t("web.library.open_in_files");
  out.append(hub.icon("open"));
  bar.append(back, el("span", "flib-pname", b.file.name), out);
  const frame = el("iframe", "flib-frame");
  frame.src = `${lib.openInFiles(b.file, name)}&embed=1&chrome=hub`;
  frame.title = b.file.name;
  wrap.append(bar, frame);
  return wrap;
}

// the list's frame is built once: the search field keeps its focus and text while the list under it changes
function shell(b, name) {
  const wrap = el("div", "flib-plist");
  const bar = el("div", "flib-ptop");
  const close = el("button", "flib-ib");
  close.type = "button";
  close.setAttribute("aria-label", hub.t("web.library.close"));
  close.title = hub.t("web.library.close");
  close.append(hub.icon("close"));
  close.addEventListener("click", () => setOpen(name, false));
  const count = el("span", "flib-n");
  bar.append(el("span", "flib-pname", hub.t("web.library.title")), count, close);
  const tools = el("div", "flib-ptools");
  const search = el("input", "flib-psearch");
  search.type = "search";
  search.placeholder = hub.t("web.library.search_here");
  search.setAttribute("aria-label", hub.t("web.library.search_here"));
  search.addEventListener("input", () => { b.q.q = search.value.trim(); load(b, name); });
  const sort = el("select", "flib-select");
  sort.setAttribute("aria-label", hub.t("web.library.sort"));
  const names = { new: hub.t("web.library.sort_new"), old: hub.t("web.library.sort_old"), name: hub.t("web.library.sort_name") };
  for (const k of ["new", "old", "name"]) { const o = el("option", null, names[k]); o.value = k; sort.append(o); }
  sort.addEventListener("change", () => { b.q.sort = sort.value; load(b, name); });
  tools.append(search, sort);
  const tabs = el("div"), list = el("div", "flib-list"), foot = el("div", "flib-pfoot");
  wrap.append(bar, tools, tabs, list, foot);
  return { wrap, count, tabs, list, foot };
}

function state(b) {
  const d = b.data;
  if (!d) return null;
  if (d.off) return el("div", "flib-empty", hub.t("web.library.off"));
  if (d.error) {
    const box = el("div", "flib-empty");
    const again = el("button", "btn quiet", hub.t("web.library.retry"));
    again.type = "button";
    again.addEventListener("click", () => load(b, b.name));
    box.append(el("p", null, hub.t("web.library.failed")), again);
    return box;
  }
  const p = d.progress;
  if (d.building || (p && (!p.live || p.done < p.total))) {
    if (!b.items.length) return el("div", "flib-note", hub.t("web.library.gathering", { done: p?.done || 0, total: p?.total || 0 }));
    return null;
  }
  if (!b.items.length) return el("div", "flib-empty", b.q.q ? hub.t("web.library.none_found") : hub.t("web.library.empty_chat"));
  return null;
}

function fill(b, name) {
  const s = b.shell;
  s.count.textContent = b.data?.counts ? String(b.data.counts.all) : "";
  s.tabs.replaceChildren(lib.tabs(hub, b.data?.counts, b.q.type, (k) => { b.q.type = k; load(b, name); }));
  const note = state(b);
  const rows = note ? [note] : [];
  let day = null;
  for (const it of note ? [] : b.items) {
    const d = new Date(it.ts * 1000).toLocaleDateString(hub.locale, { day: "numeric", month: "long" });
    if (d !== day && b.q.sort !== "name") { day = d; rows.push(el("div", "flib-day", d)); }
    rows.push(lib.tile(hub, it, { list: () => b.items, row: true, agent: !!it.by && it.by !== name,
      onOpen: (x) => openFile(b, x, name) }));
  }
  s.list.replaceChildren(...rows);
  const foot = [];
  if (!note && b.data?.more) {   // a chat with more files than a page: the next ones on a press
    const more = el("button", "btn quiet flib-pmore", hub.t("web.library.show_more"));
    more.type = "button";
    more.addEventListener("click", () => load(b, name, (b.data.page || 0) + 1));
    foot.push(more);
  }
  const all = el("button", "flib-pall", hub.t("web.library.all_of_agent"));
  all.type = "button";
  all.addEventListener("click", () => hub.go("files", { group: "agent:" + (b.items[0]?.agent || name) }));
  foot.push(all);
  s.foot.replaceChildren(...foot);
}

function paint(b, name) {
  if (b.file) return b.root.replaceChildren(fileView(b, name));
  b.shell = b.shell || shell(b, name);
  if (b.root.firstChild !== b.shell.wrap) b.root.replaceChildren(b.shell.wrap);
  fill(b, name);
}

function render(root, snap, ctx) {
  const name = ctx.session?.name;
  if (!name) return;
  ctxs.set(name, ctx);
  root.dataset.session = name;
  if (!flag()) { if (root.childNodes.length) root.replaceChildren(); drop(name); return; }
  let b = boxes.get(name);
  if (!b || b.root !== root) {
    drop(name);
    b = { root, name, q: { type: "all", q: "", sort: "new" }, data: null, items: [], file: null };
    boxes.set(name, b);
    root.classList.add("flib-panel");
    paint(b, name);
    load(b, name);
    // remembered open on a wide screen (another chat, a reload): in front of another plugin's panel, as when opened —
    // only while the panel is on the screen (closed by its grip, it stays closed)
    if (wide.matches) queueMicrotask(() => { const c = ctxs.get(name); if (c?.isOpen?.()) c.open(); });
  }
}

export default function registerPanel(h) {
  hub = h;
  hub.addSlot("session.aside", { id: "files", opener: false, title: () => hub.t("web.library.title"), render });
  hub.addSessionAction({ id: "files", label: () => hub.t("web.library.title"), checked: (s) => shown(s.name),
    run(s) { setOpen(s.name, !shown(s.name)); } });   // checked but not on the screen (the grip closed it): opens
  addEventListener("keydown", (e) => {   // Esc closes the panel it is pressed in (the lightbox takes it first)
    if (e.key !== "Escape" || e.defaultPrevented || document.querySelector(".lightbox:not([hidden]), #flib-viewer")) return;
    const name = document.activeElement?.closest?.(".flib-panel")?.dataset.session;
    if (name && flag()) setOpen(name, false);
  });
}
