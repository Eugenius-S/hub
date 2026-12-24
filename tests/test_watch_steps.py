"""A step that hangs is told to the hub (a live case: a command hung for an hour and a half inside a turn, the page showed
it as running, and no watchdog said a word: the session's other life hid it). The rule is without a model: a step of the
turn with no result and nothing moving in it for 10 minutes. Every kind of wait that is no hang is a case here."""
import tests  # noqa: F401 — keeps the machine's settings out
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from core import reducer, spool
from modules.watch import watch
from platforms import steptimes
from tests.test_watch import OWNER, base, journal

T0 = 10000   # later than the pause between alerts, counted from zero
PID = 4242


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="steps-")
        self.tasks = tempfile.mkdtemp(prefix="steps-out-")
        out = mock.patch.object(watch, "_tasks_base", lambda: self.tasks)
        out.start()
        self.addCleanup(out.stop)
        self.folder = os.path.join(self.tasks, "-w", "s-a", "tasks")
        os.makedirs(self.folder)
        self.cpu, self.asked, self.seq = {}, [], 5
        self.w = self.watcher()
        journal(self.dir, base()[:3] + [(4, 101, "session.started", "a", {"pid": PID}), base()[4]])

    def watcher(self):
        w = watch.Watcher(self.dir, cfg={"off": True}, recap=lambda *a, **k: "")
        w.running.cpu = self.look
        return w

    def look(self, pid, since):
        self.asked.append((pid, since))
        return self.cpu(len(self.asked)) if callable(self.cpu) else self.cpu

    def ev(self, ts, type, entity="a", **data):
        self.seq += 1
        journal(self.dir, [(self.seq, ts, type, entity, data)])

    def tool(self, ts=T0, id="t1", name="Bash", **data):
        self.ev(ts, "turn.tool", id=id, name=name, **{"input": {"command": "wait-for-it --all"}, **data})

    def watch(self, start, end, every=30):
        """Pass after pass over [start, end]; the alerts about steps sent meanwhile, as (when, data)."""
        out = []
        for now in range(int(start), int(end) + 1, every):
            self.w.step(now)
            for path, e in spool.take(os.path.join(self.dir, "spool")):
                os.remove(path)
                if e["type"] == "watch.alert" and e["data"]["kind"] == "step":
                    out.append((now, e["data"]))
                    self.ev(now, "watch.alert", e["entity"], **e["data"])
        return out

    def quiet(self, start=T0, end=T0 + 7200, **kw):
        self.assertEqual(self.watch(start, end, **kw), [])


