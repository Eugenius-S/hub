// Commands typed with "/" in the session input field. Two kinds:
//   core commands — /compact, /reload, /model … — the page does not type them into the session as text but records
//     the same fact for the core as the button or `hub session compact`: the core knows a compaction is under way and
//     does not confuse it with "idle, but a message is pending" (a text /compact could get stuck, the watchdog
//     raised an alarm, the hub compacted a second time);
//   plugin commands — a plugin declares them itself (hub.addCommand, API 1.13), the page calls its run without the model.
// Only what the core and plugins know is executed from the list; any other "/name" (a skill, a foreign command) goes
// to the session as plain text, just as without the command popup. A path (/Users/…) is not a command either and
// also goes as text.
import { post } from "./api.js";
import { confirmDlg } from "./dialogs.js";
import { S } from "./state.js";
import { t } from "./i18n.js";

const NAME = /^[a-z0-9][a-z0-9-]*$/;
// what the core accepts in /model and /effort — from the snapshot (core/catalog)
const lists = () => S.snap?.commands || {};
const codexHub = () => lists().codex === true;   // a hub entirely on Codex: its models are codex/<id>

// the page server's response: an error becomes an exception with its text (the field gets the typed text back); if the
// core did not record it in time, say so (queued) rather than "accepted"
async function call(path, body, ok) {
  const r = await post(path, body);
  if (r.error) throw new Error(r.error);
  return r.data?.queued || r.data?.text ? r.data.text : ok;
}

// What a command takes after its name, for the popup (suggest below): `modes` — one row each, with its own line of
// explanation (hint: a string, or a function of the words typed so far). use — how the row reads ("deputies", "<hours>");
// fill — what Tab/Enter types after the name (default: use; "" for a placeholder: the row only leaves the cursor where
// the value goes, or, with nothing else to type, runs the command as typed); more — the command cannot run yet; when —
// what the words typed before this one must look like (default: none at all), so "deputies" may follow the hours but
// not itself; after — instead of `when`: a pattern the text after the command starts with (it may end the text), the
// rest is what the row's fill is matched against (a name with spaces, hours typed without the space after them).
// `modes` may be a function: a row can depend on the snapshot (the deputies' names).
const mode = (use, hint, rest = {}) => ({ use, hint, fill: use, ...rest });
const HOURS = "\\d+(?:[.,]\\d+)?";
const AWAY_HEAD = new RegExp(`^(?:${HOURS})?$`);   // nothing, or the hours: "deputies" may follow
const AWAY_DEPUTIES = new RegExp(`^(?:${HOURS}\\s+)?deputies\\s+`, "i");   // after "deputies": whom
const awayModes = () => {
  const people = S.snap?.owner?.deputy_list || [];
  return [
    mode("", t("web.cmd.away_m_open")),
    mode("", (head) => t("web.cmd.away_m_for", { hours: head.trim() }), { after: new RegExp(`^${HOURS}\\s*$`) }),
    mode(t("web.cmd.away_m_hours_use"), t("web.cmd.away_m_hours"), { fill: "", more: true }),
    // "deputies" waits for a name once the core knows some (the snapshot's owner.deputy_list); after it the row of them all
    // and one row per deputy, with the area
    mode("deputies", t("web.cmd.away_m_deputies"), { when: AWAY_HEAD, more: people.length > 0 }),
    ...(people.length ? [mode("", t("web.cmd.away_m_all"), { after: AWAY_DEPUTIES })] : []),
    ...people.map((d) => mode("", d.zone, { fill: d.name, after: AWAY_DEPUTIES })),
  ];
};

