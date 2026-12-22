"""Where the hub takes Claude Code and Codex from — an option, off by default: hub.json "claude_source" and
"codex_source", "pinned" (the default: the copy the release names, kept by the hub — core/ownclaude, the hub's own
codex — as before) or "local" (the person's own install: PATH, ~/.local/bin, with its own updates — new models come
before the hub's release does).

- `local_claude(state)` / `local_codex(state)` — the person's program when the setting is "local" and it is there, else
  None: the callers (core/ownclaude.command, core/realclaude.find, core/daemon.claude_own, hosts/codex.codex_bin) then go
  on as before. An environment variable (HUB_CLAUDE, HUB_CODEX_BIN) stays first: the callers look at it before.
- `status(engine, state)` — what «Settings → Accounts» and `hub doctor` say: the setting, the program that runs, its
  version, and why the local one is not taken (none found, an environment variable names another).
The hub installs and updates nothing of the person's, and its pinned copy stays where it was: switching back takes effect
at once. hub.json is read per call, kept by its mtime: the next session launch takes a change, with no restart; a running
session keeps its program until it is launched again.

The top imports only the stdlib: core/ownclaude imports this file fresh in processes of an older release."""
import os
import shutil
import subprocess
import time

PINNED, LOCAL = "pinned", "local"
CHOICES = (PINNED, LOCAL)
KEYS = {"claude": "claude_source", "codex": "codex_source"}
ENV = {"claude": "HUB_CLAUDE", "codex": "HUB_CODEX_BIN"}
VERSION_TIMEOUT = 15   # s for `--version` of a program the page shows
RETRY = 600            # s before a `--version` that failed is asked again (the same file)
_READ = {}      # hub.json path -> ((mtime_ns, size), its settings)
_VERSIONS = {}  # (real path, mtime_ns, size) -> (the version its `--version` printed or "", when a failure is asked again)


def _path(state):
    from core import catalog
    if state:
        return catalog.config_path(state)
    return os.environ.get("HUB_CONFIG") or os.path.join(catalog.config_dir(), "hub.json")


def _settings(state):
    """hub.json as it is now (by its mtime); unreadable — what this process read before, or none."""
    try:
        from core import catalog
        path = _path(state)
        st = os.stat(path)
    except (OSError, ImportError, ValueError):
        return {}
    held = _READ.get(path)
    if held and held[0] == (st.st_mtime_ns, st.st_size):
        return held[1]
    try:
        got = catalog.read_settings(path)
    except (OSError, ValueError):
        return held[1] if held else {}
    got = got if isinstance(got, dict) else {}
    _READ[path] = ((st.st_mtime_ns, st.st_size), got)
    return got


def setting(engine, state=None, cfg=None):
    """"pinned" or "local" for the engine — `cfg` (hub.json as read) or the file itself; anything else is "pinned"."""
    got = (cfg if isinstance(cfg, dict) else _settings(state)).get(KEYS[engine])
    return got if got in CHOICES else PINNED


def _past(folders, name):
    """`name` in PATH past `folders` (the hub's own: its codex copy, a session's claude wrapper)."""
    skip = {os.path.normcase(os.path.abspath(f)) for f in folders}
    path = os.pathsep.join(d for d in os.environ.get("PATH", "").split(os.pathsep)
                           if d and os.path.normcase(os.path.abspath(d)) not in skip)
    return shutil.which(name, path=path)


def find_claude():
    """The person's claude: PATH past a session's wrapper (core/realclaude), then where Claude Code's own installer puts
    it (~/.local/bin) — the places the fallback of core/ownclaude.command looks; None — neither."""
    from core import realclaude
    import platforms
    wrappers = [d for d in os.environ.get("PATH", "").split(os.pathsep)
                if d and realclaude._wrapper(os.path.join(d, "claude"))]
    found = _past(wrappers, "claude")
    if found:
        return found
    home = platforms.current.claude_installed(os.path.expanduser("~"))
    return home if os.path.isfile(home) else None


def find_codex(state=None):
    """The person's codex: PATH past the hub's own copy's folder (<state>/bin, which the hub's start puts first in PATH),
    then ~/.local/bin; None — neither."""
    from core import codexinstall
    own = codexinstall.own_place(state) if state else None
    found = _past([os.path.dirname(own)] if own else [], "codex")
    if found:
        return found
    at = codexinstall.place()
    return at if os.path.isfile(at) else None


def floor(engine):
    """The oldest version the core works with: older is never taken as the local one (core/version CLAUDE_FLOOR — what
    «Setup» counts as ready; core/codexinstall MIN_CODEX)."""
    try:
        if engine == "claude":
            from core import version
            return getattr(version, "CLAUDE_FLOOR", "2.1.218")   # a core before the name: its value then
        from core import codexinstall
        return codexinstall.MIN_CODEX
    except Exception:  # noqa: BLE001 — a tree without them: no floor
        return None


def too_old(ver, engine):
    """`ver` is below the engine's floor; an unknown version is not (its first launch says it)."""
    low = floor(engine)
    key = lambda v: tuple(int(x) for x in v.split("."))   # noqa: E731
    return bool(ver and low) and key(ver) < key(low)


def _fit(found, engine, state):
    return found if found and not too_old(_version(found, engine, state), engine) else None


def local_claude(state=None):
    return _fit(find_claude(), "claude", state) if setting("claude", state) == LOCAL else None


