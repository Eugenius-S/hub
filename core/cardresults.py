"""What a session's own helpers handed it, put on its card to the owner.

A session sends a specialist or its executor off to do the work, the result comes back to the session (a reply to the
task, or a message from the helper), and the session asks the owner "do you accept it?" in a card. The file or the
address of that result stays in the helper's message: the owner, who reads only the card, has nothing to look at.

The core puts it there itself (a session forgets to, a rule in its prompt does not make it remember): when a card is
asked, the files and addresses from what the session's helpers sent it in this turn go with the card
(req["results"]). Taken as written, with no reading of words: an absolute path in `code` (how sessions write a file for
the owner) and a web address; what the question itself names is left out, and so are patterns, commands, files with
keys and addresses inside a cluster: they are not something to open. A key in an address is masked (the block goes to
Telegram). The page and Telegram show them under the question as links.

A file a helper sent the owner (`hub send-file`, owner.file) is a result too, with no path in its words ("sent it as a
file"): the core keeps what a session sends on the task of its turn (and on the session itself,
note_file), and a card carries the files of the tasks its helpers reported on in this turn and the files the session
itself sent in this turn — first, as {"file": true, "name"}: the page links it by its name the way the feed links a sent
file, Telegram sends it with the card.
"""
import re

from core import chain, i18n, redact
from core.machines import ENDED

MAX = 5        # links of each kind on one card (sent files, links in the words): past that it is a report, not a result
KEEP = 5       # files kept per task and per session: as many as a card shows
TEXT = 20000   # the beginning of one message is read
LINK = 2000    # one link, masked (redact.mask_head)

CODE = re.compile(r"`([^`\n]{3,400})`")
# an absolute path under a root the page links (markdown.js HREF_PATH, the same list) or in the home; "/api/x" and
# "/compact" are not files, nor are paths the page would leave as text (/srv, /mnt, a Windows drive); a folder may end
# with one slash (`/x/pairs/`), the page links it as well
ROOTS = ("Users", "private", "tmp", "opt", "var", "etc", "home", "data", "Volumes")
PATH = re.compile(r"^(?:~|~?/(?:" + "|".join(ROOTS) + r"))(?:/[^/?#]+)+/?$")
URL = re.compile(r"https?://[^\s<>()\[\]{}`'\"]+[^\s<>()\[\]{}`'\".,;:!?*]")
# a glob, a brace or a placeholder (`market/**`, `osv-*.json`, `cmp-{a,b}`, `<name>.md`, `$HOME/x`): a pattern, not a file
PATTERN = re.compile(r"[*?{}\[\]<>$]")
# a command in code (`/x/bin/tool --check`, `… | tee`, `… && …`, `… > out`): its path is a program, not a result
COMMAND = re.compile(r"\s(?:--?\w|\||&|;)")
# a file with keys or a tool's own settings: not shown to the owner as work, the block goes to Telegram
SECRET = re.compile(r"(?:^|[\\/])(?:\.[^\\/]+|[^\\/]*\.(?:key|pem|p12|pfx|jks|keystore|kdbx|ppk|asc|gpg)|id_(?:rsa|dsa|ecdsa|ed25519)"
                    r"[^\\/]*|[^\\/]*(?:credential|secret|password|token)[^\\/]*)$|[\\/]\.(?:ssh|aws|gnupg|kube|docker)[\\/]", re.I)
# an address inside a cluster or a private zone: it does not open from the owner's phone or browser
INTERNAL = re.compile(r"^https?://[^/?#]*\.(?:svc|cluster\.local|internal)(?::\d+)?(?:[/?#]|$)", re.I)


def _helpers(st, name):
    """Sessions working for name: the ones it gave a task (delegation) and its executors."""
    out = {s for s, x in (st.get("sessions") or {}).items() if x.get("raised_by") == name}
    for d in (st.get("delegations") or {}).values():
        if d.get("for_session") == name or d.get("by") == name:
            out.add(d.get("session"))
    out.discard(name)
    out.discard(None)
    return out


def links(text):
    """The files and addresses in a text, in order, once each."""
    text = str(text or "")[:TEXT]
    got = []
    for m in CODE.finditer(text):
        s = m[1].strip()
        if URL.fullmatch(s) or PATH.match(s) and not COMMAND.search(s):
            got.append(s)
    for m in URL.finditer(CODE.sub(" ", text)):
        got.append(m[0])
    out = []
    for s in got:
        if s not in out and _opens(s):
            out.append(s)
    return out


