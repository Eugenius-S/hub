"""Goals: the owner's word to a working session is a goal with a term, held by the core (hub.json `goals`, off by default).

The owner's word reaches a session in two ways: he writes to it himself, or the hub passes his word on (`hub send
<session> --for mN`). Neither makes a task dN at the session, so nothing in the core held "the owner waits for this":
each link closed its own task and the chain went quiet. A goal is that missing object:

- it opens at the session that got the word (the lead), anchored at the owner's message mN; a new word of his to the
  same lead replaces its goal (his latest word is what he waits for);
- the lead's first turn on the word handed everything in itself (no task of the chain open, no live session of the
  chain, no background work of its own left): the goal is closed by that turn; work is left — the goal lives with the
  term the lead names (`hub goal --by`), else the fallback term (FALLBACK_MIN after the word); the core never asks for
  a term;
- delivered (closed) only by what went to the owner from a session of the chain (the lead, the sessions its turns gave
  tasks or messages to): a file (owner.file) or a notice to his channel naming a chain session (owner.notify, not the
  goal's own, not a relay of the lead's status turn). A turn result is never a delivery, owner_reply or not ("on it",
  "passed it to X" read the same as the result): a result with a file goes as a file, anything else — `hub goal done`;
- the term passed with nothing delivered: one line to the lead and one notice to the owner (Telegram too) — what was
  promised, by when, who has it now; one signal per goal, never repeated. A term that passes while the hub is off for
  longer than STALE expires quietly (no morning flood of yesterday's goals);
- `hub goal done` (the lead, the hub or the owner) closes it by hand; `hub goal list` shows the open ones.

Whether the owner read a Telegram message the bot cannot know: the goal tracks delivery only."""
from datetime import datetime

from core import forms, i18n
from core.coretext import T
from core.dispatch import NEXT
from core.zones import zone

TIMER = "goal:"            # hubd's timer per open goal (reducer.pending_timers)
FALLBACK_MIN = 90          # the term of a goal whose lead named none: minutes after the word
STALE = 3 * 3600           # a term found passed by more than this (the hub was off): expired, no signal
HOLD_ASK = 30 * 60         # the term passed while the lead's card waits for the owner: looked at again in this much
TERM_MAX = 14 * 86400      # a named term is at most this far ahead
TEXT_MAX = 300
KEEP = 200                 # closed goals kept in the state (the newest)
OPEN = ("open",)

LEAD_MISSED = T("core.goals.lead_missed",
                "The term of goal {anchor} passed ({at}: «{text}») and nothing has reached the owner along its chain. "
                "Deliver the result to the owner now, or tell the owner the new term: hub goal --by HH:MM \"<what>\".")
OWNER_MISSED = T("core.goals.owner_missed",
                 "Promised by {at}: «{text}» ({anchor}). Nothing has reached you yet; now with: {who}.")
NO_GOAL = T("core.goals.no_goal", "no open goal of {name}{anchor} (hub goal list)")
BAD_TERM = T("core.goals.bad_term", "the term is a time ahead, within 14 days (hub goal --by HH:MM | --in 90m)")


def minutes_of(value):
    """hub.json `goals`: true — on with the fallback term; {"fallback_minutes": N} — on with N; anything else — off."""
    if value is True:
        return FALLBACK_MIN
    if isinstance(value, dict) and value.get("on", True) is not False:
        n = value.get("fallback_minutes", FALLBACK_MIN)
        return int(n) if isinstance(n, int) and not isinstance(n, bool) and 10 <= n <= 24 * 60 else FALLBACK_MIN
    return None


def on(st):
    return bool((st.get("owner") or {}).get("goals"))


def of(st, anchor):
    return (st.get("goals") or {}).get(anchor)


def open_of(st, name):
    """The lead's open goal (one per lead)."""
    return next((g for g in (st.get("goals") or {}).values() if g["session"] == name and g["state"] in OPEN), None)


def open_goals(st):
    return [g for g in (st.get("goals") or {}).values() if g["state"] in OPEN]


def _at(st, ts):
    return datetime.fromtimestamp(ts, zone((st.get("owner") or {}).get("tz") or "UTC")).strftime("%H:%M")


def _close(g, state, ts, by=None, **extra):
    g.update(state=state, closed=ts, **({"closed_by": by} if by else {}), **extra)


def _prune(st):
    gs = st.get("goals") or {}
    done = [k for k, g in gs.items() if g["state"] not in OPEN]
    for k in done[:max(0, len(done) - KEEP)]:
        del gs[k]


# --- opening ---------------------------------------------------------------------------------------------------------

def _join(st, data, msg, name, sess):
    """The lead's turn on the word wrote to another session, or a message of the chain's root reached one: it is in the
    chain (the hub is never: it passes everything on, so in a chain its other work — a file, an answer — would close the
    goal)."""
    root = msg.get("root")
    sender = data.get("sender") if data.get("channel") == "session" else None
    for g in open_goals(st):
        if root and root in (g["anchor"], g["msg"]) and name not in g["chain"] and sess.get("kind") != "hub":
            g["chain"].append(name)
        if sender == g["session"] and name != sender and sess.get("kind") != "hub":
            _handed(st, g)


