"""A whole-hub restart waits for the turns that run (up to its ceiling, restart_wait_minutes) and then cuts them. On a
busy fleet it was never free: while it waited, a session that finished its turn took its next message and began a new
turn, so the ceiling passed and the restart cut turns that had begun only minutes before (replay of a real journal:
every turn cut by a waiting restart had begun after the request). Now a free session starts no new turn while a whole
restart waits: the running turns end, the restart comes, the queued message is typed after the bring-up. The owner's
words and urgent messages still go at once; the hold lasts at most HOLD_TURNS_MINUTES from the request, not with
`--now` and not while the page holds the restart (a recording may take two hours). The watcher does not call a held
message undelivered. hub.json `keep_work: false` turns it off (and the task after a compaction, tests/test_hook.py)."""
import tests  # noqa: F401 - keeps the machine's settings out
import os
import tempfile
import unittest

from core import reducer, restart, spool
from modules.watch import watch
from tests.test_watch import OWNER, journal

FROM_A = {"channel": "session", "owner": False, "sender": "a"}


class Hold(unittest.TestCase):
    def setUp(self):
        self.st, self.seq, self.later = reducer.empty(), 0, 0
        self.ev("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        for name in ("a", "b"):
            self.ev("session.requested", name, cwd="/w", session_id=f"s-{name}", **OWNER)
        for name in ("hub", "a", "b"):
            self.ev("session.started", name)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": self.seq + self.later, "type": type,
                                                   "entity": entity, "data": data})
        return why

    def msg(self, text):
        (m,) = [m for m in self.st["messages"].values() if m["text"] == text]
        return m["state"]

    def waiting_restart(self):
        self.ev("turn.started", "a", marker=None, prompt_head="long render")
        self.ev("hub.restart_requested", None, parts=[], why="new code", channel="session", owner=False, sender="hub")
        self.assertEqual(self.st["restart"]["state"], "waiting")

    def test_a_free_session_starts_no_new_turn_while_the_whole_hub_waits(self):
        self.waiting_restart()
        self.assertIsNone(self.ev("message.received", None, to="b", text="next step", **FROM_A))
        self.assertEqual(self.msg("next step"), "queued")       # was typed at once and began a turn the restart then cut
        self.assertEqual(restart.blockers(self.st), ["a: a turn is running"])
        self.ev("turn.result", "a", text="rendered")
        self.assertEqual(restart.due(self.st, self.seq), {"parts": []})   # nobody began a turn meanwhile: it goes now
        self.ev("hub.restart_started", None, parts=[])
        self.ev("core.started", None, pid=1)
        self.ev("session.started", "b")
        self.assertEqual(self.msg("next step"), "typing")       # after the bring-up, as usual

    def test_the_owners_words_and_urgent_ones_go_at_once(self):
        self.waiting_restart()
        self.ev("message.received", None, to="b", text="from the owner", **OWNER)
        self.assertEqual(self.msg("from the owner"), "typing")

    def test_the_hold_ends_after_its_period(self):
        self.waiting_restart()
        self.ev("message.received", None, to="b", text="next step", **FROM_A)
        self.assertEqual(self.msg("next step"), "queued")
        self.later = restart.HOLD_TURNS_MINUTES * 60
        self.ev("page.held", None, tab="t1", holds=[], channel="web")   # any event: the queue is looked at again
        self.assertEqual(self.msg("next step"), "typing")

    def test_now_and_the_setting_off_do_not_hold(self):
        self.ev("owner.settings", None, timezone="UTC", keep_work=False)
        self.waiting_restart()
        self.ev("message.received", None, to="b", text="next step", **FROM_A)
        self.assertEqual(self.msg("next step"), "typing")
        self.ev("owner.settings", None, timezone="UTC", keep_work=True)
        self.assertNotIn("keep_work", self.st["owner"])
        self.ev("hub.restart_requested", None, parts=[], now=True, channel="session", owner=False, sender="hub")
        self.assertFalse(restart.holds_turns(self.st, self.seq))

    def test_the_page_holding_the_restart_does_not_hold_turns(self):
        self.waiting_restart()
        self.ev("page.held", None, tab="t1", holds=["voice"], channel="web")
        self.ev("message.received", None, to="b", text="next step", **FROM_A)
        self.assertEqual(self.msg("next step"), "typing")

    def test_not_typed_into_a_process_the_restart_is_ending(self):
        # a stand on the PR's first version: the last turn ended, hubd recorded hub.restart_started and in the same
        # step typed the held line into b — its turn began in the process hub-up was stopping, was cut, and b got
        # "a hub restart cut off your turn" after the bring-up
        self.waiting_restart()
        self.ev("message.received", None, to="b", text="next step", **FROM_A)
        self.ev("turn.result", "a", text="rendered")
        self.ev("hub.restart_started", None, parts=[])
        self.assertEqual(self.msg("next step"), "queued")
        self.ev("core.started", None, pid=1)
        self.ev("session.started", "b")
        self.assertEqual(self.msg("next step"), "typing")

    def test_a_restart_that_does_not_come_up_lets_go(self):
        self.waiting_restart()
        self.ev("message.received", None, to="b", text="next step", **FROM_A)
        self.ev("turn.result", "a", text="rendered")
        self.ev("hub.restart_started", None, parts=[])
        self.later = restart.UNREAD
        self.ev("page.held", None, tab="t1", holds=[], channel="web")
        self.assertEqual(self.msg("next step"), "typing")

    def test_the_owners_words_through_the_hub_go_at_once(self):
        self.waiting_restart()
        self.ev("message.received", None, to="b", text="the owner asks to stop", channel="session", owner=False,
                sender="hub")
        self.assertEqual(self.msg("the owner asks to stop"), "typing")

    def test_a_timer_types_the_held_line_when_the_hold_ends(self):
        # nothing else may happen for ten minutes (a quiet long turn): the hold's end is a timer of its own
        self.waiting_restart()
        self.ev("message.received", None, to="b", text="next step", **FROM_A)
        end = self.st["restart"]["since"] + restart.HOLD_TURNS_MINUTES * 60
        self.assertIn((end, restart.HOLD_TIMER, 0), reducer.pending_timers(self.st, self.seq))
        self.later = end - self.seq - 1
        self.ev("timer.fired", restart.HOLD_TIMER, attempt=0, n=0)
        self.assertEqual(self.msg("next step"), "typing")
        self.assertNotIn(restart.HOLD_TIMER, [t for _, t, _ in reducer.pending_timers(self.st, self.seq)])

    def test_no_timer_without_a_held_line(self):
        self.waiting_restart()
        self.assertNotIn(restart.HOLD_TIMER, [t for _, t, _ in reducer.pending_timers(self.st, self.seq)])


