"""The files library: every file of every chat — what a session sent (hub send-file), what the owner or a
group member attached, what a session named by a full path in its words, what it wrote (Write, done) — gathered from
the feed rows, not from raw events. The feed already decides which chat a row is in (a renamed session, an executor's
reply in the chat of whoever gave the task, a schedule job's file in two feeds, a helper's steps under its call), so a
file stands exactly in the chats where the feed shows it, and nothing the feed does not show.

Sources, oldest first:
- each journal archive: its feed parse (<archive>.items.json, core/history.py) gives a small side file once,
  <archive>.library.json — only the file appearances. It records which parse it was made of (inode, size and time of
  the parse, the parse version and language): a parse made again (`hub journal scrub`, a new history version) makes
  the side again. It is written by a separate process (a parse is read whole: hundreds of MB at the peak) under the
  lock archive replacements take (journal.replacing), and checked against the parse once more under it;
- the live journal: read whole by a separate process (a reader without the page's row limit) the first time the
  library is asked in this page process — after the page's first read of the journal (the caller waits for
  Tail.ready) — and never taken from an earlier process (cache/library-live.json carries this process's token);
- every feed row the page's reader makes after its first read (Tail.rows): the page keeps only the last rows of a
  chat (views.TIMELINE_LIMIT), a row it drops later is here already. A row is turned into its small appearances at
  once; only a Write still running is held until it finishes.
`hub journal scrub` (its record, scrub.done, changed): what the library held in memory goes, and it is read again from
the cleaned sources; the scrub itself removes the sides and the live read from disk.

An appearance is {session, seq, ts, how, key, path, copy?, caption, by?, name?, mime?}: `key` is the file as the
session knows it (a sent copy and its source are one file), `path` is what the feed row shows. The session is the name
the feed row had: all(name_of) puts the current name of a renamed session. Which files a client may open, and how,
is not decided here (the page's server) — this module only knows what the feeds say.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid

import platforms
from core import history, journal, views

SIDE = ".library.json"
LIVE = os.path.join("cache", "library-live.json")
VERSION = 2   # what an appearance holds; a new one makes every side again in the background (2: a path inside a caption is its name)
OLDER = tuple(range(1, VERSION))   # sides of these still show their files until theirs is made again
ORDER = ("sent", "attached", "member", "linked", "written")   # the strongest label of a file first
CAPTION = 140
HOOK_MAX = 50000   # Write steps held while running; beyond — the oldest go (a step whose end never comes)
SCRUBBED = "scrub.done"   # core/scrub.DONE (it imports this module): rewritten by every `hub journal scrub`
FULL = 10 ** 9     # rows of a feed the live read keeps: all of them (as history.parse keeps an archive's)
# a full path in words: from "/" or "~", greedy over path characters, ending in the last ".ext" not followed by a word
# character, "/" or "-" — "/tmp/report.v2.pdf." is /tmp/report.v2.pdf, "~/.hub-core/box" is a folder, not "~/.hub"
# (views.file_pattern only says whether a line has one)
PATH = re.compile(r"(?<![\w:/\\.~-])(?:~|/|[A-Za-z]:[\\/])[^\s`'\"<>|*?()\[\]{},;]+\.[A-Za-z0-9]{1,8}(?![\w/\\-])")
ANY_PATH = re.compile(r"(?<![\w:/\\.~-])(?:~/|/|[A-Za-z]:[\\/])[^\s`'\"<>|*?()\[\]{},;]*")   # for a caption: folders too
LABEL = re.compile(r"\[[^\]\n]{0,20}#\d+\]\s*")   # an attachment's label in the words: [Image #1], in any language
# files the library does not gather in one place (they stay openable from the feed)
SECRET = re.compile(r"(?:^|/)(?:\.env(?:\.[^/]*)?|\.envrc|\.netrc|\.npmrc|\.pypirc|\.pgpass|id_(?:rsa|dsa|ecdsa|ed25519)"
                    r"|credentials\.json|[^/]*\.(?:ejson|pem|key|p12|pfx|keystore|jks|kdbx))$", re.I)
HIDDEN = {"agents.md", "claude.md", "claude.local.md"}
TYPES = {
    "image": "png jpg jpeg gif webp heic heif avif svg bmp",
    "doc": "md txt pdf html htm doc docx rtf odt pptx pages log",
    "code": "py js mjs cjs ts tsx jsx sh swift kt go rs rb java c h cpp css json jsonl yml yaml toml xml sql",
    "table": "csv tsv xlsx xls numbers ods",
    "media": "mp3 m4a wav ogg opus flac mp4 mov webm mkv m4v",
}
EXT = {ext: kind for kind, exts in TYPES.items() for ext in exts.split()}


def paths(text):
    """The full paths named in text, in order, each once (as written: "~" is not expanded)."""
    out = []
    for p in PATH.findall(str(text or "")[:200000]):
        if p not in out:
            out.append(p)
    return out


def _clean(line):
    """A line of words without markdown marks, links' addresses and the extra spaces."""
    line = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", line)
    line = re.sub(r"[`*_>#|]+", " ", line)
    line = re.sub(r"\s+([,.;:!?])", r"\1", " ".join(line.split()))   # "words , more" — where a path was cut out
    line = re.sub(r"([,;:])(?:\s*[,;:])+", r"\1", line)
    return line.strip(" -—:;,.")


