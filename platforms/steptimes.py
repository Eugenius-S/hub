"""The processor time of what a session's step or background command started: the watchdog (modules/watch/steps.py) tells
by it work from standing still. Read only; bounded looks, nothing here waits for a process or stops one.

`of(pid, since)` -> {pid: processor seconds} of the live descendants of the session's process born after the step began.
What is older (MCP servers, commands left in the background) and everything below it is someone else's work: a background
loop that keeps starting new processes must not pass for the movement of a hung step. {} means looked, and the step has
no process of its own; None means it could not be looked at — never to be read as "no movement".

`tasks({key: (pid, since, output)})` -> {key: {pid: processor seconds} or None}: the same for background commands, all by
one look at the table. A command's processes are the session's child born when it was launched and everything below it.
Commands launched together are told apart by the file their first process prints to; those that cannot be (Windows, no
such right) share their processes: the movement of one then counts for the other.

Asked about once, before an alert: `listens(pids)` -> is a TCP port open for connections (None: not known), and
`stands_at(pids)` -> the command line of the lowest live process, "" if not known."""
import os
import subprocess
import sys
import time

EARLY = 3       # s, either way: macOS gives ages in whole seconds, and the step's line reaches the journal around the start itself
TIMEOUT = 5     # s for a `ps` or `lsof` call (macOS)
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


def _table():
    """{pid: (parent, age, processor seconds)} of the machine; None: it could not be read."""
    try:
        return _linux() if os.path.isdir("/proc/self") else _ps()
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _below(table, pid, oldest=float("inf")):
    """{pid: processor seconds} below the process; one older than `oldest` s is not entered: its children neither."""
    below, mine, todo = {}, {}, [pid]
    for p, (parent, _, _) in table.items():
        below.setdefault(parent, []).append(p)
    while todo:
        for p in below.get(todo.pop(), ()):
            if p not in mine and p != pid and table[p][1] <= oldest:
                mine[p] = table[p][2]
                todo.append(p)
    return mine


def _posix(pid, since):
    table = _table()
    return _below(table, pid, time.time() - since + EARLY) if table and pid in table else None


def _stdout(pids):
    """{pid: what its standard output is open on} for those that could be read."""
    found = {}
    if os.path.isdir("/proc/self"):
        for p in pids:
            try:
                found[p] = os.readlink(f"/proc/{p}/fd/1")
            except OSError:
                continue
        return found
    pid = None
    for line in (_lsof(pids, "-d", "1", "-Fpn") or "").splitlines():
        if line[:1] == "p":
            pid = int(line[1:])
        elif line[:1] == "n":
            found[pid] = line[1:]
    return found


