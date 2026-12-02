// A click on a link to a .md file on this computer opens the file in the app the system uses for .md
// (setting files.open_md_in_app, off by default). The page only recognises the link; the server checks everything again
// (modules/files/server.py launch_file: a local request, a file "Files" would open, .md only). From a phone, from another
// computer, with the setting off, with a modifier key or when the server refuses, the link opens "Files" as before.
// No DOM and no imports: tests/web/launch.test.mjs runs it in Node.
const MD = /\.(?:md|markdown)$/i;
export const LOCAL_HOSTS = ["127.0.0.1", "localhost", "[::1]"];

// what to ask /api/launch to open for a link into "Files", or null: /open?path=…&cwd=…&session=… (markdown.js fileLink)
// gives {path, cwd?, session?}, /#/<root>/<path>?line=… (markdown.js filesHref) gives {root, path}
export function launchTarget(href, pageHost, filesPort) {
  let u;
  try { u = new URL(href); } catch { return null; }
  if (u.hostname !== pageHost || String(u.port) !== String(filesPort)) return null;
  if (u.pathname === "/open") {
    const path = u.searchParams.get("path");
    if (!path || !MD.test(path)) return null;
    const out = { path };
    for (const k of ["cwd", "session"]) if (u.searchParams.get(k)) out[k] = u.searchParams.get(k);
    return out;
  }
  const m = u.pathname === "/" && u.hash.match(/^#\/([^/?]+)\/([^?]+)/);
  if (!m) return null;
  let root, path;
  try { root = decodeURIComponent(m[1]); path = decodeURIComponent(m[2]); } catch { return null; }
  return MD.test(path) ? { root, path } : null;
}

// the body for /api/launch for this click, or null (the link then works as before): a plain left click on such a link,
// on this computer, with the setting on
export function launchFor(e, href, { features, hostname, filesPort }) {
  if (!href || e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return null;
  if (!(features || []).includes("files.open_md_in_app") || !LOCAL_HOSTS.includes(hostname)) return null;
  return launchTarget(href, hostname, filesPort);
}
