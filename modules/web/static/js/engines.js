// Two engines in one hub (spec d3155086): sessions run on Claude Code or on Codex. The page reads snap.engines — a row per
// engine (allowed, the main one, its program found, its sign-in, its limits, how many sessions) — and each session's
// `engine` and `engine_off` (it sleeps on an engine the hub has turned off). Everything here shows only when the hub has
// two engines or sessions on two: a hub with one engine looks as before. «Settings → Engines» is always there: it is
// where a second engine is turned on.
import { el } from "./dom.js";
import { S, render } from "./state.js";
import { banner, post } from "./api.js";
import { t } from "./i18n.js";
import { group, row, band, rowButton } from "./setrows.js";
import { codeBox } from "./codex.js";
import { confirmDlg } from "./dialogs.js";

export const engineRows = () => (Array.isArray(S.snap?.engines) ? S.snap.engines : []);
const rowOf = (id) => engineRows().find((e) => e.id === id);
// more than one engine is on, or sessions run on more than one (one turned off still has its sessions): the page shows
// engines; otherwise not a node of it changes
export function twoEngines() {
  const rows = engineRows();
  return rows.filter((e) => e.allowed).length > 1 || rows.filter((e) => e.sessions > 0).length > 1;
}
export const engineLabel = (id) => rowOf(id)?.label || (id === "codex" ? "Codex" : "Claude Code");
export const mainEngine = () => engineRows().find((e) => e.default)?.id || "claude";
// the badge: the engine's short name, the same in every language (the products' names)
export const shortEngine = (id) => (id === "codex" ? "Codex" : "Claude");

// "Move to <main engine>": the existing model change — "default" is the main engine's default model (the core keeps
// the conversation of the engine it leaves for a return)
export async function moveToMain(s) {
  const r = await post("/api/session/model", { session: s.name, model: "default" });
  if (r.error) banner(r.error);
  else if (r.data?.queued) banner(r.data.text);
  render();
}

// turn an engine on (the owner's word, as hub engines allow): a hub built entirely on Codex takes Claude Code on after a
// soft restart, which the core asks for itself — said in the banner
export async function turnOn(engine) {
  const r = await post("/api/engines", { do: "allow", engine });
  if (r.error) banner(r.error);
  else if (r.data?.restart) banner(t("web.engines.restart"));
  drop();
}

// the engine badge of a session row; null on a hub with one engine
export function engineBadge(s) {
  if (!twoEngines() || s.engine_off) return null;
  const b = el("span", "eng-badge", shortEngine(s.engine));
  b.dataset.engine = s.engine || "claude";
  b.title = engineLabel(s.engine);
  return b;
}

// the two actions of a session asleep on an engine turned off: as menu items (the list) or buttons (the bar)
export function offActions(s) {
  const off = s.engine_off, main = mainEngine();
  return [
    { label: t("web.engines.move_to", { engine: engineLabel(main) }), onClick: () => moveToMain(s), primary: true },
    { label: t("web.engines.turn_on", { engine: engineLabel(off) }), onClick: () => turnOn(off) },
  ];
}

// ——— «Settings → Engines» ———
let detail = null, loadedAt = 0, loading = false, reload = false, ask = null;   // ask: the engine whose turning off waits for a choice
const note = el("p", "ac-note eng-note");
note.setAttribute("role", "status");
function drop() { loadedAt = 0; load(true); }
// again: a change was made (a switch, an install, a sign-in) while a reading was under way: that reading was asked before
// it and does not say it — one more follows at once, not in half a minute
async function load(again) {
  if (loading) { if (again) reload = true; return; }
  loading = true;
  reload = false;
  try {
    const r = await fetch("/api/engines", { headers: { "X-Hub": "1" } });
    if (r.ok) detail = await r.json();
  } catch { /* the snapshot's rows stay */ } finally {
    loading = false;
    loadedAt = reload ? 0 : Date.now();
  }
  if (reload) return load();
  render();
}

async function act(body, done) {
  note.textContent = "…";
  const r = await post("/api/engines", body);
  note.textContent = r.error ? r.error : done || "";
  if (!r.error && r.data?.restart) note.textContent = t("web.engines.restart");
  ask = null;
  drop();
}

// what the snapshot and /api/engines say of one engine, in one line: found, version, sign-in, sessions
function facts(e, d) {
  const prog = d?.program, login = d?.sign_in, parts = [];
  parts.push(e.found || prog?.found ? (prog?.version ? t("web.engines.version", { version: prog.version }) : t("web.engines.found"))
    : t("web.engines.not_found"));
  if (e.allowed) {
    const acc = login?.account || e.login;
    if (e.lost) parts.push(t("web.codex.row_lost"));   // Codex stopped taking it: a new sign-in is needed
    else if (login ? login.state === "ok" : e.login) parts.push(acc?.email ? t("web.engines.signed_as", { who: acc.email }) : t("web.engines.signed_in"));
    else if (login && ["todo", "failed"].includes(login.state)) parts.push(t("web.engines.signed_out"));
    if (e.pool) parts.push(t("web.engines.pool"));
  }
  parts.push(t("web.engines.sessions", { count: e.sessions || 0 }));
  return parts.join(", ");
}

