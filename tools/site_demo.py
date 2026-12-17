"""The site demo (spec d3646897): the hub's own page on invented data, recorded by the real core and played back in the
visitor's browser with no server — no API, no hub, nothing sent.

    python3 tools/site_demo.py build [out] [--raw DIR] [--hub-origin URL --files-origin URL]
        # record the story and write the folder (default: a temporary one); --raw keeps the recordings there, or builds
        # from them; the origins: where a site serves the folder and its files/ ("Files" is an address of its own)
    python3 tools/site_demo.py serve <out> [port] [host]   # show a built folder on host:port (127.0.0.1:8795) and its
                                                          # "Files" (files/) on port+1, files only

The folder holds poster.png and poster-phone.png too, at 2x: the stage's first frame as the landing's section holds it
from 1100 px (the window and the phone), and a phone with Nora's hub for narrower screens (what a page shows before the
demo itself is there).

`build` runs stand hubs in temporary folders with an empty HOME (tools/sitedemo/stand.py), a headless Chrome through a
recording proxy, and refuses to write a pack that carries this machine's names or the account pool
(tools/sitedemo/clean.py). Needs node and headless Chrome (modules/testchrome)."""
import functools
import http.server
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def recordings(raw):
    """{hub: [recording, …]} of a folder of recordings (recording-<hub>-<n>.json, in the order of the passes)."""
    import glob
    import json
    import re
    out = {}
    for p in sorted(glob.glob(os.path.join(raw, "recording-*.json")), key=lambda p: int(re.findall(r"\d+", p)[-1])):
        with open(p, encoding="utf-8") as f:
            out.setdefault(os.path.basename(p).split("-")[1], []).append(json.load(f))
    return out


def build(out=None, raw=None, origins=None):
    """Record the story (or take the recordings already in `raw`) and write the folder. raw given — the recordings
    stay there (the pages can be built again without recording: the page's files and the tour change more often).
    origins {"hub": url, "files": url}: the addresses the folder and its files/ are served at (a site); none — the
    files/ folder on the next port of the hub's (serve)."""
    from tools.sitedemo import bundle, record
    out = out or tempfile.mkdtemp(prefix="site-demo-")
    keep = raw is not None
    raw = raw or tempfile.mkdtemp(prefix="site-demo-raw-")
    try:
        if not recordings(raw):
            record.record(raw)
        recs = recordings(raw)
        want = len(record.plans(__import__("tools.sitedemo.scenes", fromlist=["scenes"]).scenes()))
        if any(len(got) != want for got in recs.values()):
            raise SystemExit(f"{raw}: the recordings are not whole ({ {h: len(g) for h, g in recs.items()} } of {want} "
                             "passes): empty the folder to record them again")
        langs = ("en", "ru")   # the site is English; Russian by /ru/ (the owner's posts, colleagues)
        packs = {(hub, lang): {**bundle.pack(got, hub, lang), **({"origins": origins} if origins else {})}
                 for hub, got in recs.items() for lang in langs}
        bundle.write(out, packs, {(hub, lang): got[0] for hub, got in recs.items() for lang in langs})
        write_files(out, raw, recs, langs, origins)
        poster(out)
    finally:
        if not keep:
            shutil.rmtree(raw, ignore_errors=True)
    return out


def write_files(out, raw, recs, langs, origins):
    """"Files" of the hubs that show them: the folder of the second address (tools/sitedemo/files.py)."""
    from tools.sitedemo import files, scenes
    for hub in scenes.FILES:
        got = files.recorded(recs.get(hub) or [])
        if not got:
            raise SystemExit(f"{raw}: no recording of the Files of {hub}: empty the folder to record them again")
        files.write(out, got, langs, origins)


class Files(http.server.SimpleHTTPRequestHandler):
    """The folder as a static host serves it: files only, an unknown address is 404."""
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript",
                      ".mjs": "text/javascript", ".json": "application/json", ".webmanifest": "application/manifest+json",
                      ".svg": "image/svg+xml", ".woff2": "font/woff2"}

    def log_message(self, *a):
        pass

    def end_headers(self):
        # a rebuilt folder is seen at the next load (the names of the demo's own files do not change between builds)
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def servers(out, port=8795, host="127.0.0.1"):
    """The folder on host:port and its "Files" (files/) on the next port, files only; port 0 — two free neighbours."""
    for _ in range(50):
        srv = http.server.ThreadingHTTPServer((host, port), functools.partial(Files, directory=out))
        try:
            side = http.server.ThreadingHTTPServer((host, srv.server_address[1] + 1),
                                                   functools.partial(Files, directory=os.path.join(out, "files")))
        except OSError:
            srv.server_close()
            if port:
                raise
            continue
        return srv, side
    raise SystemExit("no two free neighbouring ports")


