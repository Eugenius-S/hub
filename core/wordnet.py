"""The net under the owner's words: one put into a turn that ended without reading it is not left "delivered" in silence.

An insertion mid-turn is "delivered" once typed; a turn with its mark (insertback.read) says the session read it. A refusal
of the host and the end of the process return it to the queue at once (core/insertback.py). Here is the rest:
  - the turn ended, the process lives, no turn took the word. Claude Code starts the next turn on what its stdin held within
    seconds (the longest of 5 days of a hub's journal: 32 s), so after PAUSE of a free session, or at the end of one more
    turn, the word goes back to the queue, once, for a turn of its own (OWN: not inserted into another one). A turn may
    have read it without its mark: the host saw which lines Claude Code took, and instead of writing such a one again
    answers READ (hosts/streamjson.type again) — it is delivered;
  - TERM after the turn that lost it, whatever returned it to the queue, still no turn with it: one letter to the hub.
Not touched: what is not the owner's, what he cancelled, what a stop withdrew. tmux: its host does not see what was read, so
only the letter.

st[NET] = {from, up, words}: words created before `from`, the first start of a core with the net, are not looked at (their
turns are long over); up — the last start, after which a letter waits GRACE: the sessions are coming up; words = {id:
{since}}, since None while the turn goes on (a compaction in it). All of it is in the state, so a restart keeps the terms.
Only in the journal of a core that does so (core.started word_net)."""
from core import forms, insertback
from core.coretext import T
from core.dispatch import NEXT
from core.machines import GAVE_UP

NET = MARK = "word_net"
OWN = "own_turn"          # on the message: returned by the net; "again" until it is typed (typed)
TOLD = "unread_told"      # on the message: the hub has its letter
TIMER = "unread:"
READ = "read"             # the host's answer to a repeat: Claude Code took this line already
PAUSE = 60
TERM = 15 * 60
GRACE = 120
HEAD = 200
LETTER = T("core.msg.word_unread",
           "The owner's message {id} to session {name} has had no turn for {minutes} minutes: it came in the middle of a turn "
           "that ended without it. It begins: \"{text}\". See what the session is doing (`hub show {name}`) and make sure "
           "the owner gets an answer.")


def begun(st, ev, kind, data, actions, ctx):
    """core.started: the net is on from the first start of a core that has it."""
    if kind == "core.started":
        if data.get(MARK):
            net = st.setdefault(NET, {"from": ev["ts"], "words": {}})
            net["up"], net["tmux"] = ev["ts"], data.get("host") == "tmux"
        else:
            st.pop(NET, None)
    return NEXT


def _words(st):
    return st[NET]["words"] if NET in st else {}


def watch(st, m):
    """An insertion the session has not read is on the list (insertback.back too: it returns to the queue); its terms
    run from the end of the turn."""
    if NET in st and m and m["state"] in ("queued", "delivered") and m.get("from_owner") \
            and m["created"] >= st[NET]["from"]:
        _words(st).setdefault(m["id"], {"since": None})


def unread(st, sess, ids, kind, source, ts):
    """The turn ended or the process did (insertback.left): ids were put into it and not read. Those of a turn a
    compaction only interrupted wait for its end."""
    if NET not in st:
        return
    _clean(st)
    for mid in ids or ():
        watch(st, st["messages"].get(mid))
    if kind != "session.started" or source != "compact":
        gone = kind in ("session.exited", "session.started") and source != "clear"
        _ended(st, sess, gone, ts)


def _ended(st, sess, gone, ts):
    """gone: the process went too, or there is a new one."""
    words = _words(st)
    mine = [mid for mid in words if st["messages"][mid]["session"] == sess["name"]]
    late = [mid for mid in mine if words[mid]["since"] is not None and words[mid]["since"] + PAUSE <= ts]
    for mid in mine:
        if words[mid]["since"] is None:
            words[mid]["since"] = ts
    if gone:
        insertback.back(st, sess, mine, ts)   # what the old process had and no turn took: also after the turn's end
    else:
        for mid in late:   # a whole turn more, and it did not take the word
            _return(st, mid, ts)


def _return(st, mid, ts):
    m = st["messages"][mid]
    if _returnable(st, m) and insertback.back(st, st["sessions"][m["session"]], [mid], ts):
        m[OWN] = "again"


def _returnable(st, m):
    return m["state"] == "delivered" and bool(m.get("injected")) and not m.get(OWN) and not st[NET]["tmux"]


