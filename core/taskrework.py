"""A rework of an executor's task (`--about`): the task is in progress again."""
from core import delegations
from core.machines import DELEGATION, step


def reopened(st, name, mid, ev, did):
    """A rework of an executor's task: in progress again, and the result of the turn on message mid answers it. Closed by
    its raiser (hub task done), it is reopened by its own `--about` (reworkable)."""
    d = st["delegations"].get(did) or {}
    if d.get("state") == "done":
        d["state"], d["since"] = step(DELEGATION, "done", "_reopened")[0], ev["ts"]
    delegations.continued(st, name, mid, ev, did)
