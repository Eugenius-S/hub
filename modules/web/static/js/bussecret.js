// A secret of the Secrets to another hub over the bus (core/bussecret.py, modules/web/bussecretweb.py). The page only
// names a secret: the core reads the vault and seals the letter, no value passes through the browser either way.
// - the Secrets tab: "Give to a hub…" in a secret's window — the hubs it may go to (linked, the code checked, a core
//   that reads it; the others greyed with why), the words to that hub, «Give» (POST /api/secrets/give; the tab's PIN
//   opened it already); the line "Came from the hub X" of a secret another hub gave;
// - a session's card for it (cards.js): «Give» goes by its own path, POST /api/secrets/send, with the tab's PIN when one
//   is set — the general answer of a card gives nothing; «Do not give» the same way.
import { el } from "./dom.js";
import { post } from "./api.js";
import { t } from "./i18n.js";

// the line of a secret another hub gave (vault `from`): which hub, which session there wrote the letter
export function fromText(from, when) {
  const key = from.session ? "web.secrets.from_hub_session" : "web.secrets.from_hub";
  return t(key, { hub: from.hub || "", session: from.session || "", when });
}

// why a linked hub cannot take a secret now; "" — it can
function whyNot(c, relayV) {
  if (c.status !== "known") return t("web.secrets.give_not_accepted");
  if (!c.verified) return t("web.secrets.give_not_checked");
  if (c.quarantine) return t("web.secrets.give_quarantine");
  if ((relayV || 1) < 4) return t("web.secrets.give_relay_old");
  return c.v4 ? "" : t("web.secrets.give_old_hub");
}

// "Give to a hub…": a block under the window's facts — the hub, the words, «Give»; done(text, bad) says the outcome
export function giveBlock(m, done) {
  const box = el("div", "sec-dlg-sec sec-give");
  const open = el("button", "btn small", t("web.secrets.give"));
  open.type = "button";
  box.append(open);
  open.addEventListener("click", async () => {
    open.disabled = true;
    const r = await post("/api/bus/act", { op: "view" }), view = r.data || {};
    open.disabled = false;
    if (r.error || !view.enabled) return done(r.error || t("web.secrets.give_no_bus"), true);
    box.replaceChildren(form(m, view, done));
  });
  return box;
}

function form(m, view, done) {
  const f = el("div", "sec-give-form");
  const hubs = el("select");
  let usable = 0;
  for (const c of view.contacts || []) {
    const why = whyNot(c, view.relay && view.relay.bus_v);
    const o = el("option", null, why ? `${c.label} (${why})` : c.person ? `${c.label} (${c.person})` : c.label);
    o.value = c.name;
    o.disabled = !!why;
    if (!why && !usable++) o.selected = true;
    hubs.append(o);
  }
  const words = el("textarea");
  words.rows = 2;
  words.placeholder = t("web.secrets.give_words_hint");
  const go = el("button", "btn small primary", t("web.secrets.give_go"));
  go.type = "button";
  go.disabled = !usable;
  go.addEventListener("click", async () => {
    if (!words.value.trim()) { words.focus(); return done(t("web.secrets.give_words_needed"), true); }
    go.disabled = true;
    const r = await post("/api/secrets/give", { name: m.name, contact: hubs.value, text: words.value });
    go.disabled = false;
    if (r.error) return done(r.error, true);
    done(t("web.secrets.give_done", { name: m.name, hub: hubs.selectedOptions[0]?.textContent || hubs.value }), false);
  });
  // visible labels, as the window's other fields (secrets.js field()): a placeholder alone is gone once typed into
  const labeled = (text, input) => { const l = el("label", "sec-field"); l.append(el("span", null, text), input); return l; };
  f.append(el("h3", null, t("web.secrets.give_head")), labeled(t("web.secrets.give_hub"), hubs),
           labeled(t("web.secrets.give_words"), words), el("small", "ac-muted", t("web.secrets.give_what")), go);
  if (!usable) f.append(el("p", "hint", t("web.secrets.give_none")));
  return f;
}

// a session's card for a secret to a hub: «Give» and «Do not give» by the card's own path; with the tab's PIN set the
// server asks for it (403 code "pin") — a PIN field appears in the card and the press is tried again with it
export function cardAnswer(f, req, pick, label) {
  const say = f.querySelector(".bs-line") || f.appendChild(el("p", "hint bs-line"));
  const send = async (pin) => {
    const r = await post("/api/secrets/send", { card: req.id, pick, ...(pin ? { pin } : {}) });
    if ((r.data || {}).code === "pin" && pick === "give") return askPin(f, say, send, label);
    say.textContent = r.error || "";
  };
  return send();
}

function askPin(f, say, send, label) {
  say.textContent = t("web.secrets.give_pin");
  let pin = f.querySelector(".bs-pin");
  if (!pin) {
    pin = el("input", "bs-pin");
    pin.type = "password";
    pin.inputMode = "numeric";
    pin.autocomplete = "off";
    pin.setAttribute("aria-label", t("web.secrets.give_pin"));
    const go = el("button", "btn small primary", label);
    go.type = "button";
    go.addEventListener("click", () => { if (pin.value) send(pin.value); });
    pin.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); go.click(); } });
    say.after(pin, go);
  }
  pin.focus();
}
