"""hub.json `fyi_when_free` (off by default): an "FYI" (`hub send --fyi`) goes to a free session by itself, as if the
owner pressed "Send now" on its "FYI" rows (reducer._fyi_now); the core's own aside notes go with it, not alone.

Without the key an "FYI" starts no turn: it waits aside and rides with the session's next message (reducer._ride), and
an important one lay for hours at a free session until the owner pressed the button. With it on, reducer._pump gives
a free session's "FYI" now: arrived while the session is free — at once; arrived mid-turn — when the turn has ended and
nothing else waits in its queue (anything queued is typed first, and the "FYI" rides with it as before).

"Free" is the session machine's idle with nothing queued or typed to it: a busy session finishes its turn first; one
asking a card (dialog), coming up or asleep (asleep, parked, retired, stopped) is not woken by it — the "FYI" waits for
its next turn, as without the key (a wake costs a process start and the prompt cache). A session whose stdin may still
hold a line it has not read (stdin_unread: a typed line given up, an insertion the ended turn did not take) gets
nothing either: its next ordinary message carries the "FYI", and a session that does not read its input is not typed
a note again and again.

The note is the "Send now" one (fyi_now: the readers — the board, delegations._service, "the result is the owner's" —
treat it alike), with its own text (the owner did not press anything) and a mark fyi_free; the turn it starts counts
as raised by the hub (forms.turn_cause: other). Once: the note is a message in the state, so while it is queued, typed
or delivered the "FYI" rows carry its id (with) and no second note is made; a replay of the journal folds the same."""
from core import forms
from core.coretext import T

KEY = "fyi_when_free"
NOTE = T("core.msg.fyi_free", "What waited for you \"for your information\" came now, while you have no turn running "
                              "(the owner's setting).")


def setting(cfg, own, want):
    """hub.json → the owner.settings the daemon writes (Hub.load_catalog): the key only if set, or set before — the
    journal of a hub without it stays as it was. Returns the value the state should hold."""
    value = cfg.get(KEY) is True
    if value or own.get(KEY):
        want[KEY] = value
    return value


def on(st):
    """Is the key on (owner.settings keeps it in the state only as set: a hub that never set it folds as before)."""
    return bool((st.get("owner") or {}).get(KEY))


def due(sess):
    """May this session get its "FYI" now: free (idle; not stopped, not being put to sleep after its turn) and its
    stdin holds no unread line."""
    return sess["state"] == "idle" and not sess.get("stopped") and sess.get("closing") in (None, "none") \
        and not sess.get("stdin_unread")


def give(st, ev, new_message):
    """Before reducer._pump on every event: each free session (due) with an "FYI" not on its way and nothing queued or
    typed to it gets the "Send now" note, queued; _pump types it in the same event and every "FYI" waiting at it rides
    with it (reducer._ride). Only someone's "FYI" starts it — a session's, the hub's, the owner's, a module's: the
    core's own aside notes ride along but start no turn by themselves, as they wake no one (reducer.fyi_wakes). A week
    of the owner's journal: 73 turns with them, 43 of them on "the core fast-forwarded your folder" alone; 24 without. A row given to a carrier that is no longer queued, typed or delivered is not on its way (_pump
    frees it). A message handed to an executor (handover) is never typed to this session, so it does not count.
    new_message is reducer.new_message (this module does not import the reducer)."""
    if not on(st):
        return
    aside, busy = set(), set()
    for m in st["messages"].values():
        if m["state"] == "aside" and not forms.is_core(m) and (st["messages"].get(m.get("with") or "") or {}).get(
                "state") not in ("queued", "typing", "delivered"):
            aside.add(m["session"])
        elif m["state"] in ("queued", "typing") and not m.get("handover"):
            busy.add(m["session"])
    for name in sorted(aside - busy):
        sess = st["sessions"].get(name)
        if sess and due(sess):
            new_message(st, f"m{ev['seq']}", name, NOTE, ev["ts"], origin=forms.ORIGIN_CORE, fyi_now=True,
                        fyi_free=True)