def _opens(link):
    """Something the owner opens: not a pattern, not a file with keys, not an address only a cluster reaches."""
    if URL.fullmatch(link):
        return "*" not in link and not INTERNAL.match(link) and not SECRET.search(re.split(r"[?#]", link)[0])
    return not PATTERN.search(link) and not SECRET.search(link.rstrip("\\/"))


def _since(st, sess):
    """When the session's current turn began (the delivery of the message that started it): what reached it from then on
    is what it works on now. A chain from the owner's word runs for hours and days, its early results belong to other
    questions; a turn with no message (a background job woke it) has nothing handed in. The turn's head, not
    turn_marker (reducer._head): a message inserted mid-turn (`--now`, the watchdog) moves the marker to itself, and a
    background notice with no marker clears it, while the turn is still the one the hand-in began."""
    m = (st.get("messages") or {}).get(sess.get("turn_head", sess.get("turn_marker")) or "")
    return (m or {}).get("delivered_at")


def of_card(st, name, questions):
    """[{"link", "from"}] for a card of session name with these questions (AskUserQuestion input), the newest first;
    [] when nothing came from its helpers in this run of work."""
    sess = (st.get("sessions") or {}).get(name)
    since = _since(st, sess) if sess else None
    if since is None:
        return []
    helpers = _helpers(st, name)
    asked = " ".join(str(q.get("question", "")) + " " + " ".join(str(o.get("description", "")) + str(o.get("label", ""))
                                                                    for o in q.get("options") or [] if isinstance(o, dict))
                     for q in questions or [] if isinstance(q, dict))
    came = [m for m in (st.get("messages") or {}).values()
            if m.get("session") == name and m.get("state") == "delivered" and (m.get("delivered_at") or 0) >= since
            and (m.get("from") or {}).get("kind") == "session" and (m.get("from") or {}).get("name") in helpers]
    came.sort(key=lambda m: m.get("delivered_at") or 0, reverse=True)
    asked = asked.replace("\\", "/")
    files = _files(st, name, sess, since, came, asked)[:MAX]
    said = _said(came, asked, files)
    # the sent files do not push out what the report names (a review's report.md behind its five screenshots): each
    # its own MAX, as the words alone had before
    return files + said[:MAX]


def _said(came, asked, files):
    """The files and addresses written in the helpers' messages, once each; not one the question names or a sent file's
    source (its row is there already)."""
    seen = {_key(p) for r in files for p in (r["link"], r.get("source")) if p}
    out = []
    for m in came:
        for link in links(m.get("text")):
            bare = link.replace("\\", "/").rstrip("/")   # a folder with its trailing slash and without is one result
            key = bare.lower()
            if key in seen or bare in asked:
                continue
            seen.add(key)
            # sessions' messages to each other are not masked, and the block goes to Telegram: a key in an address
            out.append({"link": redact.mask_head(link, LINK), "from": m["from"]["name"]})
    # a folder next to files (sent ones too) is where the helper worked ("D:/work", "~/tmp"), the files are what it made
    if files or any(_made(r) for r in out):
        out = [r for r in out if _made(r)]
    return out


def _key(path):
    return path.replace("\\", "/").rstrip("/").lower()


def note_file(st, ev, data):
    """owner.file from a session: kept on the task(s) its turn works on and on the session, the newest KEEP each. Not a
    schedule job's file (`schedule_job`: not from the turn, as with `hub send`), not the owner's or a module's."""
    sess = (st.get("sessions") or {}).get(data.get("sender") or "")
    if data.get("channel") != "session" or not sess or data.get("schedule_job"):
        return
    src = data.get("source")
    rec = {"path": str(data["path"]), "name": re.split(r"[/\\]", str(src or data["path"]))[-1],
           **({"source": str(src)} if src else {}), "seq": ev["seq"], "ts": ev["ts"]}
    _keep(sess, rec)
    for d in _tasks_now(st, sess):
        _keep(d, rec, "files")


