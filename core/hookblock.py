"""A session hook refused the prompt (exit 2 / decision:block): what the core does with the messages that prompt
carried (reducer._turn_result). The model did not read them, so they fail with the hook's reason, with no retry: the same
hook would refuse again. A batch (core/queuebatch.py) is the exception: the hook objected to one of its letters, not to
all of them, so it goes back to the queue and comes again one message a turn, and the one refused again fails."""
import re

from core import queuebatch


def _took(st, sess, messages_of):
    """A busy session: this prompt's messages, not the turn's (the model read what an earlier prompt of the turn carried;
    turn_also keeps the whole turn). Otherwise the core hook was too late: whatever is being typed (a turn without a
    mark, from the terminal, leaves what was typed to wait for its own turn)."""
    if sess["state"] == "busy":
        return [st["messages"].get(mid or "") for mid in (sess.get("turn_marker"), *(sess.get("prompt_also") or ()))]
    return [m for m in messages_of(st, sess["name"]) if m["state"] == "typing"]


def _batched(st, took):
    """Ids of the carriers and riders among took: they shared one input, so which of them the hook refused is not
    known."""
    if not queuebatch.on(st, queuebatch.AGAIN):
        return set()
    return {mid for m in took if m and m.get("batch") for mid in queuebatch.with_head(st, m["id"])}


def _undo(st, sess, m, why, ts, again, move, badge):
    """One message the model did not read: failed with the hook's reason, or (again) back to the queue."""
    move(m, ("_requeue" if m["state"] == "typing" else "_unread_back") if again else "_blocked", ts)
    m.pop("delivered_at", None)
    # the eyes badge on one taken by the turn: it will get no result-answer (_settle is silent at turns 0)
    badge(st, m["id"], None)
    if m["id"] in (sess.get("eyes") or []):
        sess["eyes"].remove(m["id"])
    if again:
        m["alone"] = True   # queuebatch.ALONE: a turn of its own, so the next refusal names the letter
        return
    m["reason"] = "blocked by hook"
    if why:
        m["hook"] = why[:300]


def cancel(st, sess, blocked, ts, messages_of, move, badge):
    """blocked: the match of reducer.HOOK_BLOCKED. Undo the delivery (the core's own hook runs beside the refusing one
    and may have recorded the marked turn) and tell the sender the reason. messages_of, move, badge: the reducer's (this
    module does not import it)."""
    # the reason is without the script path ("[/path/hook.sh]: ", exit 2) and the prompt echo ("Original prompt: ...")
    why = re.sub(r"^\s*\[[^\]\n]*\]:\s*", "", re.split(r"\n\s*Original prompt:", blocked.group(1))[0]).strip()
    took = _took(st, sess, messages_of)
    batch, refused = _batched(st, took), set()
    for m in took:
        if not m or m["session"] != sess["name"] or m["state"] not in ("typing", "delivered"):
            continue
        refused.add(m["id"])
        _undo(st, sess, m, why, ts, m["id"] in batch, move, badge)
    # the model did not read them: they are no part of what the turn took (reducer._took, _terminal_note)
    if refused and sess.get("turn_also"):
        left = [m for m in sess["turn_also"] if m not in refused]
        if left:
            sess["turn_also"] = left
        else:
            sess.pop("turn_also")