def _word_of(st, data, msg):
    """The owner's message that this message is, or that the hub passes on with --for: its id, else None."""
    if msg.get("from_owner"):
        return msg["id"]
    if data.get("for") and data.get("channel") == "session" and \
            ((st["sessions"].get(data.get("sender") or "") or {}).get("kind") == "hub"):
        word = st["messages"].get(str(data["for"])) or {}
        return word.get("id") if word.get("from_owner") else None
    return None


def on_message(st, ev, data, msg, name, reached):
    """A message reached session `name` (reducer._received, after it is made). The owner's own word to a working session,
    or his word the hub passed on (--for mN), opens a goal there; a message from a turn of the chain joins its session to
    the chain."""
    if not on(st) or not name or not reached:
        return
    sess = (st.get("sessions") or {}).get(name) or {}
    _join(st, data, msg, name, sess)
    if sess.get("kind") == "hub" or any(msg.get(k) for k in ("fyi", "action", "comment")) or data.get("card"):
        return
    anchor = _word_of(st, data, msg)
    if not anchor or anchor in (st.get("goals") or {}):
        return
    old = open_of(st, name)
    if old:
        _close(old, "closed", ev["ts"], by="owner", next=anchor)   # his new word is what he waits for now
    due = ev["ts"] + st["owner"]["goals"] * 60
    st.setdefault("goals", {})[anchor] = {
        "anchor": anchor, "msg": msg["id"], "session": name, "opened": ev["ts"], "due": due, "named": False,
        "text": str(data.get("text") or "")[:TEXT_MAX].strip(), "chain": [name], "state": "open"}
    _prune(st)


def on_delegation(st, d):
    """A task given from a turn of the chain (its root is the goal's word or the relay message): its session joins."""
    if not on(st):
        return
    for g in open_goals(st):
        if d.get("root") in (g["anchor"], g["msg"]) and d["session"] not in g["chain"] and \
                (st["sessions"].get(d["session"]) or {}).get("kind") != "hub":
            g["chain"].append(d["session"])
        if d.get("by") == g["session"]:
            _handed(st, g)


def _status(st, g):
    """The lead's current (or last) turn named the term or passed the work on: its result is a status."""
    seq = (st["sessions"].get(g["session"]) or {}).get("turn_seq")
    return bool(seq) and seq in (g.get("named_turn"), g.get("handed_turn"))


def _handed(st, g):
    """The lead passed work on in this turn: that turn's result is a status, not the result."""
    seq = (st["sessions"].get(g["session"]) or {}).get("turn_seq")
    if seq:
        g["handed_turn"] = seq


# --- the lead's commands ---------------------------------------------------------------------------------------------

def _term(st, ev, g, data, sender):
    """goal.set's term and text on goal g."""
    from core.tools import Rejected
    due = data.get("due")
    if isinstance(due, bool) or not isinstance(due, (int, float)) or not ev["ts"] < due <= ev["ts"] + TERM_MAX:
        raise Rejected(BAD_TERM)
    text = str(data.get("text") or "").strip()[:TEXT_MAX]
    g.update(due=due, named=True, **({"text": text} if text else {}))
    lead = st["sessions"].get(g["session"]) or {}
    if sender == g["session"]:
        g["named_turn"] = lead.get("turn_seq")   # this turn's result is the promise, not the delivery
    g.pop("held", None)


def command(st, ev, kind, data, actions=None, ctx=None):
    """The reducer's handler of goal.set and goal.done (reducer.APPLY)."""
    if kind in ("goal.set", "goal.done"):
        return _command(st, ev, kind, data)
    return NEXT


def _command(st, ev, kind, data):
    """goal.set {due, text, anchor?} — the term; goal.done {anchor?} — closed by hand. The lead (by default its one open
    goal), the hub or the owner (an anchor is needed)."""
    from core import tools
    from core.tools import Rejected
    sender = data.get("sender") if data.get("channel") == "session" else None
    boss = tools.from_owner(data) or (st["sessions"].get(sender or "") or {}).get("kind") == "hub"
    anchor = str(data.get("anchor") or "")
    g = of(st, anchor) if anchor else open_of(st, sender)
    if not g or g["state"] not in OPEN or not (boss or g["session"] == sender):
        raise Rejected(NO_GOAL.format(name=sender or "-", anchor=f" {anchor}" if anchor else ""))
    if kind == "goal.done":
        _close(g, "closed", ev["ts"], by="owner" if tools.from_owner(data) else sender)
        return
    _term(st, ev, g, data, sender)


# --- delivery --------------------------------------------------------------------------------------------------------

def _delivered(st, g, ev, how, who):
    _close(g, "delivered", ev["ts"], delivered={"seq": ev["seq"], "how": how, "session": who})


