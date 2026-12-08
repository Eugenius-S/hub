// The shell: the app's own screens (the list of hubs, errors, settings) in the WebView that has the Capacitor bridge.
// The hub's page never runs here — it opens in HubView, a window without a bridge. What decides is in hubs.mjs and
// texts.mjs (tested with node --test); this file only puts it on the screen.
import { addLocal, load, pathKey, remove, save, startHub, withPath, withPorts } from "./hubs.mjs";
import { firstTime, forgetOldLinks, pairedHub, parseOpen, parsePair } from "./pair.mjs";
import { pickLang, t as tr } from "./texts.mjs";

const Cap = window.Capacitor;
const HubView = Cap?.Plugins?.HubView;
const HubPair = Cap?.Plugins?.HubPair;
const Scanner = Cap?.Plugins?.CapacitorBarcodeScanner;
const App = Cap?.Plugins?.App;
let catalog = {};
let lang = "en";
const t = (key, vars) => tr(catalog, lang, key, vars);

async function texts() {
  try {
    const all = await (await fetch("i18n.json")).json();
    lang = pickLang(Object.keys(all), navigator.languages);
    catalog = all;
  } catch {
    catalog = {};
  }
  document.documentElement.lang = lang;
}

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "onclick") e.addEventListener("click", v);
    else e.setAttribute(k, v);
  }
  for (const k of kids) e.append(k);
  return e;
}

function render(note = "", action = "") {
  const app = document.getElementById("app");
  const hubs = load(localStorage);
  app.replaceChildren(
    el("h1", {}, t("mobile.shell.title")),
    note ? el("p", { class: "note", role: "status" }, note) : "",
    action,
    hubs.length ? el("ul", { class: "hubs" }, ...hubs.map((h) => el("li", {},
      el("div", { class: "hubbox" }, el("button", { class: "hub", onclick: () => open(h) }, h.name || h.id),
        ...(pathKey(h.path) ? [el("span", { class: "path", onclick: () => open(h) }, t(pathKey(h.path)))] : [])),
      el("button", { class: "remove", "aria-label": t("mobile.shell.remove", { name: h.name || h.id }),
        onclick: () => forget(h) }, "×"))))
      : el("p", { class: "empty" }, t("mobile.shell.empty")),
    Scanner ? el("button", { class: "primary", id: "scan", onclick: scan }, t("mobile.pair.scan")) : "",
    el("p", { class: "hint" }, t("mobile.pair.hint")),
    el("form", { class: "local", id: "local" },
      el("label", { for: "addr" }, t("mobile.shell.local_label")),
      el("input", { id: "addr", inputmode: "url", autocomplete: "off", placeholder: "http://127.0.0.1:8787" }),
      el("button", { type: "submit" }, t("mobile.shell.add"))),
  );
  document.getElementById("local").addEventListener("submit", (e) => {
    e.preventDefault();
    const r = addLocal(load(localStorage), document.getElementById("addr").value);
    if (r.error) return render(r.error === "exists" ? t("mobile.shell.err_exists") : t("mobile.shell.err_address"));
    save(localStorage, r.hubs);
    render();
  });
}

async function open(hub, to = "") {
  if (!HubView) return render(t("mobile.shell.err_no_window"));
  try {
    const r = hub.channel
      ? await HubView.open({ id: hub.id, name: hub.name || "", channel: hub.channel, ports: hub.ports || undefined,
        to: to || undefined })
      : await HubView.open({ id: hub.id, name: hub.name || "", web: hub.web, files: hub.files || undefined });
    if (r?.ports) save(localStorage, withPorts(load(localStorage), hub.id, r.ports));   // the same origins next time: the cache stays
  } catch (e) {
    const code = e?.code || "";
    if (code === "hub_old") return render(t("mobile.shell.err_hub_old"));
    // Android's WebView without profiles, two hubs or more: one store for all of them — not opened (the audit, 08.12)
    if (code === "webview_old") {
      return render(t("mobile.shell.err_webview_old"), el("a", { class: "primary button", id: "update-webview",
        href: "https://play.google.com/store/apps/details?id=com.google.android.webview" }, t("mobile.shell.update_webview")));
    }
    // the channel's own failures and an unpairing are said by their events ("failed", "revoked") or the window's
    // loading screen; "closed" — the person left the window before its page came
    if (["key_changed", "offline", "unreachable", "tls", "channel", "revoked", "closed"].includes(code)) return;
    render(t("mobile.shell.err_open", { why: String(e?.message || e) }));
  }
}

// a hub is forgotten here: its keys and cookies go too (the hub's own "Unpair" is on its page)
async function forget(hub) {
  if (hub.channel && HubPair) await HubPair.forget({ r: hub.id }).catch(() => {});
  save(localStorage, remove(load(localStorage), hub.id));
  render();
}

async function scan() {
  try {
    const r = await Scanner.scanBarcode({ hint: 0, scanInstructions: " ", scanButton: false, scanText: " ",
      cameraDirection: 1, scanOrientation: 3 });
    if (r?.ScanResult) link(r.ScanResult, "scan");
  } catch {
    render();   // closed without a code
  }
}

