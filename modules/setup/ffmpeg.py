"""ffmpeg on first need (owner 2026-12-04: not in the package — it is not ours to embed): the build pinned in
tools/package/versions.json "ffmpeg" (per platform the archive its author hands out — BtbN's for Linux and Windows,
a static build's own release for a Mac — and the "more" archives of the same build), downloaded from that author through core/fetch
by sha256 and size, unpacked into `<state>/runtime/ffmpeg/<version>/` (only its "keep") and named in
`<state>/runtime/ffmpeg.json` (core/runtime.ffmpeg).

Who needs it and when it comes: voice (modules/voice/install.py — turning voice on downloads it with the engine, when
the machine has none) and `hub video` (modules/proof/video.py — its first recording). A video's poster in «Files» only
looks for it: without ffmpeg the video itself is served. A setting (voice.ffmpeg, video.ffmpeg) or an ffmpeg in PATH
comes first: nothing is downloaded where the machine has one."""
import json
import os
import re
import shutil
import subprocess
import tarfile
import zipfile

from core import fetch, i18n, runtime

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VERSIONS = os.path.join(REPO, "tools", "package", "versions.json")
HOMEBREW = "/opt/homebrew/bin/ffmpeg"
ROOT_ENV = "HUB_FFMPEG_DOWNLOADS"


class Refused(Exception):
    """Not downloaded or not unpacked, for a reason a person can act on; `why` — a short code."""

    def __init__(self, text, why="unpack"):
        super().__init__(text)
        self.why = why


def _pin(got):
    if not isinstance(got, dict):
        return None
    url, sha, size = got.get("url"), got.get("sha256"), got.get("size")
    if isinstance(url, str) and url.startswith("https://") and isinstance(sha, str) and \
            re.fullmatch(r"[0-9a-f]{64}", sha) and type(size) is int and size > 0:
        return {"url": url, "sha256": sha, "size": size}
    return None


def pinned(path=VERSIONS, plat=None):
    """{version, files: [pin…], dir, keep, size} of this platform's build, or None (none pinned for it). Every file of
    it must be a whole pin: one broken entry and nothing is offered."""
    from modules.setup import chrome
    try:
        with open(path, encoding="utf-8") as f:
            item = json.load(f).get("ffmpeg")
    except (OSError, ValueError, AttributeError):
        return None
    got = ((item or {}).get("files") or {}).get(plat or chrome.key()) if isinstance(item, dict) else None
    if not isinstance(got, dict):
        return None
    more = got.get("more") or []
    files = [_pin(got)] + [_pin(m) for m in (more if isinstance(more, list) else [None])]
    ver = re.match(r"[0-9][0-9.]*", str(got.get("version") or item.get("version") or ""))
    keep = item.get("keep")
    where = got.get("dir") or ""
    if None in files or not ver or not (isinstance(keep, list) and all(isinstance(k, str) for k in keep)) or \
            not (where == "" or re.fullmatch(r"[a-z]+", str(where))):
        return None
    root = os.environ.get(ROOT_ENV)
    if root:   # tests: a fake server's root (the sha256 still decides); tests/__init.py points it nowhere
        import urllib.parse
        files = [{**f, "url": root.rstrip("/") + urllib.parse.urlsplit(f["url"]).path} for f in files]
    return {"version": ver.group(0).rstrip("."), "files": files, "dir": where, "keep": keep,
            "size": sum(f["size"] for f in files)}


def _there(path):
    """path is a program here: a file, or a name PATH finds."""
    return bool(path) and (os.path.isfile(path) or bool(shutil.which(path)))


def find(setting=None, state=None):
    """The ffmpeg to run: the setting when it names one that is there, the one the hub downloaded, one in PATH,
    Homebrew's — or None: none on this machine. A setting that names a program gone (an environment of an older
    package carried one) does not hide the others."""
    if setting and _there(os.path.expanduser(setting)):
        return os.path.expanduser(setting)
    return runtime.ffmpeg(state) or shutil.which("ffmpeg") or (HOMEBREW if os.path.isfile(HOMEBREW) else None)


def _keep(root, keep):
    """Only what the hub runs stays under root (keep: globs relative to it, '/')."""
    import fnmatch
    for d, dirs, names in os.walk(root, topdown=False):
        for n in names + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
            rel = os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/")
            if not any(fnmatch.fnmatchcase(rel, k) for k in keep):
                os.unlink(os.path.join(d, n))
        if d != root and not os.listdir(d):
            os.rmdir(d)


