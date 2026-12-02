"""An idle executor gives its place to a waiting request. A request waited in the queue for a quarter of an hour while
the places it needed were held by executors that had finished their turns and did nothing: one waited for its background
work, then sat idle; another waited (`hub wait`) for exactly the subtask that stood in the queue. The places came free
only when the idle parking (park_after_hours) stopped them. Now, when a request waits on a ceiling (the raiser's places
or the hub's max_live), the core parks the longest idle executor under that ceiling after a short quiet (YIELD_AFTER);
one that waits for an answer is not taken, unless it waits for this very request and there is nobody else."""
import tests  # noqa: F401 — ignore this machine's settings
import tempfile
import unittest

from core import executors, reducer
from core.daemon import Hub
from tests.test_parking import FakeHost

OWNER = {"channel": "cli", "owner": True}


def by(name):
    return {"channel": "session", "owner": False, "sender": name}


class Yield(unittest.TestCase):
    def setUp(self):
        self.st, self.seq, self.t = reducer.empty(), 0, 1000
        self.ev("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        for n in ("lead", "design"):
            self.ev("session.requested", n, cwd=f"/{n}", session_id=f"s-{n}", role="agent", about=n, **OWNER)
            self.ev("session.started", n)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.t += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": self.t, "type": type, "entity": entity,
                                                   "data": data})
        return why

    def raise_three(self):
        """lead raises a, b, c; each started and on its task."""
        for n in ("a", "b", "c"):
            self.assertIsNone(self.ev("task.run_requested", f"lead-{n}", task=f"task {n}", **by("lead")))
            run = self.st["runs"][f"lead-{n}"]
            for type, entity, data in executors.events_for(self.st, f"lead-{n}", run, cwd=f"/w/{n}", worktree=None):
                self.assertIsNone(self.ev(type, entity, **data), (type, data))
            self.ev("session.started", f"lead-{n}")
            (d,) = [d for d in self.st["delegations"].values() if d["session"] == f"lead-{n}"]
            self.ev("turn.started", f"lead-{n}", marker=d["message"], prompt_head="task")

    def ends_turn(self, name):
        self.ev("turn.result", name, text="Done, waiting for the next step")
        self.ev("turn.stopped", name)

    def hub_wait(self, name):
        """Its own `hub wait` check is ahead (a job of the schedule that wakes it)."""
        self.st.setdefault("schedule", {})[f"{name}-wait-0a1-1"] = {
            "id": f"{name}-wait-0a1-1", "state": "active", "kind": "at", "session": name, "command": "",
            "at": self.t + 4 * 3600, "until": self.t + 4 * 3600}

    def recheck(self, name):
        """A one-shot job of its own later today (`hub schedule add --at`): it does not fall asleep by itself before it
        (executors._job_ahead), and it awaits no answer."""
        self.st.setdefault("schedule", {})[f"{name}-recheck"] = {
            "id": f"{name}-recheck", "state": "active", "kind": "at", "session": name, "command": "",
            "at": self.t + 3 * 3600}

    def test_a_request_on_the_raisers_ceiling_takes_the_place_of_the_longest_idle_executor(self):
        self.raise_three()
        self.ends_turn("lead-a")             # idle first
        self.recheck("lead-a")
        self.ends_turn("lead-b")
        self.hub_wait("lead-b")              # awaits an answer: not taken while another can go
        self.assertIsNone(self.ev("task.run_requested", "lead-d", task="post it", **by("lead")))
        self.assertEqual(self.st["runs"]["lead-d"]["state"], "queued")
        now = self.t
        self.assertEqual(executors.yielders(self.st, now), [])                    # between steps: not yet
        later = now + executors.YIELD_AFTER + 1
        self.assertEqual(executors.yielders(self.st, later), ["lead-a"])
        self.assertIsNone(self.ev("session.parked", "lead-a", channel="core", why="yield"))
        self.assertEqual(executors.promotable(self.st, later), ["lead-d"])
        self.assertEqual(executors.yielders(self.st, later), [])                  # one place for one request

    def test_the_parent_waiting_for_the_queued_subtask_gives_its_place_when_nobody_else_can(self):
        self.ev("owner.settings", None, timezone="UTC", executors={"max_live": 3}, channel="core")
        self.raise_three()
        self.ends_turn("lead-a")
        # lead-a set design a task and waits for it with `hub wait`; design's turn on it asks for an executor
        self.assertIsNone(self.ev("delegation.created", None, session="design", for_session="lead-a",
                                  context="redo the card", **by("lead-a")))
        self.hub_wait("lead-a")
        (d,) = [d for d in self.st["delegations"].values() if d["session"] == "design"]
        self.ev("turn.started", "design", marker=d["message"], prompt_head="task")
        self.assertIsNone(self.ev("task.run_requested", "design-v5", task="v5 of the card", **by("design")))
        self.assertIn("ceiling", self.st["runs"]["design-v5"]["why"])
        later = self.t + executors.YIELD_AFTER + 1
        self.assertEqual(executors.yielders(self.st, later), ["lead-a"])
        self.assertIsNone(self.ev("session.parked", "lead-a", channel="core", why="yield"))
        self.assertEqual(executors.promotable(self.st, later), ["design-v5"])
        # the subtask's answer to it raises the parked parent by itself (a message wakes a parked session)
        self.ev("message.received", None, to="lead-a", text="v5 is ready", **by("design"))
        self.assertEqual(self.st["sessions"]["lead-a"]["state"], "starting")

    def test_one_waiting_for_something_else_keeps_its_place(self):
        self.ev("owner.settings", None, timezone="UTC", executors={"max_live": 3}, channel="core")
        self.raise_three()
        self.ends_turn("lead-a")
        self.hub_wait("lead-a")                                                     # not for this request
        self.ev("turn.started", "design", prompt_head="own work")
        self.assertIsNone(self.ev("task.run_requested", "design-v5", task="v5 of the card", **by("design")))
        self.assertEqual(executors.yielders(self.st, self.t + 3600), [])

    def test_one_that_handed_in_falls_asleep_by_itself_and_is_not_parked(self):
        self.raise_three()
        self.ends_turn("lead-a")                                                    # nothing ahead: it retires
        self.assertIsNone(self.ev("task.run_requested", "lead-d", task="post it", **by("lead")))
        later = self.t + executors.YIELD_AFTER + 1
        self.assertIn(("sleep", "lead-a"), executors.retiring(self.st, later))
        self.assertEqual(executors.yielders(self.st, later), [])

    def test_one_retiring_now_frees_the_place_and_nobody_else_is_parked(self):
        # lead-a handed in and falls asleep this tick; lead-b sits idle under the same ceiling: one request, one place
        self.raise_three()
        self.ends_turn("lead-a")                                                    # nothing ahead: it retires
        self.ends_turn("lead-b")
        self.recheck("lead-b")                                                      # stays awake by itself
        self.assertIsNone(self.ev("task.run_requested", "lead-d", task="post it", **by("lead")))
        later = self.t + executors.YIELD_AFTER + 1
        self.assertIn(("sleep", "lead-a"), executors.retiring(self.st, later))
        self.assertEqual(executors.yielders(self.st, later), [])
        # a second request under the same ceiling: the retiring place is taken, so lead-b gives way for it
        self.assertIsNone(self.ev("task.run_requested", "lead-e", task="post more", **by("lead")))
        self.assertEqual(executors.yielders(self.st, later), ["lead-b"])

    def test_quiet_counts_from_the_end_of_background_work(self):
        self.raise_three()
        self.ends_turn("lead-a")
        self.recheck("lead-a")
        self.assertIsNone(self.ev("task.run_requested", "lead-d", task="post it", **by("lead")))
        later = self.t + executors.YIELD_AFTER + 1
        self.st["sessions"]["lead-a"]["background_done"] = later - 10   # its background agent just finished
        self.assertEqual(executors.yielders(self.st, later), [])
        self.assertEqual(executors.yielders(self.st, later + executors.YIELD_AFTER), ["lead-a"])

    def test_one_with_an_open_card_to_the_owner_keeps_its_place(self):
        self.raise_three()
        self.ends_turn("lead-a")
        self.recheck("lead-a")
        self.st["sessions"]["lead-a"]["asks"] = [{"id": "q9", "since": self.t}]
        self.assertIsNone(self.ev("task.run_requested", "lead-d", task="post it", **by("lead")))
        self.assertEqual(executors.yielders(self.st, self.t + executors.YIELD_AFTER + 1), [])

    def test_one_with_a_hub_run_going_keeps_its_place(self):
        self.raise_three()
        self.ends_turn("lead-a")
        self.recheck("lead-a")
        self.st["hub_runs"] = {"r1": {"id": "r1", "session": "lead-a", "state": "running", "ts": self.t}}
        self.assertIsNone(self.ev("task.run_requested", "lead-d", task="post it", **by("lead")))
        self.assertEqual(executors.yielders(self.st, self.t + executors.YIELD_AFTER + 1), [])

    def test_when_all_three_work_nobody_is_parked(self):
        self.raise_three()
        self.assertIsNone(self.ev("task.run_requested", "lead-d", task="post it", **by("lead")))
        self.assertEqual(self.st["runs"]["lead-d"]["state"], "queued")
        self.assertEqual(executors.yielders(self.st, self.t + 3600), [])

    def test_a_paused_queue_parks_nobody(self):
        self.raise_three()
        self.ends_turn("lead-a")
        self.assertIsNone(self.ev("task.queue_paused", None, why="triage", **OWNER))
        self.assertIsNone(self.ev("task.run_requested", "lead-d", task="post it", **by("lead")))
        self.assertEqual(executors.yielders(self.st, self.t + 3600), [])


