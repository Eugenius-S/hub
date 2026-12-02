"""A turn result while the session's own background still runs is interim (journal 02.12).

An executor started a background wait for a neighbour's files and ended its turn with "layout ready, waiting for the
files". The core took that line for the reply: the task went REPLIED, the mini-hub that raised it was woken with "reply
to the task", its quiet "—" then closed its own task (no executor was left working), and both had to be woken by hand
when the wait finished. Claude Code wakes the session itself when its background ends, and that turn has the result.

Now: while the session's background is open, the first result of its task is interim (in the task's record, no reply,
nobody is woken). The result of the turn after the background ended is the reply. A background that never ends (a
stand, a server left for a reviewer) releases the held result as the reply after BG_HOLD; an explicit done closes the
task as before. A result with no background replies at once, as always."""
import tests  # noqa: F401 — do not see the machine's settings
import unittest

from core import delegations
from tests.test_minihub import Delegating

WAIT = {"id": "bw1", "kind": "bash", "title": "wait for the five photos"}


class Held(Delegating):
    def setUp(self):
        super().setUp()
        self.minihub()
        self.did, mid = self.task()                       # docs set notes a task
        self.turn("notes", mid, "handed it to notes-ci", runs=["notes-ci"])
        self.start("notes-ci")
        (self.sub,) = [d for d in self.st["delegations"].values() if d["session"] == "notes-ci"]

    def executor_waits(self, text="layout ready, waiting for the photos"):
        self.ev("turn.started", "notes-ci", marker=self.sub["message"])
        self.ev("session.background", "notes-ci", **WAIT)
        self.ev("turn.result", "notes-ci", text=text)
        res = self.seq
        self.ev("turn.stopped", "notes-ci")
        return res

    def background_ends(self, text="five photos in, upscaled: /x/out"):
        self.ev("session.background", "notes-ci", tasks=[])
        self.ev("turn.started", "notes-ci", marker=None, notice={"ended": ["bw1"]})
        self.ev("turn.result", "notes-ci", text=text)
        res = self.seq
        self.ev("turn.stopped", "notes-ci")
        return res

    def test_a_result_with_background_open_is_interim(self):
        since = self.seq
        res = self.executor_waits()
        sub = self.st["delegations"][self.sub["id"]]
        self.assertEqual(sub["state"], "working")
        self.assertIsNone(sub.get("replied_seq"))
        self.assertEqual(sub["passed_seq"], res)          # interim: not in "Done", not in Telegram
        self.assertEqual(self.to("notes", since), [])     # the mini-hub is not woken with a "reply"
        # the mini-hub's own task stays in work: its executor still works on it
        self.assertEqual(self.st["delegations"][self.did]["state"], "working")

    def test_the_turn_after_the_background_ends_is_the_reply(self):
        self.executor_waits()
        since = self.seq
        res = self.background_ends()
        sub = self.st["delegations"][self.sub["id"]]
        self.assertEqual((sub["state"], sub["replied_seq"], sub["reply"]), ("replied", res, "five photos in, upscaled: /x/out"))
        self.assertNotIn("bg_held", sub)
        self.assertEqual(len(self.to("notes", since)), 1)   # one "reply to the task" to the mini-hub

    def test_the_lead_does_not_close_its_task_on_a_dash_meanwhile(self):
        # the journal's second step: the lead's turn ends with "—" while its executor waits for its background (the
        # old core woke it with "reply to the task"; with no such message, any turn of the lead)
        since = self.seq
        self.executor_waits()
        woke = self.to("notes", since)
        self.ev("turn.started", "notes", marker=woke[0]["id"] if woke else None)
        self.ev("turn.result", "notes", text="—")
        self.ev("turn.stopped", "notes")
        self.assertEqual(self.st["delegations"][self.did]["state"], "working")

    def test_still_open_after_the_wake_turn_stays_interim(self):
        self.executor_waits()
        self.ev("turn.started", "notes-ci", marker=None)   # a monitor line, the wait goes on
        self.ev("turn.result", "notes-ci", text="two of five so far")
        self.ev("turn.stopped", "notes-ci")
        self.assertEqual(self.st["delegations"][self.sub["id"]]["state"], "working")
        res = self.background_ends()
        self.assertEqual(self.st["delegations"][self.sub["id"]]["replied_seq"], res)

    def test_a_background_that_never_ends_releases_the_held_result(self):
        # a stand left up for a reviewer: the hand-in reaches the assigner after BG_HOLD, not never
        res = self.executor_waits("stand on :8801 is up, done: /x/report.md")
        held = self.st["delegations"][self.sub["id"]]["bg_held"]
        self.assertEqual(held["seq"], res)
        due = [at for at, did, _ in delegations.pending(self.st) if did == self.sub["id"]]
        self.assertIn(held["ts"] + delegations.BG_HOLD, due)
        since = self.seq
        self.ev("timer.fired", self.sub["id"], ts=held["ts"] + delegations.BG_HOLD, src="core", channel="core")
        sub = self.st["delegations"][self.sub["id"]]
        self.assertEqual((sub["state"], sub["replied_seq"], sub["reply"]),
                         ("replied", res, "stand on :8801 is up, done: /x/report.md"))
        self.assertEqual(len(self.to("notes", since)), 1)

    def test_an_explicit_done_closes_it(self):
        self.executor_waits()
        self.ev("delegation.done", self.sub["id"], channel="session", owner=False, sender="notes")
        self.assertEqual(self.st["delegations"][self.sub["id"]]["state"], "done")
        self.assertFalse([d for d, at in [(x[1], x[0]) for x in delegations.pending(self.st)] if d == self.sub["id"]])


class NoBackground(Delegating):
    def test_an_ordinary_result_replies_at_once(self):
        self.minihub()
        did, mid = self.task()
        self.turn("notes", mid, "handed it to notes-ci", runs=["notes-ci"])
        self.start("notes-ci")
        since = self.seq
        sub, _ = self.executor_done("notes-ci", "done, MR !1")
        sub = self.st["delegations"][sub["id"]]
        self.assertEqual((sub["state"], sub["reply"]), ("replied", "done, MR !1"))
        self.assertNotIn("bg_held", sub)
        self.assertEqual(len(self.to("notes", since)), 1)

    def test_background_of_an_earlier_turn_ended_before_the_result(self):
        self.minihub()
        did, mid = self.task()
        self.ev("turn.started", "notes", marker=mid)
        self.ev("session.background", "notes", **WAIT)
        self.ev("session.background", "notes", id="bw1", done=True)   # ended mid-turn
        self.ev("turn.result", "notes", text="photos upscaled")
        self.ev("turn.stopped", "notes")
        self.assertEqual(self.st["delegations"][did]["state"], "replied")


if __name__ == "__main__":
    unittest.main()
