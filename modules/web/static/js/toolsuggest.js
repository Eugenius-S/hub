// The band of the hub's advice over the session's input (spec d3716993 §3.3): the core saw that the session works without
// a tool the hub has (the owner named it, or the session reads its skill files from the disk) — core/toolsuggest.py,
// the session row's `suggest`. "Connect" of a safe tool gives it at once; of a risky one, or of a one-for-all tool another
// session holds, it first opens what will run and from whom it goes, and the second press gives it. Every press carries
// the catalog entry's `fp` (what was shown): the core grants only while that holds. "Not needed" ends the advice for this
// session (its lead, for an executor); "All tools" opens the panel of the bundled plugin `tools`, or "Skills and MCP"
// when it is off.
import { el, RISKS } from "./dom.js";
import { S } from "./state.js";
import { post } from "./api.js";
import { t } from "./i18n.js";

const kept = new Map();   // session -> { node, sig, open: tool whose "what runs" is open, note: {tool: text} }

const short = (tool) => (tool.startsWith("core:") ? tool.slice(5) : tool.split("@")[0]);

function holderOf(tool, me) {
  return (S.snap.sessions || []).find((x) => x.name !== me && (x.tools || []).includes(tool)
    && !["asleep", "parked", "retired", "removed", "closed", "failed"].includes(x.state))?.name || "";
}

// one sentence of what it is: its skills (three at most) and that it has an MCP server
function whatOf(info) {
  const skills = info.skills || [];
  const parts = skills.length ? [t("web.tools.skills", { list: skills.slice(0, 3).join(", ") + (skills.length > 3 ? "…" : "") })] : [];
  if (info.kind === "mcp") parts.push(t("web.tools.mcp"));
  return parts.join(", ") || info.description || "";
}

function whyOf(a) {
  return a.why === "owner_named" && a.quote ? t("web.tools.why_named", { quote: a.quote })
    : a.why === "skill_file" ? t("web.tools.why_file") : t("web.tools.why_named_bare", { name: a.name || "" });
}

function openAll(name) {
  // the bundled plugin `tools` takes it (preventDefault); without it — "Skills and MCP"
  if (dispatchEvent(new CustomEvent("hub-tools-open", { detail: name, cancelable: true }))) location.hash = "#/kit/" + encodeURIComponent(name);
}

async function give(s, a, info, k) {
  const r = await post("/api/tools/grant", { session: s.name, tool: a.tool, ...(info.fp ? { fp: info.fp } : {}) });
  k.note[a.tool] = r.error || r.data?.text || t("web.tools.restart_note");
  k.open = null;
  k.sig = "";
  refresh(s);
}

async function dismiss(s, a, k) {
  const r = await post("/api/tools/suggest", { session: s.name, tool: a.tool, action: "dismiss" });
  if (r.error) { k.note[a.tool] = r.error; k.sig = ""; refresh(s); }
}

function row(s, a, k) {
  const info = S.snap.catalog?.[a.tool] || {};
  const holder = info.exclusive ? holderOf(a.tool, s.name) : "";
  const careful = (info.risk || []).length > 0 || !!holder;   // what runs or from whom it goes — shown before it is given
  const r = el("div", "suggest-row");
  r.dataset.tool = a.tool;
  const tx = el("div", "suggest-text");
  const title = el("p", "suggest-title");
  const what = whatOf(info);
  title.append(el("b", null, what ? t("web.tools.band_title_what", { tool: short(a.tool), what }) : t("web.tools.band_title", { tool: short(a.tool) })));
  const why = el("p", "suggest-why");
  why.append(el("span", null, whyOf(a)), ...((info.risk || []).length
    ? [el("span", "suggest-risk", (info.risk || []).map((x) => RISKS[x] || x).join(", "))] : []));
  tx.append(title, why);
  if (k.open === a.tool) {
    const det = el("div", "suggest-open");
    if ((info.runs || []).length) det.append(el("p", null, t("web.tools.runs", { list: info.runs.join("; ") })));
    if (holder) det.append(el("p", null, t("web.tools.holder", { name: holder })));
    det.append(el("p", "hint", t("web.tools.restart_note")));
    tx.append(det);
  }
  if (k.note[a.tool]) tx.append(el("p", "suggest-note", k.note[a.tool]));
  const acts = el("div", "suggest-acts");
  const yes = el("button", "btn primary", t("web.tools.connect"));
  yes.type = "button";
  yes.addEventListener("click", () => {
    if (careful && k.open !== a.tool) { k.open = a.tool; k.sig = ""; refresh(s); return; }
    give(s, a, info, k);
  });
  const no = el("button", "btn", k.open === a.tool ? t("web.tools.cancel") : t("web.tools.dismiss"));
  no.type = "button";
  no.addEventListener("click", () => {
    if (k.open === a.tool) { k.open = null; k.sig = ""; refresh(s); return; }
    dismiss(s, a, k);
  });
  const all = el("button", "btn quiet", t("web.tools.all"));
  all.type = "button";
  all.addEventListener("click", () => openAll(s.name));
  acts.append(yes, no, all);
  r.append(tx, acts);
  return r;
}

function refresh(s) {
  const k = kept.get(s.name);
  if (k) draw(s, k);
}

function draw(s, k) {
  const items = s.suggest || [];
  const sig = JSON.stringify([items, k.open, k.note, items.map((a) => S.snap.catalog?.[a.tool]?.fp)]);
  if (sig === k.sig) return;
  k.sig = sig;
  k.node.replaceChildren(...items.map((a) => row(s, a, k)));
}

// the band's node for this session (the same node across snapshots: an open "what runs" stays open), or none
export function suggestBand(s) {
  if (!s || !(s.suggest || []).length) return [];
  let k = kept.get(s.name);
  if (!k) {
    k = { node: el("section", "suggest-band"), sig: "", open: null, note: {} };
    k.node.setAttribute("aria-label", t("web.tools.band_label"));
    kept.set(s.name, k);
  }
  const fresh = S.snap.sessions?.find((x) => x.name === s.name) || s;
  draw(fresh, k);
  return [k.node];
}
