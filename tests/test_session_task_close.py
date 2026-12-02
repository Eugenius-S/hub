"""A task between two ordinary sessions is closed by the one that set it.

Session A sets a task for session B (`hub task new B`, for_session = A, no owner's word): B's result goes to A as
"reply to task dN" with one line on closing it (final — `hub task done dN`, interim — leave it open), and the hub is not
woken by REPLIED: on one machine over a week the hub woke 576 times on such REPLIED lines and ended 569 of those turns
with "—". The owner's task, a task whose recipient is the hub and a mini-hub executor's task go as before; if nobody
closes the open task, the "silent after an interim reply" fact goes to A, not to the hub."""
import tests  # noqa: F401 — do not see the machine's settings
import unittest

from core import delegations, forms, reducer
from tests.test_followup_once import Base, OWNER, by
from tests.test_minihub import Delegating

CLOSE = "hub task done"


class PeerBase(Base):
    agents = True   # long-lived agents; plain sessions otherwise (no "task closed, reread" note queued for them)

    def setUp(self):
        super().setUp()
        for name in ("a", "b"):
            if self.agents:
                self.agent(name)
            else:
                self.ev("session.requested", name, cwd=f"/{name}", session_id=f"s-{name}", **OWNER)
                self.ev("session.started", name, session_id=f"s-{name}")

    def woke_hub(self, since):
        """Messages to the hub after seq `since` that wake it (not an aside)."""
        return [m for m in self.to("hub") if int(m["id"][1:].split("x")[0]) > since and m["state"] != "aside"]

    def reply_to(self, who, did):
        return [m for m in self.to(who) if f"reply to task {did}" in (m.get("origin") or "")]


class Peers(PeerBase):
    def test_a_peer_result_does_not_wake_the_hub_and_a_closes_the_task(self):
        did = self.task("b", "a", "check the certificate")
        mark = self.seq
        self.turn("b", self.st["delegations"][did]["message"], "the certificate is fine until May")
        self.assertEqual(self.woke_hub(mark), [])
        (got,) = self.reply_to("a", did)
        self.assertIn("the certificate is fine until May", got["text"])
        self.assertIn(f"{CLOSE} {did}", got["text"])
        self.assertIsNone(self.ev("delegation.done", did, **by("a")))
        self.assertEqual(self.st["delegations"][did]["state"], "done")

    def test_a_continuation_carries_the_line_too_and_stays_off_the_hub(self):
        did = self.task("b", "a", "deploy the service")
        self.turn("b", self.st["delegations"][did]["message"], "deploying, waiting for the checks")
        mark = self.seq
        self.turn("b", self.send("b", "and now?", "a"), "deployed, healthy")
        self.assertEqual(self.woke_hub(mark), [])
        self.assertIn(f"{CLOSE} {did}", self.reply_to("a", did)[-1]["text"])

    def test_a_result_sent_by_hub_send_gets_the_line_alone_and_stays_off_the_hub(self):
        # the executor gave a the full result itself (`hub send a`) in the same turn: a gets the line on closing it as
        # a core message, the result is not repeated, the hub gets no REPLIED either
        did = self.task("b", "a", "check the certificate")
        mark = self.seq
        self.turn("b", self.st["delegations"][did]["message"], "the certificate is fine until May", own_to="a")
        self.assertEqual(self.woke_hub(mark), [])
        self.assertEqual(self.reply_to("a", did), [])
        (line,) = [m for m in self.to("a") if f"{CLOSE} {did}" in m["text"]]
        self.assertEqual(line["origin"], forms.ORIGIN_CORE)
        self.assertNotIn("the certificate is fine until May", line["text"])

    def test_a_dash_sends_nothing(self):
        did = self.task("b", "a", "check the certificate")
        mark = self.seq
        self.turn("b", self.st["delegations"][did]["message"], "—")
        self.assertEqual(self.woke_hub(mark), [])
        self.assertFalse([m for m in self.to("a") if int(m["id"][1:].split("x")[0]) > mark])

    def test_a_dash_after_hub_send_still_carries_the_line(self):
        # it gave a the full result itself (`hub send a`) and ended its turn on "—": the hub gets no REPLIED here, so
        # a must still get the line on closing it, or nobody closes the task
        did = self.task("b", "a", "check the certificate")
        mark = self.seq
        self.turn("b", self.st["delegations"][did]["message"], "—", own_to="a")
        self.assertEqual(self.woke_hub(mark), [])
        (line,) = [m for m in self.to("a") if f"{CLOSE} {did}" in m["text"]]
        self.assertEqual(line["origin"], forms.ORIGIN_CORE)

    def test_the_owners_task_through_a_session_still_goes_to_the_hub(self):
        self.assertIsNone(self.ev("message.received", None, to="a", text="find the cause", **OWNER))
        mid = f"m{self.seq}"
        self.ev("turn.started", "a", marker=mid, prompt_head="x")
        self.assertIsNone(self.ev("delegation.created", None, session="b", for_session="a", context="logs",
                                  **{"for": mid}, **by("a")))
        did = f"d{self.seq}"
        self.ev("turn.result", "a", text="asked b")
        self.ev("turn.stopped", "a")
        self.turn("b", self.st["delegations"][did]["message"], "the cause is the cache")
        self.assertEqual(self.notes("hub", "the cause is the cache"), 1)
        self.assertNotIn(f"{CLOSE} {did}", self.reply_to("a", did)[-1]["text"])

    def test_a_task_for_the_hub_is_as_before(self):
        did = self.task("b", "hub", "fix the feed")
        self.turn("b", self.st["delegations"][did]["message"], "the feed is fixed")
        (got,) = self.reply_to("hub", did)
        self.assertNotIn(f"{CLOSE} {did}", got["text"])
        self.assertEqual(self.notes("hub", "the feed is fixed"), 0)

    def test_a_removed_setter_leaves_the_task_to_the_hub(self):
        did = self.task("b", "a", "check the certificate")
        self.st["sessions"]["a"]["state"] = "removed"
        self.turn("b", self.st["delegations"][did]["message"], "the certificate is fine")
        self.assertEqual(self.notes("hub", "the certificate is fine"), 1)


