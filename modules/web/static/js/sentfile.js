// The link to a file a session sent the owner (hub send-file): the feed's file row and a card's "Result" block
// (core/cardresults.py) open it the same way. A document opens its source in "Files" (comments on it live
// there), its copy in the attachments when the source is gone (alt); a picture or a video opens from the page itself
// (the page serves a video with Range, the browser plays it): "Files" over the tailnet does not serve other folders.
// Built from the path, not read out of text: any name opens (letters of any script, spaces, a Windows drive), where the
// text linker leaves such a path as text
import { fileLink } from "./markdown.js";

// Chrome keeps a picture by its address for the life of the tab, so a file rewritten under the same path showed its old
// look in the next message: the address carries the number of the message's event (as in a question card's preview)
export const verQuery = (ver) => (ver == null || ver === "" ? "" : "&v=" + encodeURIComponent(ver));

export const IMAGE = /\.(?:png|jpe?g|gif|webp)$/i;   // core/views.py IMAGE: what the feed shows as a picture
export const VIDEO = /\.(?:mp4|webm|mov)$/i;          // core/views.py VIDEO: what the feed plays

// it: {path, source?, image?, video?, seq?}; who — the session the file came from (comments in "Files" go to it)
export function sentFileLink(it, who) {
  if (!it.image && !it.video) {
    const a = fileLink(it.source || it.path, null, null, who);
    if (it.source) a.href += "&alt=" + encodeURIComponent(it.path);
    return a;
  }
  const a = document.createElement("a");
  a.href = "/api/file?path=" + encodeURIComponent(it.path) + verQuery(it.seq);
  a.target = "_blank";
  a.rel = "noopener";
  return a;
}
