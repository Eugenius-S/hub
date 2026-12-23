// The place of the "Voice control" button in the session's field: the bundled plugin "dive" says what a press does; until it
// has (or where it cannot), the place is empty and takes no room.
import { el, icon } from "./dom.js";

const places = new Set();
let use = null;   // { label, icon, press() }

function fill(place) {
  place.hidden = !use;
  if (!use) return place.replaceChildren();
  const b = el("button", "btn round quiet live-key");
  b.type = "button";
  b.title = use.label;
  b.setAttribute("aria-label", use.label);
  b.append(icon(use.icon));
  b.addEventListener("click", use.press);   // the microphone opens inside the press itself: a phone gives it to nothing else
  place.replaceChildren(b);
}
export function liveKey() {
  for (const p of places) if (!p.isConnected && p.childNodes.length) places.delete(p);
  const place = el("span", "live-place");
  places.add(place);
  fill(place);
  return place;
}
export function setLiveKey(next) { use = next; for (const p of places) fill(p); }
