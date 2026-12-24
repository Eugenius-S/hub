"""The processor time of what a session's step started: the watchdog (modules/watch/steps.py) tells a long step that works
from one that hangs by it. Read only; one bounded look per call, nothing here waits for a process or stops one.

`of(pid, since)` -> {pid: processor seconds} of the live descendants of the session's process born after the step began.
What is older (MCP servers, commands left in the background) and everything below it is someone else's work: a background
loop that keeps starting new processes must not pass for the movement of a hung step. {} means looked, and the step has
no process of its own; None means it could not be looked at — never to be read as "no movement"."""
import os
import subprocess
import sys
import time

EARLY = 3       # s: macOS gives ages in whole seconds, and the step's line reaches the journal around the start itself
TIMEOUT = 5     # s for the one `ps` call (macOS)
ACCESS_DENIED = 5   # the Windows error code


def _seconds(text):
    """[[days-]hours:]minutes:seconds[.fraction] as ps prints times."""
    days, _, rest = text.rpartition("-")
    total = 0.0
    for part in rest.split(":"):
        total = total * 60 + float(part)
    return total + int(days or 0) * 86400


def _linux():
    """{pid: (parent, age in seconds, processor seconds)} from /proc."""
    tick, found = os.sysconf("SC_CLK_TCK"), {}
    with open("/proc/uptime") as f:
        up = float(f.read().split()[0])
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/stat") as f:
                    x = f.read().rsplit(")", 1)[1].split()
                found[int(d)] = (int(x[1]), up - int(x[19]) / tick, (int(x[11]) + int(x[12])) / tick)
            except (OSError, ValueError, IndexError):
                continue   # it ended while being read
    return found


def _ps():
    """The same from one `ps` call (macOS)."""
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,etime=,time="], capture_output=True, text=True, errors="replace",
                         timeout=TIMEOUT, env={**os.environ, "LC_ALL": "C"}).stdout
    found = {}
    for line in out.splitlines():
        try:
            pid, parent, age, cpu = line.split()
            found[int(pid)] = (int(parent), _seconds(age), _seconds(cpu))
        except ValueError:
            continue
    return found


def _posix(pid, since):
    try:
        table = _linux() if os.path.isdir("/proc/self") else _ps()
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if pid not in table:
        return None
    below, oldest = {}, time.time() - since + EARLY
    for p, (parent, _, _) in table.items():
        below.setdefault(parent, []).append(p)
    mine, todo = {}, [pid]
    while todo:
        for p in below.get(todo.pop(), ()):
            if p not in mine and p != pid and table[p][1] <= oldest:   # an older one is not entered: its children neither
                mine[p] = table[p][2]
                todo.append(p)
    return mine


def _spent(k32, pid):
    """The processor time of a Windows process; 0.0: it ended meanwhile; None: it lives and does not let itself be read."""
    import ctypes
    from ctypes import wintypes
    from platforms import windows
    handle = k32.OpenProcess(windows._PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None if ctypes.get_last_error() == ACCESS_DENIED else 0.0
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return None
        return sum((t.dwHighDateTime << 32) | t.dwLowDateTime for t in times[2:]) / 10 ** 7
    finally:
        k32.CloseHandle(handle)


def _windows(pid, since):
    from platforms import windows
    born = {}
    tree = windows._tree_of(pid, born)
    if not tree:
        return None   # no such process, or the snapshot failed
    first = int((since - EARLY + 11644473600) * 10 ** 7)   # as FILETIME: 100 ns since 1601
    mine = [p for p in tree if p != pid]
    for old in [p for p in mine if (born.get(p) or 0) < first]:
        if old in mine:
            gone = {old, *(windows._tree_of(old, born) or ())}
            mine = [p for p in mine if p not in gone]
    k32 = windows._kernel32()
    found = {p: _spent(k32, p) for p in mine}
    return None if None in found.values() else found


of = _windows if sys.platform == "win32" else _posix
