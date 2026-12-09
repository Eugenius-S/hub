// The shell's few icons: Icons8 m_outlined, the pack of the hub's page (modules/web/icons8.json), as inline SVG paths —
// qr-code 85938, appointment-reminders 82754, chat 85701, delete-sign 82771 (the page's i-deny); "board" is the page's
// own i-board (Material Icons).
const PATHS = {
  qr: "M 4 3 C 3.448 3 3 3.448 3 4 L 3 8 C 3 8.552 3.448 9 4 9 L 8 9 C 8.552 9 9 8.552 9 8 L 9 4 C 9 3.448 8.552 3 8 3 L 4 3 z M 11 3 L 11 5 L 13 5 L 13 3 L 11 3 z M 16 3 C 15.448 3 15 3.448 15 4 L 15 8 C 15 8.552 15.448 9 16 9 L 20 9 C 20.552 9 21 8.552 21 8 L 21 4 C 21 3.448 20.552 3 20 3 L 16 3 z M 5 5 L 7 5 L 7 7 L 5 7 L 5 5 z M 17 5 L 19 5 L 19 7 L 17 7 L 17 5 z M 11 7 L 11 9 L 13 9 L 13 7 L 11 7 z M 3 11 L 3 13 L 5 13 L 5 11 L 3 11 z M 7 11 L 7 13 L 9 13 L 9 11 L 7 11 z M 11 11 L 11 13 L 13 13 L 13 11 L 11 11 z M 13 13 L 13 15 L 15 15 L 15 13 L 13 13 z M 15 13 L 17 13 L 17 11 L 15 11 L 15 13 z M 17 13 L 17 15 L 19 15 L 19 13 L 17 13 z M 19 13 L 21 13 L 21 11 L 19 11 L 19 13 z M 19 15 L 19 17 L 21 17 L 21 15 L 19 15 z M 19 17 L 17 17 L 17 19 L 19 19 L 19 17 z M 19 19 L 19 21 L 21 21 L 21 19 L 19 19 z M 17 19 L 15 19 L 15 21 L 17 21 L 17 19 z M 15 19 L 15 17 L 13 17 L 13 19 L 15 19 z M 13 19 L 11 19 L 11 21 L 13 21 L 13 19 z M 13 17 L 13 15 L 11 15 L 11 17 L 13 17 z M 15 17 L 17 17 L 17 15 L 15 15 L 15 17 z M 4 15 C 3.448 15 3 15.448 3 16 L 3 20 C 3 20.552 3.448 21 4 21 L 8 21 C 8.552 21 9 20.552 9 20 L 9 16 C 9 15.448 8.552 15 8 15 L 4 15 z M 5 17 L 7 17 L 7 19 L 5 19 L 5 17 z",
  bell: "M 12 2 C 11.172 2 10.5 2.672 10.5 3.5 L 10.5 4.1953125 C 7.9131836 4.862095 6 7.2048001 6 10 L 6 16 L 4 18 L 4 19 L 10.269531 19 A 2 2 0 0 0 10 20 A 2 2 0 0 0 12 22 A 2 2 0 0 0 14 20 A 2 2 0 0 0 13.728516 19 L 20 19 L 20 18 L 18 16 L 18 10 C 18 7.2048001 16.086816 4.862095 13.5 4.1953125 L 13.5 3.5 C 13.5 2.672 12.828 2 12 2 z M 12 6 C 14.206 6 16 7.794 16 10 L 16 16 L 16 16.828125 L 16.171875 17 L 7.828125 17 L 8 16.828125 L 8 16 L 8 10 C 8 7.794 9.794 6 12 6 z",
  chat: "M 4 3 C 2.9 3 2 3.9 2 5 L 2 17 L 5 14 L 8 14 L 8 17 C 8 18.1 8.9 19 10 19 L 19 19 L 22 22 L 22 10 C 22 8.9 21.1 8 20 8 L 16 8 L 16 5 C 16 3.9 15.1 3 14 3 L 4 3 z M 4 5 L 14 5 L 14 12 L 4 12 L 4 5 z M 16 10 L 20 10 L 20 17 L 10 17 L 10 14 L 14 14 C 15.1 14 16 13.1 16 12 L 16 10 z",
  board: "M19 5v2h-4V5h4M9 5v6H5V5h4m10 8v6h-4v-6h4M9 17v2H5v-2h4M21 3h-8v6h8V3zM11 3H3v10h8V3zm10 8h-8v10h8V11zm-10 4H3v6h8v-6z",
  check: "M 9 16.17 L 4.83 12 L 3.41 13.41 L 9 19 L 21 7 L 19.59 5.59 Z",
  remove: "M 4.7070312 3.2929688 L 3.2929688 4.7070312 L 10.585938 12 L 3.2929688 19.292969 L 4.7070312 20.707031 L 12 13.414062 L 19.292969 20.707031 L 20.707031 19.292969 L 13.414062 12 L 20.707031 4.7070312 L 19.292969 3.2929688 L 12 10.585938 L 4.7070312 3.2929688 z",
};

export function icon(name) {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "ic");
  const p = document.createElementNS(NS, "path");
  p.setAttribute("d", PATHS[name]);
  svg.append(p);
  return svg;
}
