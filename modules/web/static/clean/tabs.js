// The "All | Now" chips over the list of sessions, a part of the Clean theme (clean.js). on() — is it chosen; counted() — its
// "Counts in the list" option.
export function mountTabs(on, counted) {
  // "All · 38" → "All" and a "38" badge; the "Counts in the list" option off (the default) — the tab keeps its word alone: a count
  // of everyone is decoration next to the red "waiting for you" number on a row. What the core wrote (__said, sidebar.js activeBar)
  // stays beside the button: the core writes it again only when it changes, and the option may be turned on in between
  const fitHook = { run: null };   // the app's limits line (topFit): the chips set its room, so it is fitted once they have their final words
  const splitTabs = () => {
    const bar = document.getElementById("active-bar");
    if (!bar || !on()) return;
    const counts = counted();
    let moved = false;   // a chip changed its width: the room of the limits line beside them did too
    for (const b of bar.querySelectorAll(":scope > button")) {
      const badge = b.querySelector(".c-n");
      if (badge) { if (!counts) { b.replaceChildren(document.createTextNode(b.firstChild?.textContent || "")); moved = true; } continue; }
      const m = /^(.*?)[\s\p{Bidi_Control}]+(\d+)\p{Bidi_Control}*$/u.exec(b.__said || b.textContent || "");   // a right-to-left page isolates the number (i18n.js: first strong isolate … pop) and may mark directions: they are not part of the word
      if (!m || (!counts && b.textContent === m[1])) continue;   // the word already stands alone
      moved = true;
      if (!counts) { b.replaceChildren(document.createTextNode(m[1])); continue; }
      const n = document.createElement("span");
      n.className = "c-n";
      n.textContent = m[2];
      b.replaceChildren(document.createTextNode(m[1]), n);
    }
    if (moved) fitHook.run?.();
  };
  return { splitTabs, fitHook };
}
