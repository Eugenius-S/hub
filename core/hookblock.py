"""A session hook refused the prompt (exit 2 / decision:block): what the core does with the messages of that turn
(reducer._turn_result)."""
import re


def _took(st, hook_sess):
    """The messages the refused prompt was to carry. A busy session: this prompt's, not the turn's (the model read what an
    earlier prompt of the turn carried; turn_also keeps the whole turn). Otherwise whatever is being typed: a turn
    without a mark (terminal) leaves what was typed to wait for its own turn."""
    from core import reducer
    if hook_sess["state"] == "busy":
        return [st["messages"].get(mid or "")
                for mid in (hook_sess.get("turn_marker"), *(hook_sess.get("prompt_also") or ()))]
    return [m for m in reducer._messages_of(st, hook_sess["name"]) if m["state"] == "typing"]


def _fail(st, m, hook_sess, why, ts):
    """One message the model did not read: cancelled, its eyes badge taken off (it gets no result-answer, _settle is
    silent at turns 0), the reason kept."""
    from core import reducer
    reducer._msg_move(m, "_blocked", ts)
    m.pop("delivered_at", None)
    reducer._badge(st, m["id"], None)
    if m["id"] in (hook_sess.get("eyes") or []):
        hook_sess["eyes"].remove(m["id"])
    m["reason"] = "blocked by hook"
    if why:
        m["hook"] = why[:300]


def cancel(st, ev, hook_sess, blocked):
    """A session hook deliberately refused the prompt (exit 2 / decision:block): the model did not read it, although the
    core hook (hooks run in parallel) has already recorded the marked turn; cancel the delivery and tell the sender the
    reason. No restart or retry: the same hook would refuse again. The marked turn's messages, if no Stop followed it
    (the session is mid-turn); if the core hook was too late, whatever is being typed."""
    # the reason is without the script path ("[/path/hook.sh]: ", exit 2) and without the prompt echo ("Original prompt: ...")
    why = re.sub(r"^\s*\[[^\]\n]*\]:\s*", "", re.split(r"\n\s*Original prompt:", blocked.group(1))[0]).strip()
    failed = set()
    for m in _took(st, hook_sess):
        if m and m["session"] == hook_sess["name"] and m["state"] in ("typing", "delivered"):
            _fail(st, m, hook_sess, why, ev["ts"])
            failed.add(m["id"])
    # the model did not read them: they are no part of what the turn took (_took, _terminal_note)
    left = [m for m in hook_sess.get("turn_also") or () if m not in failed]
    if failed and hook_sess.get("turn_also"):
        hook_sess["turn_also"] = left
        if not left:
            hook_sess.pop("turn_also")
