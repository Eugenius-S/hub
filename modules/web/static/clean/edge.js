// The edge of the list of sessions, and of the sections of Settings that take its place, fades on scroll: a mask (clean.css,
// [data-clean-fade]) only on the side where there is more to scroll. Part of the Clean theme (clean.js); on() — is it chosen.
export function mountEdge(on) {
  const one = (l) => {
    if (!l.dataset.cleanFadeOn) { l.dataset.cleanFadeOn = "1"; l.addEventListener("scroll", fade, { passive: true }); }
    // under the sections a few px of their bottom padding alone are not "more": the fade would dim a row that is all there
    const end = l.id === "setnav" && parseFloat(getComputedStyle(l).paddingBottom) || 1;
    const v = on() ? [l.scrollTop > 1 && "up", l.scrollTop + l.clientHeight < l.scrollHeight - end && "down"].filter(Boolean).join(" ") : "";
    if (v) { if (l.dataset.cleanFade !== v) l.dataset.cleanFade = v; } else if (l.hasAttribute("data-clean-fade")) delete l.dataset.cleanFade;
  };
  const fade = () => document.querySelectorAll("#list, #setnav").forEach(one);
  addEventListener("resize", fade, { passive: true });
  return fade;
}
