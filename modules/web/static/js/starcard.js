// "Enjoying Hub? Star on GitHub": a small card at the bottom of the session list, over ☰ and the limits. It appears once the
// hub's chat has given its first finished answer (the person has seen the hub work), not at install. Nothing is requested
// from anywhere: the button is a plain link to the repository that opens in a new tab; the page cannot know whether the star
// was given (that needs a GitHub sign-in), so the card goes away for good after the click or the cross.
// "Gone" is kept in this browser (localStorage): it is a matter of this screen, not of the hub's state.
import { $, el, icon, kit } from "./dom.js";
import { S } from "./state.js";
import { t } from "./i18n.js";

export const STAR_URL = "https://github.com/icons8/hub";
export const STAR_KEY = "hub.star";   // "gone" — the card is closed for good in this browser
const THANKS_MS = 3000;   // "Thanks for the star" stays this long, then the card leaves

let thanks = 0;     // the timer of the thank-you line: while it runs the card is shown, although "gone" is already written
let goneHere = false;   // closed in this page's life even where localStorage is not available

const gone = () => {
  try { return goneHere || localStorage.getItem(STAR_KEY) === "gone"; } catch { return goneHere; }
};
function setGone() {
  goneHere = true;
  try { localStorage.setItem(STAR_KEY, "gone"); } catch { /* no storage — until the page is reloaded */ }
}

// the hub's chat answered the owner at least once (the core's `owner_out`: the seq of its last result for him)
const hubAnswered = () => !!S.snap?.sessions?.some((s) => s.kind === "hub" && s.owner_out > 0);

// the signs are the page's own icons: the sprite's (Classic) or the theme's (Clean has its own star and cross)
const star = () => { const i = icon("star"); i.classList.add("star-ic"); return i; };

function ask(card) {
  const close = el("button", "star-x");
  close.type = "button";
  close.setAttribute("aria-label", t("web.star.close"));
  close.title = t("web.star.close");
  close.append(icon("close"));
  const shut = () => { setGone(); starCard(); };
  close.addEventListener("click", shut);
  close.addEventListener("auxclick", (e) => { if (e.button === 1) shut(); });   // a middle click is an answer too
  const go = el("a", "btn solid star-go", t("web.star.go"));
  go.href = STAR_URL;
  go.target = "_blank";
  go.rel = "noopener noreferrer";
  const thank = () => {   // the link itself opens the tab; here the card says thanks and leaves
    setGone();
    clearTimeout(thanks);
    thanks = setTimeout(() => { thanks = 0; starCard(); }, THANKS_MS);
    starCard();
  };
  go.addEventListener("click", thank);
  go.addEventListener("auxclick", (e) => { if (e.button === 1) setTimeout(thank); });   // a middle click opens the tab without a click; the link stays until it has
  card.setAttribute("role", "region");
  card.setAttribute("aria-label", t("web.star.title"));
  card.replaceChildren(star(), el("p", "star-t", t("web.star.title")), el("p", "star-s", t("web.star.text")), close, go);
}

function say(card) {   // a star and "Thanks for the star", read out (role=status)
  card.setAttribute("role", "status");
  card.removeAttribute("aria-label");
  card.replaceChildren(star(), el("p", "star-t", t("web.star.thanks")));
}

// where the focus goes when the card takes it away with it (the cross, the button): the session list, not the top of the page;
// a card only drawn again (another look) gives it back to the same control
function keepFocus(card) {
  const at = document.activeElement;
  if (!card.contains(at)) return () => {};
  const same = at.classList.contains("star-x") ? ".star-x" : at.classList.contains("star-go") ? ".star-go" : "";
  return () => {
    const there = same && $("star-card")?.querySelector(same);
    if (there) return there.focus({ preventScroll: true });
    const list = $("list");
    if (!list) return;
    list.tabIndex = -1;   // the next Tab goes to the first row
    list.focus({ preventScroll: true });
  };
}

// called on every redraw of the list: puts the card in or takes it out; the same node stays while it is shown
export function starCard() {
  const foot = $("aside-foot");
  if (!foot) return;
  let card = $("star-card");
  const saying = thanks !== 0;
  if (!saying && (gone() || !hubAnswered())) {
    const back = card ? keepFocus(card) : null;
    card?.remove();
    back?.();
    return;
  }
  if (!card) { card = el("div", "star-card"); card.id = "star-card"; foot.before(card); }
  const state = saying ? "thanks" : "ask", look = `${kit.icons.star || ""}|${kit.icons.close || ""}`;
  if (card.dataset.state === state && card.dataset.look === look) return;   // nothing changed: the focus on the button or the cross stays put
  card.dataset.state = state;
  card.dataset.look = look;   // the signs come from the page's theme: another theme draws them again
  const back = keepFocus(card);
  (saying ? say : ask)(card);
  back();
}