def _work_left(st, g):
    """Work of the chain still going: a task given from its turns not finished, a chain session in a turn, the lead's
    own background work."""
    from core import chain
    roots = (g["anchor"], g["msg"])
    lead = st["sessions"].get(g["session"]) or {}
    return bool(lead.get("background")) or any(
        d.get("root") in roots and d["state"] == "working" for d in st["delegations"].values()) or any(
        (st["sessions"].get(n) or {}).get("state") in chain.BUSY for n in g["chain"] if n != g["session"])


def on_result(st, sess, ev, blocked):
    """A turn result of the lead (reducer._turn_result): never a delivery. Its first turn on the word handed everything
    in itself — the goal is closed by it; work is left — it lives on with its term (named or the fallback); the core
    never asks the lead for a term."""
    if not on(st) or not sess or blocked:
        return
    name = sess["name"]
    for g in open_goals(st):
        if name != g["session"] or g.get("first") or (sess.get("turn_ts") or 0) < g["opened"] - 1:
            continue
        took = [sess.get("turn_head", sess.get("turn_marker"))] + list(sess.get("turn_also") or [])
        if g["msg"] not in took:
            continue
        g["first"] = ev["seq"]
        if not g["named"] and not _work_left(st, g):
            _close(g, "closed", ev["ts"], by="turn")   # handed in by the turn itself: nobody to remind


def on_file(st, ev, data):
    """owner.file: a file of a chain session went to the owner."""
    who = data.get("sender") if data.get("channel") == "session" else None
    if on(st) and who:
        for g in open_goals(st):
            if who in g["chain"]:
                _delivered(st, g, ev, "file", who)


def on_notify(st, ev, data):
    """owner.notify naming a chain session (a module or plugin relaying a late result to his channel); never the goals'
    own signal."""
    who = data.get("session")
    if not on(st) or not who or str(data.get("id") or "").startswith(TIMER):
        return
    for g in open_goals(st):
        if who in g["chain"] and not (who == g["session"] and _status(st, g)):
            _delivered(st, g, ev, "notify", who)   # a relay of the lead's status turn is its promise, not the result


# --- the term --------------------------------------------------------------------------------------------------------

def pending(st):
    """(deadline, goal:<anchor>, 0) of the open goals, for reducer.pending_timers."""
    if not on(st):
        return []
    return [(g.get("held") or g["due"], TIMER + g["anchor"], 0) for g in open_goals(st)]


def _holders(st, g):
    """Who has the work now: chain sessions in a turn or with an open task of the chain, else the lead."""
    from core import chain
    busy = [n for n in g["chain"] if ((st["sessions"].get(n) or {}).get("state") in chain.BUSY)
            or any(d["session"] == n and d.get("root") in (g["anchor"], g["msg"]) and d["state"] == "working"
                   for d in st["delegations"].values())]
    return busy or [g["session"]]


def fired(st, ev, actions, ctx):
    """timer.fired goal:<anchor>."""
    from core import owner
    g = of(st, str(ev.get("entity"))[len(TIMER):])
    if not g or g["state"] not in OPEN or (g.get("held") or g["due"]) > ev["ts"]:
        return
    if ev["ts"] - g["due"] > STALE:
        _close(g, "expired", ev["ts"])   # the hub was off past the term: no signal for a stale goal
        return
    lead = st["sessions"].get(g["session"]) or {}
    if lead.get("state") not in (None, "removed") and owner.open_asks(lead, ev["ts"]):
        g["held"] = ev["ts"] + HOLD_ASK   # the lead waits for his answer to its card: the term is his now
        return
    at = _at(st, g["due"])
    _close(g, "missed", ev["ts"], signaled=ev["ts"])
    if lead.get("state") not in (None, "removed"):
        ctx["new_message"](st, f"m{ev['seq']}", g["session"],
                           LEAD_MISSED.format(anchor=g["anchor"], at=at, text=g["text"]), ev["ts"], origin=forms.ORIGIN_CORE)
    lang = i18n.state_lang(st)
    # through the daemon's owner_notice (owner.notify, channel core): his channel and Telegram, the lead as "about"
    actions.append({"do": "owner_notice", "about": g["session"], "id": TIMER + g["anchor"], "source": "goals",
                    "title": "\u23f0 " + g["anchor"],
                    "text": i18n.tr(lang, "core.goals.owner_missed", at=at, text=g["text"], anchor=g["anchor"],
                                    who=", ".join(_holders(st, g)))})


# --- the list --------------------------------------------------------------------------------------------------------

def listing(st, name=None, closed=False):
    """Lines of `hub goal list`: the open goals (all with closed), of one lead if named."""
    rows = []
    for g in sorted((st.get("goals") or {}).values(), key=lambda x: x["opened"]):
        if (name and g["session"] != name) or (g["state"] not in OPEN and not closed):
            continue
        term = _at(st, g.get("held") or g["due"]) + ("" if g["named"] else "*")
        rows.append(f"{g['anchor']}  {g['state']:<9} {term:<6} {g['session']:<20} {g['text'][:90]}")
    return rows
