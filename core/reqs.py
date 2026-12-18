"""The owner's requirements of a piece of work (hub.json owner_reqs, off by default): every word of the owner — written
to a session directly or passed on by the hub, text or voice — is kept by the core as an item of the list of the work it
belongs to, verbatim, with its message id and time; no session writes it.

A work is a chain (core/chain.py): its key is the owner's message it began with (the root of its tasks). His word to a
session busy on a task of a chain is an item of that chain; a word outside any task begins a chain of its own. When a
session passes work on in a turn of the owner's words — a task, or a message without `--for` (the hub does it so most
often) — those words (the turn's head and what was inserted into it) become items of the chain they go into: the
recipient sees them as with `--for`. A turn not on the owner's words passes none. Chains do not mix: a long-lived session
working on several of them shows each task only its own.

The list is shown:
- in the brief of every new task of the chain (the newest MAX_SHOWN);
- the items a session has not seen yet, once: with the next message the core types to it (note), and at once between its
  steps when it is busy on a task of the chain (spread) — before it hands in; with nothing new it hears nothing;
- after a compaction of its conversation (hooks/hub_hook.compacted_context) and in `hub task show` / `hub task reqs`.

An acknowledgement ("ok", "yes", "go", an emoji) is no item: it is counted as the owner's word (acks) and is not shown.
Rule: is_ack.

State: st["reqs"] = {"lists": {chain: [item]}, "seen": {session: {chain: seq of the newest item it saw}}, "acks":
{chain: {"n": count, "last": mid, "ts"}}}; an item is {"id": mN, "ts", "text", "files"?}. Items older than KEEP_DAYS go, a
list keeps the newest MAX_ITEMS. Analysis 18.12: 5 of 20 lost results of the owner's word in two weeks were a
requirement of theirs forgotten after a compaction or a handover."""
import re

from core import chain

KEEP_DAYS = 14
MAX_ITEMS = 40
MAX_SHOWN = 12
ITEM_CHARS = 2000   # kept
SHOWN_CHARS = 500   # in a brief or a note: the rest is in `hub task reqs`
ACK_WORDS = 3   # words at most in an acknowledgement ("ok, do it")
OPEN = ("working", "replied", "waiting-owner")

HEAD = ("The owner's requirements of this work, in their own words (the core keeps them, `hub task reqs {holder}`); "
        "check the result against each before you hand it in:")
NEW_HEAD = ("The owner added to this work since you last saw the list (the core keeps it, `hub task reqs {holder}`); "
            "check the result against it before you hand it in:")
CUT = "… (the rest: hub task reqs {holder})"
NONE = "No requirements of the owner recorded for {ref} (hub.json owner_reqs: {on})."
EARLIER = "… ({n} earlier: hub task reqs {holder})"


def on(st):
    return bool((st.get("owner") or {}).get("owner_reqs"))


def _state(st):
    return st.setdefault("reqs", {"lists": {}, "seen": {}, "acks": {}})


def _seq(mid):
    try:
        return int(str(mid).lstrip("m").split("x")[0])
    except ValueError:
        return 0


WORD = re.compile(r"[^\W\d_]+", re.U)
ACKS = {"ok", "okay", "yes", "yep", "yeah", "go", "sure", "fine", "good", "great", "thanks", "thx", "agreed", "done",
        "do", "it", "please", "cool", "nice", "right", "alright", "ack", "y", "k"}


def _acks():
    from core import langdata
    return ACKS | {w.casefold() for w in langdata.words("words", "ack") + langdata.words("words", "yes")}


def is_ack(text, files=0):
    """A bare acknowledgement — no item: no attachment, no digit, and every word is one of the acknowledgements (ACKS and
    the languages' `words.ack`/`words.yes`) or there are no words at all (an emoji, "+"). A short word that is not one
    ("Kling", "no subtitles") is an item: better kept than lost."""
    text = str(text or "").strip()
    if files or any(c.isdigit() for c in text):
        return False
    words = [w.casefold() for w in WORD.findall(text)]
    return len(words) <= ACK_WORDS and all(w in _acks() for w in words)


def _lists(st):
    return (st.get("reqs") or {}).get("lists") or {}


def task_chain(st, name):
    """The chain of session `name`'s newest open task that has one (its root) — or None."""
    tasks = sorted((d for d in (st.get("delegations") or {}).values()
                    if d.get("session") == name and d.get("state") in OPEN and chain.task_root(d)),
                   key=lambda d: d.get("created") or 0)
    return chain.task_root(tasks[-1]) if tasks else None


def holder_of(st, name):
    """Which chain's list session `name` works by: its newest open task's, else its turn's (the last one) — if listed."""
    lists = _lists(st)
    for key in (task_chain(st, name), ((st.get("sessions") or {}).get(name or "") or {}).get("turn_root")):
        if key and lists.get(key):
            return key
    return None


