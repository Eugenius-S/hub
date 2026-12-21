// The page's theme-color while Clean is chosen: the colour a phone paints its status bar with (a browser, and the hub's phone
// app, whose window takes the page's theme-color on iOS and Android). The core's tags follow the system scheme
// (prefers-color-scheme), but Clean is light or dark on its own: both tags get Clean's colour of the screen under the bar,
// when the theme is switched off — their own previous values.
//   - the list, and a wide window (its windows stand on the shell): the shell's colour (--c-shell in clean.css);
//   - a chat, or Settings, on a phone's width: the chat's own ground (--background in palette.css), so the bar is one with
//     the chat's top, not a darker stripe over it.
// The colours are written here, not read from the style: on the first run the stylesheet is not loaded yet.
export const COLORS = { shell: { light: "#f1f1f3", dark: "#121214" }, main: { light: "#ffffff", dark: "#1c1c1f" } };

// on — whether Clean is chosen; phone — the theme's phone width (a MediaQueryList). Returns the function that puts the
// colour in (called again when the theme changes); the screen's change (#app's data-view, main.js) and the window crossing
// the phone's width call it by themselves
export function mountThemeColor(on, phone) {
  let saved = null;
  const onMain = () => phone.matches && document.getElementById("app")?.dataset.view === "session";
  const apply = () => {
    const metas = [...document.querySelectorAll('meta[name="theme-color"]')];
    if (!metas.length) return;
    if (on()) {
      saved ??= metas.map((m) => m.content);
      const c = COLORS[onMain() ? "main" : "shell"][document.documentElement.classList.contains("th-clean-dark") ? "dark" : "light"];
      for (const m of metas) if (m.content !== c) m.content = c;
    } else if (saved) {
      metas.forEach((m, i) => { if (saved[i]) m.content = saved[i]; });
      saved = null;
    }
  };
  phone.addEventListener("change", apply);
  const app = document.getElementById("app");
  if (app) new MutationObserver(apply).observe(app, { attributes: true, attributeFilter: ["data-view"] });
  return apply;
}