def _cut(text):
    return text if len(text) <= CAPTION else text[:CAPTION - 1].rstrip() + "…"


def _named(sentence, path):
    """The sentence with its paths as words: a path the words lead into ("the draft is in X") becomes its file or folder
    name — cut out, it left "the draft is in"; one standing alone (at the start, after "Before and after:") goes. Cleaned
    as words (_clean), the names stay as written ("tile_cache.py" keeps its "_")."""
    names = []

    def word(m):
        before = re.sub(r"[\s`*_\"'«“(\[]+$", "", m.string[:m.start()])
        name = re.split(r"[\\/]", m.group(0).rstrip("/\\"))[-1]
        if not (before and re.match(r"\w", before[-1]) and re.search(r"\w", name)):
            return " "
        names.append(name)
        return f" \0{len(names) - 1}\0 "
    said = _clean(re.sub(f"{re.escape(path)}|{ANY_PATH.pattern}", word, sentence))
    return re.sub(r"\0(\d+)\0", lambda m: names[int(m.group(1))], said)


def caption_of(text, path):
    """Why the file is there, in the session's words: the sentence that names it, its paths as names (_named); nothing
    else in it — the line before (a heading, "the comparison is below")."""
    lines = str(text or "").splitlines()
    for i, line in enumerate(lines):
        if path not in line:
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if path in sentence:
                said = _named(sentence, path)
                if len(re.sub(r"\W", "", said)) >= 3:
                    return _cut(said)
        before = next((_clean(x) for x in reversed(lines[:i]) if _clean(x)), "")
        return _cut(before)
    return ""


def first_line(text):
    """The first line of words of a message, without the attachment labels ([Image #1])."""
    for line in str(text or "").splitlines():
        line = _clean(LABEL.sub("", line))
        if line:
            return _cut(line)
    return ""


def kind_of(name, mime=None):
    """The tab of a file: image, doc, code, table, media or other — by extension, an attachment also by its type."""
    ext = os.path.splitext(str(name or ""))[1].lower().lstrip(".")
    if ext in EXT:
        return EXT[ext]
    mime = str(mime or "")
    if mime.startswith("image/"):
        return "image"
    if mime.startswith(("audio/", "video/")):
        return "media"
    return "other"


def skipped(path):
    """Never in the library: secrets' files and the agents' own instructions."""
    p = str(path or "").replace("\\", "/")
    return bool(SECRET.search(p)) or p.rsplit("/", 1)[-1].lower() in HIDDEN


def _base(session, row):
    return {"session": session, "seq": row.get("seq", 0), "ts": row.get("ts", 0)}


