"""The feed rows of a file sent to the owner (`hub send-file`, the event owner.file): whose feed shows it and with what
mark. A screenshot is visible on the page and to plugins, not only in Telegram (owner decision 2026-10-06).

- From a session — into its own feed, by its name, not by state: after a journal rotation the tail lands on a snapshot
  taken before the tail, in which a session born later does not exist (10-22: the file went to the hub's feed, the owner
  saw nothing). From outside a session — into the hub's feed.
- A mini-hub's executor (the bus, core/minihub) — into the mini-hub's feed only: the owner talks only to it (10-22).
- Any other executor — its own feed and the feeds of the sessions that raised it, up to the first one that is not an
  executor, while they are there (17.12: the hub raised an executor, it sent a PDF, and the owner talking to the hub
  saw nothing). Its own chat stays: off the bus the owner's words reach it directly.
- A schedule job's file (20.11: a sleeping session's job — no turn, no mark, the file lay in a feed nobody opens) is the
  owner's news like `hub notify` from a job: the hub's feed has it too.

A row in another session's feed carries `by` — the page writes "<by> sent you"."""
import re

from core import minihub


def raisers(st, name):
    """Whose feeds also get the file of executor `name` off the bus: the session that raised it, while it is there, and
    up the chain while that one is an executor too (an executor's subtask: the owner talks to the session at its top).
    A direction raised by `hub task run` (with a backlog) is not an executor (minihub.runner)."""
    out, sess = [], st["sessions"].get(name) or {}
    while minihub.runner(sess) and len(out) < 8:
        up = st["sessions"].get(sess.get("raised_by") or "") or {}
        if not up or up["state"] in minihub.GONE or up["name"] in out or up["name"] == name:
            break
        out.append(up["name"])
        sess = up
    return out


def rows(st, data, base, hub, image, video):
    """[(feed, row)] of one owner.file; hub — the hub session's name, image/video — the page's patterns of a path."""
    path = str(data.get("path") or "")
    own = data.get("channel") == "session" and data.get("sender")
    sent = data["sender"] if own or data.get("sender") in st["sessions"] else hub
    who = minihub.hub_of(st, st["sessions"].get(sent)) or sent
    row = {**base, "kind": "file", "path": path, "caption": data.get("caption"),
           # a copy in attachments (hub send-file) — under the name the session gave it
           "name": re.split(r"[/\\]", str(data.get("source") or path))[-1],
           "image": bool(image.search(path)), "video": bool(video.search(path)),
           **({"source": str(data["source"])} if data.get("source") else {})}
    items = [(who, {**row, **({"by": sent} if sent != who else {})})]
    also = raisers(st, sent) if who == sent else []
    if data.get("schedule_job") and own:
        also.append(hub)
    for feed in dict.fromkeys(also):
        if feed and feed != who:
            items.append((feed, {**row, "by": sent}))
    return items