def serve(out, port=8795, host="127.0.0.1"):
    """The folder on host:port and its "Files" on port+1, files only (host: an address of this machine, e.g. its
    tailnet one for a look from a phone; the folder holds nothing but the demo)."""
    import threading
    srv, side = servers(out, port, host)
    threading.Thread(target=side.serve_forever, daemon=True).start()
    print(f"http://{host}:{srv.server_address[1]}/try/  ({out}; Files on :{side.server_address[1]})", flush=True)
    srv.serve_forever()


# name: (the stage's room in CSS pixels, taken at 2x; its address; the frame that must have drawn; what it must show).
# No frame: the loading skeleton alone (the landing's picture until the stage itself is on the screen) — the window and
# the phone, and the whole screen of a phone (the landing's dialog)
POSTERS = {"poster.png": ((1206, 576), "/try/?embed=1", "nora", "API_QUESTION"),
           "poster-phone.png": ((296, 612), "/try/?embed=1&show=phone", "theo", "DIRECTION"),
           "poster-loading.png": ((1206, 576), "/try/?embed=1&hold=skeleton", None, None),
           "poster-loading-phone.png": ((390, 844), "/try/?embed=1&hold=skeleton", None, None)}


def poster(out):
    """The first frame of the stage as pictures in the folder (poster.png: the window and the phone as the landing's
    section from 1100 px holds them; poster-phone.png: a phone with Nora's hub, narrower), at 2x: what a page shows
    before the demo itself is there. Taken from the folder as served, in a headless Chrome of its own."""
    import threading
    from tools.sitedemo import record, scenes
    srv, side = servers(out, 0)
    for s in (srv, side):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    work = tempfile.mkdtemp(prefix="site-demo-poster-")
    # no scrollbars on the picture: a visitor's browser draws them over the content only while scrolling (macOS, phones),
    # a headless Chrome on Linux draws them always
    browser = record.Browser(work, flags=("--hide-scrollbars",))
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}/"
        words = {"API_QUESTION": scenes.API_QUESTION, "DIRECTION": scenes.DIRECTIONS[0][0]}
        for name, ((w, h), where, frame, shows) in POSTERS.items():
            win = f"document.getElementById('{frame}').contentWindow"
            # the frame's words, then the stage's own "ready" (its pictures decoded: stage.js readiness); the skeleton
            # alone — the stage's "shell", the band stopped where it starts (a picture has no motion)
            until = ("document.documentElement.dataset.shell === '1' && (document.querySelectorAll('.sk .shine')"
                     ".forEach((b) => { b.style.display = 'none'; }), true)" if not frame else
                     f"!!{win}.document && {win}.document.body.innerText.includes({json.dumps(words[shows])}) && "
                     "document.documentElement.dataset.ready === '1'")
            got = browser.steps(base, [{"size": [w, h], "dpr": 2}, {"go": where, "look": None, "feed": None},
                                       {"until": until, "ms": 60000},
                                       {"sleep": 2500 if frame else 500}, {"shot": os.path.join(out, name)}])
            if not got[2].get("until"):
                raise SystemExit(f"the stage did not draw its first frame for {name}")
    finally:
        browser.stop()
        srv.shutdown()
        side.shutdown()
        shutil.rmtree(work, ignore_errors=True)
    return [os.path.join(out, n) for n in POSTERS]


def main(argv):
    if argv[:1] == ["build"]:
        opts = {k: argv[argv.index(k) + 1] for k in ("--raw", "--hub-origin", "--files-origin") if k in argv}
        rest = [a for a in argv[1:] if a not in opts and a not in opts.values()]
        raw = opts.get("--raw")
        if raw:
            os.makedirs(raw, exist_ok=True)
        if ("--hub-origin" in opts) != ("--files-origin" in opts):
            raise SystemExit("--hub-origin and --files-origin go together")
        origins = {"hub": opts["--hub-origin"], "files": opts["--files-origin"]} if "--hub-origin" in opts else None
        print(build(rest[0] if rest else None, raw, origins))
    elif argv[:1] == ["serve"] and len(argv) > 1:
        serve(argv[1], int(argv[2]) if len(argv) > 2 else 8795, argv[3] if len(argv) > 3 else "127.0.0.1")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
