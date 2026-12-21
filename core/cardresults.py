"""The files sent to the owner for the work a session's card asks about, put on that card under "Files".

A session sends a specialist or its executor off to do the work, the helper sends the owner what it made (`hub send-file`,
owner.file) and tells the session "sent it as a file", and the session asks the owner "do you accept it?" in a card. The
file is somewhere up the chat (or not in Telegram at all, a chain begun on the page): the owner, who reads only the card,
has nothing to look at.

The core keeps what a session sends the owner on the task of its turn (and on the session itself, note_file), and a card
carries the files of the tasks its helpers reported on in this turn and the files the session itself sent in this turn
(req["results"], each {"link", "from", "file": true, "name"}): the page links it by its name the way the feed links a
sent file, Telegram sends it with the card. A file the question names, or one with keys, is left out.

Only sent files: the addresses and paths a helper's report names are not results — a research hands in the dozens of
pages it read as its sources, and those are not what the owner is asked about. A card kept in the state by an earlier
core may hold such rows ({"link"} with no "file"): shown() leaves them out wherever the block is shown.
"""
import re

from core import chain, i18n
from core.machines import ENDED

MAX = 5        # files on one card: past that it is a report, not a result
KEEP = 5       # files kept per task and per session: as many as a card shows

# a file with keys or a tool's own settings: not shown to the owner as work, the block goes to Telegram
SECRET = re.compile(r"(?:^|[\\/])(?:\.[^\\/]+|[^\\/]*\.(?:key|pem|p12|pfx|jks|keystore|kdbx|ppk|asc|gpg)|id_(?:rsa|dsa|ecdsa|ed25519)"
                    r"[^\\/]*|[^\\/]*(?:credential|secret|password|token)[^\\/]*)$|[\\/]\.(?:ssh|aws|gnupg|kube|docker)[\\/]", re.I)


def _helpers(st, name):
    """Sessions working for name: the ones it gave a task (delegation) and its executors."""
    out = {s for s, x in (st.get("sessions") or {}).items() if x.get("raised_by") == name}
    for d in (st.get("delegations") or {}).values():
        if d.get("for_session") == name or d.get("by") == name:
            out.add(d.get("session"))
    out.discard(name)
    out.discard(None)
    return out


def _since(st, sess):
    """When the session's current turn began (the delivery of the message that started it): what reached it from then on
    is what it works on now. A chain from the owner's word runs for hours and days, its early results belong to other
    questions; a turn with no message (a background job woke it) has nothing handed in. The turn's head, not
    turn_marker (reducer._head): a message inserted mid-turn (`--now`, the watchdog) moves the marker to itself, and a
    background notice with no marker clears it, while the turn is still the one the hand-in began."""
    m = (st.get("messages") or {}).get(sess.get("turn_head", sess.get("turn_marker")) or "")
    return (m or {}).get("delivered_at")


def of_card(st, name, questions):
    """[{"link", "from", "file", "name"}] for a card of session name with these questions (AskUserQuestion input), the
    newest first; [] when no file was sent for the work of this turn."""
    sess = (st.get("sessions") or {}).get(name)
    since = _since(st, sess) if sess else None
    if since is None:
        return []
    helpers = _helpers(st, name)
    asked = " ".join(str(q.get("question", "")) + " " + " ".join(str(o.get("description", "")) + str(o.get("label", ""))
                                                                    for o in q.get("options") or [] if isinstance(o, dict))
                     for q in questions or [] if isinstance(q, dict)).replace("\\", "/")
    came = [m for m in (st.get("messages") or {}).values()
            if m.get("session") == name and m.get("state") == "delivered" and (m.get("delivered_at") or 0) >= since
            and (m.get("from") or {}).get("kind") == "session" and (m.get("from") or {}).get("name") in helpers]
    return _files(st, name, sess, since, came, asked)[:MAX]


def shown(results):
    """The rows of a card's results the page and Telegram show: its sent files (an earlier core kept addresses too)."""
    return [r for r in results or [] if isinstance(r, dict) and r.get("file") and r.get("link")]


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


def block(results):
    """The files as text under a card's question (a reminder, Telegram): a heading line and a line per file, `path` — the
    page and Telegram make paths in code links. A file is its source, where "Files" opens it (the copy in the
    attachments they do not serve over the tailnet), else its copy. "" with no file."""
    files = shown(results)
    if not files:
        return ""
    return "**" + i18n.t("web.cards.files") + "**\n" + "\n".join(f"`{r.get('source') or r['link']}`" for r in files)