class HungStep(Case):
    def test_one_alert_names_the_command_and_how_long(self):
        self.tool()
        (hit,) = self.watch(T0, T0 + 4 * 3600)   # once per step, though the pause between alerts is over long ago
        self.assertTrue(T0 + 600 <= hit[0] <= T0 + 660, hit[0] - T0)
        self.assertEqual(hit[1]["step"], "t1")
        self.assertIn('Bash "wait-for-it --all"', hit[1]["reason"])
        self.assertIn("11 min", hit[1]["reason"])

    def test_uneven_passes_do_not_put_it_off(self):
        self.tool()
        (hit,) = self.watch(T0, T0 + 1500, every=7)   # looks fall 63 s apart, the deciding one still comes in time
        self.assertTrue(T0 + 660 <= hit[0] <= T0 + 660 + 2 * 7, hit[0] - T0)

    def test_the_hub_gets_it_as_a_fact_of_the_core(self):
        self.tool()
        ((now, data),) = self.watch(T0, T0 + 1500)
        st, actions, why = reducer.reduce(self.w.state, {"seq": 99, "ts": now + 9999, "type": "watch.alert",
                                                         "entity": "a", "data": {**data, **OWNER}})
        self.assertIsNone(why)
        text = json.dumps(st["messages"], ensure_ascii=False, default=str)
        self.assertIn("nothing in it moves", text)
        self.assertIn("wait-for-it", text)

    def test_nobody_is_stopped(self):
        self.tool()
        with mock.patch("os.kill") as kill, mock.patch("os.killpg", create=True) as group:
            self.assertEqual(len(self.watch(T0, T0 + 1500)), 1)
        self.assertEqual((kill.call_count, group.call_count), (0, 0))

    def test_other_life_of_the_session_does_not_hide_it(self):
        self.ev(T0 - 1, "session.background", id="b1", kind="bash", title="server")
        self.tool()
        out = os.path.join(self.folder, "b1.output")
        hits = []
        for i in range(24):
            at = T0 + 60 * (i + 1)
            self.tool(at, id=f"h{i}", name="Read", parent="agent")
            self.ev(at + 1, "turn.tool_result", id=f"h{i}", parent="agent")
            self.tool(at + 2, id=f"p{i}", name="Grep")
            self.ev(at + 3, "turn.tool_result", id=f"p{i}")
            with open(out, "a") as f:
                f.write("alive\n")
            os.utime(out, (at, at))
            self.ev(at + 4, "session.said", "hub", text="x")
            hits += self.watch(at + 10, at + 50, every=20)
        self.assertEqual([h[1]["step"] for h in hits], ["t1"])

    def test_a_poll_with_sleep_is_told_too(self):
        self.tool()
        self.cpu = lambda n: {50: 0.01 * n}   # the shell wakes up and falls asleep: hundredths of a second a minute
        self.assertEqual(len(self.watch(T0, T0 + 1500)), 1)

    def test_a_command_that_stopped_moving_is_told_later(self):
        self.tool()
        self.cpu = lambda n: {50: min(n, 9) * 5.0}   # a look a minute: it works for 9 minutes
        (hit,) = self.watch(T0, T0 + 3 * 3600)
        self.assertTrue(T0 + 540 + 600 <= hit[0] <= T0 + 540 + 660, hit[0] - T0)

    def test_a_second_hung_step_waits_for_the_pause_and_is_not_lost(self):
        self.tool()
        self.tool(T0 + 5, id="t2")
        first, second = self.watch(T0, T0 + 3 * 3600)
        self.assertEqual({first[1]["step"], second[1]["step"]}, {"t1", "t2"})
        self.assertGreater(second[0] - first[0], reducer.WATCH_COOLDOWN)

    def test_a_restarted_watchdog_does_not_repeat_it(self):
        self.tool()
        self.assertEqual(len(self.watch(T0, T0 + 1500)), 1)
        self.w = self.watcher()
        self.quiet(T0 + 1530, T0 + 3 * 3600)

    def test_a_watchdog_started_in_the_middle_watches_for_ten_minutes_first(self):
        self.tool()
        self.quiet(T0, T0 + 400)
        self.w = self.watcher()
        (hit,) = self.watch(T0 + 430, T0 + 1800)
        self.assertTrue(T0 + 1030 <= hit[0] <= T0 + 1090, hit[0] - T0)

    def test_a_key_in_the_command_is_masked(self):
        key = "sk-ant-" + "api03-" + "a1B2" * 20
        self.tool(input={"command": f"curl -H 'x-api-key: {key}' host"})
        (hit,) = self.watch(T0, T0 + 1500)
        self.assertNotIn(key, json.dumps(hit[1]))