def local_codex(state=None):
    return _fit(find_codex(state), "codex", state) if setting("codex", state) == LOCAL else None


def pinned_version(engine):
    """The version the release tested: Claude Code's CLAUDE_TESTED of this tree, Codex's pinned release."""
    from core import ownclaude
    if engine == "claude":
        return ownclaude.release()
    from core import codexinstall
    return codexinstall.PIN["version"]


def _version(exe, engine, state):
    """The version of the program at `exe`: where it lies (core/ownclaude.launched: the hub's copy, a native install), else
    its `--version` (Codex with the hub's CODEX_HOME, never the personal ~/.codex), kept by the file's mtime; "" unknown."""
    from core import ownclaude
    if engine == "claude":
        got = ownclaude.launched(exe)
        if got:
            return got
    try:
        real = os.path.realpath(exe)
        st = os.stat(real)
    except (OSError, TypeError, ValueError):
        return ""
    key = (real, st.st_mtime_ns, st.st_size)
    held = _VERSIONS.get(key)
    if held and (held[0] or time.monotonic() < held[1]):
        return held[0]
    got = _ask_version(exe, engine, state)
    # a failure is kept for a while: a program that hangs costs one timeout per RETRY, not one per page poll
    _VERSIONS[key] = (got, time.monotonic() + RETRY)
    return got


def _ask_version(exe, engine, state):
    from core import ownclaude
    env = dict(os.environ)
    if engine == "codex" and state:
        try:
            from core import codexcli, codexmodel
            codexcli._prepare(state)
            env = codexmodel.env(state)
        except Exception:  # noqa: BLE001 — no hub Codex folder: its version stays unknown
            return ""
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=VERSION_TIMEOUT, stdin=subprocess.DEVNULL, env=env).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    found = ownclaude.VERSION.search(out or "")
    return found.group(0) if found else ""


def running(engine, state):
    """The program a new launch on `engine` takes — the very search the core makes."""
    if engine == "claude":
        from core import ownclaude
        return (ownclaude.command(state) or [""])[0]
    from hosts.codex import codex_bin
    return codex_bin(state)


def _where(engine, state, want, exe):
    """(source, reason) of the program `exe` a launch takes — see status()."""
    if os.environ.get(ENV[engine]):
        return "env", "env" if want == LOCAL else None
    if want != LOCAL:
        return PINNED, None
    local = find_claude() if engine == "claude" else find_codex(state)
    if local and too_old(_version(local, engine, state), engine):
        return PINNED, "old"   # also when no pinned copy is there and the PATH fallback runs that same program
    norm = lambda p: os.path.normcase(os.path.abspath(p))   # noqa: E731
    if local and exe and norm(local) == norm(exe):
        return LOCAL, None
    return PINNED, "missing"


def status(engine, state, cfg=None):
    """{setting, source: env | local | pinned, path, version, tested, reason: None | "env" | "missing" | "old"}: the
    program the next launch takes and where from, as this process finds it (hubd and the page run with the hub's PATH; a
    shell may have another). tested — its version is the one the release tested. reason — "local" is chosen and not taken:
    an environment variable names another, the person has none, or theirs is below the floor (then the pinned copy runs,
    as with "pinned")."""
    want = setting(engine, state, cfg)
    exe = running(engine, state)
    found = exe if exe and (os.path.isfile(exe) or shutil.which(exe)) else None
    source, reason = _where(engine, state, want, exe)
    ver = _version(found, engine, state) if found else ""
    return {"setting": want, "source": source, "path": found or exe or "", "reason": reason, "version": ver,
            "tested": bool(ver) and ver == pinned_version(engine), "floor": floor(engine) or ""}


def shown(row, state, cfg):
    """status() for a row of «Settings → Accounts» (GET /api/engines): only an engine that is on; None — off, or the
    search failed (the row then shows what «Setup» says, as before)."""
    if not row.get("allowed") or row.get("id") not in KEYS:
        return None
    try:
        return status(row["id"], state, cfg)
    except Exception:  # noqa: BLE001 — the section must not fail over its version line
        return None


def doctor_rows(state, cfg):
    """`hub doctor`: a row per engine the hub has where "local" is chosen — which program runs, or why the pinned copy
    does. Nothing with "pinned" (the doctor says as before)."""
    from core import engines, i18n
    out = []
    for engine in ("claude", "codex"):
        if setting(engine, state, cfg) != LOCAL or not engines.allows(cfg, engine):
            continue
        got = status(engine, state, cfg)
        what = i18n.t("cli.doctor.what_source", engine=engines.label(engine))
        if got["reason"] == "env":
            out.append(("warn", what, i18n.t("cli.doctor.source_env", var=ENV[engine], path=got["path"])))
        elif got["reason"] == "missing":
            out.append(("warn", what, i18n.t("cli.doctor.source_missing", path=got["path"] or "-")))
        elif got["reason"] == "old":
            out.append(("warn", what, i18n.t("cli.doctor.source_old", floor=got["floor"], path=got["path"] or "-")))
        elif got["tested"]:
            out.append(("ok", what, i18n.t("cli.doctor.source_local_tested", path=got["path"], version=got["version"])))
        else:
            out.append(("ok", what, i18n.t("cli.doctor.source_local", path=got["path"], version=got["version"] or "?")))
    return out