def _tasks_now(st, sess):
    """The tasks a session's file is for: those of its turn (a task inserted with --now, also_tasks, is worked in the
    same turn); between turns (a background command of its sends it) its latest task, while that is open."""
    dels = st.get("delegations") or {}
    busy = sess.get("state") in chain.BUSY
    ids = (sess.get("delegation"), *sess.get("also_tasks", [])) if busy else (sess.get("last_task") or sess.get("delegation"),)
    got = [dels.get(did or "") for did in ids]
    # between turns a task not closed: an interim reply ("replied", "the render is on its way") is followed by its file
    return [d for d in got if d and (busy or d.get("state") not in ENDED)]


def _keep(rec_of, rec, key="sent_files"):
    kept = rec_of.setdefault(key, [])
    kept.append(dict(rec))
    del kept[:-KEEP]


def _task_of(st, m, lead):
    """The task a helper's message reports on: its number (a reply to the task, `hub send --about`), else the helper's
    latest task for the lead (`hub send lead "sent it as a file"` carries none; an executor has one) — if it is still
    open or was closed after the message was written: a task finished last week is not what today's message is about,
    and an older one is not either."""
    did = m.get("task") or m.get("about")
    if did:
        return did
    who = m["from"]["name"]
    mine = [d for d in (st.get("delegations") or {}).values()
            if d.get("session") == who and lead in (d.get("for_session"), d.get("by"))]
    d = max(mine, key=lambda d: d.get("created") or 0) if mine else None
    return d["id"] if d and (d.get("state") not in ENDED or (d.get("since") or 0) >= (m.get("created") or 0)) else None


def _files(st, name, sess, since, came, asked):
    """The files sent to the owner for this card, newest first: those of the tasks its helpers reported on in this turn,
    and its own of this turn."""
    out, seen = [], set()
    for f, who in _sent(st, name, sess, since, came):
        paths = [p for p in (f["path"], f.get("source")) if p]
        key = _key(f.get("source") or f["path"])   # sent again (a new copy each time): the newest one
        # a file with keys is not shown; one the question names is a link there already
        if key in seen or any(SECRET.search(p) or p.replace("\\", "/") in asked for p in paths):
            continue
        seen.add(key)
        out.append({"link": f["path"], "from": who, "file": True, "name": f["name"],
                    **({"source": f["source"]} if f.get("source") else {})})
    return _named_apart(out)


def _named_apart(rows):
    """Two files of one name (before/clean-390.png, after/clean-390.png): each named with its folder."""
    names = [r["name"] for r in rows]
    for r in rows:
        if names.count(r["name"]) > 1 and r.get("source"):
            r["name"] = "/".join(re.split(r"[\\/]", r["source"].rstrip("\\/"))[-2:])
    return rows


def _sent(st, name, sess, since, came):
    """[(kept file, its sender)] of the tasks the helpers' messages of this turn report on and of name's own turn."""
    dels = st.get("delegations") or {}
    tasks = {_task_of(st, m, name) for m in came} - {None}
    got = [(f, dels[did].get("session")) for did in tasks if did in dels for f in dels[did].get("files") or []]
    got += [(f, name) for f in sess.get("sent_files") or [] if (f.get("ts") or 0) >= since]
    return sorted(got, key=lambda x: x[0].get("seq") or 0, reverse=True)


def _url(link):
    """A web address among the links (the rest are paths, which start with ~ or /). Not URL.fullmatch: a masked key
    (`?token=[masked]`, redact.mask_head) is outside its characters, the address stays one; the page tells them apart
    the same way (cards.js askResults)."""
    return link.startswith(("http://", "https://"))


def _made(row):
    """A file (a name with an extension) or a web address: something to open, not a folder."""
    link = row["link"]
    if _url(link):
        return True
    last = re.split(r"[\\/]", link.rstrip("\\/"))[-1]
    return "." in last.strip(".")


def block(results):
    """The results as text under a card's question: a heading line and a line per link (`path` — the page and Telegram
    make paths in code links; an address stays as it is). A sent file is its source, where "Files" opens it (the copy
    in the attachments they do not serve over the tailnet), else its copy."""
    if not results:
        return ""
    lines = [r["link"] if _url(r["link"]) else f"`{r.get('source') or r['link']}`" for r in results]
    return "**" + i18n.t("web.cards.results") + "**\n" + "\n".join(lines)
