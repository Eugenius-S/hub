import { locale, t } from "./i18n.js";

// Estimated for the next launch. Codex reserves headroom for the usable context, but tests its automatic
// compaction limit against the full window. With mid_turn off it uses the catalog limit instead of the hub's.
export function windowInfo(snap, id, threshold, fallback = false) {
  const row = snap?.settings?.find(r => r.key === "codex.context_window");
  if (!row) return null;   // previous server or no Codex
  const model = (id && id !== "default" ? id : row.model)?.replace(/^codex\//, "");
  const m = row.windows?.[model], max = m?.max_context_window, percent = m?.effective_context_window_percent;
  const value = fallback ? "default" : row.value;
  const size = !m ? null : typeof value === "number" ? Math.min(value, max || value)
    : value === "max" ? max || m.context_window : m.context_window;
  if (!size) return { text: t("web.settings.codex_window_unknown", { model: model || "—" }) };
  const ceiling = Math.floor(size * 9 / 10);
  const limit = Math.min(ceiling, (row.mid_turn ? threshold : m.auto_compact_token_limit) || ceiling);
  const fmt = n => n.toLocaleString(locale);
  const parts = [t("web.settings.codex_window_size", { model, size: fmt(size) })];
  if (value === "max" && !max) parts.push(t("web.settings.codex_window_no_max"));
  if (percent && percent <= 100) parts.push(t("web.settings.codex_window_usable", { size: fmt(Math.floor(size * percent / 100)) }));
  parts.push(t(!id && row.mid_turn ? "web.settings.codex_window_shared" : "web.settings.codex_window_auto", { limit: fmt(limit) }));
  if (!row.mid_turn) parts.push(t("web.settings.codex_window_idle"));
  return { text: parts.join(", "), warning: threshold > limit
    ? t("web.settings.codex_window_warning", { model, limit: fmt(limit) }) : "" };
}