// the same list for clients outside the page — commands.list of the snapshot (server.py COMMANDS; a test checks the names)
const CORE = [
  // the core decides when to compact and restart; progress shows as lines in the feed ("compacting", "compacted",
  // "restarted")
  { name: "compact", args: t("web.cmd.compact_args"), hint: t("web.cmd.compact_hint"), run: (a, c) => call("/api/session/compact",
    { session: c.name, ...(a ? { text: a } : {}) }, t("web.cmd.compact_ok")),
    modes: () => [mode("", t("web.cmd.compact_hint")), mode(t("web.cmd.compact_args"), t("web.cmd.compact_m_keep"), { fill: "", more: true })] },
  { name: "reload", hint: t("web.cmd.reload_hint"), run: (_, c) => call("/api/session/reload", { session: c.name }, t("web.cmd.reload_ok")) },
  { name: "model", args: t("web.cmd.model_args"), hint: t("web.cmd.model_hint"), choices: () => lists().models,
    modes: () => (lists().models || []).map((m) => mode(m, "")),
    // a full claude-… id too; a hub on Codex (its models are codex/<id>) — any codex/<id>, as the core accepts
    // a hub with two engines (lists().groups) — either. A level after the model (/model <model> <level>, as the feed
    // shows a pick of the model menu) — both in one restart (d3193556)
    need: (a) => {
      const [m, level, more] = a.split(/\s+/);
      const ok = (lists().models || []).includes(m) || (codexHub() ? /^codex\/[A-Za-z0-9][\w.:-]{0,79}$/ : /^claude-[\w.[\]-]+$/).test(m)
        || !!lists().groups?.codex && /^codex\/[A-Za-z0-9][\w.:-]{0,79}$/.test(m);
      return ok && !more && (!level || [...(lists().efforts || []), "default"].includes(level));
    },
    run: (a, c) => {
      const [model, level] = a.split(/\s+/);
      return call("/api/session/model", { session: c.name, model, ...(level ? { level } : {}) },
        t("web.cmd.model_ok", { name: c.name, value: a }));
    } },
  { name: "effort", args: t("web.cmd.effort_args"), hint: t("web.cmd.effort_hint"), choices: () => [...(lists().efforts || []), "default"],
    modes: () => [...(lists().efforts || []).map((e) => mode(e, "")), mode("default", t("web.cmd.effort_m_default"))],
    need: (a) => [...(lists().efforts || []), "default"].includes(a),   // default — clear the session's own level (it is not in the snapshot)
    run: (a, c) => call("/api/session/effort", { session: c.name, level: a }, t("web.cmd.effort_ok", { name: c.name, value: a })) },
  { name: "stop", hint: t("web.cmd.stop_hint"), run: (_, c) => call("/api/interrupt", { session: c.name }, t("web.cmd.stop_ok")) },
  // specs for this session (core/specmode.py): only a person turns them on, here or in Telegram
  { name: "spec", args: t("web.cmd.spec_args"), hint: t("web.cmd.spec_hint"), choices: () => ["on", "off"],
    modes: () => [mode("on", t("web.cmd.spec_m_on")), mode("off", t("web.cmd.spec_m_off"))],
    need: (a) => ["on", "off"].includes(a),
    run: (a, c) => call("/api/session/spec", { session: c.name, on: a === "on" },
      t(a === "on" ? "web.cmd.spec_on" : "web.cmd.spec_off", { name: c.name })) },
  { name: "away", args: t("web.cmd.away_args"), hint: t("web.cmd.away_hint"), modes: awayModes, run: (a) => {
    // /away [hours] [deputies [<person> …]]: the deputies' areas go to them (core/deputies.py)
    const words = a.split(/\s+/).filter(Boolean), at = words.findIndex((w) => w.toLowerCase() === "deputies");
    // a deputy's name may have spaces: the longest known names are taken whole, the other words one by one
    const known = (S.snap?.owner?.deputy_list || []).map((d) => d.name).sort((x, y) => y.length - x.length);
    const names = [];
    for (let rest = at < 0 ? [] : words.slice(at + 1); rest.length;) {
      const hit = known.find((n) => n.toLowerCase().split(/\s+/).every((w, i) => (rest[i] || "").toLowerCase() === w));
      const take = hit ? hit.split(/\s+/).length : 1;
      names.push(hit || rest[0]);
      rest = rest.slice(take);
    }
    const flag = at < 0 ? null : (names.length ? names : true);
    const h = at < 0 ? words : words.slice(0, at);
    const hours = h.length ? Number(h[0].replace(",", ".")) : null;
    if (h.length > 1 || (h.length && !(hours > 0))) throw new Error(t("web.cmd.away_bad"));
    return call("/api/away", { ...(hours ? { hours } : {}), ...(flag ? { deputies: flag } : {}) },
      hours ? t("web.cmd.away_for", { hours: h[0] }) : t("web.cmd.away_ok"));
  } },
  { name: "back", hint: t("web.cmd.back_hint"), run: () => call("/api/owner/back", {}, t("web.cmd.back_ok")) },
  { name: "restart", args: t("web.cmd.restart_args"), hint: t("web.cmd.restart_hint"),
    modes: () => [mode("", t("web.cmd.restart_m_all")), mode(t("web.cmd.restart_args"), t("web.cmd.restart_m_parts"), { fill: "", more: true })],
    run: (a) => {
    const parts = a.split(/\s+/).filter(Boolean);
    if (parts.length) return call("/api/restart", { parts }, t("web.cmd.restart_parts", { parts: parts.join(", ") }));
    return new Promise((done, fail) => {
      confirmDlg(t("web.cmd.restart_title"), t("web.commands.restart_text"), t("web.cmd.restart_btn"),
      () => call("/api/restart", { parts: [] }, t("web.cmd.restart_ok")).then(done, fail), "primary");
      document.getElementById("confirm-dlg")?.addEventListener("close", (e) => {
        if (e.target.returnValue !== "ok") done(t("web.cmd.restart_cancelled"));
      }, { once: true });
    });
  } },
].map((c) => ({ args: "", ...c, by: t("web.cmd.by_core") }));
const CORE_NAMES = new Set(CORE.map((c) => c.name));

