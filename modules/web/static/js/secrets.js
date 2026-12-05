// Settings → Secrets (spec d2345345 §3.3): the hub's own vault. The owner adds, changes, removes and copies secrets;
// agents put them into form fields of their browser and into commands' environment without seeing them
// (`hub secret fill|exec`). The state comes from GET /api/secrets, not from the snapshot, and has no values at all: a
// value reaches the page only as the answer of "Copy" (POST /api/secrets/copy) and is never drawn — agents take
// screenshots of the page. Through Cloudflare Access values travel neither way (`values: false`): the value field and
// "Copy" are not there. A session may put a value in itself (`hub secret add`, spec d2441132): the card names it and the
// file, and "Change" lists the previous values with "Return" — the boxes move sealed, so that works everywhere.
import { el, icon } from "./dom.js";
import { band, group, row as spRow, foldRow } from "./setrows.js";
import { clock } from "./clock.js";
import { post } from "./api.js";
import { copyText } from "./markdown.js";
import { confirmDlg } from "./dialogs.js";
import { locale, t } from "./i18n.js";

const AGAIN = 60000;   // the tab is drawn on every snapshot: the state is asked again no more often than this
const HOLD = 20000;    // a value the browser would not copy after the request waits this long for a second press
let root = null, info = null, asked = 0, form = null, error = "", said = "";
let query = "";   // the search over the secrets
const opened = new Set();   // secrets whose row is open: the list is drawn anew after every load
let held = null;   // {name, field, value, timer}: the value of a refused copy, until the second press or HOLD

function button(label, cls, onClick) {
  const b = el("button", "btn small " + (cls || ""), label);
  b.type = "button";
  b.addEventListener("click", async () => { b.disabled = true; try { await onClick(b); } finally { b.disabled = false; } });
  return b;
}

async function load(force = false) {
  if (!force && Date.now() - asked < AGAIN) return;
  asked = Date.now();
  try {
    const r = await fetch("/api/secrets", { headers: { "X-Hub": "1" } });
    info = r.ok ? await r.json() : null;
  } catch {
    info = null;
  }
  draw();
  window.dispatchEvent(new Event("hub-secrets"));   // the count in the side column of Settings
}

async function act(what, body) {
  const r = await post("/api/secrets/" + what, body);
  error = r.error || "";
  return r;
}

function forget() {
  if (held) clearTimeout(held.timer);
  held = null;
}

// "Copy": in a secure context the clipboard takes the request's promise in the same press (Safari keeps the gesture);
// otherwise the value is copied right after the answer; a browser that refuses that gets a second press, which copies
// at once from memory. The value is never put into the page.
async function copy(name, field) {
  error = said = "";
  if (held && held.name === name && held.field === field) {
    const value = held.value;
    forget();
    try { await copyText(value); said = t("web.secrets.copied"); } catch { error = t("web.secrets.copy_failed"); }
    return draw();
  }
  forget();
  const req = act("copy", { name, field });
  if (window.isSecureContext && navigator.clipboard?.write && window.ClipboardItem) {
    try {
      await navigator.clipboard.write([new ClipboardItem({ "text/plain": req.then((r) => {
        if (r.error) throw new Error(r.error);
        return new Blob([r.data.value], { type: "text/plain" });
      }) })]);
      said = t("web.secrets.copied");
      return draw();
    } catch { /* below: by the answer, or a second press */ }
  }
  const r = await req;
  if (r.error) return draw();
  try {
    await copyText(r.data.value);
    said = t("web.secrets.copied");
  } catch {
    held = { name, field, value: r.data.value, timer: setTimeout(() => { held = null; draw(); }, HOLD) };
  }
  draw();
}

function ago(ts) {
  const d = new Date(typeof ts === "number" ? ts * 1000 : ts);   // the fold keeps the event's time in seconds
  if (Number.isNaN(d.getTime())) return "";
  return clock(d.getTime() / 1000, locale, { day: "numeric", month: "short" });
}

function lastLine(last) {
  if (!last) return t("web.secrets.never_used");
  const when = ago(last.ts), who = last.who || "";
  if (last.how === "copy") return t("web.secrets.last_copy", { when });
  const where = last.where || "";
  const key = last.outcome === "pending" ? "web.secrets.last_pending" : last.outcome === "failed" ? "web.secrets.last_failed"
    : last.how === "exec" ? "web.secrets.last_exec" : "web.secrets.last_fill";
  return t(key, { when, who, where });
}

// who set a value: "" — the owner on this page, ":terminal" — `hub secret add` without a session, else a session
function whoName(who) {
  if (!who) return t("web.secrets.who_you");
  return who === ":terminal" ? t("web.secrets.who_terminal") : t("web.secrets.who_session", { name: who });
}

