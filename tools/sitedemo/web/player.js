// The player of the site demo (spec d3646897 §3.1–3.2): the hub's own page runs on a recording, with no server. It runs
// first in <head>, before the page's scripts, and answers everything the page asks its hub — /i18n.json, /api/*, the
// stream — from window.__demoPack (tools/sitedemo/bundle.py). Nothing goes to any network: the page's own files are
// plain files of the same folder, and the CSP of index.html keeps every other address out.
//
// The pack: passes — one per combination of the story's branches — each a list of scenes with the stream messages
// recorded in it (whole sections), the other answers, the feeds of every session at its end and the snapshot at its end.
// A scene with a trigger (the page's request that starts it, e.g. an answer to a card) plays when the page sends that
// request; the branch is the one whose key the request names, else the first.
//
// The pack comes in two parts (tools/sitedemo/packing.py, split): the script in <head> holds the opening — the scenes the
// page opens on, of the first pass, the other scenes as their ids (and what the page may read of them first) — and
// names the rest (P.rest: every pass whole, its repeated parts once, packing.packed) and the page strings (P.i18n_url). The rest is fetched after the page has loaded, or at once when
// the page asks what only it holds; until then the page's reads are answered from the opening when it has their exact
// answer, and anything else waits for the rest.
(() => {
  "use strict";
  const P = window.__demoPack;
  if (!P) return;
  const RealDate = Date, realFetch = window.fetch.bind(window), RealES = window.EventSource;
  // what the page says when the visitor sends words of their own (the pack carries it in the page's language)
  const DEMO_REFUSAL = P.refusal || "This is a demo: here the agents follow a script. Install Hub to talk to yours.";
  // the landing's dialog (x=1, stage.js): its close button sits at the bottom right over the page (faces.css)
  if (new URLSearchParams(location.search).get("x") === "1") document.documentElement.dataset.demoX = "1";

  // ---- a hub seen from the phone app: the page looks as the Hub app shows it (first-paint.js reads the User-Agent:
  // html.in-app app-switch; sidebar.js finds the app's channel for the row of hubs) — nothing of the page changes.
  // Nora's hub on the stage's phone (?app=1) is seen so too: its list under "Hub ▾" and ☰ at the top, as the app has it
  const agent = P.agent || (new URLSearchParams(location.search).has("app") ? P.appAgent : null);
  if (agent) {
    try { Object.defineProperty(navigator, "userAgent", { get: () => agent, configurable: true }); } catch { /* as it is */ }
    window.hubSwitch = { postMessage() {} };
  }

  // ---- "Files": the folder files/ of the demo on an address of its own, as the hub's "Files" is a process on its own
  // port — the next port of this page's (a local show), or the address the build was given (a site: the page takes
  // it by window.__hubFilesOrigin, static/js/origin.js). A link there carries the language of this page (hl)
  const ownPort = Number(location.port || (location.protocol === "https:" ? 443 : 80));
  const FILES_ORIGIN = P.origins?.files || `${location.protocol}//${location.hostname}:${ownPort + 1}`;
  const FILES_PORT = Number(new URL(FILES_ORIGIN).port || (FILES_ORIGIN.startsWith("https:") ? 443 : 80));
  if (P.origins?.files) window.__hubFilesOrigin = P.origins.files;
  const toFiles = (e) => {
    const a = e.target.closest?.("a[href]");
    if (!a || !a.href.startsWith(`${FILES_ORIGIN}/`)) return;
    const url = new URL(a.href);
    if (!url.searchParams.has("hl")) url.searchParams.set("hl", P.lang || "en");
    a.href = url.href;
  };
  addEventListener("click", toFiles, true);
  addEventListener("auxclick", toFiles, true);

  // ---- storage: in memory, one per window load — nothing of the demo outlives the page or leaks between windows
  class Memory {
    constructor() { this.m = new Map(); }
    get length() { return this.m.size; }
    key(i) { return [...this.m.keys()][i] ?? null; }
    getItem(k) { return this.m.has(String(k)) ? this.m.get(String(k)) : null; }
    setItem(k, v) { this.m.set(String(k), String(v)); }
    removeItem(k) { this.m.delete(String(k)); }
    clear() { this.m.clear(); }
  }
  const stored = P.storage || {};
  for (const name of ["localStorage", "sessionStorage"]) {
    const mem = new Memory();
    for (const [k, v] of Object.entries(stored[name] || {})) mem.setItem(k, v);
    try { Object.defineProperty(window, name, { value: mem, configurable: true }); } catch { /* the page keeps the real one */ }
  }

  // ---- the clock: "now" on the page is the recording's time plus the time since the scene began. It runs: the page's
  // own waits and retries count on it (a clock that stands leaves a feed "Loading…" for good). It never goes back: the
  // page measures its short waits by it (a redraw held while a button is down or the feed scrolls, a receipt's wait),
  // and a clock set back by the minute a visitor lingered over a scene would stretch each by that minute — words sent
  // as a scene starts stay "sending". A scene that starts later than it did in the recording moves the recording on
  // instead: every time of it the page is given (later) is that much later, so its rows still come "just now"
  let offset = 0, shift = 0, anchored = false;
  const anchor = (at) => {
    if (!at) return;
    const want = (at + shift) * 1000 - RealDate.now();
    if (!anchored || want >= offset) offset = want;
    else shift += (offset - want) / 1000;
    anchored = true;
  };
  // the times of the recording are seconds of its day (scene.at): a number within a day of it is a time ("ts",
  // "delivered_at", "since", …; tests/test_site_demo.py checks no other number of a pack is there)
  const ats = P.passes.flatMap((p) => p.scenes.map((s) => s.at)).filter(Boolean);
  const DAY_LO = Math.min(...ats) - 86400, DAY_HI = Math.max(...ats) + 86400;
  const moved = (v) => {
    if (typeof v === "number") return v >= DAY_LO && v <= DAY_HI ? v + shift : v;
    if (Array.isArray(v)) return v.map(moved);
    if (!v || typeof v !== "object") return v;
    const o = {};
    for (const k of Object.keys(v)) o[k] = moved(v[k]);
    return o;
  };
  // a text of the recording (JSON) as the page gets it: its times moved on with the clock
  const later = (text) => {
    if (!shift || typeof text !== "string" || !/^\s*[[{]/.test(text)) return text;
    try { return JSON.stringify(moved(JSON.parse(text))); } catch { return text; }
  };
  class DemoDate extends RealDate {
    constructor(...a) { if (a.length) super(...a); else super(RealDate.now() + offset); }
    static now() { return RealDate.now() + offset; }
  }
  window.Date = DemoDate;

  // ---- the times on the screen stay as they came: a visitor who keeps the page open sees "just now" stay "just now",
  // not "4 min ago" (the page refreshes them by itself every 30 s). A message's time (.ago) keeps the words it first had
  // for its moment (data-ts); a row of the list keeps its time (data-clean-ago, Clean) while the row says the same
  const said = new Map();
  const keep = (key, now, put) => {
    if (!said.has(key)) said.set(key, now);
    else if (said.get(key) !== now) put(said.get(key));
  };
  function stillTimes() {
    for (const n of document.querySelectorAll(".ago[data-ts]")) {
      keep(`ago ${n.dataset.ts} ${n.parentElement?.className || ""}`, n.textContent, (v) => { n.textContent = v; });
    }
    for (const r of document.querySelectorAll("#list .srow[data-clean-ago]")) {
      keep(`row ${r.textContent}`, r.dataset.cleanAgo, (v) => { r.dataset.cleanAgo = v; });
    }
  }
  new MutationObserver(stillTimes).observe(document, { subtree: true, childList: true, characterData: true,
    attributes: true, attributeFilter: ["data-clean-ago", "data-ts"] });

  // ---- the rest of the pack and the page strings, from files of the build (the folder's own address: connect-src 'self')
  let passes = P.passes, complete = !P.rest, resting = null;
  // {t, b} back to the passes: {"$r": i} is the i-th part of t (itself packed so), {"$j": v} a JSON text of v
  function unpacked({ t, b }) {
    const done = new Map();
    const out = (v) => {
      if (Array.isArray(v)) return v.map(out);
      if (!v || typeof v !== "object") return v;
      const keys = Object.keys(v);
      if (keys.length === 1 && keys[0] === "$r") {
        if (!done.has(v.$r)) done.set(v.$r, out(t[v.$r]));
        return done.get(v.$r);
      }
      if (keys.length === 1 && keys[0] === "$j") return JSON.stringify(out(v.$j));
      const o = {};
      for (const k of keys) o[k] = out(v[k]);
      return o;
    };
    return out(b);
  }
  // a file of the build, as JSON: a drop or a bad answer is asked again a few times, a second apart and more
  const file = (url, tries = 5) => realFetch(url).then((r) => { if (!r.ok) throw new Error(`${r.status} ${url}`); return r.json(); })
    .catch((e) => (tries > 1 ? new Promise((ok) => setTimeout(ok, 1000 * (6 - tries))).then(() => file(url, tries - 1)) : Promise.reject(e)));
  let lost = false;   // the rest never came: what needs it is answered as a page with no answer, not left waiting
  function rest() {
    if (complete || lost) return Promise.resolve();
    resting ||= file(P.rest).then((d) => { passes = unpacked(d); complete = true; pathsKnown = null; })
      .catch(() => { lost = true; }).then(() => setTimeout(settle, 0));   // the diagrams' library may go now (below)
    return resting;
  }
  addEventListener("load", () => setTimeout(rest, 0));   // after the first frame: the page's own files went first
  // the diagrams' library (1.1 MB) after the rest too: the page asks it as soon as a feed with a diagram is drawn, even one
  // not on the screen (the Hub's report under a phone's list), and a script put in while the page loads holds its load
  // event (and the rest with it). Its address is given when the rest is here (or gone): the script then loads as asked.
  // On the stage's phone (?app=1) the list hides every feed while the page is a phone's (up to 760 px, main.js): the
  // library waits until the visitor opens one, so a phone that only looks at the list never downloads it; the frame
  // wider (a tablet, a phone on its side) shows a feed beside the list and gets it at once
  const scriptSrc = Object.getOwnPropertyDescriptor(HTMLScriptElement.prototype, "src");
  const held = [];
  let settled = false;
  const phonePage = matchMedia("(max-width: 760px)");
  const listOnly = () => !!agent && phonePage.matches && /^(#\/?|#\/sessions\/?)?$/.test(location.hash);
  const release = () => { if (settled && !listOnly()) held.splice(0).forEach((go) => go()); };
  const settle = () => { settled = true; release(); };
  addEventListener("hashchange", release);
  phonePage.addEventListener("change", release);
  Object.defineProperty(HTMLScriptElement.prototype, "src", {
    configurable: true, get() { return scriptSrc.get.call(this); },
    set(v) {
      if (!/\/vendor\/(v\/[^/]+\/)?mermaid\.min\.js$/.test(String(v))) return scriptSrc.set.call(this, v);
      held.push(() => scriptSrc.set.call(this, v));
      release();
    },
  });
  if (complete) settled = true;   // a pack with no rest: nothing to wait for
  let strings = null;
  const stringsOf = () => (strings ||= P.i18n ? Promise.resolve(P.i18n)
    : file(P.i18n_url).then((d) => (P.i18n = d), (e) => { strings = null; throw e; }));   // the tests read P.i18n
  stringsOf().catch(() => {});   // asked at once: the page asks them first

  // ---- where the story is
  const triggers = P.triggers || {};
  const ids = passes[0].scenes.map((s) => s.id);
  let pass = 0;
  // before the first scene with a trigger everything is already there: the page opens on the state after them
  let pos = Math.max(0, ids.findIndex((id) => triggers[id]) - 1);
  if (pos < 0 || !ids.some((id) => triggers[id])) pos = ids.length - 1;
  let live = passes[pass].scenes[pos].state;
  let playing = null;
  anchor(passes[pass].scenes[pos].at);
  const listeners = new Set();
  // a hub whose story has a voice message has the microphone on (the stand has no recognizer: its words come from
  // the pack, below)
  // ... and its "Files" where the demo's "Files" are (files/ of the folder: the next port, or the build's address)
  // ... and a feed the visitor wrote in keeps their rows: its revision never goes below theirs (ownWords)
  // ... and its times moved on with the clock (later)
  const shaped = (type, data) => {
    const voice = P.voice_text && (type === "snapshot" || data.includes('"voice"'));
    const files = type === "snapshot" || data.includes('"files_port"');
    const mine = own.size && data.includes('"timeline_rev"');
    if (!voice && !files && !mine) return later(data);
    const msg = JSON.parse(later(data));
    if (voice) msg.voice = true;
    if (files) msg.files_port = FILES_PORT;
    if (mine && msg.timeline_rev) for (const name of own.keys()) msg.timeline_rev[name] = revOf(name, msg.timeline_rev[name] ?? 0, msg);
    return JSON.stringify(msg);
  };
  const emit = (type, data) => { const d = shaped(type, data); for (const l of listeners) l(type, d); };
  let down = false;   // the hub is away (a restart): a new stream waits until it is back
  const waiting = new Set();   // the streams the page opened while it was away: they open as it comes back

  function choices(p) { return passes[p].choices || {}; }

  // the pass that keeps every choice made so far and takes `key` for `scene` (the first such pass: later scenes on
  // their first branches)
  function passFor(scene, key) {
    const upto = ids.slice(0, ids.indexOf(scene));
    const want = { ...Object.fromEntries(upto.map((s) => [s, choices(pass)[s]]).filter(([, v]) => v !== undefined)), [scene]: key };
    const i = passes.findIndex((p, n) => Object.entries(want).every(([s, k]) => choices(n)[s] === k));
    if (i >= 0) return i;
    // the passes cover every branch once, not every combination: the latest choice (on screen now) wins
    const latest = passes.findIndex((p, n) => choices(n)[scene] === key);
    return latest < 0 ? pass : latest;
  }

  function branchOf(scene, body) {
    const keys = [...new Set(passes.map((p) => p.choices?.[scene]).filter((k) => k !== undefined))];
    return keys.find((k) => body.includes(JSON.stringify(k).slice(1, -1))) ?? keys[0];
  }

  function play(index) {
    const scene = passes[pass].scenes[index];
    anchor(scene.at);
    playing = index;
    const timers = [];
    for (const [t, type, data] of scene.stream) {
      timers.push(setTimeout(() => {
        const msg = JSON.parse(data);
        if (type === "snapshot") live = msg;
        else live = Object.assign({}, live, Object.fromEntries(Object.entries(msg).filter(([k]) => !k.startsWith("_"))));
        emit(type, data);
      }, Math.max(0, t * 1000)));
    }
    const end = Math.max(0, ...scene.stream.map(([t]) => t * 1000)) + 50;
    timers.push(setTimeout(() => { pos = index; playing = null; live = scene.state; window.dispatchEvent(new CustomEvent("demo:scene", { detail: { id: scene.id, pass } })); }, end));
  }

  // ---- answers
  const json = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json" } });

  // ---- the visitor's own words (the approved state "Own message", 17.12): taken as sent — a row of the chat as the hub
  // writes an owner's message — and the hub answers in the demo's words with a link to install Hub: nothing red. The
  // chat's next recorded message, when it has one, then waits over the field as a chip that plays it. The rows go in
  // between the recorded ones (fractional k, seq, rev): what the story says next still comes after them
  const own = new Map();   // session -> the rows the visitor's words added
  const INSTALL = "https://github.com/icons8/hub#quick-start";
  const mainName = () => (live.sessions || []).find((s) => s && s.kind === "hub")?.name || "hub";
  // a feed's revision as the page is told it: the story's, never below the visitor's own rows in it (a scene's end, a
  // branch or the restart put the recorded one back — their rows would drop out)
  const ownTop = (name, f = (r) => r.rev) => Math.max(0, ...(own.get(name) || []).map(f));
  function revOf(name, recorded, state = live) {
    const v = recorded ?? (state.timeline_rev || {})[name] ?? 0;
    return Math.max(v, ownTop(name));
  }
  function feedEnd(name) {   // the last row of a session's feed on screen now: its k, seq and rev
    const scenes = passes[pass].scenes;
    let full = null;
    for (let i = Math.max(playing ?? pos, pos); i >= 0 && !full; i--) full = scenes[i].timelines?.[name] || null;
    const want = revOf(name, (live.timeline_rev || {})[name] ?? full?.rev ?? 0);
    const mine = own.get(name) || [];
    const rows = [...(full?.items || []), ...mine].filter((r) => (r.rev || 0) <= want);
    const top = (f) => Math.max(0, ...rows.map(f).filter(Number.isFinite));
    // the time of the last row as the page has it: the recording's moved on (later), the visitor's own as they came
    return { k: top((r) => r.k), seq: top((r) => r.seq), rev: want, ts: top((r) => (mine.includes(r) ? r.ts : moved(r.ts))) };
  }
  function addOwn(name, row) {
    // halfway to the next whole number: the story's own rows (whole numbers) stay after the visitor's, however many
    const next = (v) => v + (Math.floor(v) + 1 - v) / 2;
    const end = feedEnd(name), seq = next(Math.max(live.seq || 0, ...[...own.values()].flat().map((r) => r.seq)));
    // ... and never before the feed's last row in time: the page lays a feed out by time (main.js feedList), and a scene
    // that starts between the words and the answer sets the clock to its own recording (anchor) — the answer would go
    // above the words it answers
    const r = { ...row, k: next(end.k), seq: next(end.seq), rev: next(end.rev), ts: Math.max(row.ts, end.ts + 0.001) };
    if (r.kind === "in") r.id = `m${r.seq}`;
    own.set(name, [...(own.get(name) || []), r]);
    live = { ...live, seq, timeline_rev: { ...(live.timeline_rev || {}), [name]: r.rev } };
    emit("patch", JSON.stringify({ seq, timeline_rev: live.timeline_rev }));
    return r;
  }
  // an open card: a session of this hub waits for the owner's answer (the snapshot's `pending`); on the stage (/try/,
  // the same origin) the other hub's player says the same of its own, so a card on Theo's phone counts at Nora's
  const cardsOpen = () => (live.sessions || []).some((s) => (s?.pending || []).length > 0);
  const peers = () => {
    try {
      return [...window.parent.document.querySelectorAll("iframe")].map((f) => f.contentWindow)
        .filter((w) => w && w !== window && w.__demo).map((w) => w.__demo);
    } catch { return []; }
  };
  const cardsElsewhere = () => peers().some((d) => d.cardsOpen?.());
  // a scene playing here or on the other hub that leads somewhere: what comes of it (a later scene, a card it leaves
  // open) is not on the screen yet. The story's last step (the restart) leads nowhere — the recording's looks after it are
  // no steps: words sent while it plays get the end
  const leads = () => playing != null && (ids.some((id, n) => n > playing && triggers[id])
    || (passes[pass].scenes[playing].state?.sessions || []).some((s) => (s?.pending || []).length > 0));
  const busy = () => leads() || peers().some((d) => d.leads?.());
  // a scene ahead the visitor starts from a feed (the restart link): the story is not over while it is there; the other
  // hub's scenes it starts itself (its own steps) do not count here
  const linkAhead = () => ids.some((id, n) => n > Math.max(pos, playing ?? -1) && triggers[id]?.outage);
  function ownWords(body) {
    let sent;
    try { sent = JSON.parse(body || "{}"); } catch { return null; }
    const name = typeof sent.session === "string" ? sent.session : "", text = String(sent.text || "").trim();
    if (!name || !text) return null;
    // the chat's open card is pinned under its feed: the answer points to it; a chat with none — to Files and the others.
    // Read as the words are sent, from the chat on screen (its head names it; the hash may be the list's, #/sessions)
    const onScreen = document.querySelector("main > .head h2")?.title === name;
    const card = onScreen && !!document.querySelector("main .ask-card");
    // ... and the restart link already in the feed above the words (it comes below them while its scene still plays)
    const linkAbove = onScreen && !!document.querySelector('main a[href="#demo-restart"]');
    const mine = addOwn(name, { ts: Date.now() / 1000, kind: "in", text, attachments: [], channel: "web", sender: null,
      from: { kind: "owner" } });
    setTimeout(() => {
      // what the answer points to: the card below; a card in another chat or on the other hub; with no card anywhere, the
      // story's next step (the chip: below in this chat, else in the Hub's own chat — which then offers it); a step the
      // visitor takes in a feed (the restart link) or a scene still playing here or on the other hub — the same; with
      // none — the end: Files or Hub. In the Hub's own chat the step is here: the link above, or what comes below
      const here = nextStep(name), link = linkAhead(), later = !here && (anyNextStep() || link || busy());
      if (later) chips.add(mainName());
      const inHub = name === mainName();
      const said = (card ? P.script_reply : cardsOpen() || cardsElsewhere() ? P.script_reply_free
        : here ? P.script_reply_next_here
        : later && inHub ? (link && linkAbove ? P.script_reply_next_above : P.script_reply_next_here)
        : later ? P.script_reply_next : P.script_reply_end) || P.script_reply;
      const hub = mainName(), words = `${said}\n\n[${P.install}](${INSTALL})`, ts = Date.now() / 1000;
      // in the hub's own chat its answer; in another chat the hub's reply there (by its name, markdown, never folded into
      // "Brief"'s group of messages between sessions as words with a sender would be)
      addOwn(name, name === hub ? { ts, kind: "out", text: words } : { ts, kind: "reply", from: hub, again: true, text: words });
      chips.add(name);
      chip();
      // the field lets go once the hub has answered: on a phone a field being written in opens its second row (executors,
      // the model) and keeps it, so the chat would jump by that row under the answer; the demo asks no more words. The
      // page redraws the field when the words go: the focus may be gone already without the field having been left, and a
      // window not in front gets no focus events at all (the phone theme then still counts it as written in) — it is told
      // so, as a blur in front would (twice is harmless: the theme looks where the focus is)
      const field = document.querySelector("main form.composer:not(.ask-card form) textarea");
      if (field && !field.value.trim()) {
        if (document.activeElement === field) field.blur();
        if (!field.closest("form")?.contains(document.activeElement)) field.dispatchEvent(new FocusEvent("focusout", { bubbles: true }));
      }
    }, 900);
    return json({ ok: true, receipt: "accepted", seq: mine.seq, id: mine.id }, 202);
  }

  // the chat's next step: the next recorded message to this session (a scene a send of these words starts, not played
  // yet); none — no chip. A tap sends those words: the scene plays as recorded
  const chips = new Set();   // the chats where the visitor wrote their own words
  // a step still to take: after the scene on screen and after the one playing (its words are already sent)
  const stepAt = (n, name) => n > Math.max(pos, playing ?? -1) && triggers[ids[n]]?.path === "/api/send" && !!triggers[ids[n]].has
    && (name === undefined || triggers[ids[n]].session === name);
  const nextStep = (name) => {
    const i = ids.findIndex((id, n) => stepAt(n, name));
    return i < 0 ? null : triggers[ids[i]].has;
  };
  const anyNextStep = () => ids.some((id, n) => stepAt(n));
  const openChat = () => decodeURIComponent((location.hash.match(/^#\/s\/([^/?#]+)/) || [])[1] || "");
  function chip() {
    const name = openChat(), words = chips.has(name) && playing == null ? nextStep(name) : null;
    // the last of the chat's feed, right over its field (the field floats over the feed on a phone: the feed leaves room)
    // one node for the same words: the page rebuilds its feed (it drops what it did not build) and the chip goes back in
    // as it was — a press across a redraw still lands, its focus stays
    const feed = document.querySelector("main .feed .feed-inner");
    if (!words || !feed) { chipNode?.remove(); return; }
    if (!chipNode || chipNode.dataset.words !== words || chipNode.dataset.chat !== name) {
      chipNode?.remove();
      const c = chipNode = document.createElement("button");
      Object.assign(c, { type: "button", id: "demo-next", className: "demo-next", textContent: words });
      Object.assign(c.dataset, { words, chat: name });
      c.addEventListener("click", () => {
        chips.delete(name);
        c.remove();
        chipNode = null;
        window.fetch("/api/send", { method: "POST", headers: { "Content-Type": "application/json", "X-Hub": "1" },
          body: JSON.stringify({ session: name, text: words }) });
      });
    }
    if (chipNode.parentElement !== feed || chipNode.nextElementSibling) {
      const had = document.activeElement === chipNode;
      feed.append(chipNode);
      if (had) chipNode.focus();
    }
  }
  let chipNode = null;
  // the hub's reply in another chat as Clean draws a session's reply: its face in the left column, its name in bold (Clean
  // finds the replier by the first word, a session's name — the Hub's is shown by its label)
  function dress() {
    const face = document.querySelector("#list .srow[data-clean-k='hub']")?.style.getPropertyValue("--clean-face")
      || 'url("/static/clean/a/hub.png")';
    for (const rows of own.values()) for (const r of rows) {
      if (r.kind !== "reply") continue;
      const row = document.querySelector(`main .row[data-key="${r.seq}reply"]`), g = row?.querySelector(":scope > .g");
      if (!g || g.querySelector(".clean-av")) continue;
      const av = document.createElement("span");
      av.className = "clean-av";
      av.dataset.cleanAv = face;
      av.style.setProperty("--clean-av", face);
      g.replaceChildren(av);
      const first = row.querySelector(".reply-box > .meta")?.firstChild, m = first?.nodeType === 3 && /^([^,\s]+)([\s\S]*)$/.exec(first.nodeValue);
      // the name and the time as the Hub's own chat writes them ("Hub just now"), not a session's reply ("Hub, just now")
      if (m) first.replaceWith(Object.assign(document.createElement("b"), { className: "clean-who", textContent: m[1] }),
        document.createTextNode(m[2].replace(/^,\s*/, " ")));
    }
  }
  // the restart link once the restart has played: the page draws it anew with the feed
  function spent() {
    if (!document.documentElement.dataset.demoRestarted) return;
    for (const a of document.querySelectorAll('a[href="#demo-restart"]:not([tabindex])')) {
      a.tabIndex = -1;
      a.setAttribute("aria-disabled", "true");
    }
  }
  let chipFrame = 0;
  new MutationObserver(() => {
    if ((chips.size || own.size || document.documentElement.dataset.demoRestarted) && !chipFrame)
      chipFrame = requestAnimationFrame(() => { chipFrame = 0; dress(); chip(); spent(); });
  }).observe(document, { subtree: true, childList: true });
  addEventListener("hashchange", () => chip());

  // where the paths of the agents' words lead (static/js/markdown.js asks a batch of them): each path by what any
  // recording answered for it — the batches of a play differ from the recorded ones
  let pathsKnown = null;
  function paths(body) {
    if (!pathsKnown) {
      pathsKnown = new Map();
      for (const p of passes) for (const s of p.scenes) for (const [m, path, sent, status, , got] of s.http) {
        if (m !== "POST" || path !== "/api/paths" || status !== 200) continue;
        try {
          const asked = JSON.parse(sent).items || [], answers = JSON.parse(got).items || [];
          asked.forEach((item, i) => pathsKnown.set(JSON.stringify(item), answers[i] || {}));
        } catch { /* not that answer */ }
      }
    }
    let items = [];
    try { items = JSON.parse(body).items || []; } catch { /* none */ }
    return json({ items: items.map((item) => moved(pathsKnown.get(JSON.stringify(item)) || {})) });
  }

  // a recorded answer as the page gets it (its times moved on with the clock)
  const replay = (hit) => new Response(later(hit[5]), { status: hit[3], headers: { "Content-Type": hit[4] || "application/json" } });
  function recorded(method, path, body) {
    const hit = recordedRaw(method, path, body);
    return hit ? replay(hit) : null;
  }

  // what a recorded action and the visitor's must share for the recorded answer to be theirs: the words sent and the
  // answer to a card (the client's own id differs on every send). Other words to these addresses were never sent in
  // the recording — the page gets the demo's refusal, not an "accepted" for text nobody will read
  const SAME = { "/api/send": ["session", "text", "attachments"], "/api/answer": ["session", "request_id", "answers"],
    "/api/bus/act": ["op", "name", "text", "files", "id", "code", "alias", "person", "mode", "on"] };
  // the page's reads that go as a POST (its «Hubs»: the contacts, a contact's thread): answered as a GET is — the newest
  // recording of the scenes played (the thread as it stands now), by the op and the contact only
  // (and the step of a link job it polls while one is open: any body)
  const READS = { "/api/bus/act": { ops: ["view", "people", "history"], keys: ["op", "name"] },
    "/api/bus/job": { ops: null, keys: [] } };
  function readOf(method, path, body) {
    const r = READS[path.split("?")[0]];
    if (method !== "POST" || !r) return null;
    try { return !r.ops || r.ops.includes(JSON.parse(body || "{}").op) ? r : null; } catch { return null; }
  }
  function sameBody(path, sent, recordedBody, read = null) {
    const keys = read ? read.keys : SAME[path.split("?")[0]];
    if (!keys) return true;
    try {
      const a = JSON.parse(sent || "{}"), b = JSON.parse(recordedBody || "{}");
      return keys.every((k) => JSON.stringify(a[k] ?? null) === JSON.stringify(b[k] ?? null));
    } catch { return false; }
  }

  // early: the opening only (the rest not here yet) — an exact answer of the scenes played or nothing (a looser answer
  // of the opening may lose to an exact one of the rest)
  function recordedRaw(method, path, body = "", early = false) {
    const bare = path.split("?")[0];
    const scenes = passes[pass].scenes;
    const upto = playing ?? pos;
    // the scenes played so far first (the newest answer wins); then any scene of the pass: a page the visitor opens
    // off the story (a section of Settings) was recorded in a scene of its own
    const read = readOf(method, path, body);
    // a read of the hubs' thread: the scene on screen first (the next one already holds what the story has not said yet)
    const order = [...Array(Math.min(upto + (playing == null && !read ? 1 : 0), scenes.length - 1) + 1).keys()].reverse();
    // only a read: an action (POST) of a scene not played is the story's own, not an answer to the visitor's
    if (method === "GET" || read) for (let i = scenes.length - 1; i >= 0; i--) if (!order.includes(i)) order.push(i);
    const find = (list) => list.find(([m, p, sent]) => m === method && (exact ? p === path : p.split("?")[0] === bare)
      && (method === "GET" || sameBody(p, body, sent, read)));
    let exact;
    for (exact of early ? [true] : [true, false]) {
      for (const i of order) {
        const hit = find(scenes[i].http);
        if (hit) return hit;
      }
    }
    if (early) return null;
    // the visitor's own look is kept in the first pass only (bundle.shared_look): a read nothing of this pass answers
    if (pass && (method === "GET" || read)) {
      for (exact of [true, false]) {
        for (const s of passes[0].scenes) {
          const hit = s.id.startsWith("look-") && find(s.http);
          if (hit) return hit;
        }
      }
    }
    return null;
  }

  // a feed as the page asks it (static/js/timeline.js): the rows changed after `since`, of the snapshot's epoch, up to
  // the revision the snapshot names — rows the stream has not "reached" yet stay out until it does
  function timeline(q, early = false) {
    const name = q.get("session"), since = Number(q.get("since") || 0), epoch = live.epoch;
    const scenes = passes[pass].scenes;
    let full = null;
    for (let i = Math.max(playing ?? pos, pos); i >= 0 && !full; i--) full = scenes[i].timelines?.[name] || null;
    if (!full && early) return null;
    if (!full) return json({ error: "no such session" }, 404);
    const want = revOf(name, (live.timeline_rev || {})[name] ?? full.rev);
    const mine = own.get(name) || [];
    const upto = [...full.items, ...mine].filter((r) => (r.rev || 0) <= want).sort((a, b) => a.k - b.k);
    const whole = q.get("epoch") !== epoch || !since;
    const items = (whole ? upto : upto.filter((r) => (r.rev || 0) > since)).map((r) => (mine.includes(r) || !shift ? r : moved(r)));
    return json({ ...(shift ? moved({ ...full, items: [] }) : full), epoch, rev: Math.max(want, since), full: whole, items });
  }

  // the scene the page's request starts: a later one whose trigger it is (the request, the session, the words). The
  // visitor goes in any order, so it need not be the next one
  function triggered(method, path, body) {
    let sent = {};
    try { sent = JSON.parse(body || "{}"); } catch { /* not JSON */ }
    return ids.findIndex((id, i) => {
      const t = triggers[id];
      return i > pos && t && !t.external && t.method === method && t.path === path.split("?")[0] &&
        (!t.has || body.includes(t.has)) && (!t.session || sent.session === t.session);
    });
  }

  // the scenes before `target` the visitor passed by (a card left unanswered): the recording holds whole sections, so a
  // later scene carries what the earlier ones did — caught up at once, on the branch of this pass, without animation
  // the scene playing now has ended (resolves at once when none plays)
  const idle = () => new Promise((done) => {
    const look = () => (playing == null ? done() : setTimeout(look, 100));
    look();
  });

  function catchUp(target) {
    if (target <= pos + 1) return;
    pos = target - 1;
    live = passes[pass].scenes[pos].state;
    emit("snapshot", JSON.stringify(live));
  }

  // a scene starts: the pass of the branch the visitor chose, then the scene's stream
  function start(next, key) {
    const was = pass;
    pass = passFor(ids[next], key);
    if (pass !== was) {   // another recording of the same story so far: its own full snapshot first
      live = passes[pass].scenes[pos].state;
      emit("snapshot", JSON.stringify(live));
    }
    if (!triggers[ids[next]]?.outage) return setTimeout(() => play(next), 30);
    // the hub restarts: every stream drops, a new one fails while it is away, then the scene (its first message is
    // the full snapshot the restarted hub sent) plays
    down = true;
    playing = next;
    // the link that started it has done its part: plain words from now on (faces.css), out of the keyboard's way too
    document.documentElement.dataset.demoRestarted = "1";
    spent();
    for (const l of [...listeners]) l("error", "");
    // back: the page's attempt under way connects at once (words written meanwhile come with its first snapshot), not at
    // its next try seconds later
    setTimeout(() => { down = false; for (const s of [...waiting]) s.open(); waiting.clear(); play(next); }, 2600);
  }

  function trigger(method, path, body) {
    if (playing != null) return null;
    const next = triggered(method, path, body);
    if (next < 0) return null;
    const t = triggers[ids[next]];
    catchUp(next);
    start(next, branchOf(ids[next], body));
    const hit = passes[pass].scenes[next].http.find(([m, p]) => m === method && p.split("?")[0] === t.path);
    return hit ? replay(hit) : json({ ok: true }, 202);
  }

  // a scene started from outside the page's requests: the other hub's scene led to it (the stage), or the visitor's
  // link "restart the hub" in the feed; `key` is the branch the visitor chose there
  function external(id, key) {
    if (!complete) { rest(); return false; }   // the stage asks again on its next look
    const target = ids.indexOf(id);
    if (target <= pos || !triggers[id]?.external || playing != null) return false;
    catchUp(target);
    start(target, key);
    return true;
  }

  // the restart: the link of the hub's answer in the feed, or the page's own restart (the /restart command)
  addEventListener("click", (e) => {
    const a = e.target.closest?.('a[href="#demo-restart"]');
    if (!a) return;
    e.preventDefault();
    e.stopPropagation();
    rest().then(() => external("restart"));
  }, true);

  // what the opening answers by itself (the rest not here yet): the strings, a feed of the scenes played, a read with
  // its exact recorded answer; null — the rest is needed
  function early(method, url, body) {
    if (url.pathname === "/i18n.json") return stringsOf().then((d) => json(d), () => json({}, 503));
    if (url.pathname === "/api/timeline" && method === "GET") return timeline(url.searchParams, true);
    if (method !== "GET" && !readOf(method, url.pathname + url.search, body)) return null;
    const hit = recordedRaw(method, url.pathname + url.search, body, true);
    return hit ? replay(hit) : null;
  }

  function respond(method, url, body) {
    const path = url.pathname + url.search;
    if (url.pathname === "/i18n.json") return stringsOf().then((d) => json(d), () => json({}, 503));
    // the recognizer of a voice message: the words of the story (the microphone gave silence: nothing was listened to)
    if (url.pathname === "/api/voice" && method === "POST" && P.voice_text) return json({ text: P.voice_text });
    if (url.pathname === "/api/timeline" && method === "GET") return timeline(url.searchParams);
    if (url.pathname === "/api/paths" && method === "POST") return paths(body);
    // Settings asks the hub to check itself again when the recorded check is old: taken, the recorded check stays
    if (url.pathname === "/api/setup/run" && method === "POST" && /"step"\s*:\s*"doctor"/.test(body)) return json({ ok: true });
    if (url.pathname === "/api/restart" && method === "POST" && external("restart")) return json({ ok: true }, 202);
    // a step of a later scene taken while one still plays (a card that came mid-scene, tapped before its scene ends):
    // it waits for that scene's end and then starts its own, as the hub takes an answer after the turn: never refused
    if (playing != null && triggered(method, path, body) > playing) return idle().then(() => respond(method, url, body));
    const started = trigger(method, path, body);
    if (started) return started;
    const got = recorded(method, path, body);
    if (got) return got;
    if (method === "POST" && url.pathname === "/api/send") return ownWords(body) || json({ error: DEMO_REFUSAL, code: "demo" }, 403);
    return method === "GET" ? json({}, 404) : json({ error: DEMO_REFUSAL, code: "demo" }, 403);
  }

  const log = [];   // what the page asked and what it got: for the tests (a request the pack has no answer for)
  async function answer(method, url, body) {
    let r = complete ? null : early(method, url, body);
    if (!r) {
      await rest();
      r = complete ? respond(method, url, body)
        : method === "GET" ? json({}, 404) : json({ error: DEMO_REFUSAL, code: "demo" }, 403);   // the rest never came
    }
    r = await r;
    log.push([method, url.pathname + url.search, r.status]);
    return r;
  }

  const ours = (url) => url.origin === location.origin && (url.pathname.startsWith("/api/") || url.pathname === "/i18n.json");

  window.fetch = async (input, init = {}) => {
    const req = input instanceof Request ? input : null;
    const url = new URL(req ? req.url : String(input), location.href);
    if (!ours(url)) return realFetch(input, init);
    const method = (init.method || req?.method || "GET").toUpperCase();
    const body = typeof init.body === "string" ? init.body : (req ? await req.clone().text() : "");
    await new Promise((r) => setTimeout(r, 40));   // a page that never waits for its server is not this page
    return answer(method, url, body);
  };

  // ---- the stream
  class DemoSource extends EventTarget {
    constructor(url) {
      super();
      this.url = String(url);
      this.readyState = 0;
      this.onopen = this.onmessage = this.onerror = null;
      this.feed = (type, data) => {
        if (type === "error") return this.fail();
        const e = new MessageEvent(type, { data });
        this.dispatchEvent(e);
        if (type === "message" && this.onmessage) this.onmessage(e);
      };
      setTimeout(() => {
        if (this.readyState === 2) return;
        if (down) return waiting.add(this);   // the hub is away: the attempt waits for it (as a connection to a port coming up)
        this.open();
      }, 60);
    }
    open() {
      if (this.readyState === 2) return;
      this.readyState = 1;
      this.onopen?.(new Event("open"));
      this.dispatchEvent(new Event("open"));
      this.feed("snapshot", shaped("snapshot", JSON.stringify(live)));
      listeners.add(this.feed);
    }
    fail() {   // the connection dropped, as a hub that went away drops it
      listeners.delete(this.feed);
      this.readyState = 2;
      this.onerror?.(new Event("error"));
      this.dispatchEvent(new Event("error"));
    }
    close() { this.readyState = 2; listeners.delete(this.feed); waiting.delete(this); }
  }
  DemoSource.CONNECTING = 0; DemoSource.OPEN = 1; DemoSource.CLOSED = 2;
  window.EventSource = function (url, opts) {
    const u = new URL(String(url), location.href);
    return ours(u) ? new DemoSource(u) : new RealES(url, opts);
  };
  Object.assign(window.EventSource, { CONNECTING: 0, OPEN: 1, CLOSED: 2 });

  // ---- pictures the page asks of its hub (a plugin's icon: <img src="/api/…">) never reach the network either: the
  // recorded answer as a data: address (an SVG), anything else of /api an empty picture
  const EMPTY = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==";
  const picture = (v) => {
    let url;
    try { url = new URL(String(v), location.href); } catch { return v; }
    if (!ours(url)) return v;
    const hit = recordedRaw("GET", url.pathname + url.search);
    return hit && /svg/.test(hit[4] || "") ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(hit[5])}` : EMPTY;
  };
  const srcOf = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, "src");
  Object.defineProperty(HTMLImageElement.prototype, "src", {
    configurable: true, get() { return srcOf.get.call(this); }, set(v) { srcOf.set.call(this, picture(v)); },
  });
  const setAttr = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (name, value) {
    return setAttr.call(this, name, this instanceof HTMLImageElement && name === "src" ? picture(value) : value);
  };

  // ---- the rest of the ways out: none
  navigator.sendBeacon = () => true;
  window.WebSocket = function () { throw new Error("the demo has no server"); };
  const xopen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) {
    if (ours(new URL(String(url), location.href))) throw new Error("the demo has no server");
    return xopen.call(this, method, url, ...rest);
  };

  // ---- the microphone: a silent stream, no device and no permission asked (the words come from the recording). A page
  // over plain http (a look from a phone on the local network) has no microphone at all, and the hub's page says
  // "voice needs a secure page": the demo never listens, so it is the same silent stream there
  if (!window.isSecureContext) {
    try { Object.defineProperty(window, "isSecureContext", { get: () => true, configurable: true }); } catch { /* as it is */ }
    if (!navigator.mediaDevices) {
      try { Object.defineProperty(navigator, "mediaDevices", { value: {}, configurable: true }); } catch { /* as it is */ }
    }
  }
  if (navigator.mediaDevices) {
    navigator.mediaDevices.getUserMedia = async () => {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const dest = ctx.createMediaStreamDestination();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      gain.gain.value = 0;
      osc.connect(gain).connect(dest);
      osc.start();
      return dest.stream;
    };
  }

  // for the stage and the tests: where the story is, without reaching into the page
  window.__demo = {
    get scene() { return ids[pos]; },
    get playing() { return playing == null ? null : ids[playing]; },
    get pass() { return pass; },
    choice: (id) => choices(pass)[id],
    past: (id) => ids.includes(id) && ids.indexOf(id) <= pos,
    play: external,
    cardsOpen,
    leads,
    log,
    refusal: DEMO_REFUSAL,
  };
})();