def _lsof(pids, *what):
    """What macOS says of the open files of these processes; "": nothing such; None: it could not be asked."""
    lsof = "/usr/sbin/lsof" if os.path.exists("/usr/sbin/lsof") else "lsof"   # a service's PATH may not name /usr/sbin
    try:
        r = subprocess.run([lsof, "-nP", "-w", "-a", "-p", ",".join(map(str, sorted(pids))), *what], capture_output=True,
                           text=True, errors="replace", stdin=subprocess.DEVNULL, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.stdout or not r.stderr.strip() else None   # its code is 1 for "nothing found" too


def _posix_tasks(asks):
    table = _table() or {}
    now, born = time.time(), {}
    for key, (pid, since, _) in asks.items():
        born[key] = [p for p, (parent, age, _) in table.items() if parent == pid and abs(now - age - since) <= EARLY]
    several = {p for mine in born.values() if len(mine) > 1 for p in mine}
    prints = {p: os.path.basename(x) for p, x in _stdout(several).items()} if several else {}
    found = {}
    for key, (_, _, output) in asks.items():
        spent = {}
        for p in _own(born[key], os.path.basename(output or ""), prints):
            spent.update({p: table[p][2], **_below(table, p)})
        found[key] = spent or None
    return found


def _own(mine, name, prints):
    """Of the processes born when a command was launched, those of the command that prints to the file `name`."""
    if len(mine) < 2:
        return mine
    return [p for p in mine if name and prints.get(p) == name] or \
        [p for p in mine if not prints.get(p, "").endswith(".output")]   # another command's file: not this one


def _deepest(pids):
    """The lowest live process of these; of several the first started: in `wait | tail` it is the one waited for."""
    table = _table() or {}

    def depth(p):
        n, seen = 0, set()
        while p in table and p not in seen:
            seen.add(p)
            p, n = table[p][0], n + 1
        return n
    return max((p for p in pids if p in table), key=lambda p: (depth(p), table[p][1], -p), default=None)


def _posix_listens(pids):
    if not os.path.isdir("/proc/self"):
        out = _lsof(pids, "-iTCP", "-sTCP:LISTEN", "-Fp")
        return None if out is None else bool(out.strip())
    try:
        for p in pids:
            if not os.path.isdir(f"/proc/{p}"):
                continue
            ears = set()
            for name in ("tcp", "tcp6"):
                if os.path.exists(f"/proc/{p}/net/{name}"):
                    with open(f"/proc/{p}/net/{name}") as f:
                        ears |= {f"socket:[{x[9]}]" for x in map(str.split, f) if x[3] == "0A"}
            for fd in os.listdir(f"/proc/{p}/fd") if ears else ():
                try:
                    if os.readlink(f"/proc/{p}/fd/{fd}") in ears:
                        return True
                except FileNotFoundError:
                    continue   # closed while being read
    except (OSError, IndexError):
        return None
    return False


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


def _windows_tree(pid, since):
    """({pid: start as FILETIME}) of the descendants born since; what is older and everything below it is left out."""
    from platforms import windows
    born = {}
    tree = windows._tree_of(pid, born)
    if not tree:
        return None   # no such process, or the snapshot failed
    first = _filetime(since - EARLY)
    mine = [p for p in tree if p != pid]
    for old in [p for p in mine if (born.get(p) or 0) < first]:
        if old in mine:
            gone = {old, *(windows._tree_of(old, born) or ())}
            mine = [p for p in mine if p not in gone]
    return {p: born[p] for p in mine}


def _filetime(ts):
    return int((ts + 11644473600) * 10 ** 7)   # 100 ns since 1601


def _windows_spent(pids):
    from platforms import windows
    k32 = windows._kernel32()
    found = {p: _spent(k32, p) for p in pids}
    return None if None in found.values() else found


def _windows(pid, since):
    mine = _windows_tree(pid, since)
    return None if mine is None else _windows_spent(mine)


def _windows_tasks(asks):
    from platforms import windows
    found = {}
    for key, (pid, since, _) in asks.items():
        mine = _windows_tree(pid, since) or {}
        tops = [p for p, at in mine.items() if at <= _filetime(since + EARLY)]
        own = {p for top in tops for p in (top, *(windows._tree_of(top) or ()))}
        found[key] = _windows_spent(own) if own else None
    return found


def _windows_deepest(pids):
    from platforms import windows
    trees = {p: set(windows._tree_of(p) or ()) for p in pids}
    live = [p for p in pids if trees[p]]
    return max(live, key=lambda p: (sum(p in t for t in trees.values()), -p), default=None)


def _windows_listens(pids):
    """The machine's listening ports with their owners (GetExtendedTcpTable): netstat prints its words in the language of
    the system."""
    import ctypes
    from ctypes import wintypes
    listeners = 3   # TCP_TABLE_OWNER_PID_LISTENER
    try:
        ask = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
        for family, row in ((2, 24), (23, 56)):   # AF_INET, AF_INET6: the size of a row; its last field is the owner
            size = wintypes.DWORD(0)
            ask(None, ctypes.byref(size), False, family, listeners, 0)
            size.value += 16 * row   # more may open between the two calls
            box = ctypes.create_string_buffer(size.value)
            if ask(box, ctypes.byref(size), False, family, listeners, 0):
                return None
            for i in range(int.from_bytes(box.raw[:4], "little")):
                end = 4 + (i + 1) * row
                if int.from_bytes(box.raw[end - 4:end], "little") in pids:
                    return True
    except (OSError, AttributeError):
        return None
    return False


def stands_at(pids):
    import platforms
    lowest = (_windows_deepest if sys.platform == "win32" else _deepest)(pids)
    try:
        return platforms.current.command_line(lowest) if lowest else ""
    except (OSError, subprocess.SubprocessError):
        return ""


of, tasks, listens = (_windows, _windows_tasks, _windows_listens) if sys.platform == "win32" else \
    (_posix, _posix_tasks, _posix_listens)