// where a value came from: a file and its line as "path (KEY)", "stdin" as it is
function sourceText(by) {
  return by.key ? `${by.source || ""} (${by.key})` : by.source || "";
}

// who put a value in, as a text (the "Added" line of an opened secret); none once the owner set a value or returned one here
// (a note or a switch the owner edits leaves the value the session's)
function byText(m) {
  if (!m.by || !m.by.who || m.by.restored) return "";
  return t(m.prev && m.prev.length ? "web.secrets.changed_by" : "web.secrets.added_by",
    { who: whoName(m.by.who), source: sourceText(m.by), when: ago(m.by.ts || m.changed) });
}

// "Change": the previous values (up to three), each with "Return"; the current one goes to them in its turn
function previous(m) {
  const box = el("div", "sec-prev");
  box.append(el("p", "ac-note", t("web.secrets.prev_title")));
  for (const p of m.prev) {
    const when = ago(p.changed), who = whoName(p.by && p.by.who);
    const row = el("div", "sec-row");
    row.append(el("span", "ac-muted", p.by && p.by.source ? t("web.secrets.prev_row_from", { when, who, source: sourceText(p.by) })
      : t("web.secrets.prev_row", { when, who })));
    row.append(button(t("web.secrets.restore"), "", () => {
      confirmDlg(t("web.secrets.restore_title", { when }), t("web.secrets.restore_text"), t("web.secrets.restore"), async () => {
        const r = await act("restore", { name: m.name, id: p.id });
        if (r.error) return draw();
        form = null;
        said = t("web.secrets.restored");
        await load(true);
      }, "");   // not a removal: an ordinary button
    }));
    box.append(row);
  }
  return box;
}

// catalog text with `commands` in backticks — <code> nodes for them
function withCode(text) {
  return text.split("`").map((part, i) => (i % 2 ? el("code", null, part) : document.createTextNode(part)));
}

// a button with an icon before its label; a phone shows the icon only (the label stays its name)
function iconed(b, name) {
  const label = b.textContent;
  b.replaceChildren(icon(name), el("span", "sec-btn-lb", label));
  b.setAttribute("aria-label", label);
  return b;
}

// a chip beside a name ("commands", "with login")
const chip = (text) => el("span", "sec-chip", text);

// a row is the secret (Settings redesign 20A): the name, its note or when it was used last, "Copy"; opened with the chevron:
// the whole note, where it goes, who put it in, when it was used, "Change" and "Remove"
function card(m) {
  const open = opened.has(m.name);
  const c = el("div", "sec-card" + (open ? " open" : ""));
  c.dataset.name = m.name;
  const top = el("div", "sec-top"), left = el("div", "sp-l"), title = el("div", "sec-title");
  title.append(el("span", "sec-name", m.name));
  if (m.commands) title.append(chip(t("web.secrets.commands_badge")));
  if (m.login) title.append(chip(t("web.secrets.with_login")));
  const used = m.value ? lastLine(m.last) : t("web.secrets.no_value");
  left.append(title, el("p", "sp-h sec-line", m.note || used));
  const right = el("div", "sec-row sp-r");
  const again = (f) => held && held.name === m.name && held.field === f;
  const canCopy = m.value && info.values;
  if (canCopy) {
    // with a login the word says which one it copies; without, the short one
    const label = again("password") ? t("web.secrets.copy_again") : t(m.login ? "web.secrets.copy" : "web.secrets.copy_short");
    right.append(iconed(button(label, again("password") ? "primary" : "", () => copy(m.name, "password")), "copy"));
  }
  const more = el("div", "sec-more-body");
  if (m.note) more.append(el("p", "sec-desc", m.note));
  const facts = el("dl", "sec-facts"), fact = (k, v) => { if (v) facts.append(el("dt", null, k), el("dd", null, v)); };
  fact(t("web.secrets.fact_where"), m.sites.length ? m.sites.join(", ") : t("web.secrets.no_sites"));
  fact(t("web.secrets.fact_added"), byText(m));
  fact(t("web.secrets.fact_used"), used);
  more.append(facts);
  const acts = el("div", "sec-row sec-acts");
  if (canCopy && m.login) acts.append(iconed(button(again("username") ? t("web.secrets.copy_again") : t("web.secrets.copy_login"),
    again("username") ? "primary" : "", () => copy(m.name, "username")), "person"));
  acts.append(button(t("web.secrets.edit"), "", () => { form = { name: m.name, isNew: false, m }; error = said = ""; draw(); }));
  acts.append(button(t("web.secrets.remove"), "danger", () => {
    confirmDlg(t("web.secrets.remove_title", { name: m.name }), t("web.secrets.remove_text"), t("web.secrets.remove"),
      async () => { const r = await act("remove", { name: m.name }); if (!r.error) await load(true); else draw(); });
  }));
  more.append(acts);
  more.hidden = !open;
  // closed: "…", opened: the chevron up (the same button)
  const dots = el("button", "btn quiet small sec-more-btn");
  dots.type = "button";
  const face = (on) => { dots.replaceChildren(icon(on ? "chevron" : "more")); };
  face(open);
  dots.setAttribute("aria-label", t("web.settings.more_of", { name: m.name }));
  dots.title = t("web.settings.more_of", { name: m.name });
  dots.setAttribute("aria-expanded", String(open));
  dots.addEventListener("click", () => {
    const on = more.hidden;
    more.hidden = !on;
    c.classList.toggle("open", on);
    face(on);
    dots.setAttribute("aria-expanded", String(on));
    if (on) opened.add(m.name); else opened.delete(m.name);
  });
  right.append(dots);
  top.append(left, right);
  c.append(top, more);
  if (held && held.name === m.name) c.append(el("p", "hint", t("web.secrets.press_again")));
  return c;
}