def started(st, ev, kind, data, actions, ctx):
    """turn.started: the words the session read."""
    if kind == "turn.started" and _words(st):
        name = _name(st, ev)
        for mid in insertback.read(data):
            if (st["messages"].get(mid) or {}).get("session") == name:
                _words(st).pop(mid, None)
    return NEXT


def _name(st, ev):
    """A renamed session's process keeps the old name until its end."""
    return ev["entity"] if ev["entity"] in st["sessions"] else st["aliases"].get(f"was:{ev['entity']}")


def stopped(st, ev, kind, data, actions, ctx):
    """turn.stopped: the end of a turn with a compaction in it. The core has the session idle since the compaction, so
    insertback.left does not come with it."""
    if kind == "turn.stopped" and _words(st):
        for mid, word in _words(st).items():
            if word["since"] is None and (st["messages"].get(mid) or {}).get("session") == _name(st, ev):
                word["since"] = ev["ts"]
    return NEXT


def typed(m):
    """The field of the type action (reducer._typed): the first repeat after the return is written although the host wrote
    this line before; the next attempts are ordinary ones."""
    if m.get(OWN) != "again":
        return {}
    m[OWN] = True
    return {"again": True}


def host_said(st, ev, kind, data, actions, ctx):
    """host.done of a repeat: Claude Code had read the line in the turn it was put into. What was to ride with the repeat
    was not written: it goes back to wait."""
    if kind == "host.done" and data.get("result") == READ and data.get("do") == "type":
        m = st["messages"].get(data.get("message") or "")
        if m and m["state"] == "typing" and m["attempt"] == data.get("attempt"):
            _was_read(st, m, ev["ts"])
    return NEXT


def _was_read(st, m, ts):
    from core import reducer
    for r in st["messages"].values():
        if r.get("with") == m["id"]:
            del r["with"]
    reducer._msg_move(m, "_delivered", ts)
    m["delivered_at"] = ts
    _words(st).pop(m["id"], None)


def _next(st, mid, word):
    """(when, what) of the nearest step for a word, None — nothing to wait for now."""
    m, since = st["messages"].get(mid), word["since"]
    if not m or since is None or not _waits(m):
        return None
    sess, steps = st["sessions"].get(m["session"]) or {}, []
    if _returnable(st, m) and sess.get("state") == "idle":
        steps.append((max(since, sess["since"]) + PAUSE, lambda st, mid, ev: _return(st, mid, ev["ts"])))
    if not m.get(TOLD) and sess.get("kind") != "hub":   # a letter to the hub would stand behind the hub's own word
        steps.append((max(since + TERM, st[NET]["up"] + GRACE), _tell))
    return min(steps, key=lambda s: s[0]) if steps else None


def _waits(m):
    """Neither cancelled nor withdrawn: on its way, or given up on after its attempts."""
    return m["state"] in ("queued", "typing", "delivered") or m["state"] == "failed" and m.get("reason") == GAVE_UP


def timers(st):
    """For reducer.pending_timers: the nearest step of each word."""
    return [(step[0], TIMER + mid, 0) for mid, word in _words(st).items() if (step := _next(st, mid, word))]


def fired(st, ev, kind, data, actions, ctx):
    """timer.fired TIMER<id>. A stale one is a fact with no consequences."""
    if kind == "timer.fired" and str(ev.get("entity")).startswith(TIMER):
        mid = ev["entity"][len(TIMER):]
        step = _next(st, mid, _words(st).get(mid) or {"since": None})
        if step and step[0] <= ev["ts"] + 1:
            step[1](st, mid, ev)
        return None
    return NEXT


def _tell(st, mid, ev):
    from core import reducer
    m = st["messages"][mid]
    m[TOLD] = True
    text = " ".join(str(m["text"]).split())
    minutes = int((ev["ts"] - _words(st)[mid]["since"]) // 60)
    reducer._notify_hub(st, ev, LETTER.format(id=mid, name=m["session"], minutes=minutes, text=forms.quote_labels(
        text[:HEAD] + ("…" if len(text) > HEAD else ""))))


def _clean(st):
    """A word that left the state, was cancelled or withdrawn is not watched any more."""
    words = _words(st)
    for mid in [mid for mid in words if not _waits(st["messages"].get(mid) or {"state": None})]:
        del words[mid]