class Watcher(unittest.TestCase):
    """A message held for the restart is no undelivered one; once the hold ends, the usual period counts from its end."""

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="hold-turns-")
        journal(self.state, [(1, 100, "session.requested", "hub", {"cwd": "/h", "session_id": "s-hub", "kind": "hub",
                                                                   **OWNER}),
                             (2, 100, "session.requested", "a", {"cwd": "/w", "session_id": "s-a", **OWNER}),
                             (3, 100, "session.requested", "b", {"cwd": "/w", "session_id": "s-b", **OWNER}),
                             (4, 101, "session.started", "a", {}), (5, 101, "session.started", "b", {}),
                             (6, 102, "turn.started", "a", {"marker": None, "prompt_head": "long render"}),
                             (7, 103, "hub.restart_requested", None, {"parts": [], "channel": "cli", "owner": True}),
                             (8, 104, "message.received", None, {"to": "b", "text": "next step", **FROM_A})])
        self.w = watch.Watcher(self.state, {}, ask=lambda text: {"trouble": False}, needs=None, urgent=None,
                               recap=lambda text: "")
        self.alerts(105)

    def alerts(self, now):
        self.w.step(now)
        return [ev for path, ev in spool.take(os.path.join(self.state, "spool"))
                if not os.unlink(path) and ev["data"].get("kind") == "undelivered"]

    def test_no_alarm_while_the_restart_holds_it(self):
        end = 103 + restart.HOLD_TURNS_MINUTES * 60
        self.assertEqual(self.alerts(104 + watch.UNDELIVERED + 1), [])
        self.assertEqual(self.alerts(end - 1), [])
        self.assertEqual(len(self.alerts(end + watch.UNDELIVERED + 1)), 1)   # a hold that does not let go is still reported


class Switch(unittest.TestCase):
    """hub.json `keep_work`: on by default and then nothing is added to the journal; false reaches the state."""

    def hub(self, cfg):
        from core.daemon import Hub
        h = Hub(tempfile.mkdtemp(prefix="keep-"), type("H", (), {"alive": lambda s, n: True})(),
                registry_dir=tempfile.mkdtemp())
        h.read_config = lambda: cfg
        h.load_catalog()
        return h

    def test_on_by_default_and_off_by_the_key(self):
        h = self.hub({})
        self.assertNotIn("keep_work", h.state["owner"])
        h.read_config = lambda: {"keep_work": False}
        h.load_catalog()
        self.assertIs(h.state["owner"].get("keep_work"), False)
        h.read_config = lambda: {}
        h.load_catalog()
        self.assertNotIn("keep_work", h.state["owner"])


if __name__ == "__main__":
    unittest.main()