def _unpack(archive, into):
    """An archive into `into` (empty): a zip by chrome.unpack's rules (nothing outside, links only downward), a tar by
    tarfile's data filter; its one top folder dropped."""
    from modules.setup import chrome
    tmp = into + ".x"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    try:
        try:   # a broken archive, or a Python without lzma for a .tar.xz: words, not a traceback
            if archive.endswith(".zip"):
                chrome.unpack(archive, tmp)
            else:
                with tarfile.open(archive) as t:
                    t.extractall(tmp, filter="data")
        except (chrome.Refused, tarfile.TarError, zipfile.BadZipFile) as e:
            raise Refused(f"{os.path.basename(archive)}: {e}") from None
        top = os.listdir(tmp)
        root = os.path.join(tmp, top[0]) if len(top) == 1 and os.path.isdir(os.path.join(tmp, top[0])) else tmp
        for name in os.listdir(root):
            dest = os.path.join(into, name)
            if os.path.isdir(dest) and os.path.isdir(os.path.join(root, name)):   # bin/ of two archives
                for inner in os.listdir(os.path.join(root, name)):
                    os.replace(os.path.join(root, name, inner), os.path.join(dest, inner))
            else:
                os.replace(os.path.join(root, name), dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def program(root):
    """The ffmpeg program of an unpacked build (relative to root), or None."""
    for rel in ("bin/ffmpeg", "bin/ffmpeg.exe"):
        if os.path.isfile(os.path.join(root, *rel.split("/"))):
            return rel
    return None


def install(state, pin, say=None, progress=None, log=None, run=subprocess.run):
    """Download, check, unpack, name it in runtime/ffmpeg.json; -> the program's path. fetch.Failed or Refused. One at
    a time (voice turned on while a `hub video` runs, two voice messages at once): the second waits for the first and
    takes what it put in place."""
    import platforms
    if not (state and os.path.isabs(state)):   # never into the folder this runs in (a session's repository)
        raise Refused("no state folder of the hub", "state")
    base = runtime.folder(state)
    os.makedirs(os.path.join(base, "ffmpeg"), exist_ok=True)
    with platforms.current.exclusive(os.path.join(base, "ffmpeg.lock")):
        return _install(state, base, pin, say or (lambda text: None), progress, log, run)


def _install(state, base, pin, say, progress, log, run):
    final = os.path.join(base, "ffmpeg", pin["version"])
    rel = program(final) if os.path.isdir(final) else None
    if rel and _runs(os.path.join(final, rel), run) is None:   # unpacked before: named again, no second download
        return _name(base, pin, final, rel)
    downloads = os.path.join(state, "downloads")
    os.makedirs(downloads, exist_ok=True)
    got, done = [], 0
    say(i18n.t("cli.setup.ffmpeg_downloading", mb=f"{pin['size'] / 1e6:.0f}"))
    for f in pin["files"]:
        # by its sum: a download cut off goes on from its .part next time, a whole one is not downloaded again
        dest = os.path.join(downloads, f"ffmpeg-{f['sha256'][:16]}{_suffix(f['url'])}")
        if not (os.path.isfile(dest) and os.path.getsize(dest) == f["size"] and fetch.sha256(dest) == f["sha256"]):
            fetch.download(f["url"], dest, f["sha256"], f["size"], f"ffmpeg {pin['version']}",
                           i18n.t("cli.setup.ffmpeg_again"),
                           progress=(lambda d, t, off=done: progress and progress(off + d, pin["size"])),
                           log=log, say=say)
        got.append(dest)
        done += f["size"]
    tmp = final + ".new"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(os.path.join(tmp, *([pin["dir"]] if pin["dir"] else [])))
    try:
        for path in got:
            _unpack(path, os.path.join(tmp, pin["dir"]) if pin["dir"] else tmp)
        _keep(tmp, pin["keep"])
        rel = program(tmp)
        if not rel:
            raise Refused("no ffmpeg program in the archive")
        bad = _runs(os.path.join(tmp, rel), run)
        if bad is not None:
            raise fetch.Failed("start", i18n.t("cli.setup.ffmpeg_no_start", output=bad))
        shutil.rmtree(final, ignore_errors=True)
        os.replace(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    for path in got:   # only once it is in place: a verified archive stays for the next try until then
        try:
            os.remove(path)
        except OSError:
            pass
    return _name(base, pin, final, rel)


def _suffix(url):
    for s in (".tar.xz", ".tar.gz", ".zip"):
        if url.endswith(s):
            return s
    return ""


def _runs(exe, run):
    """Why the program does not answer `-version` (text), or None when it does."""
    try:
        r = run([exe, "-hide_banner", "-version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                stdin=subprocess.DEVNULL, timeout=60)
        return None if r.returncode == 0 else ((r.stderr or "") + (r.stdout or "")).strip()[-400:] or r.returncode
    except (OSError, subprocess.SubprocessError) as e:
        return f"{type(e).__name__}: {e}"[:400]


def _name(base, pin, final, rel):
    from core import catalog
    exe = os.path.join(final, rel)
    catalog.write_private(os.path.join(base, runtime.FFMPEG_FILE), {"version": pin["version"],
                                                                     "path": os.path.relpath(exe, base)})
    for old in os.listdir(os.path.join(base, "ffmpeg")):   # an earlier build or a cut-off try: gone once this one is named
        if old != pin["version"]:
            shutil.rmtree(os.path.join(base, "ffmpeg", old), ignore_errors=True)
    return exe


def ensure(setting=None, state=None, say=None, progress=None, log=None, run=subprocess.run):
    """The ffmpeg to run, downloaded first when the machine has none (find). Refused(platform) — none pinned for this
    platform; fetch.Failed — the download did not work out (the text says what to do)."""
    have = find(setting, state)
    if have:
        return have
    pin = pinned()
    if not pin:
        raise Refused(i18n.t("cli.setup.ffmpeg_platform"), "platform")
    return install(state or runtime.state_dir() or "", pin, say=say, progress=progress, log=log, run=run)