function field(label, input, hint) {
  const l = el("label", "sec-field");
  l.append(el("span", null, label), input);
  if (hint) l.append(el("small", "ac-muted", hint));
  return l;
}

function editor() {
  const f = el("form", "ac-card sec-form");
  f.autocomplete = "off";
  const m = form.m || { name: "", sites: [], commands: false, note: "", login: false };
  const name = el("input");
  name.value = m.name;
  name.disabled = !form.isNew;
  name.maxLength = 40;
  name.spellcheck = false;
  const login = el("input");
  login.autocomplete = "off";
  login.placeholder = form.isNew ? "" : (m.login ? t("web.secrets.keep") : "");
  const value = el("input");
  value.type = "password";
  value.autocomplete = "new-password";
  value.placeholder = form.isNew ? "" : t("web.secrets.keep");
  const sites = el("textarea");
  sites.rows = 2;
  sites.spellcheck = false;
  sites.value = m.sites.join("\n");
  const commands = el("input");
  commands.type = "checkbox";
  commands.checked = !!m.commands;
  const note = el("input");
  note.maxLength = 200;
  note.value = m.note || "";
  f.append(el("h4", null, form.isNew ? t("web.secrets.add") : t("web.secrets.edit_title", { name: m.name })),
    field(t("web.secrets.name"), name, t("web.secrets.name_hint")));
  if (info.values) {
    f.append(field(t("web.secrets.login"), login), field(t("web.secrets.value"), value));
  } else f.append(el("p", "hint warn", t("web.secrets.no_values_remote")));
  f.append(field(t("web.secrets.sites_label"), sites, t("web.secrets.sites_hint")));
  const opt = el("label", "opt"), txt = el("span");
  txt.append(document.createTextNode(t("web.secrets.commands")), el("small", null, t("web.secrets.commands_hint")));
  opt.append(commands, txt);
  f.append(opt, field(t("web.secrets.note"), note));
  if (!form.isNew && m.prev && m.prev.length) f.append(previous(m));
  const save = el("button", "btn small primary", t("web.secrets.save"));
  save.type = "submit";
  const cancel = button(t("web.secrets.cancel"), "", () => { form = null; error = ""; draw(); });
  const row = el("div", "sec-row");
  row.append(save, cancel);
  f.append(row);
  if (error) f.append(el("p", "hint warn", error));
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    save.disabled = true;
    const body = { name: name.value.trim(), sites: sites.value.split(/\s+/).filter(Boolean), commands: commands.checked,
                   note: note.value.trim(), new: form.isNew };
    if (info.values && value.value) body.password = value.value;
    if (info.values && login.value.trim()) body.login = login.value.trim();   // empty: a new one without, an old one as it is
    const r = await act("save", body);
    value.value = "";
    save.disabled = false;
    if (r.error) return draw();
    form = null;
    said = t("web.secrets.saved");
    await load(true);
  });
  return f;
}

