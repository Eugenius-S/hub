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

  let laid = null;
  function place(name, w, h, k) {
    const f = frames[name], clip = f.parentElement;
    Object.assign(f.style, { width: `${w}px`, height: `${h}px`, transform: k === 1 ? "" : `scale(${k})` });
    clip.style.width = `${w * k}px`;
    clip.style.height = `${h * k}px`;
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
  if (PHONE_ONLY) {
    $("win-nora").hidden = true;
    frames.theo.src = `${home}${built("?frame=nora&app=1")}#/sessions`;
  } else {
    frames.nora.src = `${home}${built(`?frame=nora${narrow.matches ? "&app=1" : ""}`)}${narrow.matches ? "#/sessions" : "#/s/api"}`;
    if (!narrow.matches) theoNow();   // on a phone Theo's hub is not shown: it comes when the story needs it (bridge)
  }
  addEventListener("resize", layout);
  narrow.addEventListener("change", () => { layout(); if (!narrow.matches && !PHONE_ONLY) theoNow(); });
  frames.nora.addEventListener("load", () => {
    try {   // the version of the hub the demo was built from: the window's title says it on a hover
      const version = frames.nora.contentWindow.__demoPack?.version;
      if (version) $("bar-nora").title = t("sitedemo.nora_built", { version });
    } catch { /* not readable yet */ }
  });
  layout();
  tick();
  window.__stage = { frames: Object.keys(frames) };
})();