class NoHang(Case):
    def test_a_step_with_a_result(self):
        self.tool()
        self.ev(T0 + 590, "turn.tool_result", id="t1")
        self.quiet()

    def test_a_long_test_that_uses_the_processor(self):
        self.tool()
        self.cpu = lambda n: {50: 0.1, 51: n * 2.0}
        self.quiet()

    def test_a_long_test_of_short_processes(self):
        self.tool()
        self.cpu = lambda n: {50: 0.1, 1000 + n: 1.5}   # a new one at every look
        self.quiet()

    def test_output_that_grows(self):
        self.tool()
        out = os.path.join(self.folder, "x1.output")
        for i in range(20):
            at = T0 + 300 * (i + 1)
            with open(out, "a") as f:
                f.write("line\n")
            os.utime(out, (at, at))
            self.quiet(at, at + 290)

    def test_helpers_questions_and_tools_of_a_server(self):
        for i, name in enumerate(("Agent", "Task", "AskUserQuestion", "ExitPlanMode", "mcp__x__wait", "WebFetch")):
            self.tool(id=f"n{i}", name=name)
        self.tool(id="h", parent="n0")   # a helper's own step
        self.quiet()

    def test_a_permission_nobody_answered(self):
        self.tool()
        self.ev(T0 + 1, "permission.requested", request_id="r1", tool="Bash", input={"command": "x"})
        self.quiet()
        self.assertEqual(self.w.state["sessions"]["a"]["state"], "dialog")

    def test_the_time_before_the_answer_is_not_the_steps(self):
        self.tool()
        self.ev(T0 + 1, "permission.requested", request_id="r1", tool="Bash", input={"command": "x"})
        self.quiet(T0, T0 + 3000)
        self.ev(T0 + 3000, "permission.answered", request_id="r1", decision="allow", **OWNER)
        self.quiet(T0 + 3001, T0 + 3590)
        self.assertEqual(self.w.state["sessions"]["a"]["state"], "busy")
        self.assertEqual(len(self.watch(T0 + 3600, T0 + 3800)), 1)

    def test_the_machine_slept(self):
        self.tool()
        self.ev(T0 + 7000, "core.slept", None, **{"from": T0 + 60, "to": T0 + 7000, "seconds": 6940})
        self.quiet(T0 + 7010, T0 + 7010 + 590)
        self.assertEqual(len(self.watch(T0 + 7010 + 600, T0 + 7010 + 700)), 1)   # awake for 10 minutes and still

    def test_a_step_the_turn_or_the_process_left_behind(self):
        for type, data in (("turn.result", {"text": "done"}), ("session.exited", {"code": 1})):
            with self.subTest(type):
                self.setUp()
                self.tool()
                self.ev(T0 + 5, type, **data)
                self.quiet()

    def test_a_result_the_last_line_of_the_journal_holds_back(self):
        """core/hold.py gives the last line a pass later: the result is written, the watchdog has not taken it in yet."""
        self.tool()
        self.quiet(T0, T0 + 640)
        with open(os.path.join(self.dir, "journal.jsonl"), "a", encoding="utf-8") as f:   # as another process writes it
            f.write(json.dumps({"seq": 7, "ts": T0 + 660, "type": "turn.tool_result", "entity": "a", "data": {"id": "t1"}}) + "\n")
        self.quiet(T0 + 661, T0 + 661)
        self.assertEqual(self.w.hold.event["seq"], 7)

    def test_what_cannot_be_seen_is_not_called_a_hang(self):
        self.tool()
        self.cpu = None
        self.quiet()

    def test_a_gap_in_the_looks_starts_the_watch_over(self):
        self.tool()
        self.cpu = lambda n: {} if n == 1 or n > 30 else None
        self.quiet(T0, T0 + 31 * 60 + 590)
        self.assertEqual(len(self.watch(T0 + 31 * 60 + 600, T0 + 31 * 60 + 660)), 1)

    def test_short_steps_cost_no_look_and_the_others_one_a_minute(self):
        for i in range(20):
            self.tool(T0 + 60 * i, id=f"s{i}")
            self.quiet(T0 + 60 * i, T0 + 60 * i + 56, every=2)
            self.ev(T0 + 60 * i + 57, "turn.tool_result", id=f"s{i}")
        self.assertEqual(self.asked, [])
        start = T0 + 2000
        self.tool(start)
        self.quiet(start, start + 598, every=2)
        self.assertEqual(self.asked, [(PID, start)] * 9)

    def test_a_step_told_later_or_never_seen_is_not_looked_at_more_often(self):
        self.tool()
        self.tool(T0, id="t2")   # held by the pause after the first alert
        self.assertEqual(len(self.watch(T0, T0 + 1790, every=2)), 1)
        self.assertLessEqual(len(self.asked), 11 + 29)
        self.setUp()
        self.tool()
        self.cpu = None
        self.quiet(T0, T0 + 1790, every=2)
        self.assertEqual(len(self.asked), 29)


class ProcessTimes(unittest.TestCase):
    """The table of the processes as the system gives it (platforms/steptimes.py)."""

    @unittest.skipIf(sys.platform == "win32", "the table of POSIX systems")
    def test_only_what_the_step_started_counts(self):
        now = time.time()
        table = {1: (0, 9e6, 5.0), 10: (1, 5000, 90.0),          # the session
                 11: (10, 4900, 40.0), 12: (11, 20, 3.0),         # an older server of its and a new child of that one
                 20: (10, 700, 0.5), 21: (20, 30, 1.5), 99: (1, 10, 7.0)}
        read = "_linux" if os.path.isdir("/proc/self") else "_ps"
        with mock.patch.object(steptimes, read, lambda: table):
            self.assertEqual(steptimes.of(10, now - 700), {20: 0.5, 21: 1.5})
            self.assertEqual(steptimes.of(10, now - 10), {})
            self.assertIsNone(steptimes.of(77, now))              # no such process: not seen, not "no movement"
        with mock.patch.object(steptimes, read, side_effect=OSError):
            self.assertIsNone(steptimes.of(10, now))

    def test_times_of_ps(self):
        self.assertEqual([steptimes._seconds(x) for x in ("0:00.01", "05:07", "1:02:03", "01-02:36:18")],
                         [0.01, 307, 3723, 95778])

    def test_a_live_child_is_seen_with_its_time(self):
        since = time.time()
        child = subprocess.Popen([sys.executable, "-c", "x = sum(i * i for i in range(3000000)); print(1, flush=True); input()"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            child.stdout.readline()   # it has worked and now waits
            seen = steptimes.of(os.getpid(), since)
            if sys.platform == "win32":   # the caller's own tree is never given there (_tree_of): ask about the child
                self.assertIsNotNone(steptimes.of(child.pid, since))
            else:
                self.assertGreater(seen[child.pid], 0)
        finally:
            child.communicate(b"\n")
        self.assertNotIn(child.pid, steptimes.of(os.getpid(), since) or {})


if __name__ == "__main__":
    unittest.main()
