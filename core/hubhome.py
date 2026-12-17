"""The Windows coordinator folder. Setup owns only its links, imports and intact local copies.
The host refreshes copies on restart, including after a package switches its code junction."""
import hashlib
import os
import sys
import tempfile
from pathlib import Path

import platforms
from core import appcode

CLAUDE, TOUR, AGENTS = "CLAUDE.md", "ONBOARDING.md", "AGENTS.md"
RULES = (CLAUDE, TOUR)


def _document(name, body):
    source = CLAUDE if name == AGENTS else TOUR
    digest = hashlib.sha256(body).hexdigest()
    return body + f"\n<!-- hub-home/{source} sha256={digest} -->\n".encode("ascii")


def _link_target(path):
    # Windows readlink returns a substitution path, even for an ordinary drive or UNC target.
    raw = os.readlink(path)
    if platforms.current.APP_OS == "windows":
        raw = "\\\\" + raw[8:] if raw.startswith("\\\\?\\UNC\\") else raw.removeprefix("\\\\?\\")
    return Path(raw)


def _import_target(data):
    """Only the exact line written by setup, including the final LF or CRLF. Never open this path."""
    if not data.startswith(b"@"):
        return None
    try:
        target = Path(data[1:].rstrip(b"\r\n").decode("utf-8"))
    except UnicodeDecodeError:
        return None
    line = f"@{target.as_posix()}".encode("utf-8")
    if data not in (line + b"\n", line + b"\r\n") or any(c in line for c in (b"\n", b"\r", b"\0")):
        return None
    return target


def _intact(name, data):
    body, mark, _ = data.rpartition(b"\n<!-- hub-home/")
    return name in (AGENTS, TOUR) and bool(mark) and data == _document(name, body)


def _entry(path):
    """Kind and destination, if any. Inspect links even when broken and leave hard links alone."""
    if not os.path.lexists(path):
        return "missing", None
    if path.is_symlink():
        kind, target = "link", _link_target(path)
    elif path.is_file() and path.stat().st_nlink == 1:
        data = path.read_bytes()
        if _intact(path.name, data):
            return "copy", None
        kind, target = "import", _import_target(data)
    else:
        return "personal", None
    if (path.name in RULES and target is not None and target.is_absolute()
            and ".." not in target.parts and target.parts[-2:] == ("hub-home", path.name)):
        return kind, target
    return "personal", None


def can_move(path, windows_state):
    """Save and restore only setup's own files in the Windows coordinator folder. Recheck on undo."""
    if not isinstance(path, str):
        return False
    if windows_state is None:
        return True
    home = Path(os.path.abspath(windows_state)) / "hub-home"
    path = Path(os.path.abspath(path))
    if path.parent != home:
        return True
    try:
        return not appcode.is_pointer(home) and _entry(path)[0] != "personal"
    except OSError:
        return False


def move_paths(state, osname):
    home = os.path.join(state, "hub-home")
    paths = [os.path.join(home, name) for name in RULES]
    if osname != "windows":
        return paths
    paths.append(os.path.join(home, AGENTS))
    return [path for path in paths if can_move(path, state)]


def skip_export(home, rel):
    """The rules belong to the destination install. Only a generated top-level AGENTS.md is excluded."""
    if rel != AGENTS:
        return rel in RULES
    try:
        return _entry(Path(home) / rel)[0] == "copy"
    except OSError:
        return False


def _replace(path, data, link=None):
    """Stage next to the file. A partial write would look like a personal edit on later runs."""
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / path.name
        if link is not None:
            try:
                tmp.symlink_to(link)
            except OSError:   # a standard Windows account cannot create file links
                tmp.write_bytes(data)
        else:
            tmp.write_bytes(data)
        platforms.current.replace(tmp, path)


def install(repo, state, run=None):
    """Retarget a previous install, including a clone moved to the app. Setup.exe may only read through --run."""
    home = Path(state) / "hub-home"
    if appcode.is_pointer(home):
        return
    pointer = Path(os.path.abspath(repo))
    home.mkdir(exist_ok=True, parents=True)
    for name in RULES:
        path, source = home / name, pointer / "hub-home" / name
        kind, target = _entry(path)
        if kind in ("personal", "copy") or target == source:
            continue
        _replace(path, f"@{source.as_posix()}\n".encode("utf-8"), link=source)
    refresh(state, run or pointer, pointer=pointer)


def _copy(path, source):
    new = _document(path.name, source.read_bytes())
    if not path.exists() or path.read_bytes() != new:
        _replace(path, new)


def _tour(home, source, pointer):
    path = home / TOUR
    kind, target = _entry(path)
    if kind == "copy" or (kind == "import" and target == pointer / TOUR):
        _copy(path, source / TOUR)


def _agents(home, source, pointer):
    path = home / AGENTS
    kind, _ = _entry(path)
    if kind not in ("missing", "copy"):
        return
    if _entry(home / CLAUDE) == ("import", pointer / CLAUDE):
        _copy(path, source / CLAUDE)
    elif kind == "copy":
        path.unlink()   # let Codex see the person's CLAUDE.md or a link


def refresh(state, repo, pointer=None):
    """Codex reads AGENTS.md first and takes Claude's @path literally. The tour is read separately on demand."""
    home = Path(state) / "hub-home"
    if appcode.is_pointer(home) or not home.is_dir():
        return
    if pointer is None:
        pointer = Path(state) / "code" if appcode.on_layer(state, repo) else repo
    source = Path(os.path.abspath(repo)) / "hub-home"
    expected = Path(os.path.abspath(pointer)) / "hub-home"
    for name, update in ((TOUR, _tour), (AGENTS, _agents)):
        try:
            update(home, source, expected)
        except OSError as e:   # a locked document must not stop setup or the host
            print(f"hub-home: could not refresh {name} ({e})", file=sys.stderr)