// a link from the scanner ("scan"), the camera app or another app ("os"): pairing asks first, open only navigates
function link(url, from) {
  const open1 = parseOpen(url);
  if (open1) {
    const hub = load(localStorage).find((h) => h.id === open1.hub);
    return hub ? open(hub, open1.to) : render(t("mobile.pair.unknown_hub"));
  }
  const p = parsePair(url);
  if (p.error) return render(p.error === "version" ? t("mobile.pair.err_version") : t("mobile.pair.err_link"));
  // a pairing link of the app's own scheme handed over by the system: any app may claim the scheme, so its code may
  // have been seen elsewhere — only the https link (Universal Links, App Links) or the app's own scanner pair
  if (p.legacy && from !== "scan") return render(t("mobile.pair.err_scheme"));
  confirmPair(p);
}

// "Pair with <name>?" on the screen: a link never pairs by itself (spec §7-6)
function confirmPair(p) {
  const app = document.getElementById("app");
  app.replaceChildren(
    el("h1", {}, t("mobile.pair.title")),
    el("p", { class: "ask" }, t("mobile.pair.ask", { name: p.n })),
    el("p", { class: "hint" }, p.s),
    el("div", { class: "row" },
      el("button", { class: "primary", id: "pair-yes", onclick: () => doPair(p) }, t("mobile.pair.yes")),
      el("button", { class: "secondary", onclick: () => render() }, t("mobile.pair.no"))),
  );
}

async function doPair(p) {
  document.getElementById("pair-yes")?.setAttribute("disabled", "");
  try {
    const answer = await HubPair.pair(p);
    const hub = pairedHub(p, answer);
    save(localStorage, [...remove(load(localStorage), hub.id), hub]);
    render(t("mobile.pair.done", { name: hub.name }));   // under the window: the list, back from it, says so
    open(hub);   // paired — its window at once (spec §4: the last step is the hub's window)
  } catch (e) {
    const code = e?.code || "";
    if (code === "pair_token") return render(t("mobile.pair.err_token"));
    if (code === "pair_rate") return render(t("mobile.pair.err_rate"));
    if (code === "key_changed") return render(t("mobile.shell.err_key_changed"));
    if (code === "offline" || code === "unreachable") return render(t("mobile.shell.err_unreachable"));
    render(t("mobile.pair.err_failed"));
  }
}

// why the channel could not bring the page, in words (spec §5.1)
function failure(reason) {
  if (reason === "key_changed") return t("mobile.shell.err_key_changed");
  if (reason === "offline") return t("mobile.shell.err_offline");
  if (reason === "unreachable") return t("mobile.shell.err_unreachable");
  return t("mobile.shell.err_channel");
}

await texts();
HubView?.addListener("closed", () => render());
// the window's way to its hub changed (directly at home, through the server): the list says it under the hub's name
HubView?.addListener("path", (e) => {
  const hubs = withPath(load(localStorage), e.id, e);
  save(localStorage, hubs);
  // the line of that hub in the list now, without drawing the list anew (a note on the screen stays)
  const i = hubs.findIndex((h) => h.id === e.id);
  const box = document.querySelectorAll(".hubs .hubbox")[i];
  if (!box) return;
  box.querySelector(".path")?.remove();
  const key = pathKey(hubs[i].path);
  if (key) box.append(el("span", { class: "path", onclick: () => open(hubs[i]) }, t(key)));
});
HubView?.addListener("failed", async (e) => {
  await HubView.close();
  // the window's proxy lost a port in the background (iOS): the window stopped; the hub opens anew — a new proxy and
  // a new launch secret (the audit, 08.12)
  const hub = e.reason === "lost" && load(localStorage).find((h) => h.id === e.id);
  if (hub) return open(hub);
  render(failure(e.reason));
});
HubView?.addListener("revoked", async (e) => {
  const hubs = load(localStorage);
  const gone = hubs.find((h) => h.id === e.id);
  save(localStorage, remove(hubs, e.id));
  await HubPair?.forget({ r: e.id }).catch(() => {});
  await HubView.close();
  render(t("mobile.shell.revoked", { name: gone?.name || e.id }));
});
// a new intent is always acted on (a second tap on the same push opens it again) and remembered, so that only the
// launch intent a cold start replays is skipped
let fresh = false;   // a new intent came while starting: it is the one the person just gave, the launch one is older
App?.addListener("appUrlOpen", (e) => { fresh = true; firstTime(localStorage, e.url).catch(() => {}); link(e.url, "os"); });
await forgetOldLinks(localStorage).catch(() => {});   // before the launch link is looked at: it may be among them
render();
const launched = await App?.getLaunchUrl?.().catch(() => null);
if (launched?.url && await firstTime(localStorage, launched.url).catch(() => true) && !fresh) link(launched.url, "os");
// nothing asked (no link, no push's tap; a launch link replayed again is not asked): the only hub opens by itself,
// the list is one step back from it
else if (!fresh) {
  const only = startHub(load(localStorage));
  if (only) open(only);
}