class Daemon(unittest.TestCase):
    """The daemon's queue pass parks the idle one before it raises: the request leaves the queue in the same tick."""
    def tick(self, hours):
        state, host, now = tempfile.mkdtemp(), FakeHost(), [1000.0]
        h = Hub(state, host, registry_dir=state, clock=lambda: now[0])
        h.execute = lambda a: host.release(a["session"]) if a["do"] == "release" else None
        h.config["park_after_hours"] = hours
        h.record("session.requested", "lead", {"cwd": "/lead", "session_id": "s-lead", "role": "agent", **OWNER})
        h.record("session.started", "lead", {})
        for n in ("a", "b", "c"):
            h.record("task.run_requested", f"lead-{n}", {"task": n, **by("lead")})
            for type, entity, data in executors.events_for(h.state, f"lead-{n}", h.state["runs"][f"lead-{n}"],
                                                           cwd=f"/w/{n}", worktree=None):
                h.record(type, entity, data)
            h.record("session.started", f"lead-{n}", {})
            host.living.add(f"lead-{n}")
            (d,) = [d for d in h.state["delegations"].values() if d["session"] == f"lead-{n}"]
            h.record("turn.started", f"lead-{n}", {"marker": d["message"], "prompt_head": "task"})
        h.record("turn.result", "lead-a", {"text": "Done"})
        h.record("turn.stopped", "lead-a", {})
        h.state["schedule"]["lead-a-recheck"] = {"id": "lead-a-recheck", "state": "active", "kind": "at",
                                                 "session": "lead-a", "command": "", "at": now[0] + 3 * 3600}
        h.record("task.run_requested", "lead-d", {"task": "post it", **by("lead")})
        now[0] += executors.YIELD_AFTER + 5
        h.stopping = False
        h.run_tasks()
        return h, host

    def test_the_queue_pass_parks_the_idle_one_and_raises_the_request(self):
        h, host = self.tick(2)
        self.assertEqual(h.state["sessions"]["lead-a"]["state"], "parked")
        self.assertEqual(host.released, ["lead-a"])
        self.assertNotEqual((h.state["runs"].get("lead-d") or {}).get("state"), "queued")

    def test_with_parking_off_nobody_is_parked(self):
        h, host = self.tick(0)
        self.assertEqual(h.state["sessions"]["lead-a"]["state"], "idle")
        self.assertEqual(h.state["runs"]["lead-d"]["state"], "queued")

    def test_a_hand_written_setting_is_read_as_a_number(self):
        # hub.json edited by hand: "2" is two hours, a word is the default; neither breaks the queue pass
        for raw in ("2", "soon"):
            with self.subTest(raw=raw):
                h, host = self.tick(raw)
                self.assertEqual(h.state["sessions"]["lead-a"]["state"], "parked")
        h, host = self.tick("0")
        self.assertEqual(h.state["sessions"]["lead-a"]["state"], "idle")


if __name__ == "__main__":
    unittest.main()
