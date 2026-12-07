// The fold of a foldable screen, in the page's own terms: html[data-hub-fold="book|tabletop"] ("book" — a vertical fold,
// the two halves side by side; "tabletop" — a horizontal one, one above the other) and, in CSS pixels of the window,
// --hub-fold-start (where the hinge begins) and --hub-fold-size (how wide it is). css/hinge.css lays the page out by
// them; with no attribute the page is what it was.
//
// Who writes it: the phone app's window (a fold it reads from the system, before the page loads and at each change), or,
// in a browser that has the standard (Viewport Segments in Chrome on a foldable), this file from window.viewport.segments.
// An attribute the app has put is not touched: we change only what we wrote ourselves.
const root = document.documentElement;
const ATTR = "data-hub-fold", START = "--hub-fold-start", SIZE = "--hub-fold-size";
const px = (v) => `${Math.round(v * 100) / 100}px`;

// the two segments the browser reports (null with one segment or none: a phone or a window with no fold in it)
export function fromSegments(segments) {
  if (!segments || segments.length !== 2) return null;
  const [a, b] = [...segments].sort((p, q) => p.x - q.x || p.y - q.y);
  if (b.x >= a.x + a.width) return { kind: "book", start: a.x + a.width, size: b.x - (a.x + a.width) };
  if (b.y >= a.y + a.height) return { kind: "tabletop", start: a.y + a.height, size: b.y - (a.y + a.height) };
  return null;
}

let mine = null;   // what this file put on <html>: {kind, start, size}; the app's own write is anything else
const stands = () => root.style.getPropertyValue(START) === px(mine.start) && root.style.getPropertyValue(SIZE) === px(mine.size);
const ours = () => {
  const a = root.getAttribute(ATTR);
  if (a === null) { mine = null; return true; }   // taken off by whoever: nothing of ours is left to remove
  return mine !== null && a === mine.kind && stands();
};
function apply(fold) {
  if (!ours()) return;
  if (fold) {
    root.setAttribute(ATTR, fold.kind);
    root.style.setProperty(START, px(fold.start));
    root.style.setProperty(SIZE, px(fold.size));
    mine = fold;
  } else if (mine !== null) {
    root.removeAttribute(ATTR);
    root.style.removeProperty(START);
    root.style.removeProperty(SIZE);
    mine = null;
  }
}
const read = () => apply(fromSegments(window.viewport?.segments));
read();
addEventListener("resize", read);
navigator.devicePosture?.addEventListener?.("change", read);

// the rest of the page learns the fold from here, whoever wrote it (the app or this file)
export const fold = () => root.getAttribute(ATTR);
export const book = () => fold() === "book";
new MutationObserver(() => dispatchEvent(new CustomEvent("hub-fold", { detail: { fold: fold() } })))
  .observe(root, { attributes: true, attributeFilter: [ATTR] });
