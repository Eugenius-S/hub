// The stage of the site demo (spec d3646897 §3.6, the owner's decision of 16.12: no tour, as openbot.run): Nora's hub in
// a macOS window, Theo's hub in the Hub app on his phone beside it on a wide screen; narrower, Nora's hub on the whole
// screen as on a phone. The visitor goes where they like; the stage only carries the story between the two hubs (each
// frame plays its own recording, window.__demo): Nora asked Theo for a shorter headline — his phone gets the card; Theo
// answered — Nora's hub gets the answer over the bus. Theo answers by himself a few seconds after his card shows, unless
// the visitor taps it first (on a phone the visitor does not see his window at all). Nothing is sent anywhere; the stage
// counts nothing. ?show=phone: only a phone holding Nora's hub (the landing's picture on a phone, the build's poster).
(() => {
  "use strict";
  // the words: the sitedemo.* keys of the hub's catalogs (i18n/<lang>.json), put by the build into /demo/stage-text.js;
  // a language the build has no page for, or a key not translated yet, falls back to English
  const TEXT = window.__stageText || {};
  const query = new URLSearchParams(location.search);
  const asked = query.get("lang") || "en";
  const LANG = TEXT[asked] && TEXT[asked].pages ? asked : "en";
  const t = (key, v = {}) => (TEXT[LANG]?.[key] ?? TEXT.en?.[key] ?? key).replace(/\{(\w+)\}/g, (_, k) => v[k] ?? "");
  const $ = (id) => document.getElementById(id);
  const PHONE_ONLY = query.get("show") === "phone";
  // the build's own files live under /demo/v/<build>/ (a new address with every build, cached for good): the pictures
  // next to this script, and the hubs' pages asked with the same build in their address (v=), so a page and its
  // recording never come from two builds
  const HERE = document.currentScript?.src || location.href;
  const BUILD = (new URL(HERE).pathname.match(/\/demo\/v\/([^/]+)\//) || [])[1] || "";
  const built = (q) => (BUILD ? `${q}&v=${BUILD}` : q);
  const HOLD = query.get("hold") === "skeleton";   // the loading skeleton only, the hubs never load (the build's picture)
  // opened by itself, not in the landing's frame (?embed=1: as in it — the posters are taken so)
  const ALONE = window.top === window && !query.has("embed");

  // ---- the windows. Sizes are the landing frame's at 1440, times k: the window and the phone 576 high, 50 apart; the
  // window's bar 28, the phone 280 wide (a 268 screen in a 6 frame) with a 38 status bar
  const frames = { nora: $("nora"), theo: $("theo") };
  const H = 576, BAR = 28, PHONE_W = 280, EDGE = 6, SBAR = 38, GAP = 50, SCREEN = PHONE_W - 2 * EDGE;
  const NORA_H = 800;                   // Nora's page, logical: 800 high, as wide as the window lets it (1024 at least)
  const NORA_MIN = 1024, NORA_MAX = 1360;
  const THEO = [390, Math.round((H - 2 * EDGE - SBAR) * 390 / SCREEN)];   // Theo's page, logical: an iPhone's width
  const FULL_K = 390 / SCREEN;          // the status bar on the whole screen of a phone: as an iPhone's
  const doc = (f) => { try { return frames[f].contentDocument; } catch { return null; } };
  const demo = (f) => { try { return frames[f].contentWindow.__demo || null; } catch { return null; } };
  const narrow = matchMedia("(max-width: 1099px)");

  // the status bars from their template: the caption of each phone (on the whole screen the island instead)
  function statusBar(host, who, label) {
    const bar = $("sbar-t").content.firstElementChild.cloneNode(true);
    bar.querySelector(".pill img").src = new URL(`${who}.png`, HERE).href;
    bar.querySelector(".pt").textContent = label;
    host.prepend(bar);
  }

  // ---- the loading skeleton (the approved state "Live demo · Loading", 17.12): until the stage is ready each window
  // holds grey plates where the hub's page has its parts — as the hub's own skeleton draws them (clean.css .sk-*: the
  // plate colour, the radii, one moving band) — over its frame, which takes no click until then. The plates are in the
  // page's own pixels and scaled with its frame: [x, y, w, h, radius, tone] (tone: "" a plate, "w" white, "f" a field,
  // "s" the chat's floating field: white with its shadow)
  const SKELETON = {
    // Nora's window: the list on the window's grey, the chat on its white panel (the page as wide as the window lets it)
    desk(W) {
      const out = [[280, 8, W - 288, 784, 12, "w"], [24, 24, 186, 36, 10, "f"], [222, 30, 24, 24, 6, ""],
        [24, 72, 224, 36, 10, "f"], [28, 76, 108, 28, 8, "w"], [68, 87, 28, 6, 3, ""], [172, 87, 36, 6, 3, ""]];
      const row = (y, on) => {
        if (on) out.push([24, y, 214, 56, 10, "w"]);
        out.push([32, y + 12, 32, 32, 8, ""], [76, y + 15, 104, 8, 4, ""], [76, y + 33, 140, 8, 4, ""], [204, y + 15, 24, 6, 3, ""]);
      };
      row(136);
      out.push([32, 224, 64, 8, 4, ""]);
      [244, 300, 356, 412].forEach((y, i) => row(y, i === 0));
      out.push([32, 500, 64, 8, 4, ""]);
      [520, 576, 632].forEach((y) => row(y));
      out.push([24, 752, 32, 32, 8, "w"], [96, 764, 40, 8, 4, ""], [150, 764, 50, 8, 4, ""]);
      const cw = Math.min(W - 336, 720), cx = 280 + (W - 288 - cw) / 2, card = Math.min(Math.round(cw * 0.66), 460);
      out.push([304, 32, 28, 10, 5, ""], [W - 232, 26, 104, 24, 8, "f"], [W - 228, 30, 44, 16, 6, "w"], [W - 92, 34, 30, 8, 4, ""],
        [280, 63, W - 288, 1, 0, "f"],
        [cx + cw - 310, 112, 310, 38, 19, "f"], [cx + cw - 294, 127, 278, 8, 4, ""],
        [cx, 174, 28, 28, 7, ""], [cx + 40, 176, 24, 6, 3, ""], [cx + 40, 192, cw - 80, 8, 4, ""], [cx + 40, 208, Math.round(cw / 2), 8, 4, ""],
        [cx, 240, card, 300, 14, "f"], [cx + 14, 256, card - 28, 8, 4, ""], [cx + 14, 274, card - 28, 8, 4, ""],
        [cx + 14, 296, card - 28, 54, 8, ""], [cx + 14, 358, card - 28, 38, 8, ""], [cx + 14, 404, card - 28, 38, 8, ""],
        [cx + 14, 450, card - 28, 38, 8, ""], [cx + 14, 498, 124, 28, 8, ""],
        [cx + 16, 640, cw - 32, 24, 8, "f"], [cx + 26, 648, 60, 6, 3, ""], [cx + cw - 116, 648, 90, 6, 3, ""],
        [cx, 680, cw, 96, 16, "s"], [cx + 16, 698, cw - 32, 8, 4, ""], [cx + cw - 156, 752, 44, 6, 3, ""], [cx + cw - 92, 752, 22, 6, 3, ""]);
      return out;
    },
    // Theo's phone: his chat — its head, a message, the card and the field
    chat: () => [[12, 12, 40, 40, 20, "f"], [60, 10, 206, 44, 22, "f"], [68, 18, 28, 28, 8, ""], [104, 22, 110, 8, 4, ""],
      [104, 36, 90, 6, 3, ""], [276, 10, 102, 44, 22, "f"],
      [16, 112, 32, 32, 8, ""], [60, 114, 24, 6, 3, ""], [60, 130, 300, 8, 4, ""], [60, 146, 300, 8, 4, ""], [60, 162, 170, 8, 4, ""],
      [16, 200, 358, 412, 20, "f"], [34, 226, 260, 8, 4, ""], [34, 246, 140, 8, 4, ""], [34, 270, 260, 8, 4, ""],
      [34, 290, 140, 8, 4, ""], [34, 316, 322, 68, 12, ""], [34, 396, 322, 48, 12, ""], [34, 456, 322, 48, 12, ""],
      [34, 516, 322, 48, 12, ""], [34, 576, 160, 26, 12, ""],
      [12, 691, 366, 60, 30, "f"], [22, 701, 40, 40, 12, ""], [72, 718, 70, 8, 4, ""]],
    // a phone holding Nora's hub: her list as the Hub app shows it, on the list's grey
    list() {
      const out = [[16, 24, 54, 20, 10, ""], [330, 12, 44, 44, 22, "w"], [16, 66, 176, 40, 14, ""], [18, 68, 86, 36, 12, "w"],
        [48, 82, 24, 8, 4, ""], [128, 82, 36, 8, 4, "f"], [220, 80, 24, 10, 5, ""], [250, 80, 32, 10, 5, ""],
        [296, 80, 40, 10, 5, ""], [342, 80, 32, 10, 5, ""], [8, 130, 374, 64, 20, "w"]];
      const row = (y, long) => out.push([30, y + 14, 36, 36, 10, ""], [76, y + 16, long ? 248 : 70, 10, 5, ""],
        [long ? 100 : 76, y + 40, long ? 260 : 190, 9, 4, ""], [334, y + 18, 26, 9, 4, ""]);
      row(130, true);
      out.push([30, 220, 78, 11, 5, ""]);
      [250, 314, 378, 442].forEach((y) => row(y, true));
      out.push([30, 532, 72, 11, 5, ""]);
      [562, 626, 690].forEach((y) => row(y, false));
      out.push([16, 762, 126, 27, 14, ""]);
      return out;
    },
  };
  const plates = {};
  function skeleton(name, kind, w, h, k) {
    const clip = frames[name].parentElement, key = `${kind} ${w} ${h}`;
    let sk = plates[name];
    if (!sk) {
      sk = plates[name] = document.createElement("div");
      sk.className = "sk";
      sk.setAttribute("aria-hidden", "true");
      clip.append(sk);
    }
    Object.assign(sk.style, { width: `${w}px`, height: `${h}px`, transform: k === 1 ? "" : `scale(${k})` });
    if (sk.dataset.key === key) return;
    sk.dataset.key = key;
    sk.dataset.kind = kind;
    // a phone's plates are drawn for a 390 page: a wider one (a tablet, a narrow window) moves those on the right with
    // its edge and stretches those across the middle
    const wider = kind === "desk" ? 0 : w - 390;
    const fit = ([x, y, pw, ph, r, tone]) => (x >= 195 ? [x + wider, y, pw, ph, r, tone] : x + pw > 195
      ? [x, y, Math.max(8, pw + wider), ph, r, tone] : [x, y, pw, ph, r, tone]);
    sk.replaceChildren(...SKELETON[kind](w, h).map(fit).map(([x, y, pw, ph, r, tone]) => {
      const p = document.createElement("i");
      if (tone) p.className = tone;
      Object.assign(p.style, { left: `${x}px`, top: `${y}px`, width: `${pw}px`, height: `${ph}px`, borderRadius: `${r}px` });
      return p;
    }), Object.assign(document.createElement("b"), { className: "shine" }));
  }

  let laid = null;
  function place(name, w, h, k) {
    const f = frames[name], clip = f.parentElement;
    Object.assign(f.style, { width: `${w}px`, height: `${h}px`, transform: k === 1 ? "" : `scale(${k})` });
    clip.style.width = `${w * k}px`;
    clip.style.height = `${h * k}px`;
    // Nora's hub: her chat in a window, her list on a phone; Theo's phone: his chat (on the phone alone: Nora's list)
    skeleton(name, name === "nora" ? (narrow.matches ? "list" : "desk") : PHONE_ONLY ? "list" : "chat", w, h, k);
  }
  function layout() {
    const mode = PHONE_ONLY ? "phone" : narrow.matches ? "nora" : "both";
    laid = narrow.matches;
    const stage = $("stage");
    stage.dataset.show = mode;
    $("top").hidden = !(ALONE && mode === "both");
    const pad = ALONE && mode === "both" ? 56 : 0, W = innerWidth - pad, Hv = innerHeight - pad;
    if (mode === "nora") {   // the page's own phone layout, full size, under an iPhone's status bar
      document.documentElement.style.setProperty("--k", FULL_K);
      const top = SBAR * FULL_K;
      place("nora", innerWidth, innerHeight - top, 1);
      $("win-nora").style.width = "";
      return;
    }
    if (mode === "phone") {   // one phone holding Nora's hub, as large as the room lets it
      const k = Math.min(Hv / H, W / PHONE_W) * 0.98;
      document.documentElement.style.setProperty("--k", k);
      place("theo", THEO[0], THEO[1], (SCREEN * k) / THEO[0]);
      return;
    }
    // both: the height sets k, unless Nora's page would get narrower than NORA_MIN
    // (2 px kept round the edge: the frames' hairlines and a rounding of the scale stay inside the room)
    const k = Math.min((Hv - 2) / H, (W - 4) / (PHONE_W + GAP + NORA_MIN * (H - BAR) / NORA_H));
    const s = ((H - BAR) * k) / NORA_H;   // Nora's page scale
    const winW = Math.min(W - 4 - (PHONE_W + GAP) * k, NORA_MAX * s);
    document.documentElement.style.setProperty("--k", k);
    place("nora", winW / s, NORA_H, s);
    $("win-nora").style.width = `${winW}px`;
    place("theo", THEO[0], THEO[1], (SCREEN * k) / THEO[0]);
  }

  // ---- the story between the two hubs
  const AUTO_MS = { narrow: 4000, wide: 9000 };   // Theo answers by himself after this (the visitor may tap first)
  let theoAsked = 0;
  // Theo's hub: at once beside Nora's window; on a phone (his window not shown) only once Nora has answered her card,
  // the moment his phone takes the story — nothing of his loads before, while the visitor waits for Nora's hub
  function theoNow() {
    if (frames.theo.getAttribute("src") !== "about:blank") return;
    frames.theo.src = `${LANG === "en" ? "/" : `/${LANG}/`}theo/${built("?frame=theo")}#/s/copy`;
  }
  function bridge() {
    const nora = demo("nora"), theo = demo("theo");
    if (PHONE_ONLY) return;
    if (nora && !theo && nora.choice("card") && nora.past("card")) theoNow();
    if (!nora || !theo) return;
    // Nora's answer to her hub's card reached Theo's hub (a shorter headline: his phone shows the card)
    if (nora.choice("card") && nora.past("card") && !nora.playing && !theo.past("card") && !theo.playing) {
      theo.play("card", nora.choice("card"));
    }
    // Theo's answer played on his hub: the same story goes on at Nora's (the copy comes over the bus)
    if (theo.past("theo-card") && !theo.playing && nora.past("card") && !nora.past("theo-card") && !nora.playing) {
      nora.play("theo-card", theo.choice("theo-card"));
    }
    // Theo's card waits on his phone: he answers by himself in a few seconds
    const card = theo.scene === "card" && !theo.playing && doc("theo")?.querySelector("form.ask-card label.opt");
    if (!card) { theoAsked = 0; return; }
    theoAsked = theoAsked || Date.now();
    if (Date.now() - theoAsked > AUTO_MS[narrow.matches ? "narrow" : "wide"]) {
      theoAsked = 0;
      card.click();
    }
  }

  // a phone's status bar in the colour of the page's top under it, as in the app (the list grey, a chat white)
  function sbarColour(screen, f) {
    // the skeleton still on: the status bar in its colour (the list's grey, a chat's white)
    if (ready !== "yes" && plates[f]) { screen.style.setProperty("--sbar-bg", getComputedStyle(plates[f]).backgroundColor); return; }
    const d = doc(f);
    let n = d && d.elementFromPoint(8, 2);
    while (n && n.nodeType === 1) {
      const c = getComputedStyle(n).backgroundColor;
      if (c && c !== "transparent" && !/rgba\(.*,\s*0\)$/.test(c)) { screen.style.setProperty("--sbar-bg", c); return; }
      n = n.parentElement;
    }
  }

  // ---- ready: the frames in sight have drawn their hub in Clean and decoded its pictures. Clean draws the heads of the
  // list in a row's ::before (--clean-face) and the tiles of directions as masks (--clean-ic), and puts them in after the
  // rows are there (its own pass, faces.json, the role's head): the pictures are read from the elements and their ::before
  // and ::after, backgrounds and masks, and read again after they are decoded, until no new one comes. The landing keeps
  // its poster over the frame until then: on a slow line the page draws long before its pictures come, and empty squares
  // would show. Said once, to the page the stage is in, and on <html> (data-ready)
  let ready = "no";
  const URL_RE = /url\("?([^")]+)"?\)/g;
  const PROPS = ["backgroundImage", "maskImage", "webkitMaskImage"];
  const decoded = new Set();
  function urlsOf(d) {
    const urls = new Set([...d.images].map((i) => i.currentSrc || i.src));
    const view = d.defaultView, vw = view.innerWidth, vh = view.innerHeight;
    for (const el of d.querySelectorAll("body *")) {
      const box = el.getBoundingClientRect();   // only what is drawn in the frame: a hidden menu's icons the page never fetches
      if (!el.getClientRects().length || box.bottom < 0 || box.top > vh || box.right < 0 || box.left > vw) continue;
      for (const pseudo of [null, "::before", "::after"]) {
        const st = view.getComputedStyle(el, pseudo);
        for (const p of PROPS) for (const m of String(st[p] || "").matchAll(URL_RE)) urls.add(m[1]);
      }
    }
    return [...urls].filter((u) => u && !u.startsWith("data:") && !u.includes("#"));
  }
  function decode(u) {
    const img = new Image();
    img.src = u;
    return img.decode().catch(() => {}).then(() => decoded.add(u));   // a picture that does not come is not waited for
  }
  // every row of the list has what Clean draws for it: a head, the Hub's mark, a direction's icon or its compass tile,
  // or a letter. Until then Clean has not done its pass (a session's emoji waits for faces.json to become a head). A
  // direction without an emoji of its own has no picture of its own by design — the compass tile (data-clean-tile, a
  // mask of clean.css, decoded below with the rest): it never holds the stage
  const faced = (d) => d.documentElement.classList.contains("th-clean") &&
    [...d.querySelectorAll("#list .srow[data-clean-k]")].every((r) => r.hasAttribute("data-clean-face") ||
      r.hasAttribute("data-clean-tile") || r.style.getPropertyValue("--clean-face") || r.style.getPropertyValue("--clean-ic") ||
      r.querySelector('.txt[data-clean-letter]:not([data-clean-letter=""])'));
  async function pictures(d) {
    await d.fonts?.ready;
    for (let round = 0; round < 40; round++) {
      const fresh = urlsOf(d).filter((u) => !decoded.has(u));
      if (!fresh.length && faced(d)) return;
      await Promise.all(fresh.map(decode));
      await new Promise((r) => setTimeout(r, 250));   // Clean's next pass may bring a picture of its own (faces.json came)
    }
  }
  function readiness() {
    if (ready !== "no") return;
    const shown = PHONE_ONLY ? ["theo"] : narrow.matches ? ["nora"] : ["nora", "theo"];
    // the hub is drawn: its rows are there and the phone's loading plates are gone
    const drawn = (d) => d?.querySelector(".srow, .ask-card, main .row") && !d.querySelector("#sk-list, .sk-feed");
    const docs = shown.map((f) => demo(f) && drawn(doc(f)) ? doc(f) : null);
    if (docs.some((d) => !d)) return;
    ready = "loading";
    Promise.all(docs.map(pictures)).then(() => {
      ready = "yes";
      document.documentElement.dataset.ready = "1";
      if (window.parent !== window) window.parent.postMessage({ hubDemo: "ready" }, "*");
    });
  }

  function tick() {
    if (laid !== narrow.matches) layout();   // a window resized with no event (a rotated phone, an emulator)
    readiness();
    // Theo's phone beside the window keeps the frame's white bar (its caption plate shows on it)
    if (PHONE_ONLY) sbarColour($("screen-theo"), "theo");
    sbarColour($("screen-nora"), "nora");
    bridge();
    setTimeout(tick, 250);
  }

  // ---- words and links
  document.documentElement.lang = LANG;
  $("title-nora").textContent = t("sitedemo.nora");
  frames.nora.title = t("sitedemo.nora_frame");
  frames.theo.title = PHONE_ONLY ? t("sitedemo.nora_frame") : t("sitedemo.theo_frame");
  statusBar($("screen-nora"), "nora", t("sitedemo.nora"));
  statusBar($("screen-theo"), PHONE_ONLY ? "nora" : "theo", PHONE_ONLY ? t("sitedemo.nora") : t("sitedemo.theo"));
  $("screen-theo").classList.toggle("white", PHONE_ONLY);
  $("install").textContent = t("sitedemo.install");
  $("install").href = "https://github.com/icons8/hub#quick-start";
  $("github").textContent = t("sitedemo.github");
  $("github").href = "https://github.com/icons8/hub";
  // Nora's hub opens on api's card (the list beside it on a wide screen), as the landing's frame shows it; Theo's phone
  // opens where his hub's questions come. On a phone, and on the phone alone, Nora's hub is her list as the Hub app
  // shows it (?app=1: "Hub ▾" and ☰ at the top, the player gives the page the app's User-Agent).
  const home = LANG === "en" ? "/" : `/${LANG}/`;
  if (PHONE_ONLY) $("win-nora").hidden = true;
  if (HOLD) { /* the skeleton alone (the landing's picture of it is taken so): no hub loads */ }
  else if (PHONE_ONLY) frames.theo.src = `${home}${built("?frame=nora&app=1")}#/sessions`;
  else {
    // on a phone in the landing's dialog (embed) its close button sits at the bottom right: the page keeps its field clear
    // of it (x=1, player.js)
    const x = narrow.matches && query.has("embed") ? "&x=1" : "";
    frames.nora.src = `${home}${built(`?frame=nora${narrow.matches ? "&app=1" : ""}${x}`)}${narrow.matches ? "#/sessions" : "#/s/api"}`;
    if (!narrow.matches) theoNow();   // on a phone Theo's hub is not shown: it comes when the story needs it (bridge)
  }
  addEventListener("resize", layout);
  narrow.addEventListener("change", () => { layout(); if (!narrow.matches && !PHONE_ONLY && !HOLD) theoNow(); });
  frames.nora.addEventListener("load", () => {
    try {   // the version of the hub the demo was built from: the window's title says it on a hover
      const version = frames.nora.contentWindow.__demoPack?.version;
      if (version) $("bar-nora").title = t("sitedemo.nora_built", { version });
    } catch { /* not readable yet */ }
  });
  layout();
  tick();
  // the skeleton is on the screen (the windows, their captions and plates): said once, to the page the stage is in (the
  // landing shows the stage from here, its own picture of the skeleton until then) and on <html> (data-shell)
  (document.fonts?.ready || Promise.resolve()).then(() => requestAnimationFrame(() => requestAnimationFrame(() => {
    document.documentElement.dataset.shell = "1";
    if (window.parent !== window) window.parent.postMessage({ hubDemo: "shell" }, "*");
  })));
  window.__stage = { frames: Object.keys(frames) };
})();
