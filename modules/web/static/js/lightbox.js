// Feed images shown large over the page (previews inline in the chat, click to open a lightbox).
// Opens on a click on any feed image: thumbnails of message links (.thumbs), attachments, received files, a step's
// image; pages through the images of the same message. Esc, ✕ or a click outside closes; ← → and the buttons page;
// on a phone, swipe sideways; a swipe down, a tap beside the picture and the system "back" close it. The image fits the
// window; a click on it shows it at natural size with scrolling, another click fits it to the window again.
import { el, icon } from "./dom.js";
import { t, dir } from "./i18n.js";

const PICK = ".feed .thumbs img, .feed .attach-list img, .feed .tool-img, .feed .opt-img";
let box = null, list = [], at = 0;

function build() {
  box = el("div", "lightbox");
  box.hidden = true;
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-modal", "true");
  box.setAttribute("aria-label", t("web.lightbox.image"));
  const img = el("img", "lb-img");
  img.alt = "";
  const btn = (cls, label, ico, fn) => {
    const b = el("button", "lb-btn " + cls);
    b.type = "button";
    b.setAttribute("aria-label", label);
    b.title = label;
    b.append(typeof ico === "string" ? document.createTextNode(ico) : ico);
    b.addEventListener("click", (e) => { e.stopPropagation(); fn(); });
    return b;
  };
  const count = el("span", "lb-count");
  const name = el("span", "lb-name");
  const bar = el("div", "lb-bar");
  const open = el("a", "lb-open", t("web.lightbox.open_file"));
  open.target = "_blank";
  open.rel = "noopener";
  open.addEventListener("click", (e) => e.stopPropagation());
  bar.append(count, name, open);
  box.append(img, btn("lb-prev", t("web.lightbox.prev"), "‹", () => go(-1)), btn("lb-next", t("web.lightbox.next"), "›", () => go(1)),
    btn("lb-close", t("web.lightbox.close"), icon("close"), close), bar);
  box.addEventListener("click", (e) => { if (e.target === box) close(); });   // outside the image
  img.addEventListener("click", (e) => {   // on the image — as is (so a before/after screenshot can be read whole), again — fit to window
    e.stopPropagation();
    box.classList.toggle("zoom");
    box.scrollTo(0, 0);
  });
  let x0 = null, y0 = 0;   // swipe on a phone
  box.addEventListener("pointerdown", (e) => { x0 = e.pointerType === "mouse" ? null : e.clientX; y0 = e.clientY; });
  box.addEventListener("pointerup", (e) => {
    if (x0 === null) return;
    const dx = e.clientX - x0, dy = e.clientY - y0;
    x0 = null;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy)) go((dx < 0) === (dir !== "rtl") ? 1 : -1);   // a swipe toward the start of a line is "next"
  });
  // a swipe down closes it, from the top of the picture (a tall one scrolls: touch events, not pointer ones — the browser
  // takes a vertical drag over for scrolling and cancels the pointer)
  let pull = null;
  box.addEventListener("touchstart", (e) => { pull = e.touches.length === 1 && box.scrollTop === 0 ? [e.touches[0].clientX, e.touches[0].clientY] : null; }, { passive: true });
  box.addEventListener("touchcancel", () => { pull = null; }, { passive: true });
  box.addEventListener("touchend", (e) => {
    const end = e.changedTouches[0], from = pull;
    pull = null;
    if (!from || !end || box.classList.contains("zoom")) return;   // zoomed in, a drag looks around the picture
    const dx = end.clientX - from[0], dy = end.clientY - from[1];
    if (dy > 90 && dy > Math.abs(dx) * 1.5 && box.scrollTop === 0) close();
  }, { passive: true });
  document.body.append(box);
}

function show() {
  const src = list[at];
  box.classList.remove("zoom");
  const img = box.querySelector(".lb-img");
  img.src = src.src;
  img.alt = src.alt || "";
  box.querySelector(".lb-count").textContent = `${at + 1} / ${list.length}`;
  box.querySelector(".lb-name").textContent = src.name;
  box.querySelector(".lb-open").href = src.src;
  box.querySelectorAll(".lb-prev, .lb-next").forEach((b) => { b.hidden = list.length < 2; });
  box.querySelector(".lb-count").hidden = list.length < 2;
}

function go(d) {
  if (list.length < 2) return;
  at = (at + d + list.length) % list.length;
  show();
}

export function close() {
  if (!box || box.hidden) return false;
  box.hidden = true;
  box.querySelector(".lb-img").removeAttribute("src");
  document.documentElement.classList.remove("lb-open");
  last?.focus?.();
  if (held) {   // the history step the viewer took: give it back (the page stays where it was)
    held = false;
    if (history.state?.hubLightbox) {
      giving = true;   // the step goes back later: a picture opened before then takes no new step, and that pop is not a "back"
      history.back();
      setTimeout(() => { giving = false; }, 400);   // no pop came (nothing to go back to): do not wait for one
    }
  }
  return true;
}

// on a phone (or in a narrow window) the system "back" (a button, an edge swipe) closes the viewer, not the page: the
// viewer holds one history step while it is open (the address does not change); a wide mouse window keeps its history as it was
let held = false, giving = false;
function hold() {
  if (held || !matchMedia("(pointer: coarse), (max-width: 760px)").matches) return;
  history.pushState({ hubLightbox: true }, "");
  held = true;
}
window.addEventListener("popstate", () => {
  if (giving) {
    giving = false;
    if (box && !box.hidden && !held) hold();   // opened while the step was going back: takes its own step now
  } else if (held) { held = false; close(); }
});

let last = null;
function nameOf(src) {
  const p = decodeURIComponent((String(src).split("path=")[1] || String(src)).split("&")[0]);   // cut at the literal & (v=…) before decoding: a name may hold an encoded one
  return p.split("/").pop();
}

export function openLightbox(imgs, i) {
  if (!box) build();
  last = document.activeElement;
  list = imgs.map((im) => ({ src: im.currentSrc || im.src, alt: im.alt, name: nameOf(im.src) }));
  at = Math.max(0, i);
  show();
  box.hidden = false;
  document.documentElement.classList.add("lb-open");
  if (!giving) hold();
  box.querySelector(".lb-close").focus({ preventScroll: true });
}

// a click on a feed image opens the lightbox with the images of the same message (not a new tab)
document.addEventListener("click", (e) => {
  const im = e.target.closest?.(PICK);
  if (!im || e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
  e.preventDefault();
  e.stopPropagation();
  const scope = im.closest(".row") || im.closest(".feed");
  const imgs = [...scope.querySelectorAll(PICK.replaceAll(".feed ", ""))];
  openLightbox(imgs, imgs.indexOf(im));
}, true);

// keys — ahead of the others: Esc closes the image rather than stopping the turn or closing the file
window.addEventListener("keydown", (e) => {
  if (!box || box.hidden) return;
  if (e.key === "Escape") close();
  else if (e.key === "ArrowLeft") go(dir === "rtl" ? 1 : -1);   // the arrows point at the neighbors on the screen
  else if (e.key === "ArrowRight") go(dir === "rtl" ? -1 : 1);
  else return;
  e.preventDefault();
  e.stopImmediatePropagation();
}, true);