const plugins = new Map();   // name -> {name, args, hint, run, by, ext}

// hub.addCommand (API 1.13): an error is returned as text (the plugin sees it under "Plugins"), otherwise null
export function addCommand(ext, cmd) {
  const name = String(cmd?.name || "").replace(/^\//, "");
  if (!NAME.test(name) || typeof cmd.run !== "function") return t("web.cmd.bad_name");
  if (CORE_NAMES.has(name)) return t("web.cmd.core_taken", { name });
  const had = plugins.get(name);
  if (had && had.ext !== ext) return t("web.cmd.taken", { name, ext: had.ext });
  plugins.set(name, { name, args: String(cmd.args || ""), hint: String(cmd.hint || ""), run: cmd.run, ext,
    by: String(cmd.by || ext.split(":").pop()) });
  return null;
}

// "/name arguments" → {name, args}; a path (/Users/…) and plain text give null
export function parse(text) {
  const m = /^\/([A-Za-z0-9][\w:.-]*)(?:\s+([\s\S]*))?$/.exec(String(text || "").trim());
  return m ? { name: m[1], args: (m[2] || "").trim() } : null;
}

// what to do with the typed text: {kind: "core"|"plugin", cmd, args} | {kind: "none"} (not in the list) | null (not a command)
export function resolve(text) {
  const p = parse(text);
  if (!p) return null;
  const name = p.name.toLowerCase();
  if (CORE_NAMES.has(name)) return { kind: "core", cmd: CORE.find((c) => c.name === name), args: p.args };
  if (plugins.has(name)) return { kind: "plugin", cmd: plugins.get(name), args: p.args };
  return { kind: "none" };
}

// Rows of the popup while typing "/". Typing the name: core commands, then plugins, by name prefix; each row is the command
// itself (to — what the field holds once it is chosen, go — a click may run it). Once the name and a space are typed:
// the modes of that command (see `mode`), narrowed by the word being typed; each row is {name, by, use, hint, to, go}.
export function suggest(text) {
  const m = /^\/([\w-]*)$/.exec(text);
  if (m) {
    const q = m[1].toLowerCase();
    return [...CORE, ...plugins.values()].filter((c) => c.name.startsWith(q))
      .map((c) => ({ ...c, to: `/${c.name}` + (c.args ? " " : ""), go: !(c.args || "").startsWith("<") }));
  }
  const a = /^\/([\w-]+) ([^\n]*)$/.exec(text);
  const cmd = a && CORE.find((c) => c.name === a[1].toLowerCase());
  if (!cmd?.modes) return [];
  const rest = a[2], cut = rest.lastIndexOf(" ") + 1, head = rest.slice(0, cut), tail = rest.slice(cut).toLowerCase();
  const rows = [];
  for (const md of cmd.modes()) {
    let h = head, t = tail;
    if (md.after) {
      const m = md.after.exec(rest);
      if (!m) continue;
      h = m[0];
      t = rest.slice(h.length).toLowerCase();
    } else if (!(md.when || /^$/).test(head.trim())) continue;
    if (t && !md.fill.toLowerCase().startsWith(t)) continue;
    rows.push({ name: cmd.name, by: cmd.by, hint: typeof md.hint === "function" ? md.hint(h) : md.hint,
      use: (md.fill ? h + md.fill : md.more ? h + md.use : h).trim(),
      to: `/${cmd.name} ${h}${md.fill}`.trimEnd() + (md.more ? " " : ""), go: !md.more });
  }
  return rows;
}

// execute: returns a result string for the hint under the field; an error is an exception with text for the owner
export async function run(r, session) {
  const c = r.cmd;
  // extra text after a command without arguments is not dropped silently (/stop urgent) — the typed text returns to the field
  if (r.kind === "core" && !c.args && r.args) throw new Error(t("web.cmd.no_args", { name: c.name }));
  const one = c.choices ? t("web.cmd.one_of", { list: (c.choices() || []).join(", ") }) : "";
  if (c.args.startsWith("<") && !r.args) throw new Error(`/${c.name} ${c.args}${one}`);
  if (c.need && !c.need(r.args)) throw new Error(`/${c.name} ${c.args}${one}`);
  const out = await c.run(r.args, { name: session?.name, session });
  return typeof out === "string" ? out : t("web.cmd.done", { name: c.name });
}