function draw() {
  if (!root) return;
  if (!info) return void root.replaceChildren();
  const typing = root.contains(document.activeElement) && document.activeElement.matches(".sec-find input");
  const sec = el("section", "settings-sec ac secrets");
  // the hubs of this account without a page password (spec d2344898 §2.0): anyone on this computer opens their page — on top
  if (Array.isArray(info.unlocked) && info.unlocked.length) {
    const go = el("button", "btn small primary", t("web.secrets.set_password"));
    go.type = "button";
    go.addEventListener("click", () => dispatchEvent(new CustomEvent("hub-open-settings", { detail: "general" })));
    sec.append(band(t("web.secrets.unlocked_band", { count: info.unlocked.length }), t("web.secrets.unlocked_who", { names: info.unlocked.join(", ") }), [go]));
  }
  const warn = { no_lib: "web.secrets.no_lib", lost: "web.secrets.lost", key_inside: "web.secrets.key_inside",
                 broken: "web.secrets.broken" }[info.state];
  if (!info.on) sec.append(el("p", "hint warn", t("web.secrets.off")));
  if (warn) {
    const p = el("div", "sec-more");
    p.append(el("p", "hint warn", t(warn)));
    if (info.state === "no_lib") p.append(button(t("web.secrets.install"), "primary", async (b) => {
      b.textContent = t("web.secrets.installing");
      const r = await act("install", {});
      if (!r.error) await load(true); else draw();
    }));
    if (info.state === "lost") p.append(button(t("web.secrets.start_over"), "", () => {
      confirmDlg(t("web.secrets.start_over"), t("web.secrets.start_over_text"), t("web.secrets.start_over"),
        async () => { const r = await act("start-over", {}); if (!r.error) await load(true); else draw(); });
    }));
    sec.append(p);
  }
  if (!info.values) sec.append(el("p", "hint warn", t("web.secrets.no_values_remote")));
  if (info.state === "ok" || info.state === "lost") {
    const top = el("div", "sec-tools");
    // the search and "Add a secret" in one line (a phone: the search over the button)
    if (info.items.length) {
      const find = el("label", "sec-find");
      const input = el("input");
      input.type = "search";
      input.value = query;
      input.placeholder = t("web.secrets.find");
      input.setAttribute("aria-label", t("web.secrets.find"));
      input.addEventListener("input", () => { query = input.value; filter(); });
      find.append(icon("search"), input);
      top.append(find);
    }
    if (!form && info.state === "ok") {
      const add = button(t("web.secrets.add"), "primary", () => { form = { isNew: true }; error = said = ""; draw(); });
      add.classList.replace("small", "sec-add");   // 36 high, as the search beside it
      add.prepend(icon("plus"));
      top.append(add);
    }
    if (top.children.length) sec.append(top);
    if (said) sec.append(el("p", "ac-note ac-muted sec-said", said));
    if (form) sec.append(editor());
    if (error && !form) sec.append(el("p", "hint warn", error));
    if (info.items.length) {
      const list = el("div", "sec-list");
      list.append(...info.items.map(card), el("p", "sp-h sec-none", t("web.secrets.no_match")));
      sec.append(group(t("web.settings.tab.secrets"), [list], { count: info.items.length }));
    } else if (!form) sec.append(group(t("web.settings.tab.secrets"), [spRow({ label: t("web.secrets.empty") })], { count: 0 }));
  }
  // for agents: the commands they use, and how the vault keeps the values (the long words are one row away)
  const intro = el("p", "ac-note sec-intro");
  intro.append(...withCode(t("web.secrets.intro")));
  const cmds = el("span", "sec-cmds");
  for (const c of ["hub secret list", "add", "fill", "exec"]) cmds.append(el("code", null, c));
  sec.append(group(t("web.secrets.agents_head"), [
    spRow({ label: t("web.secrets.commands_row"), hint: t("web.secrets.commands_row_hint"), value: cmds }),
    foldRow(t("web.secrets.storage_row"), [intro, el("p", "ac-note", t("web.secrets.boundary"))], "secrets:storage"),
  ], { cls: "sec-agents" }));
  root.replaceChildren(sec);
  filter();
  if (typing) root.querySelector(".sec-find input")?.focus();
}
// the search hides the secrets whose name and note do not hold it
function filter() {
  const q = query.trim().toLocaleLowerCase();
  let shown = 0;
  for (const c of root?.querySelectorAll(".sec-card") || []) {
    const m = info.items.find((x) => x.name === c.dataset.name);
    c.hidden = !!q && !`${m?.name || ""} ${m?.note || ""}`.toLocaleLowerCase().includes(q);
    shown += !c.hidden;
  }
  const none = root?.querySelector(".sec-none");
  if (none) none.hidden = shown > 0;
}

export function secretsWarn() {
  if (!info) { load(); return 0; }   // asked at most once a minute; its answer redraws Settings (hub-secrets)
  return (["no_lib", "lost", "key_inside", "broken"].includes(info.state) ? 1 : 0) + (Array.isArray(info.unlocked) && info.unlocked.length ? 1 : 0);
}

export function secretsSection() {
  root = el("div", "secrets-wrap");
  load(true);
  return root;
}

// the tab is refreshed on every snapshot: ask again now and then, never while the form is open or a value is held
export function refreshSecrets() {
  if (!form && !held && !(root && root.contains(document.activeElement))) load();
}
