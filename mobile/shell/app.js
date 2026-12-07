// The shell: the app's own screens (the list of hubs, errors, settings) in the WebView that has the Capacitor bridge.
// The hub's page never runs here — it opens in HubView, a window without a bridge. What decides is in hubs.mjs and
// texts.mjs (tested with node --test); this file only puts it on the screen.
import { addLocal, load, remove, save } from "./hubs.mjs";
import { pickLang, t as tr } from "./texts.mjs";

const Cap = window.Capacitor;
const HubView = Cap?.Plugins?.HubView;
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

function render(note = "") {
  const app = document.getElementById("app");
  const hubs = load(localStorage);
  app.replaceChildren(
    el("h1", {}, t("mobile.shell.title")),
    note ? el("p", { class: "note", role: "status" }, note) : "",
    hubs.length ? el("ul", { class: "hubs" }, ...hubs.map((h) => el("li", {},
      el("button", { class: "hub", onclick: () => open(h) }, h.name || h.id),
      el("button", { class: "remove", "aria-label": t("mobile.shell.remove", { name: h.name || h.id }),
        onclick: () => { save(localStorage, remove(hubs, h.id)); render(); } }, "×"))))
      : el("p", { class: "empty" }, t("mobile.shell.empty")),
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

async function open(hub) {
  if (!HubView) return render(t("mobile.shell.err_no_window"));
  try {
    await HubView.open({ id: hub.id, name: hub.name || "", web: hub.web, files: hub.files || undefined });
  } catch (e) {
    render(t("mobile.shell.err_open", { why: String(e?.message || e) }));
  }
}

await texts();
HubView?.addListener("closed", () => render());
render();