function onSwitch(e, box) {
  if (box.checked) return act({ do: "allow", engine: e.id });
  if (e.sessions > 0) { ask = e.id; render(); return; }   // its sessions: sleep, or move them all — the owner's choice
  return act({ do: "deny", engine: e.id });
}

function engineRow(e, d) {
  const box = el("input", "switch");
  box.type = "checkbox";
  box.checked = !!e.allowed;
  box.disabled = !!e.default;   // the main engine is not turned off: another one becomes the main first
  // the switch's name is the engine; its checked state says on or off, the tooltip says it in words
  box.setAttribute("aria-label", e.label);
  box.title = e.default ? t("web.engines.main_cannot_off") : e.allowed ? t("web.engines.on_aria", { engine: e.label })
    : t("web.engines.turn_on", { engine: e.label });
  box.addEventListener("change", () => onSwitch(e, box));
  const acts = [];
  const prog = d?.program, login = d?.sign_in;
  if (e.id === "codex" && prog) {
    if (prog.state === "running") acts.push(el("span", "sp-v", t("web.engines.installing")));
    else if (prog.state !== "ok" && (prog.own || !prog.found)) {
      acts.push(rowButton(t(prog.state === "failed" ? "web.engines.install_again" : "web.engines.install"), async () => {
        note.textContent = "…";
        const r = await post("/api/setup/run", { step: "codex" });
        note.textContent = r.error ? r.error : "";
        drop();
      }, "primary"));
    }
    if (e.allowed && prog.state === "ok" && login && ["todo", "failed"].includes(login.state)) {
      acts.push(rowButton(t("web.engines.sign_in"), async () => {
        note.textContent = "…";
        const r = await post("/api/codex/login", {});
        note.textContent = r.error ? r.error : "";
        drop();
      }, "primary"));
    }
  }
  const label = el("span", "sp-lb eng-name");
  label.append(e.label, ...(e.default ? [el("span", "eng-main", t("web.engines.is_main"))] : []));
  const r = row({ label, hint: facts(e, d), actions: [...acts, box], cls: "eng-row" });
  r.dataset.engine = e.id;
  // where the conversations go: under Codex's facts, in its own row
  if (e.id === "codex") r.querySelector(".sp-l").append(el("span", "sp-h eng-data", t("web.engines.openai_note")));
  const out = [r];
  const code = login?.job?.state === "running" && login.job.code ? login.job : null;
  if (e.id === "codex" && code) out.push(codeBox(code.url, code.code));
  if (ask === e.id) {
    const main = engineLabel(mainEngine());
    out.push(band(t("web.engines.off_title", { engine: e.label }), t("web.engines.off_text", { count: e.sessions, engine: e.label }), [
      rowButton(t("web.engines.off_sleep"), () => act({ do: "deny", engine: e.id })),
      rowButton(t("web.engines.off_move", { engine: main }), () => act({ do: "deny", engine: e.id, move: true }), "primary"),
      rowButton(t("web.engines.cancel"), () => { ask = null; render(); }, "quiet"),
    ]));
  }
  return out;
}

function mainRow() {
  const pick = el("select", "eng-pick");
  pick.setAttribute("aria-label", t("web.engines.main_label"));
  pick.translate = false;
  for (const e of engineRows()) {
    const o = el("option", null, e.label);
    o.value = e.id;
    o.selected = !!e.default;
    pick.append(o);
  }
  pick.addEventListener("change", () => {
    const to = pick.value, label = engineLabel(to);
    pick.value = mainEngine();   // until the owner confirms
    confirmDlg(t("web.engines.main_confirm_title", { engine: label }), t("web.engines.main_confirm", { engine: label }),
      t("web.engines.main_ok"), () => act({ do: "main", engine: to }), "");
  });
  return row({ label: t("web.engines.main_label"), hint: t("web.engines.main_hint"), value: pick, cls: "eng-main-row" });
}

export function enginesSection() {
  const wrap = el("div", "settings-groups engines");
  refreshEngines(wrap);
  return wrap;
}

// the snapshot redraws the section; the programs and sign-ins are asked again every 30 s, every 3 s while an install or
// a sign-in goes on
export function refreshEngines(wrap) {
  const busy = (detail?.engines || []).some((d) => d.program?.state === "running" || d.sign_in?.job?.state === "running");
  if (Date.now() - loadedAt > (busy ? 3000 : 30000)) load();
  const by = new Map((detail?.engines || []).map((d) => [d.id, d]));
  const focus = document.activeElement && wrap.contains(document.activeElement) ? document.activeElement : null;
  const sig = JSON.stringify([engineRows(), detail, ask]);
  if (wrap.dataset.sig === sig || focus?.tagName === "SELECT") return;
  wrap.dataset.sig = sig;
  wrap.replaceChildren(group(null, [mainRow()]), group(t("web.engines.list"), engineRows().flatMap((e) => engineRow(e, by.get(e.id)))), note);
}