def _sent(session, row):
    if not row.get("path"):
        return []
    src = row.get("source")
    app = {**_base(session, row), "how": "sent", "key": src or row["path"], "path": row["path"],
           "caption": _cut(_clean(str(row.get("caption") or ""))), "name": row.get("name")}
    if src:
        app["copy"] = row["path"]
    if row.get("by"):
        app["by"] = row["by"]
    return [app]


def _attached(session, row):
    out, words = [], first_line(row.get("label") or row.get("text"))
    member = row.get("member")
    for a in row.get("attachments") or []:
        if isinstance(a, dict) and a.get("path"):
            app = {**_base(session, row), "how": "member" if member else "attached", "key": a["path"], "path": a["path"],
                   "caption": words, "name": a.get("name"), "mime": a.get("mime")}
            who = member.get("name") if isinstance(member, dict) else member
            if who:
                app["by"] = str(who)
            out.append(app)
    return out


def _linked(session, row):
    text = str(row.get("text") or "")
    by = row.get("from") if row.get("kind") == "reply" and isinstance(row.get("from"), str) else None
    out = []
    for p in paths(text):
        app = {**_base(session, row), "how": "linked", "key": p, "path": p, "caption": caption_of(text, p)}
        if by:
            app["by"] = by
        out.append(app)
    return out


def _written(session, row):
    if row.get("name") != "Write" or row.get("status") != "done":
        return []
    inp = row.get("input")
    fp = inp.get("file_path") if isinstance(inp, dict) else None
    if not isinstance(fp, str) or not fp:
        return []
    return [{**_base(session, row), "how": "written", "key": fp, "path": fp, "caption": ""}]


def appearances(session, row):
    """The file appearances of one feed row of session's feed (a feed row of the page's reader or of an archive parse)."""
    if not isinstance(row, dict):
        return []
    kind = row.get("kind")
    if kind == "file":
        got = _sent(session, row)
    elif kind == "in" and row.get("attachments"):
        got = _attached(session, row)
    elif kind in ("out", "reply"):
        got = _linked(session, row)
    elif kind == "tool":
        got = _written(session, row)
    else:
        return []
    return [a for a in got if not skipped(a["key"]) and not skipped(a["path"])]


def of_feeds(timelines):
    """Appearances of whole feeds {session: [rows]}."""
    return [a for session, rows in (timelines or {}).items() for row in rows or [] for a in appearances(session, row)]


def ident(app):
    """One appearance in every source (a rotation carry repeats events in the next journal)."""
    return app["session"], app["seq"], app["how"], app["key"]


# --- archive sides ---------------------------------------------------------------------------------------------------

def stamp(archive):
    """What an archive's side is made of: its feed parse as it is on disk now, or None (no parse of this version yet)."""
    try:
        st = os.stat(archive + history.CACHE)
        with open(archive + history.INDEX, encoding="utf-8") as f:
            index = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(index, dict) or index.get("parse", 1) != history.PARSE:
        return None
    return [st.st_ino, st.st_size, st.st_mtime_ns, index.get("parse"), index.get("lang", "ru")]


