// The shell's list of hubs: what it keeps and checks, without the screen (node --test checks it).
// A hub: {id, name, web, files} — web and files are loopback origins the window loads. Paired hubs (spec §4) add their
// route and key; until then a hub reachable on this phone's own loopback (a stand forwarded with `adb reverse`) can
// be added by its address.

export const KEY = "hubs.v1";

export function load(storage) {
  try {
    const list = JSON.parse(storage.getItem(KEY) || "[]");
    return Array.isArray(list) ? list.filter((h) => h && typeof h.id === "string" &&
      (typeof h.web === "string" || (h.channel && typeof h.channel.s === "string" && typeof h.channel.k === "string"))) : [];
  } catch {
    return [];
  }
}

export function save(storage, hubs) {
  storage.setItem(KEY, JSON.stringify(hubs));
}

export function remove(hubs, id) {
  return hubs.filter((h) => h.id !== id);
}

// the hub the window showed last (its id): the app opens it again by itself, the list marks it as the current one
export const LAST = "hubs.last";

export function lastHub(storage) {
  try {
    return storage.getItem(LAST) || "";
  } catch {
    return "";
  }
}

export function setLast(storage, id) {
  storage.setItem(LAST, id);
}

// the hub the app opens by itself when it starts with nothing else asked (no link, no push): the one opened last; none
// opened yet — the only one paired. The last one removed or unpaired — nothing: the list, to choose from
export function startHub(hubs, last = "") {
  if (last) return hubs.find((h) => h.id === last) || null;
  return hubs.length === 1 ? hubs[0] : null;
}

// the proxy's two ports of a hub, kept with it: the WebView's cache is per origin (spec §5.1)
export function withPorts(hubs, id, ports) {
  const ok = (p) => Number.isInteger(p) && p > 1023 && p < 65536;
  if (!ports || !ok(ports.web) || !ok(ports.files)) return hubs;
  return hubs.map((h) => (h.id === id ? { ...h, ports: { web: ports.web, files: ports.files } } : h));
}

// how the hub was reached last (hub spec d3212826 §7): the window's ways of its page and its Files ("unknown",
// "trying", "direct", "relay") and whether the local network is allowed — kept with the hub, no address of it
const WAYS = ["unknown", "trying", "direct", "relay"];
export function withPath(hubs, id, path) {
  if (!path || !WAYS.includes(path.web) || !WAYS.includes(path.files)) return hubs;
  const kept = { web: path.web, files: path.files, allowed: path.allowed !== false };
  return hubs.map((h) => (h.id === id ? { ...h, path: kept } : h));
}

// the key of the line under a hub's name in the list, or null (not known yet): directly — the page directly (Files
// too, or not opened yet); Files through the server; through the server — with the hint where to allow the local
// network when the phone said no
export function pathKey(path) {
  if (!path || !WAYS.includes(path.web) || path.web === "unknown" || path.web === "trying") return null;
  if (path.web === "direct") return path.files === "relay" ? "mobile.shell.path_files_relay" : "mobile.shell.path_direct";
  return path.allowed === false ? "mobile.shell.path_denied" : "mobile.shell.path_relay";
}

// "http://127.0.0.1:<port>" and nothing else: no other host, no path, no user — the window loads only this phone's
// loopback; anything else is the channel's work (spec §5)
export function loopbackOrigin(text) {
  let u;
  try {
    u = new URL(String(text || "").trim());
  } catch {
    return null;
  }
  if (u.protocol !== "http:" || u.hostname !== "127.0.0.1" || !u.port || u.username || u.password) return null;
  if (u.pathname !== "/" || u.search || u.hash) return null;
  return u.origin;
}

// add a hub by its loopback address: {hubs} or {error: "address" | "exists"}
export function addLocal(hubs, text) {
  const web = loopbackOrigin(text);
  if (!web) return { error: "address" };
  if (hubs.some((h) => h.web === web)) return { error: "exists" };
  const port = Number(new URL(web).port);
  return { hubs: [...hubs, { id: `local-${port}`, name: `127.0.0.1:${port}`, web, files: null }] };
}
