"""The icon of a plugin installed from a marketplace is the one of its catalog entry: a catalog can give its plugins new
icons at once, and the list of the installed shows them without a new version of each plugin. No catalog, entry, icon or
file — the icon of the plugin's own folder, as it was.

The plugins go with every snapshot of the page, so git is read once per state of the catalogs and the installs (a new
catalog commit, an install), not per plugin or request: the catalog file, the list of the icons, the icons in one call.
What was read stays in memory, and the page's <img> takes it from there."""
import json
import os
import threading
import time
from urllib.parse import quote

from core import catalog, codestore, marketplace, marketplaces, pluginicon

RETRY = 60        # seconds until a catalog that did not read is tried again
BATCH = 100       # icons per git call: a command line has a limit (32K characters on Windows)
_LOCK = threading.Lock()
_HELD = {}        # state folder -> {"key", "at", "failed", "rows": {plugin: (catalog, entry)}, "files": {(catalog, commit, entry): (bytes, ext)}}


def _installs(cfg):
    """The extensions installed from a catalog: {key: what matches them to an entry}."""
    exts = cfg.get("extensions") if isinstance(cfg.get("extensions"), dict) else {}
    return {k: {f: x[f] for f in ("source", "subdir", "market", "entry") if f in x} for k, x in exts.items()
            if isinstance(x, dict) and isinstance(x.get("market"), str) and isinstance(x.get("source"), str)}


def _catalogs(cfg, names):
    """The records of the connected catalogs with these names, without what changes at every check (the time)."""
    mps = cfg.get("marketplaces") if isinstance(cfg.get("marketplaces"), dict) else {}
    return {n: {f: m.get(f) for f in ("source", "commit", "official")} for n, m in sorted(mps.items())
            if n in names and isinstance(m, dict) and isinstance(m.get("source"), str) and isinstance(m.get("commit"), str)}


def _entries(name, m, cat, exts):
    """{plugin: its entry with an icon}. The entry named by the install must also be of the same repo: a namesake
    the catalog took from another one does not give its icon."""
    out = {}
    for e, _, key, _ in marketplaces.installed({"extensions": exts}, name, m["source"], m["commit"], cat):
        src, x = marketplace.source_of(m["source"], m["commit"], e), exts[key]
        if e.get("icon") and marketplaces.same(marketplaces._installed_url(x["source"]), src["url"]) \
                and (x.get("subdir") or None) == src.get("subdir"):
            out[key] = e
    return out


def _git(repo, *args):
    r = codestore.git(f"--git-dir={repo}", *args, binary=True)
    if r.returncode:
        raise RuntimeError(f"git: {codestore.said(r)}")
    return r.stdout


def _blobs(repo, commit, paths):
    """{path: bytes} of the files at the commit, up to ICON_MAX each; one that is not there is left out."""
    found, out = {}, {}
    for row in _git(repo, "ls-tree", "-z", "-l", "--full-tree", commit, "--", *paths).decode("utf-8", "replace").split("\0"):
        head, _, path = row.partition("\t")
        mode, kind, sha, size = (head.split() + [""] * 4)[:4]
        if kind == "blob" and mode != "120000" and int(size) <= marketplaces.ICON_MAX:
            found[path] = (sha, int(size))
    sizes = dict(found.values())
    data, at = _git(repo, "show", "--no-textconv", *sizes) if sizes else b"", 0
    if len(data) != sum(sizes.values()):
        raise RuntimeError("git: the icons came in another size than the catalog lists")
    for sha, size in sizes.items():   # one after another, in the order asked
        out[sha] = data[at:at + size]
        at += size
    return {path: out[sha] for path, (sha, _) in found.items()}


def _load(state_dir, cats, exts):
    """(rows, files, failed) of every catalog; one that does not read leaves its plugins their own icons."""
    rows, files, failed = {}, {}, False
    for name, m in cats.items():
        try:
            cat, _ = marketplaces._read(state_dir, name, m)
            if cat is None:
                failed = True
                continue
            entries = _entries(name, m, cat, exts)
            paths = sorted({e["icon"] for e in entries.values()})
            blobs = {}
            for i in range(0, len(paths), BATCH):
                blobs.update(_blobs(marketplace._repo(state_dir, name), m["commit"], paths[i:i + BATCH]))
        except (RuntimeError, ValueError, OSError):
            failed = True
            continue
        for key, e in entries.items():
            if e["icon"] in blobs:
                rows[key] = (name, e["name"])
                files[(name, m["commit"], e["name"])] = (blobs[e["icon"]], os.path.splitext(e["icon"])[1].lower())
    return rows, files, failed


def _held(state_dir, cfg):
    exts = _installs(cfg)
    cats = _catalogs(cfg, {x["market"] for x in exts.values()})
    key = json.dumps([cats, exts], sort_keys=True)
    with _LOCK:
        got = _HELD.get(state_dir)
        if not got or got["key"] != key or got["failed"] and time.monotonic() - got["at"] >= RETRY:
            rows, files, failed = _load(state_dir, cats, exts)
            got = _HELD[state_dir] = {"key": key, "at": time.monotonic(), "failed": failed, "rows": rows, "files": files}
        return got


def over(plugins, state_dir, cfg):
    """The rows of Web.plugins() with the catalog's icon where there is one: `icon` and `tile` are its, `icon_own` and
    `tile_own` — the plugin's, for a page that could not load it. The address names the commit: a new icon is a new one."""
    got = _held(state_dir, cfg)
    commits = {(name, entry): commit for name, commit, entry in got["files"]}
    for p in plugins:
        if p["name"] in got["rows"]:
            name, entry = got["rows"][p["name"]]
            data, ext = got["files"][(name, commits[(name, entry)], entry)]
            p.update(icon_own=p["icon"], tile_own=p["tile"], tile=ext == ".svg" and bool(pluginicon.svg_source(data)),
                     icon=f"/api/marketplaces/icon?catalog={quote(name)}&entry={quote(entry)}&v={commits[(name, entry)][:12]}")
    return plugins


def file(state_dir, cfg, name, entry):
    """The icon of a catalog entry -> (bytes, extension) or None: from memory for the installed, else from the clone."""
    m = _catalogs(cfg, {name}).get(name)
    got = (_HELD.get(state_dir) or {}).get("files", {}).get((name, m["commit"], entry)) if m else None
    return got or marketplaces.icon(state_dir, catalog.config_path(state_dir), name, entry)
