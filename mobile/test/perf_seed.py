#!/usr/bin/env python3
"""The journal of a busy invented hub for the phone app's page measurements (spec d3121706 §16-6): the hub and 20
sessions, one of them (`long`) with a feed of 500 turns — the owner's message, the session's words with a list or a code
block now and then, two tools with their results, the turn's result. Written into a state folder of a stand; nothing of
a live hub.

    python3 mobile/test/perf_seed.py <state dir> [--turns 500] [--sessions 20]"""
import argparse
import os
import sys

CORE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, CORE)

WORDS = ("tile cache shard route index replica bucket worker queue schema render layout bundle token budget probe "
         "metric deploy rollback window buffer stream batch").split()


def text(i, n):
    w = [WORDS[(i * 7 + k * 3) % len(WORDS)] for k in range(n)]
    return " ".join(w).capitalize() + "."


def seed(state, turns=500, sessions=20):
    from core import journal
    os.makedirs(state, exist_ok=True)
    j = journal.Journal(os.path.join(state, "journal.jsonl"))

    def ev(t, e=None, **d):
        return j.append(t, e, d)

    ev("owner.settings", None, timezone="UTC", parallel=3, channel="core")
    ev("session.requested", "hub", session_id="s-hub", cwd="/home/x/hub", kind="hub", channel="core")
    ev("session.started", "hub", session_id="s-hub")
    names = ["long"] + [f"maps-{i:02d}" for i in range(1, sessions)]
    for n in names:
        ev("session.requested", n, session_id=f"s-{n}", cwd=f"/home/x/{n}", role="agent", about=f"Work on {n}",
           channel="core", owner=True)
        ev("session.started", n, session_id=f"s-{n}")
        ev("session.info", n, model="claude-opus-5-5", effort="high", mode="bypassPermissions")
    for n in names[1:]:   # a few turns each: a list with something in every row
        for i in range(3):
            m = ev("message.received", None, to=n, channel="web", owner=True, text=text(i, 12))["seq"]
            ev("turn.started", n, marker=f"m{m}", prompt_head=text(i, 5))
            ev("session.said", n, text=text(i + 1, 30))
            ev("turn.result", n, context=12000, text=text(i + 2, 20))
        ev("session.gist", n, text=text(3, 6))
    for i in range(turns):
        m = ev("message.received", None, to="long", channel="web", owner=True, text=text(i, 15))["seq"]
        ev("turn.started", "long", marker=f"m{m}", prompt_head=text(i, 5))
        body = text(i, 40)
        if i % 5 == 0:
            body += "\n\n" + "\n".join(f"- **{WORDS[(i + k) % len(WORDS)]}** — {text(i + k, 8)}" for k in range(5))
        if i % 10 == 0:
            body += "\n\n```python\n" + "\n".join(f"def step_{k}(x):\n    return x * {k} + {i}" for k in range(6)) + "\n```"
        ev("session.said", "long", text=body)
        for k in range(2):
            ev("turn.tool", "long", id=f"t{i}-{k}", name="Bash", input={"command": f"make check-{WORDS[(i + k) % len(WORDS)]} N={i}"})
            ev("turn.tool_result", "long", id=f"t{i}-{k}", text=text(i + k, 25), error=False)
        ev("turn.result", "long", context=30000 + i * 10, text=text(i + 3, 35))
    ev("session.gist", "long", text="A long feed for the measurements")


def add(state, name):
    """one more session in a running stand's journal: what the page must show once its stream is live again. The
    e2e stands run no hubd (the page's server and Files only read the journal): this is its only writer"""
    from core import journal
    j = journal.Journal(os.path.join(state, "journal.jsonl"))
    j.append("session.requested", name, {"session_id": f"s-{name}", "cwd": f"/home/x/{name}", "role": "agent",
                                         "about": f"Work on {name}", "channel": "core", "owner": True})
    j.append("session.started", name, {"session_id": f"s-{name}"})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("state")
    ap.add_argument("--turns", type=int, default=500)
    ap.add_argument("--sessions", type=int, default=20)
    ap.add_argument("--add", help="only append this session to the journal")
    a = ap.parse_args()
    add(a.state, a.add) if a.add else seed(a.state, a.turns, a.sessions)
