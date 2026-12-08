// The critic's block in «Settings → Accounts», after the engines' rows (core/critic.py; js/engines.js holds it): the
// switch; one model of any engine the hub has — the groups of a session's model menu — and its effort; where a request
// goes when that model's engine cannot take it (the spare model). The server
// sends snap.critic (modules/web/server.critic_view): the model and the effort in effect (the owner's pick, or the
// earlier settings read as one), the spare, off — the pick's engine is turned off on this hub. A choice is one setting
// written as any other (critic.use.model, critic.use.effort through /api/settings/set); the switch is the one that
// was the Modules card's (/api/modules/toggle, id critic).
import { S } from "./state.js";
import { el } from "./dom.js";
import { post } from "./api.js";
import { t } from "./i18n.js";
import { group, row } from "./setrows.js";
import { modelTitle } from "./modelpicker.js";
import { engineLabel } from "./engines.js";

const CODEX_EFFORTS = ["low", "medium", "high"];
const sig = () => JSON.stringify([S.snap?.critic, S.snap?.commands?.groups, S.snap?.commands?.models,
  S.snap?.commands?.model_efforts, S.snap?.commands?.titles]);

// the models by engine, as the model menu lists them: [[engine label or null, [ids]]]
function models(own) {
  const cmd = S.snap?.commands || {};
  const out = cmd.groups
    ? Object.entries(cmd.groups).filter(([, ids]) => ids.length).map(([engine, ids]) => [engineLabel(engine), ids])
    : [[null, (cmd.models || []).filter((id) => id !== "default")]];
  if (own && !out.some(([, ids]) => ids.includes(own))) out.push([null, [own]]);   // the pick the lists lack: as it is
  return out;
}

// the levels a model knows: a Codex model's own (model_efforts), Claude Code's for a Claude model
function efforts(model, own) {
  const per = S.snap?.commands?.model_efforts || {};
  const known = per[model] || (model.startsWith("codex/") ? CODEX_EFFORTS : S.snap.critic.efforts || []);
  return known.includes(own) ? known : [...known, own];
}

function select(aria, groups, value, title, onchange) {
  const s = el("select", "eng-pick");
  s.setAttribute("aria-label", aria);
  s.setAttribute("translate", "no");
  for (const [label, ids] of groups) {
    const parent = label ? el("optgroup") : s;
    if (label) { parent.label = label; s.append(parent); }
    for (const id of ids) {
      const o = el("option", null, title(id));
      o.value = id;
      o.selected = id === value;
      parent.append(o);
    }
  }
  s.addEventListener("change", () => onchange(s.value));
  return s;
}

async function save(note, key, value) {
  note.textContent = "…";
  const r = await post("/api/settings/set", { key, value });
  note.textContent = r.error ? t("web.updates.failed", { error: r.error }) : t("web.updates.saved");
  setTimeout(() => { if (note.textContent === t("web.updates.saved")) note.textContent = ""; }, 2500);
}

function draw(box) {
  const c = S.snap?.critic;
  if (!c) return;   // a page server before the critic's section: nothing to draw from
  const note = el("p", "ac-note critic-note");
  const sw = el("input", "switch");
  sw.type = "checkbox";
  sw.checked = !!c.enabled;
  sw.setAttribute("aria-label", t("web.settings.critic_enabled"));
  sw.addEventListener("change", async () => {
    sw.disabled = true;
    const r = await post("/api/modules/toggle", { id: "critic", enabled: sw.checked });
    sw.disabled = false;
    if (r.error) { sw.checked = !sw.checked; note.textContent = r.error; }
  });
  const rows = [row({ label: t("web.settings.critic_enabled"), hint: t("web.settings.critic_hint"), actions: [sw],
    cls: "critic-on" })];
  if (c.enabled) {
    rows.push(row({ label: t("web.settings.critic_use_model"), hint: t("web.settings.critic_model_hint"), cls: "critic-model",
      actions: [select(t("web.settings.critic_use_model"), models(c.model), c.model, modelTitle,
        (v) => save(note, "critic.use.model", v))] }));
    rows.push(row({ label: t("web.settings.critic_effort"), hint: t("web.settings.critic_effort_hint"), cls: "critic-effort",
      actions: [select(t("web.settings.critic_effort"), [[null, efforts(c.model, c.effort)]], c.effort, (x) => x,
        (v) => save(note, "critic.use.effort", v))] }));
    if (c.spare) {
      rows.push(row({ label: t("web.settings.critic_spare", { engine: engineLabel(c.engine) }), cls: "critic-spare",
        hint: t("web.settings.critic_spare_hint", { model: modelTitle(c.spare.model) }), value: modelTitle(c.spare.model) }));
    }
  }
  box.append(group(null, rows));   // its first row names it, as an engine's row does above it
  if (c.enabled && c.off) {
    note.textContent = c.spare ? t("web.settings.critic_engine_off", { engine: c.engine_label, model: modelTitle(c.spare.model) })
      : t("web.settings.critic_engine_off_none", { engine: c.engine_label });
  }
  box.append(note, el("p", "sp-h critic-list", t("web.settings.critic_list_note")));
}

export function criticSection() {
  const box = el("div", "critic-set");
  box.dataset.sig = sig();
  draw(box);
  return box;
}

// a snapshot: drawn anew only when what it shows changed (a select keeps the keyboard and an open list)
export function refreshCritic(box) {
  const focus = document.activeElement && box.contains(document.activeElement) ? document.activeElement : null;
  if (focus?.tagName === "SELECT") return;
  const now = sig();
  if (box.dataset.sig === now) return;
  box.dataset.sig = now;
  box.replaceChildren();
  draw(box);
}