class Silent(PeerBase):
    """An interim reply and no closing: the fact goes to whoever set the task."""
    agents = False

    def test_the_open_fact_goes_to_the_setter(self):
        did = self.task("b", "a", "deploy the service")
        self.turn("b", self.st["delegations"][did]["message"], "deploying, waiting for the checks")
        mark = self.seq
        for _ in range(2):   # the reminder to b (it answers "—": nothing to add), then the fact
            (due,) = [t for t in reducer.pending_timers(self.st) if t[1] == did]
            self.hours = (due[0] - 1000) / 3600 + 0.01
            self.ev("timer.fired", did, attempt=due[2], n=due[2])
            d = self.st["delegations"][did]
            if not d.get("open_fact"):
                self.turn("b", d["open_nudge_mid"], "—")
        self.assertTrue(self.st["delegations"][did].get("open_fact"))
        facts = [m for m in self.to("a") if m["text"].startswith(f"TIMEOUT {did}")]
        self.assertEqual(len(facts), 1)
        self.assertEqual(facts[0]["origin"], forms.ORIGIN_CORE)
        self.assertEqual(self.woke_hub(mark), [])
        # a may not wake an executor it did not raise (the core refuses): the fact offers only what a can do
        self.assertNotIn("session wake", facts[0]["text"])
        self.assertIn(f"hub task done {did}", facts[0]["text"])
        # the reminder b got does not promise that the hub closes the task
        nudge = self.st["messages"][self.st["delegations"][did]["open_nudge_mid"]]
        self.assertNotIn("hub will", nudge["text"])


class MiniHub(Delegating):
    def test_a_mini_hub_executors_result_is_as_before(self):
        self.minihub()
        did, mid = self.task()
        self.turn("notes", mid, "delegated", runs=["notes-ci"])
        self.start("notes-ci")
        mark = self.seq
        sub, _ = self.executor_done("notes-ci", "done, MR !1")
        (got,) = self.to("notes", mark)
        self.assertEqual(got["text"], "done, MR !1")
        self.assertFalse([m for m in self.to("hub", mark) if f"REPLIED {sub['id']}" in m["text"]])


if __name__ == "__main__":
    unittest.main()