def of_task(st, did):
    return chain.task_root((st.get("delegations") or {}).get(did or "") or {})


def items(st, holder):
    return list(_lists(st).get(holder or "") or [])


def _line(it, st, cut=SHOWN_CHARS, holder=""):
    from core import owner
    when = owner._local(it["ts"], (st.get("owner") or {}).get("tz") or "UTC").strftime("%d.%m %H:%M")
    text = " ".join(it["text"].split())
    if cut and len(text) > cut:
        text = text[:cut] + " " + CUT.format(holder=holder)
    files = f" (+{it['files']} files)" if it.get("files") else ""
    return f"- {it['id']} · {when}: «{text}»{files}"


def block(st, holder, its=None, head=HEAD, cut=SHOWN_CHARS):
    its = items(st, holder) if its is None else its
    if not its:
        return ""
    lines = [_line(it, st, cut, holder) for it in its[-MAX_SHOWN:]] if cut else [_line(it, st, 0) for it in its]
    if cut and len(its) > MAX_SHOWN:
        lines.insert(0, EARLIER.format(n=len(its) - MAX_SHOWN, holder=holder))
    return head.format(holder=holder) + "\n" + "\n".join(lines)


def of_task_text(st, did):
    """The lines `hub task show` adds under a task, with their line breaks: its chain's whole list, or nothing."""
    listed = block(st, of_task(st, did), cut=0)
    return "\n" + listed + "\n" if listed else ""


def show(st, ref, me):
    """`hub task reqs [dN|mN|<session>]`: the whole list of a task's chain, of a chain by the owner's message it began
    with, or of a session's current work; by default of the caller's own."""
    ref = ref or me
    holder = of_task(st, ref) if ref in st["delegations"] else ref if items(st, ref) else holder_of(st, ref or "")
    return block(st, holder or "", cut=0) or NONE.format(ref=ref, on="on" if on(st) else "off")


def _seen(st, name, key):
    return ((st.get("reqs") or {}).get("seen", {}).get(name) or {}).get(key, 0)


def _see(st, name, key, upto=None):
    its = items(st, key)
    if its or upto:
        seen = _state(st)["seen"].setdefault(name, {})
        seen[key] = max(seen.get(key, 0), _seq(upto or its[-1]["id"]))


def _prune(st, now):
    """Lists whose newest item is older than KEEP_DAYS go, and what was seen of them."""
    r = _state(st)
    keep = now - KEEP_DAYS * 86400
    for key in [k for k, v in r["lists"].items() if not v or v[-1]["ts"] < keep]:
        r["lists"].pop(key)
    for key in [k for k, a in r["acks"].items() if (a.get("ts") or 0) < keep]:
        r["acks"].pop(key)
    for name in list(r["seen"]):
        r["seen"][name] = {k: v for k, v in r["seen"][name].items() if k in r["lists"]}
        if not r["seen"][name]:
            r["seen"].pop(name)


def _put(st, key, mid, text, ts, files=0):
    """mid as an item of chain key's list (an acknowledgement is counted). Returns the item, None if not new."""
    r = _state(st)
    if is_ack(text, files):
        a = r["acks"].setdefault(key, {"n": 0})
        if a.get("last") != mid:
            a["n"], a["last"], a["ts"] = a["n"] + 1, mid, ts
        _prune(st, ts)
        return None
    lst = r["lists"].setdefault(key, [])
    if any(it["id"] == mid for it in lst):
        return None
    it = {"id": mid, "ts": ts, "text": str(text or "").strip()[:ITEM_CHARS], **({"files": files} if files else {})}
    lst.append(it)
    lst.sort(key=lambda x: _seq(x["id"]))
    lst[:] = [x for x in lst if x["ts"] >= ts - KEEP_DAYS * 86400][-MAX_ITEMS:]
    _prune(st, ts)
    return it


def _word(m):
    return m.get("answer_body") or m.get("text"), len(m.get("attachments") or [])


def record(st, name, mid, text, ts, files=0, key=None):
    """The owner's word mid reached session `name` (directly or passed on by the hub): an item of the chain it belongs
    to — the one of name's open task, else its own. Returns (chain, item) or None. The hub's own words are kept as well
    (they go on with its tasks and messages, pass_on), shown to it never."""
    if not on(st) or not name:
        return None
    key = key or task_chain(st, name) or mid
    it = _put(st, key, mid, text, ts, files)
    if it:
        _see(st, name, key, mid)   # its own prompt carries the words
    return (key, it) if it else None


def turn_words(st, name):
    """The owner's words of the turn session `name` is running now: what it began with and what was inserted into it."""
    sess = (st.get("sessions") or {}).get(name or "") or {}
    if sess.get("state") not in chain.BUSY:
        return []
    msgs = st.get("messages") or {}
    out = []
    for mid in [sess.get("turn_head"), *(sess.get("turn_also") or []), sess.get("turn_root")]:
        if (msgs.get(mid or "") or {}).get("from_owner") and mid not in out:
            out.append(mid)
    return out