def read_side(archive, versions=()):
    """The archive's appearances from its side, while it is of the parse on disk and of this VERSION (or of one of
    versions: OLDER — what the library shows while it makes the side again); otherwise None."""
    try:
        with open(archive + SIDE, encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(got, dict) or got.get("v") not in {VERSION, *versions} or got.get("of") != stamp(archive):
        return None
    apps = got.get("apps")
    return apps if isinstance(apps, list) else None


def _write(path, data):
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    platforms.current.replace(tmp, path)


def build_side(archive):
    """Make the archive's side from its parse (read whole: run by a separate process, main). Published under the lock
    of archive replacements, and only when the parse is still the one read: `hub journal scrub` in between leaves
    nothing stale. -> True when written."""
    was = stamp(archive)
    if was is None:
        return False
    try:
        with open(archive + history.CACHE, encoding="utf-8") as f:
            apps = of_feeds(json.load(f))
    except (OSError, ValueError):
        return False
    with journal.replacing(archive):
        if stamp(archive) != was:
            return False
        _write(archive + SIDE, {"v": VERSION, "of": was, "apps": apps})
    return True


def main(folder, name):
    """A separate process: the side of archive name in folder (Library._build_outside)."""
    build_side(os.path.join(folder, name))


def build_live(state_dir, token):
    """A separate process: the appearances of the whole live journal as it is now — the page's own feeds, without
    its row limit — into cache/library-live.json, marked with the asking process's token and the journal's identity."""
    path = os.path.join(state_dir, "journal.jsonl")
    ino = journal.identity(path)
    reader = views.Reader(limit=FULL)
    reader.feed_all(journal.read(path))
    out = os.path.join(state_dir, LIVE)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    _write(out, {"v": VERSION, "token": token, "ino": ino, "apps": of_feeds(reader.timelines)})


def read_live(state_dir, token):
    """The live read's appearances, when it was made for token and of the live journal on disk; otherwise None (an
    earlier page process's read misses what came since, the page's reader did not hand it over to this one)."""
    try:
        with open(os.path.join(state_dir, LIVE), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(got, dict) or got.get("v") != VERSION or got.get("token") != token:
        return None
    if got.get("ino") != journal.identity(os.path.join(state_dir, "journal.jsonl")):
        return None
    apps = got.get("apps")
    return apps if isinstance(apps, list) else None


def _quick(archive):
    """The parse file's identity, by one stat: whether a side read before is still of it."""
    try:
        st = os.stat(archive + history.CACHE)
    except OSError:
        return None
    return [st.st_ino, st.st_size, st.st_mtime_ns]


def _side_mark(archive):
    """The side file's identity, by one stat: an old side is read again only once something wrote a new one."""
    try:
        st = os.stat(archive + SIDE)
    except OSError:
        return None
    return [st.st_ino, st.st_size, st.st_mtime_ns]


# --- the library of a page process -----------------------------------------------------------------------------------

class Library:
    """Every appearance of the state_dir hub: archive sides, the live parse and the rows the page's reader made since.
    Nothing is read until the library is first asked (started()); then sides and the live parse are made in the
    background, one separate process at a time, and what is ready is answered at once (progress tells how much)."""

    def __init__(self, state_dir):
        self.state_dir = os.path.abspath(state_dir)   # the separate processes run in the code folder
        self.dir = os.path.join(self.state_dir, journal.ARCHIVE)
        self.journal = os.path.join(self.state_dir, "journal.jsonl")
        self.token = uuid.uuid4().hex   # this process's live read (read_live)
        self.lock = threading.Lock()
        self.sides = {}       # archive name -> (its parse's identity, its appearances)
        self.live = None      # the live read's appearances (None — not made in this process yet)
        self.hooked = []      # appearances from the page's reader, in order
        self.seen = set()     # their idents: a reader reading the journal from its start again hands rows over again
        self.writes = {}      # a Write step still running: call id -> (session, its row)
        self.gen = 0          # grows when what the library holds changes (a side, the live read, a new row)
        self.wanted = False
        self.running = False
        self.failed = {}      # archive name or "live" -> when making it failed (not again before history.RETRY)
        self.scrub = self._scrub_mark()

    def rows(self, produced):
        """The page's reader made these feed rows (core/tail.Tail.rows): their appearances are kept at once, a Write
        still running waits for its end. Before the library is first asked (and with it off) only a running Write is
        held: its read of the whole live journal, made then, has the other rows, but not a step that ends after it."""
        apps = []
        with self.lock:
            for who, row in produced:
                if row.get("kind") == "tool" and row.get("name") == "Write" and row.get("status") == "running":
                    self.writes[row.get("id")] = (who, row)
                elif self.wanted:
                    apps += appearances(who, row)
            if not self.wanted:
                self._finished()   # ended ones go (the live read has them); the running stay, bounded
                return
            apps += self._finished()
            fresh = [a for a in apps if ident(a) not in self.seen]   # a reader reading the journal again repeats rows
            if fresh:
                self.seen.update(ident(a) for a in fresh)
                self.hooked += fresh
                self.gen += 1

    __call__ = rows   # the library is the page reader's rows hook itself: web.tail.rows = Library(...)

    def _finished(self):
        """Writes that ended since (the reader updates the row in place): their appearances; under the lock."""
        done = [k for k, (_, row) in self.writes.items() if row.get("status") != "running"]
        apps = [a for k in done for a in appearances(*self.writes.pop(k))]
        while len(self.writes) > HOOK_MAX:   # a step whose end never comes (a stopped process is marked "stopped")
            self.writes.pop(next(iter(self.writes)))
        return apps

    def started(self):
        """The first question — asked once the page's reader has read the journal (Tail.ready): from now on sides and
        the live read are kept up to date in the background."""
        self.wanted = True
        self.refresh()

    def archives(self):
        return [os.path.basename(p) for p in journal.archives(self.state_dir)]

    def _scrub_mark(self):
        try:
            st = os.stat(os.path.join(self.state_dir, SCRUBBED))
        except OSError:
            return None
        return st.st_size, st.st_mtime_ns

    def _scrubbed(self):
        """`hub journal scrub` ran (its record changed): what is held in memory may hold what it cleaned — all of it goes,
        the sources are read again (the page's reader reads the cleaned journal from its start)."""
        mark = self._scrub_mark()
        if mark == self.scrub:
            return
        with self.lock:
            self.scrub = mark
            self.sides, self.live, self.hooked, self.writes, self.seen = {}, None, [], {}, set()
            self.token = uuid.uuid4().hex
            self.gen += 1

    def _archived(self):
        """Rows from the page's reader whose journal is an archive with its side read go (the side has them); under the
        lock."""
        last = max((journal.archive_last(name) for name in self.sides), default=0)
        if last and self.hooked and self.hooked[0]["seq"] <= last:
            self.hooked = [a for a in self.hooked if a["seq"] > last]
            self.seen = {ident(a) for a in self.hooked}

    def _side(self, name):
        """Read an archive's side, when it is not held as it is on disk; -> whether it is of this VERSION. A side of an
        earlier one shows its files while the background makes this one."""
        path = os.path.join(self.dir, name)
        held, now, mark = self.sides.get(name), _quick(path), _side_mark(path)
        if held and held[0] == now and (held[2] or held[3] == mark):   # an old side: read again once a new one is written
            return held[2]
        got = read_side(path)
        fresh = got is not None
        if not fresh:   # here the side or its parse changed since it was held (or it never was): read as it is now
            got = read_side(path, OLDER)
        if got is not None and _quick(path) != now:   # the parse was made again while it was read
            got = None
        with self.lock:
            if got is None:
                self.gen += self.sides.pop(name, None) is not None
            elif not held or held[1] is not got:
                self.sides[name] = (now, got, fresh, mark)
                self.gen += 1
            else:
                self.sides[name] = (*held[:3], mark)
        return fresh

    def refresh(self):
        """Read the sides that are ready (again, when their parse was made again); start the background making of the
        missing ones."""
        if not self.wanted:
            return
        self._scrubbed()
        missing = False
        for name in self.archives():
            missing = not self._side(name) or missing
        with self.lock:
            self._archived()
        if self.live is None:
            got = read_live(self.state_dir, self.token)
            missing = missing or got is None
            if got is not None:
                with self.lock:
                    self.live = got
                    self.gen += 1
        if missing:
            self._start()

    def settle(self):
        """Writes that ended in place since (their row changed, no new row told the library): kept now, gen raised — a
        caller keeping what it made of the library by gen asks this first."""
        with self.lock:
            ended = self._finished()
            if ended:
                self.hooked = self.hooked + [a for a in ended if ident(a) not in self.seen]
                self.seen.update(ident(a) for a in ended)
                self.gen += 1

    def progress(self):
        """(archives with their side of this VERSION read, archives) and whether the live part is in: a side of an
        earlier one shows its files, the page keeps asking until its captions are new too."""
        names = self.archives()
        return sum(1 for n in names if self.sides.get(n, (0, 0, False))[2]), len(names), self.live is not None

    def live_pending(self):
        """Whether the first live read is still on its way: the newest files are in it, tiles made without it have the
        top of a newest-first list missing. Once it failed, what is known is shown — its retry later (RETRY) does not
        take tiles already shown back to grey boxes."""
        return self.live is None and "live" not in self.failed

    def all(self, name_of=None):
        """Every appearance, each once — oldest source first: a live row repeating an archived one is the same. name_of
        gives a session's name now (a renamed session's rows were made under the old name)."""
        self.settle()
        with self.lock:
            sides = [a for name in sorted(self.sides) for a in self.sides[name][1]]
            live = list(self.live or [])
            hooked = list(self.hooked)
        seen, out = set(), []
        for a in (*sides, *live, *hooked):
            a = dict(a)   # a copy: the caller may change it
            if name_of:
                a["session"] = name_of(a["session"])
                if a.get("by"):
                    a["by"] = name_of(a["by"])
            k = ident(a)
            if k not in seen:
                seen.add(k)
                out.append(a)
        return out

    def _start(self):
        with self.lock:
            if self.running:
                return
            self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        try:
            self._make_live()
            self._make_sides()
        finally:
            with self.lock:
                self.running = False

    def _run(self, code):
        """A separate process below the hub (it yields CPU); -> why it failed, or None."""
        code = f"import platforms; platforms.current.give_way(); from core import library; {code}"
        try:
            r = subprocess.run(platforms.current.below_hub([sys.executable, "-c", code]), cwd=history.ROOT,
                               env=history._child_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, timeout=history.GIVE_UP, **platforms.current.background())
        except subprocess.TimeoutExpired:
            return f"did not finish in {history.GIVE_UP} s"
        except OSError as e:
            return str(e)
        return r.returncode and f"exit code {r.returncode}: {r.stderr.decode('utf-8', 'replace').strip()[-500:]}"

    def _make_live(self):
        if self.live is not None or time.time() - self.failed.get("live", 0) < history.RETRY:
            return
        token = self.token
        why = self._run(f"library.build_live({self.state_dir!r}, {token!r})")
        got = read_live(self.state_dir, token)
        if got is None:
            self.failed["live"] = time.time()
            print(f"files library: reading the live journal failed — {why or 'no result'}", file=sys.stderr, flush=True)
            return
        with self.lock:
            if self.token == token:   # a scrub in between asks for a new read
                self.live = got
                self.gen += 1

    def _make_sides(self):
        """Each archive without a side: its feed parse first (history makes it, as for scrolling), then the side. From the
        newest archive back: the page shows the newest files first and asks again while this runs — a newer side put
        into the top of the list at every look (oldest first), a side of older files only adds to its end."""
        folder = os.path.abspath(self.dir)
        for name in reversed(self.archives()):
            path = os.path.join(self.dir, name)
            held = self.sides.get(name)
            if held and held[2] or time.time() - self.failed.get(name, 0) < history.RETRY:
                continue
            # an older side held as it is on disk is known not to be of this version: no need to parse it to learn that
            if not (held and held[3] == _side_mark(path)) and read_side(path) is not None:
                continue
            if stamp(path) is None:   # no parse of this version: history's own process makes it
                why = self._run(f"from core import history as h; h.main({folder!r}, {name!r})")
                if why:
                    self.failed[name] = time.time()
                    continue
            why = self._run(f"library.main({folder!r}, {name!r})")
            now = _quick(path)
            got = read_side(path)
            if got is not None and _quick(path) != now:   # the parse was made again while it was read: next pass
                continue
            if got is None:
                self.failed[name] = time.time()
                if why:
                    print(f"files library: the side of {name} failed — {why}", file=sys.stderr, flush=True)
                continue
            with self.lock:
                self.sides[name] = (now, got, True, _side_mark(path))
                self.gen += 1
