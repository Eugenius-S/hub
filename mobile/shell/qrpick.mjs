// A Mac has no camera for the pairing scanner (an iPhone app on an Apple Silicon Mac): there the person pastes a
// screenshot of the hub's QR (⌘V), drops the picture or picks the file, and the app reads the codes off it
// (HubPair.decode, the system's Vision). Read here, without the screen: which file is the picture, and which of its
// codes goes on to the same check the scanner's string gets.
import { parseOpen, parsePair } from "./pair.mjs";

// the app refuses a bigger picture too (QRImage.maxBytes)
export const MAX_BYTES = 12 * 1024 * 1024;

// the first picture of files the system handed over (a drop, a paste, the file chooser); null — none, or too big
export function pictureOf(files) {
  for (const f of Array.from(files || [])) {
    if (f && typeof f.type === "string" && f.type.startsWith("image/")) return f.size <= MAX_BYTES ? f : null;
  }
  return null;
}

// the codes of a picture → the string to act on: the first that is a pairing or an open link of the app, else the
// first (the shell's own check refuses it in the scanner's words); undefined — no code at all. A link of the old scheme
// is refused off a picture, so a hub's https code beside it wins
export function chooseCode(codes) {
  const list = (Array.isArray(codes) ? codes : []).filter((c) => typeof c === "string" && c);
  const good = (c) => {
    const p = parsePair(c);
    return parseOpen(c) || (!p.error && !p.legacy);
  };
  return list.find(good) ?? list[0];
}

// the base64 of a data URL (what FileReader gives); "" when it is not one
export function base64Of(dataUrl) {
  const s = String(dataUrl || "");
  const i = s.indexOf(";base64,");
  return s.startsWith("data:") && i > 0 && i < 100 ? s.slice(i + 8) : "";
}
