// "Voice control" in the ☰ menu: the bundled plugin "dive" says what a press does and whether it is on; until it has (or
// where it cannot), the menu has no such item. The same node between snapshots, as the other items (sidebar.js navMenu).
import { el, icon, kit } from "./dom.js";
import { t } from "./i18n.js";

let use = null;    // { label, icon, press(), on?() }
let nav = null;

function build() {
  const b = el("button", "srow nav live-nav"), g = el("span", "glyph"), txt = el("span", "txt");
  b.type = "button";
  nav = { b, g, nm: el("span", "nm"), lb: el("span", "lb"), mark: el("span", "nav-on"), drawn: "" };
  txt.append(nav.nm, nav.lb);
  b.append(g, txt, nav.mark);
  b.addEventListener("click", () => use?.press());   // the microphone opens inside the press itself: a phone gives it to nothing else
}
function fill() {
  const on = !!use.on?.(), drawn = [use.label, use.icon, on, kit.icons[use.icon] || "", kit.icons.allow || ""].join("\n");
  if (nav.drawn === drawn) return;   // an icon put anew under the mouse starts its hover over
  nav.drawn = drawn;
  nav.g.replaceChildren(icon(use.icon));
  nav.nm.textContent = use.label;
  nav.lb.textContent = t(on ? "web.live.nav_on" : "web.live.nav_off");
  nav.b.setAttribute("aria-pressed", String(on));
  nav.mark.replaceChildren(...(on ? [icon("allow")] : []));
}
// the item, or nothing: a list, as the menu takes it
export function liveNav() {
  if (!use) return [];
  if (!nav) build();
  fill();
  return [nav.b];
}
// again with the same object — the mode has been turned on or off
export function setLiveKey(next) {
  const other = !use !== !next;
  use = next;
  if (nav && use) fill();
  if (other) dispatchEvent(new Event("hub-redraw"));   // the item comes or goes: the menu is put together anew
}
