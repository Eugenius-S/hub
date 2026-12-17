// The player of "Files" in the site demo (tools/sitedemo/files.py): the page of "Files" runs on its recording, with no
// server. It runs first in <head>, before the page's scripts, and answers what the page asks — /i18n.json, /api/*, the
// pictures of /raw — from window.__demoFiles; nothing goes to any network.
//
// The hub page links here as to the hub's own "Files": /open?path=…[&cwd=…][&session=…] (a step's file) and /#/<root>/
// <path> (a path in a message); `hl` names the language of the hub page the link came from (its player adds it).
(() => {
  "use strict";
  const F = window.__demoFiles;
  if (!F) return;
  const RealDate = Date, here = new URL(location.href);
  const REFUSAL = F.refusal || "This is a demo: here the agents follow a script. Install Hub to talk to yours.";
  const enc = encodeURIComponent;
  const home = (lang) => (lang === "en" ? "/" : `/${lang}/`);
  const hl = here.searchParams.get("hl");
  const lang = (F.langs || []).includes(hl) ? hl : F.lang;

  // ---- /open: the file the link names, as the server finds it (an absolute path, or one in the folder `cwd`), opened
  // at its root; the page of the link's language
  function opened() {
    const q = here.searchParams, path = q.get("path") || "";
    const parts = [];
    for (const p of (path.startsWith("/") ? path : `${q.get("cwd") || ""}/${path}`).split("/")) {
      if (p === "..") parts.pop();
      else if (p && p !== ".") parts.push(p);
    }
    const abs = `/${parts.join("/")}`;
    const [root, base] = Object.entries(F.roots || {}).filter(([, b]) => abs === b || abs.startsWith(`${b}/`))
      .sort((a, b) => b[1].length - a[1].length)[0] || [];
    const keep = new URLSearchParams();
    if (/^\d+$/.test(q.get("line") || "")) keep.set("line", q.get("line"));
    for (const k of ["session", "theme"]) if (q.get(k)) keep.set(k, q.get(k));
    const tail = root == null ? "" : [root, ...abs.slice(base.length).split("/").filter(Boolean)].map(enc).join("/");
    return `${home(lang)}${hl ? `?hl=${enc(hl)}` : ""}#/${tail}${keep.size ? `?${keep}` : ""}`;
  }
  if (location.pathname.startsWith("/open")) { location.replace(opened()); return; }
  if (lang !== F.lang) { location.replace(home(lang) + location.search + location.hash); return; }

  // ---- storage: in memory, one per load (the theme chosen, the comments panel): nothing outlives the page
  class Memory {
    constructor() { this.m = new Map(); }
    get length() { return this.m.size; }
    key(i) { return [...this.m.keys()][i] ?? null; }
    getItem(k) { return this.m.has(String(k)) ? this.m.get(String(k)) : null; }
    setItem(k, v) { this.m.set(String(k), String(v)); }
    removeItem(k) { this.m.delete(String(k)); }
    clear() { this.m.clear(); }
  }
  for (const name of ["localStorage", "sessionStorage"]) {
    try { Object.defineProperty(window, name, { value: new Memory(), configurable: true }); } catch { /* as it is */ }
  }

  // ---- the clock: "now" is the time of the recording plus the time since the page opened ("changed 2 min ago" stays so)
  const offset = F.at ? F.at * 1000 - RealDate.now() : 0;
  class DemoDate extends RealDate {
    constructor(...a) { if (a.length) super(...a); else super(RealDate.now() + offset); }
    static now() { return RealDate.now() + offset; }
  }
  window.Date = DemoDate;

  // ---- the answers: an address looked up with its query decoded and sorted (tools/sitedemo/files.py norm)
  const key = (url) => `${url.pathname}?${[...url.searchParams].sort((a, b) => (a[0] === b[0] ? (a[1] < b[1] ? -1 : 1)
    : (a[0] < b[0] ? -1 : 1))).map(([k, v]) => `${k}=${v}`).join("&")}`;
  const ours = (url) => url.origin === location.origin &&
    (url.pathname.startsWith("/api/") || url.pathname === "/i18n.json" || url.pathname === "/raw" || url.pathname === "/open");
  const json = (v, status = 200) => new Response(JSON.stringify(v), { status, headers: { "Content-Type": "application/json" } });
  // for the tests: what the page asked, what it got and whether the recording had it (a server's own 404 is recorded too)
  const log = [];

  function respond(method, url) {
    if (url.pathname === "/i18n.json") return [json(F.i18n), true];
    if (method !== "GET") return [json({ error: REFUSAL, code: "demo" }, 403), false];   // a comment, an edit: the story's only
    const hit = F.http[key(url)];
    if (hit) return [new Response(hit[2], { status: hit[0], headers: { "Content-Type": hit[1] || "application/json" } }), true];
    return [json({ error: REFUSAL, code: "demo" }, 404), false];
  }

  const realFetch = window.fetch.bind(window);
  window.fetch = async (input, init = {}) => {
    const req = input instanceof Request ? input : null;
    const url = new URL(req ? req.url : String(input), location.href);
    if (!ours(url)) return realFetch(input, init);
    const method = (init.method || req?.method || "GET").toUpperCase();
    await new Promise((r) => setTimeout(r, 30));
    const [r, known] = respond(method, url);
    log.push([method, url.pathname + url.search, r.status, known]);
    return r;
  };

  // ---- pictures (<img src="/raw?…">) and downloads (<a href="/raw?…&download=1">) from the recording, never the network
  const EMPTY = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==";
  const picture = (v) => {
    let url;
    try { url = new URL(String(v), location.href); } catch { return v; }
    if (!ours(url)) return v;
    const hit = F.http[key(url)];
    log.push(["IMG", url.pathname + url.search, hit ? hit[0] : 404, !!hit]);
    return hit && /svg/.test(hit[1] || "") ? `data:image/svg+xml;charset=utf-8,${enc(hit[2])}` : EMPTY;
  };
  for (const El of [HTMLImageElement, HTMLMediaElement, HTMLSourceElement]) {
    const own = Object.getOwnPropertyDescriptor(El.prototype, "src");
    if (own) Object.defineProperty(El.prototype, "src", {
      configurable: true, get() { return own.get.call(this); }, set(v) { own.set.call(this, picture(v)); },
    });
  }
  const setAttr = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (name, value) {
    const media = this instanceof HTMLImageElement || this instanceof HTMLMediaElement || this instanceof HTMLSourceElement;
    return setAttr.call(this, name, media && name === "src" ? picture(value) : value);
  };

  // ---- the hub: the page of the hub this "Files" belongs to (the previous port, or the address the build was given),
  // in the language of this page
  const port = Number(location.port || (location.protocol === "https:" ? 443 : 80));
  const HUB = F.origins?.hub || `${location.protocol}//${location.hostname}:${port - 1}`;
  document.documentElement.dataset.hubPort = String(port - 1);
  // the page builds its links to the hub from that port (files.js: "Hub", a session's page): on a site the address the
  // build was given goes into the link itself, so its hover and a new tab show it, not this host's port - 1 (":442")
  const PORT_HUB = `${location.protocol}//${location.hostname}:${port - 1}`;
  const toHub = (a) => {
    const href = a.getAttribute("href") || "";
    if (HUB === PORT_HUB || !href.startsWith(`${PORT_HUB}/`)) return;
    const rest = href.slice(PORT_HUB.length);
    setAttr.call(a, "href", HUB + (rest === "/" ? home(F.lang) : rest));
  };
  new MutationObserver((changes) => {
    for (const c of changes) {
      if (c.type === "attributes") { if (c.target.matches?.("a[href]")) toHub(c.target); continue; }
      for (const n of c.addedNodes) {
        if (n.nodeType !== 1) continue;
        if (n.matches("a[href]")) toHub(n);
        n.querySelectorAll("a[href]").forEach(toHub);
      }
    }
  }).observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ["href"] });
  addEventListener("click", (e) => {
    const a = e.target.closest?.("a[href]");
    if (!a) return;
    const url = new URL(a.href, location.href);
    if (url.origin !== location.origin && url.port === String(port - 1) && url.pathname === "/") {
      a.href = HUB + home(F.lang);   // "Hub": its page, not an address of this machine
    } else if (url.origin === location.origin && url.pathname === "/raw") {
      e.preventDefault();   // "Download": the recorded text of the file as a file of the browser
      const read = F.http[key(new URL(`/api/read?path=${enc(url.searchParams.get("path") || "")}&root=${enc(url.searchParams.get("root") || "")}`, location.href))];
      const text = read ? JSON.parse(read[2]).text : null;
      if (text == null) return;
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
      link.download = (url.searchParams.get("path") || "file").split("/").pop();
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    }
  }, true);

  // ---- the rest of the ways out: none
  navigator.sendBeacon = () => true;
  window.WebSocket = function () { throw new Error("the demo has no server"); };
  const xopen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) {
    if (ours(new URL(String(url), location.href))) throw new Error("the demo has no server");
    return xopen.call(this, method, url, ...rest);
  };

  window.__demoFilesLog = log;
})();