def pass_on(st, sender, key, ts):
    """Session sender passes work on into chain key (a task, a message without --for) in a turn of the owner's words:
    those words are items of that chain. A turn not on his words passes none. Returns the new items."""
    if not on(st) or not key or not sender:
        return []
    msgs = st.get("messages") or {}
    new = []
    for mid in turn_words(st, sender):
        text, files = _word(msgs[mid])
        it = _put(st, key, mid, text, msgs[mid].get("created") or ts, files)
        if it:
            new.append(it)
    return new


def task_set(st, did, name, sender, src, root, ts):
    """A task did for session `name` is set (delegations.created) in chain root: with the owner's words (src) they are
    an item of it; set by a session in a turn of his words, those words are (pass_on). Returns the brief block."""
    if not on(st) or not root:
        return ""
    word = (st.get("messages") or {}).get(src or "") or {}
    if word.get("from_owner"):
        text, files = _word(word)
        _put(st, root, src, text, word.get("created") or ts, files)
    elif sender:
        pass_on(st, sender, root, ts)
    its = [it for it in items(st, root) if it["id"] != src]   # the words themselves are the task text
    if not its:
        return ""
    _see(st, name, root)
    return block(st, root, its)


def in_brief(st, did, name, sender, src, root, ts, data):
    """The data of a new task did with its chain's list added to its context (task_set), the list's start marked as the
    setter's own words end (`lead`, delegations.lead_ok); unchanged when there is no list."""
    from core import delegations
    listed = task_set(st, did, name, sender, src, root, ts)
    if not listed:
        return data
    own = data.get("context") or ""
    return {**data, "context": "\n\n".join(x for x in (own, listed) if x),
            **({"lead": len(own)} if own and not delegations.lead_ok(data.get("lead"), own) else {})}


def note(st, sess, msg):
    """The next message typed to a session carries the items of its chain's list it has not seen yet, once
    (msg["reqs"]): the chain of the message, else of its work. The hub is shown none."""
    if not on(st) or msg.get("command") or msg.get("reqs") or sess.get("kind") == "hub":
        return
    name = sess.get("name")
    key = chain.root(st, msg.get("id"))
    if not items(st, key):
        key = holder_of(st, name)
    if not key:
        return
    seen = _seen(st, name, key)
    skip = {msg.get("id"), msg.get("re")}
    new = [it for it in items(st, key) if _seq(it["id"]) > seen and it["id"] not in skip]
    if new:
        msg["reqs"] = "\n\n" + block(st, key, new, NEW_HEAD if seen else HEAD)
    _see(st, name, key)


def spread(st, key, skip=()):
    """A new item of chain key: the sessions busy now on an open task of it get it between their steps (to whom: returns
    the names; the reducer types it). One that is not in a turn gets it with its next message (note)."""
    names = []
    for d in (st.get("delegations") or {}).values():
        who = d.get("session")
        if chain.task_root(d) != key or d.get("state") != "working" or who in skip or who in names:
            continue
        if ((st.get("sessions") or {}).get(who) or {}).get("state") == "busy":
            names.append(who)
    for who in names:
        _see(st, who, key)
    return names


def _owner_req(st, ev, name, word, actions):
    """The owner's word reached session name (his message, or his message to the hub passed on with --for): an item of
    the work's list; the sessions busy on a task of that work get it between their steps."""
    if not word or not word.get("from_owner"):
        return
    got = record(st, name, word["id"], word.get("answer_body") or word.get("text"), word.get("created") or ev["ts"],
                 files=len(word.get("attachments") or []))
    if got:
        _spread(st, ev, got[0], [got[1]], name, actions)


def _spread(st, ev, key, its, skip, actions):
    """New items of chain key's list: to the sessions busy on a task of the chain, between their steps."""
    from core import forms, reducer
    if not its or actions is None:
        return
    for who in spread(st, key, skip=(skip,)):
        note_msg = reducer.new_message(st, f"m{ev['seq']}", who, block(st, key, its, NEW_HEAD), ev["ts"],
                                       origin=forms.ORIGIN_CORE)
        reducer._rush(st, note_msg, ev["ts"], actions)


def on_received(st, ev, data, msg, name, word, actions):
    """A message was received (reducer._received): the owner's word to the session joins the list of its work; a session
    passing work on without --for in a turn of the owner's words takes those words along (pass_on). Not a command, a
    copy for information or a form's action."""
    if not on(st) or msg["session"] != name or msg.get("command") or msg.get("fyi") or msg.get("action"):
        return
    _owner_req(st, ev, name, word or (msg if msg.get("from_owner") else None), actions)
    if not word and data.get("channel") == "session" and data.get("sender") not in (None, name) and msg.get("root"):
        _spread(st, ev, msg["root"], pass_on(st, data["sender"], msg["root"], ev["ts"]), name, actions)
