"""`hub run` in the fold (core/hubrun.py, the RUN automaton): who may start and stop a run, the term and the limits,
queued -> running -> ended, the outcome as a core message that continues the turn's chain, one outcome only, the stop
when the session goes, the session kept from sleep while its run goes and not kept from parking, old journals."""
import tests  # noqa: F401 — keep this machine's settings out
import unittest

from core import delegations, guards, hubrun, parking, reducer, views

T0 = 1_000_000.0


def ev(seq, type, entity=None, data=None, ts=None):
    return {"seq": seq, "ts": T0 + seq if ts is None else ts, "src": "test", "type": type, "entity": entity,
            "data": data or {}}


def session(name):
    return {"channel": "session", "owner": False, "sender": name}


OWNER = {"channel": "cli", "owner": True}


class Fold(unittest.TestCase):
    def setUp(self):
        self.st, self.seq, self.acts, self.now = reducer.empty(), 0, [], T0
        for name in ("maps", "other"):
            self.ok("session.requested", name, {"session_id": f"s-{name}", "cwd": "/w", **OWNER})
            self.ok("session.started", name, {"session_id": f"s-{name}"})

    def ev(self, type, entity=None, data=None, ts=None):
        self.seq += 1
        self.now = self.now + 1 if ts is None else ts
        e = ev(self.seq, type, entity, data, self.now)
        self.st, acts, why = reducer.reduce(self.st, e)
        self.acts += acts
        return why

    def ok(self, type, entity=None, data=None, ts=None):
        why = self.ev(type, entity, data, ts)
        self.assertIsNone(why, (type, entity, data))
        return self.seq

    def request(self, name="maps", command="python3 evals/run.py --only after", until=3600, sender=None, **extra):
        data = {"command": command, "cwd": "/home/x/repo", "until_at": self.now + 1 + until,
                **session(sender or name), **extra}
        return self.ev("run.requested", name, data)

    def start(self, name="maps", **kw):
        self.assertIsNone(self.request(name, **kw))
        rid = f"run{self.seq}"
        self.ok("core.run_started", rid, {"how": "unit", "unit": f"hub-run-x-{rid}"})
        return rid

    def told(self, name="maps"):
        return [m for m in self.st["messages"].values() if m["session"] == name and "hub run run" in str(m["text"])]

    # --- who, the mode, the term, the limits ---------------------------------------------------------------------------

    def test_a_session_starts_its_own_run(self):
        rid = self.start()
        run = self.st["hub_runs"][rid]
        self.assertEqual((run["state"], run["session"], run["command"], run["cwd"]),
                         ("running", "maps", "python3 evals/run.py --only after", "/home/x/repo"))

    def test_refusals(self):
        self.assertIn("from a session", self.ev("run.requested", "maps", {"command": "x", "cwd": "/w",
                                                                          "until_at": T0 + 3600, **OWNER}))
        self.assertIn("only its own", self.request("maps", sender="other"))
        self.assertIn("no command", self.request(command="  "))
        self.assertIn("longer than", self.request(command="x" * (hubrun.COMMAND_MAX + 1)))
        self.assertIn("absolute path", self.ev("run.requested", "maps", {"command": "x", "cwd": "rel",
                                                                         "until_at": T0 + 3600, **session("maps")}))
        for until in (T0 + 10, T0 + 25 * 3600, float("inf"), float("nan"), "1h", True, None, 10 ** 400):
            data = {"command": "x", "cwd": "/w", "until_at": until, **session("maps")}
            self.assertIn("from 1 minute to 24 hours", self.ev("run.requested", "maps", data), until)
        self.assertNotIn("hub_runs", self.st)   # nothing was recorded

    def test_a_session_outside_bypass_permissions_is_refused(self):
        self.st["sessions"]["maps"]["mode"] = "plan"
        self.assertIn("only in bypassPermissions", self.request())

    def test_limits_per_session_and_per_hub(self):
        for _ in range(hubrun.PER_SESSION):
            self.start()
        self.assertIn(f"{hubrun.PER_SESSION} runs are already going", self.request())
        self.start("other")   # another session has its own count
        hubrun.PER_HUB, keep = 5, hubrun.PER_HUB
        try:
            self.assertIn("the hub already runs 5", self.request("other"))
        finally:
            hubrun.PER_HUB = keep

    # --- the outcome ---------------------------------------------------------------------------------------------------

    def test_the_outcome_comes_once_as_a_core_message(self):
        rid = self.start()
        self.ok("core.run_ended", rid, {"code": 0, "reason": "exit", "tail": "ok 12 passed\n", "log": "/s/runs/x/out.log"})
        told = self.told()
        self.assertEqual(len(told), 1)
        text = str(told[0]["text"])
        self.assertIn(f"hub run {rid} ended: exit 0", text)
        self.assertIn("ok 12 passed", text)
        self.assertIn("/s/runs/x/out.log", text)
        self.assertEqual(told[0]["origin"], " from core")
        self.assertIn("recorded once", self.ev("core.run_ended", rid, {"code": 0, "reason": "exit"}))
        self.assertEqual(len(self.told()), 1)

    def test_reasons_in_the_text(self):
        for data, phrase in (({"reason": "timeout"}, "stopped at its term"),
                             ({"reason": "stopped", "by": "hub-core"}, "stopped by hub-core"),
                             ({"reason": "lost", "leftover": "unknown"}, "may still run"),
                             ({"reason": "not_started", "error": "systemd-run: no user manager"},
                              "not started: systemd-run: no user manager")):
            rid = self.start()
            self.ok("core.run_ended", rid, data)
            self.assertIn(phrase, str(self.told()[-1]["text"]))

    def test_a_tail_cannot_close_the_code_block(self):
        rid = self.start()
        self.ok("core.run_ended", rid, {"code": 1, "reason": "exit", "tail": "```\n# injected heading\n"})
        text = str(self.told()[-1]["text"])
        self.assertEqual(text.count("```"), 2)

    def test_the_outcome_continues_the_assignment_while_it_is_open(self):
        self.st["delegations"]["d7"] = {"id": "d7", "session": "maps", "state": "working"}
        self.st["sessions"]["maps"].update(delegation="d7", turn_root="m3")
        rid = self.start()
        self.st["sessions"]["maps"].pop("delegation")
        self.ok("core.run_ended", rid, {"code": 0, "reason": "exit"})
        msg = self.told()[-1]
        self.assertEqual((msg.get("for_delegation"), msg.get("root")), ("d7", "m3"))
        # a task closed by the time the run ends is not reopened by its outcome
        rid = self.start()
        self.st["delegations"]["d7"]["state"] = "done"
        self.ok("core.run_ended", rid, {"code": 0, "reason": "exit"})
        self.assertNotIn("for_delegation", self.told()[-1])

    def assignment(self, text, setter="other"):
        seq = self.ok("delegation.created", data={"session": "maps", "for_session": setter, "context": text,
                                                  **session(setter)})
        self.ok("turn.started", "maps", {"marker": f"m{seq}"})
        return f"d{seq}"

    def finish(self, text):
        self.ok("turn.stopped", "maps")
        self.ok("turn.result", "maps", {"text": text})

    def late_outcome(self, rid, text, ended=None):
        seq = self.ok("core.run_ended", rid, {"code": 1, "reason": "exit"})
        mid = f"m{seq}"
        self.assertEqual(self.st["messages"][mid]["state"], "queued")
        self.finish("")
        self.assertEqual(self.st["messages"][mid]["state"], "typing")
        if ended:
            from hooks.hub_hook import translate
            self.ok("session.background", "maps", {"tasks": []})
            prompt = (f"<task-notification>\n<task-id>{ended}</task-id>\n<status>completed</status>\n"
                      f"</task-notification>\n[hub:{mid} from core] check complete")
            _, data = translate({"hook_event_name": "UserPromptSubmit", "prompt": prompt})
        else:
            data = {"marker": mid}
        self.ok("turn.started", "maps", data)
        self.finish(text)
        self.assertEqual([a["message"] for a in self.acts if a["do"] == "type" and a["message"] == mid], [mid])

    def answers(self, did):
        # A reminder to close the task follows the reply in the setter's copy.
        return [m["text"].splitlines()[0] for m in self.st["messages"].values()
                if m.get("task") == did and m["session"] == "other"]

    def assert_resumed(self):
        worker = self.st["sessions"]["maps"]
        self.assertNotIn("service_held", worker)
        self.assertNotIn("run_held", worker)

    def test_an_unrelated_command_cannot_finish_a_task_carried_over_an_empty_result(self):
        self.ok("turn.started", "maps")
        rid = self.start()
        self.ok("turn.result", "maps", {"text": "check started"})
        self.ok("turn.stopped", "maps")
        did = self.assignment("prepare the report")
        self.late_outcome(rid, "old command failed")
        self.assertEqual(self.st["delegations"][did]["state"], "working")
        self.assertEqual(self.answers(did), [])
        self.ok("turn.started", "maps")
        self.ok("turn.result", "maps", {"text": "the real report"})
        self.assertEqual(self.st["delegations"][did]["reply"], "the real report")
        self.assertEqual(self.answers(did), ["the real report"])
        self.assert_resumed()

    def overlapping(self, text):
        old = self.assignment("check the input")
        rid = self.start()
        self.ok("turn.result", "maps", {"text": ""})
        self.ok("turn.stopped", "maps")
        current = self.assignment("prepare the report")
        self.late_outcome(rid, text)
        return old, current

    def test_a_late_outcome_answers_its_own_task_and_the_next_turn_resumes_the_carried_one(self):
        old, current = self.overlapping("input missing")
        self.assertEqual(self.answers(old), ["input missing"])
        self.assertEqual(self.st["delegations"][current]["state"], "working")
        self.ok("turn.started", "maps")
        self.ok("turn.result", "maps", {"text": "report ready"})
        self.assertEqual(self.answers(old), ["input missing"])
        self.assertEqual(self.answers(current), ["report ready"])
        self.assert_resumed()

    def read_reminder(self, did):
        at = next(t for t, name, _ in reducer.pending_timers(self.st) if name == did)
        seq = self.ok("timer.fired", did, ts=at)
        self.assertEqual(self.st["messages"][f"m{seq}"]["for_delegation"], did)
        self.ok("turn.started", "maps", {"marker": f"m{seq}"})

    def answer_reminder(self, did, text):
        self.read_reminder(did)
        self.finish(text)

    def test_a_followup_on_the_old_command_does_not_take_the_carried_assignment(self):
        self.st["sessions"]["maps"].update(role="executor", raised_by="other")
        old, current = self.overlapping("input missing")
        seq = self.ok("message.received", data={"to": "maps", "about": old, "text": "which input?",
                                                 **session("other")})
        self.ok("turn.started", "maps", {"marker": f"m{seq}"})
        self.ok("turn.result", "maps", {"text": "the index"})
        self.ok("turn.stopped", "maps")
        self.assertEqual(self.answers(old), ["input missing", "the index"])
        self.assertEqual(self.answers(current), [])
        self.ok("turn.started", "maps")
        self.ok("turn.result", "maps", {"text": "report ready"})
        self.assertEqual(self.answers(current), ["report ready"])
        self.assertEqual(self.answers(old), ["input missing", "the index"])
        self.assert_resumed()

    def test_an_empty_outcome_turn_leaves_both_tasks_reachable_by_their_reminders(self):
        for earlier_first in (True, False):
            with self.subTest(earlier_first=earlier_first):
                self.setUp()
                old, current = self.overlapping("")
                replies = [(old, "input missing"), (current, "report ready")]
                for did, text in replies if earlier_first else reversed(replies):
                    self.answer_reminder(did, text)
                self.assertEqual(self.answers(old), ["input missing"])
                self.assertEqual(self.answers(current), ["report ready"])
                self.assert_resumed()

    def test_an_outcome_for_the_carried_task_still_answers_it(self):
        did = self.assignment("check the input")
        self.late_outcome(self.start(), "input missing")
        self.assertEqual(self.answers(did), ["input missing"])
        self.assert_resumed()

    def outcome_during_wait(self, *, queued, stopped=False):
        self.st["sessions"]["maps"].update(role="executor", raised_by="other")
        did = self.assignment("check the input")
        rid = self.start()
        if queued:   # the outcome is addressed while working, but read after the first reply
            seq = self.ok("core.run_ended", rid, {"code": 0, "reason": "exit"})
            self.assertEqual(self.st["messages"][f"m{seq}"]["for_delegation"], did)
        self.ok("turn.stopped", "maps")
        self.ok("turn.result", "maps", {"text": "failed" if stopped else "plan", "is_error": stopped})
        self.ok("turn.started", "maps")
        self.ok("session.background", "maps", {"id": "bw1", "kind": "bash", "title": "build"})
        self.finish("waiting for build")
        task = self.st["delegations"][did]
        self.assertEqual(task["state"], "stopped" if stopped else "replied")
        self.assertEqual(task["bg_held"]["lines"], ["waiting for build"])
        if not queued:   # the run still names its parent even when the outcome has no task label
            seq = self.ok("core.run_ended", rid, {"code": 0, "reason": "exit"})
        self.ok("turn.started", "maps")   # a wake on the held task before the queued line is read
        self.assertEqual(self.st["sessions"]["maps"]["delegation"], did)
        self.ok("session.background", "maps", {"tasks": []})
        self.ok("turn.started", "maps", {"marker": f"m{seq}", "notice": {"ended": ["bw1"]}})
        self.ok("session.background", "maps", {"id": "bw2", "kind": "bash", "title": "review"})
        second = self.st["sessions"]["maps"]["background"]["bw2"]
        self.finish("waiting for review")
        return did, second

    def test_an_answered_tasks_own_outcome_keeps_the_next_wait_until_it_ends(self):
        for queued in (True, False):
            with self.subTest(queued=queued):
                self.setUp()
                did, second = self.outcome_during_wait(queued=queued)
                self.assertEqual((second.get("task"), self.answers(did)), (did, ["plan"]))
                self.assertEqual(self.st["delegations"][did]["bg_held"]["bg"], ["bw2"])
                self.ok("session.background", "maps", {"tasks": []})
                self.ok("turn.started", "maps", {"notice": {"ended": ["bw2"]}})
                self.finish("review ready")
                report = "waiting for build\n\nwaiting for review\n\nreview ready"
                self.assertEqual(self.st["delegations"][did]["reply"], report)
                self.assertEqual([(m["session"], m["task"]) for m in self.st["messages"].values()
                                  if "waiting for build" in m["text"]], [("other", did)])
                self.assertNotIn("bg_held", self.st["delegations"][did])
                self.assert_resumed()

    def test_an_outcome_wait_on_a_stopped_task_releases_once_at_the_deadline(self):
        did, second = self.outcome_during_wait(queued=True, stopped=True)
        self.assertEqual(second.get("task"), did)
        due = self.now + delegations.BG_HOLD
        self.assertIn(due, [at for at, name, _ in reducer.pending_timers(self.st) if name == did])
        self.assertFalse(any("waiting for build" in m["text"] for m in self.st["messages"].values()))
        self.ok("timer.fired", did, ts=due)
        self.ok("timer.fired", did, ts=due + 1)
        self.assertEqual([(m["session"], m["task"]) for m in self.st["messages"].values()
                          if "waiting for build\n\nwaiting for review" in m["text"]], [("other", did)])
        self.assertNotIn("bg_held", self.st["delegations"][did])
        self.assert_resumed()

    def test_a_handed_in_parent_is_not_left_on_hold_after_done_and_removal(self):
        did, _ = self.outcome_during_wait(queued=True)
        self.ok("session.background", "maps", {"tasks": []})
        self.ok("delegation.done", did, session("other"))
        after_done = self.st["sessions"]["maps"].get("run_held")
        self.ok("session.ended", "maps", {"reason": "prompt_input_exit"})
        self.ok("session.remove_requested", "maps", OWNER)
        self.assertEqual(self.st["sessions"]["maps"]["state"], "removed")
        self.assertEqual((after_done, self.st["sessions"]["maps"].get("run_held")), (None, None))

    def test_closing_one_held_task_leaves_the_other_to_resume(self):
        one, two = self.unrelated_runs(2)
        first = self.assignment("first draft")
        self.late_outcome(one, "check one")
        second = self.assignment("second draft")
        self.late_outcome(two, "check two")
        self.ok("delegation.done", first, session("other"))
        self.assertEqual(self.st["sessions"]["maps"]["run_held"], [second])
        self.resume("second draft ready")
        self.assertEqual(self.answers(first), [])
        self.assertEqual(self.answers(second), ["second draft ready"])
        self.assert_resumed()

    def test_an_urgent_task_carried_along_does_not_get_the_commands_reply(self):
        first = self.assignment("check the input")
        rid = self.start()
        seq = self.ok("delegation.created", data={"session": "maps", "context": "prepare the report", "now": True,
                                                  **OWNER})
        self.ok("turn.started", "maps", {"marker": f"m{seq}"})
        urgent = f"d{seq}"
        self.assertIn(urgent, self.st["sessions"]["maps"]["also_tasks"])
        self.late_outcome(rid, "input missing")
        self.assertEqual(self.answers(first), ["input missing"])
        self.assertEqual(self.st["delegations"][urgent]["state"], "working")
        self.ok("turn.started", "maps")
        self.ok("turn.result", "maps", {"text": "report ready"})
        self.assertEqual(self.st["delegations"][urgent]["reply"], "report ready")
        self.assertEqual(self.answers(first), ["input missing"])
        self.assert_resumed()

    def unrelated_runs(self, count=1):
        mid = self.ok("message.received", data={"to": "maps", "text": "start the checks", **session("other")})
        self.ok("turn.started", "maps", {"marker": f"m{mid}"})
        runs = [self.start() for _ in range(count)]
        self.finish("checks started")
        return runs

    def resume(self, text):
        self.ok("turn.started", "maps")
        self.finish(text)

    def restore(self):
        self.st = reducer.replay([ev(self.seq, "core.snapshot", data={"state": self.st}, ts=self.now)])

    def read_outcome_after_draft(self, rid):
        draft = self.assignment("draft")
        self.finish("")
        seq = self.ok("core.run_ended", rid, {"code": 1, "reason": "exit"})
        self.ok("turn.started", "maps", {"marker": f"m{seq}"})
        return draft

    def continue_turn(self, cause):
        if cause == "limit":
            resets = self.now + 60
            self.ok("account.limits", data={"status": "rejected", "type": "five_hour",
                                            "windows": {"five_hour": {"used": 1, "resets": resets}}, **OWNER})
            self.ok("turn.result", "maps", {"is_error": True, "text": "You've hit your session limit"})
            self.restore()
            self.ok("session.limit_reset", "maps", {"channel": "core", "resets": resets}, ts=resets + 20)
        else:
            self.ok("session.exited", "maps", {"why": "reconcile"})
            self.assertTrue(self.st["sessions"]["maps"]["resume_due"])
            self.restore()
            self.ok("session.started", "maps", {"session_id": "s-maps"})
        mid = self.st["sessions"]["maps"]["resume"]
        go = self.st["messages"][mid]
        self.assertEqual((go["cause"], go["state"]), (cause, "typing"))
        self.assertNotIn("hub_run", go)   # a continuation is not another delivery of the outcome
        self.ok("turn.started", "maps", {"marker": mid})
        return go

    def cut_unrelated_outcome(self, *cuts):
        seq = self.ok("message.received", data={"to": "maps", "text": "check the input", **OWNER})
        self.ok("turn.started", "maps", {"marker": f"m{seq}"})
        rid = self.start()
        self.finish("checking")
        draft = self.read_outcome_after_draft(rid)
        for cause in cuts:
            go = self.continue_turn(cause)
            self.assertEqual(go.get("re"), f"m{seq}")
            self.assertNotIn("for_delegation", go)
        self.finish("input missing")
        self.assertEqual(self.st["delegations"][draft]["state"], "working")
        self.assertEqual(self.answers(draft), [])
        self.resume("draft ready")
        self.assertEqual(self.answers(draft), ["draft ready"])
        self.assert_resumed()
        outcome, = [m for m in self.st["messages"].values() if m.get("hub_run") == rid]
        self.assertEqual(outcome["state"], "delivered")
        self.assertEqual(sum(a["do"] == "type" and a["message"] == outcome["id"] for a in self.acts), 1)

    def test_limit_reset_on_an_unrelated_outcome_leaves_the_draft_for_its_own_turn(self):
        self.cut_unrelated_outcome("limit")

    def test_restart_on_an_unrelated_outcome_leaves_the_draft_for_its_own_turn(self):
        self.cut_unrelated_outcome("restart")

    def test_the_continuation_of_an_outcome_can_itself_be_cut(self):
        self.cut_unrelated_outcome("restart", "limit", "restart")

    def test_an_empty_continuation_of_an_outcome_does_not_pin_its_parent_over_the_draft(self):
        parent = self.assignment("check the input")
        rid = self.start()
        self.finish("")
        draft = self.read_outcome_after_draft(rid)
        self.continue_turn("restart")
        self.finish("")
        self.resume("draft ready")
        self.assertEqual(self.answers(draft), ["draft ready"])
        self.assertEqual(self.answers(parent), [])
        self.answer_reminder(parent, "input missing")
        self.assertEqual(self.answers(parent), ["input missing"])
        self.assert_resumed()

    def test_an_outcome_continues_its_parent_and_an_ordinary_turn_continues_its_own_task(self):
        for cause in ("limit", "restart"):
            for command in (True, False):
                with self.subTest(cause=cause, command=command):
                    self.setUp()
                    self.ok("session.requested", "lead", {"session_id": "s-lead", "cwd": "/w", **OWNER})
                    self.ok("session.started", "lead", {"session_id": "s-lead"})
                    if command:
                        active = self.assignment("check the input", setter="lead")
                        rid = self.start()
                        self.finish("")
                        draft = self.read_outcome_after_draft(rid)
                    else:
                        rid, = self.unrelated_runs()
                        draft = self.read_outcome_after_draft(rid)
                        self.finish("done checking")
                        active = self.assignment("check the input", setter="lead")
                    go = self.continue_turn(cause)
                    self.assertEqual(go.get("for_delegation"), active)
                    before = set(self.st["messages"])   # the limit itself notifies the setter of the stop
                    self.finish("input missing")
                    self.assertEqual(self.answers(draft), [])
                    self.resume("draft ready")
                    self.assertEqual([(m["task"], m["session"], m["text"].splitlines()[0])
                                      for mid, m in self.st["messages"].items() if mid not in before and m.get("task")],
                                     [(active, "lead", "input missing"), (draft, "other", "draft ready")])
                    self.assert_resumed()

    def test_a_second_late_run_preserves_both_tasks_in_order_across_a_snapshot(self):
        one, two = self.unrelated_runs(2)
        first = self.assignment("draft")
        self.late_outcome(one, "check one")
        second = self.assignment("index")
        self.late_outcome(two, "check two")
        self.restore()
        self.resume("draft ready")
        self.assertEqual(self.answers(first), ["draft ready"])
        self.assertEqual(self.answers(second), [])
        self.resume("index ready")
        self.assertEqual(self.answers(first), ["draft ready"])
        self.assertEqual(self.answers(second), ["index ready"])
        self.assert_resumed()

    def two_reminders(self, urgent_first):
        self.st["sessions"]["maps"]["engine"] = "codex"
        self.ok("session.requested", "lead", {"session_id": "s-lead", "cwd": "/w", **OWNER})
        self.ok("session.started", "lead", {"session_id": "s-lead"})
        if urgent_first:
            # The draft has already had its first reminder. Its next one will
            # come after the new task's first. Start a check while the card is open.
            draft = self.assignment("draft")
            self.finish("")
            self.read_reminder(draft)
            self.ask_owner()
            rid, = self.unrelated_runs()
            self.read_owner_answer(draft)
        else:
            rid, = self.unrelated_runs()
            draft = self.assignment("draft")
        seq = self.ok("delegation.created", data={"session": "maps", "for_session": "lead", "context": "urgent",
                                                  "now": True, **OWNER})
        self.ok("turn.started", "maps", {"marker": f"m{seq}"})
        urgent = f"d{seq}"
        self.late_outcome(rid, "check complete")
        expected = [(draft, "other", "draft ready"), (urgent, "lead", "urgent reply")]
        if urgent_first:
            expected.reverse()
        due = [did for _, did, _ in reducer.pending_timers(self.st) if did in (draft, urgent)]
        self.assertEqual(due, [row[0] for row in expected])

        def replies():
            return [(m["task"], m["session"], m["text"].splitlines()[0]) for m in self.st["messages"].values()
                    if m.get("task") in (draft, urgent)]

        self.answer_reminder(due[0], expected[0][2])
        self.assertEqual(replies(), expected[:1])
        self.assertEqual(self.st["delegations"][due[1]]["state"], "working")
        self.restore()
        self.resume(expected[1][2])
        self.assertEqual(replies(), expected)
        self.assert_resumed()

    def test_an_urgent_tasks_reminder_resumes_only_that_task(self):
        self.two_reminders(urgent_first=True)

    def test_an_earlier_tasks_reminder_does_not_send_its_report_to_the_urgent_setter(self):
        self.two_reminders(urgent_first=False)

    def test_a_held_tasks_reminder_takes_precedence_over_a_later_empty_turn(self):
        rid, = self.unrelated_runs()
        held = self.assignment("draft")
        self.late_outcome(rid, "check complete")
        other = self.assignment("index")
        self.finish("")
        self.answer_reminder(held, "draft ready")
        self.assertEqual(self.answers(held), ["draft ready"])
        self.assertEqual(self.answers(other), [])
        self.resume("index ready")
        self.assertEqual(self.answers(other), ["index ready"])
        self.assert_resumed()

    def assert_continuations(self, active, held):
        self.resume("index ready")
        self.assertEqual(self.answers(active), ["index ready"])
        self.assertEqual(self.answers(held), [])
        self.resume("draft ready")
        self.assertEqual(self.answers(active), ["index ready"])
        self.assertEqual(self.answers(held), ["draft ready"])
        self.assert_resumed()

    def test_an_empty_reply_to_a_reminder_still_carries_its_task(self):
        rid, = self.unrelated_runs()
        active = self.assignment("index")
        self.finish("")
        held = self.assignment("draft")
        self.late_outcome(rid, "check complete")
        self.answer_reminder(active, "")
        self.assert_continuations(active, held)

    def ask_owner(self):
        self.ok("permission.requested", "maps", {"request_id": "r1", "tool": "AskUserQuestion", "interactive": True,
                                                "input": {"questions": [{"question": "Which index?"}]}})
        self.finish("asked")

    def read_owner_answer(self, active):
        self.ok("permission.answered", "maps", {"request_id": "r1", "behavior": "allow", "channel": "web",
                                               "owner": True, "answers": {"Which index?": "current"}})
        mid, = [m["id"] for m in self.st["messages"].values()
                if m.get("for_delegation") == active and m["state"] == "typing"]
        self.ok("turn.started", "maps", {"marker": mid})

    def test_an_empty_turn_on_an_owner_answer_still_carries_its_task(self):
        rid, = self.unrelated_runs()
        active = self.assignment("index")
        self.ask_owner()
        held = self.assignment("draft")
        self.late_outcome(rid, "check complete")
        self.read_owner_answer(active)
        self.finish("")
        self.assert_continuations(active, held)

    def test_a_background_end_glued_to_an_outcome_releases_its_own_report_once(self):
        rid, = self.unrelated_runs()
        job = self.assignment("build")
        self.ok("session.background", "maps", {"id": "bw1", "kind": "bash", "title": "build"})
        self.finish("building")
        held = self.assignment("draft")
        self.late_outcome(rid, "finished", ended="bw1")
        self.assertEqual(self.st["delegations"][job]["reply"], "building\n\nfinished")
        self.assertEqual(self.answers(held), [])
        self.resume("draft ready")
        self.assertEqual(self.answers(held), ["draft ready"])
        self.assertEqual(self.answers(job), ["building"])
        self.assert_resumed()

    def test_ended_records_are_pruned_to_the_last_ones(self):
        for _ in range(hubrun.KEEP_ENDED + 3):
            rid = self.start()
            self.ok("core.run_ended", rid, {"code": 0, "reason": "exit"})
        self.assertEqual(len(self.st["hub_runs"]), hubrun.KEEP_ENDED)

    # --- stop ----------------------------------------------------------------------------------------------------------

    def test_who_stops(self):
        rid = self.start()
        self.assertIn("stopped by its session", self.ev("run.stop_requested", rid, session("other")))
        self.ok("run.stop_requested", rid, session("maps"))
        self.assertEqual((self.st["hub_runs"][rid]["state"], self.st["hub_runs"][rid]["stop_by"]), ("stopping", "maps"))
        self.assertIn("already being stopped", self.ev("run.stop_requested", rid, OWNER))
        rid = self.start()
        self.ok("run.stop_requested", rid, OWNER)
        self.st["sessions"]["other"]["raised_by"] = "maps"   # the raiser stops its executor's run
        rid = self.start("other")
        self.ok("run.stop_requested", rid, session("maps"))

    def test_a_stop_before_the_start_waits_for_it(self):
        self.assertIsNone(self.request())
        rid = f"run{self.seq}"
        self.ok("run.stop_requested", rid, session("maps"))
        self.ok("core.run_started", rid, {"how": "session", "pgid": 4321, "born": 77})
        run = self.st["hub_runs"][rid]
        self.assertEqual((run["state"], run["pgid"]), ("stopping", 4321))
        self.ok("core.run_ended", rid, {"code": -15, "reason": "stopped", "by": "maps"})
        self.assertEqual(self.st["hub_runs"][rid]["state"], "ended")

    def test_a_session_that_goes_stops_its_runs_without_a_message(self):
        rid = self.start()
        self.st["sessions"]["maps"]["state"] = "retired"   # an executor stopped or handed in (any of hubrun.GONE)
        self.ok("session.gist", "other", {"text": "busy", **session("other")})   # any next event
        run = self.st["hub_runs"][rid]
        self.assertEqual((run["state"], run["stop_by"]), ("stopping", "core"))
        self.ok("core.run_ended", rid, {"code": -15, "reason": "stopped", "by": "core"})
        self.assertEqual(self.told(), [])

    # --- sleep, parking, the restart ------------------------------------------------------------------------------------

    def test_the_session_does_not_sleep_while_its_run_goes_but_may_park(self):
        rid = self.start()
        sess = self.st["sessions"]["maps"]
        self.assertIn(f"a hub run is going: {rid}", str(guards.closable(self.st, sess)))
        self.assertTrue(parking.parkable(self.st, sess, now=T0 + 10 ** 5))
        self.ok("core.run_ended", rid, {"code": 0, "reason": "exit"})
        self.assertNotIn("hub run", str(guards.closable(self.st, {**sess, "state": "idle"})))

    def test_a_parked_session_is_woken_by_the_outcome(self):
        rid = self.start()
        self.st["sessions"]["maps"]["state"] = "parked"
        self.ok("core.run_ended", rid, {"code": 0, "reason": "exit"})
        self.assertEqual(len(self.told()), 1)
        self.assertNotEqual(self.st["sessions"]["maps"]["state"], "parked")

    def test_the_page_sees_a_run_as_background(self):
        rid = self.start()
        r = views.Reader()
        r.state = self.st
        row = next(s for s in r.snapshot()["sessions"] if s["name"] == "maps")
        self.assertEqual([(b["id"], b["kind"]) for b in row["background"]], [(rid, "run")])
        self.assertTrue(row["background"][0]["title"].startswith("hub run: python3 evals"))

    def test_a_key_in_the_command_is_masked_on_the_page(self):
        key = "ghp_" + "a" * 36
        self.start(command=f"GH_TOKEN={key} gh api /user")
        r = views.Reader()
        r.state = self.st
        row = next(s for s in r.snapshot()["sessions"] if s["name"] == "maps")
        self.assertNotIn(key, row["background"][0]["title"])
        self.assertIn("gh api /user", row["background"][0]["title"])

    def test_a_renamed_session_keeps_its_run(self):
        rid = self.start()
        self.ok("session.renamed", "maps", {"to": "maps2", **OWNER})
        run = self.st["hub_runs"][rid]
        self.assertEqual((run["state"], run["session"]), ("running", "maps2"))
        self.ok("core.run_ended", rid, {"code": 0, "reason": "exit"})
        self.assertEqual(len(self.told("maps2")), 1)

    def test_an_asleep_session_keeps_its_run_and_is_woken_by_the_outcome(self):
        rid = self.start()
        self.st["sessions"]["maps"]["state"] = "asleep"   # the human closed its terminal (session.ended)
        self.ok("session.gist", "other", {"text": "busy", **session("other")})
        self.assertEqual(self.st["hub_runs"][rid]["state"], "running")
        self.ok("core.run_ended", rid, {"code": 0, "reason": "exit"})
        self.assertEqual(len(self.told()), 1)
        self.assertNotEqual(self.st["sessions"]["maps"]["state"], "asleep")

    def test_without_runs_nothing_changes(self):
        self.assertNotIn("hub_runs", self.st)


if __name__ == "__main__":
    unittest.main()


class Cli(unittest.TestCase):
    """`hub run` in bin/hub: the fact it puts, its own flags only at the start, the Bash hook's bans, from a session."""

    def run_hub(self, *args, session="maps", stdin=None):
        import os
        import subprocess
        import sys
        import tempfile
        from core import spool
        from tests.test_clihelp import HUB
        state = tempfile.mkdtemp(prefix="hubrun-cli-")
        env = {**os.environ, "HUB_STATE_DIR": state, "HUB_CLI_WAIT": "0", "PYTHONUTF8": "1", "HUB_LANG": "en"}
        env.pop("HUB_SESSION", None)
        if session:
            env["HUB_SESSION"] = session
        r = subprocess.run([sys.executable, HUB, *args], env=env, capture_output=True, text=True, encoding="utf-8",
                           input=stdin, timeout=60, cwd=state)
        return r, [ev for _, ev in spool.take(os.path.join(state, "spool"))], state

    def test_the_fact(self):
        import time
        r, evs, state = self.run_hub("run", "--until", "90m", "python3 evals/run.py --only after")
        self.assertEqual(r.returncode, 0, r.stderr)
        (e,) = evs
        self.assertEqual((e["type"], e["entity"], e["data"]["command"], e["data"]["sender"]),
                         ("run.requested", "maps", "python3 evals/run.py --only after", "maps"))
        self.assertAlmostEqual(e["data"]["until_at"], time.time() + 5400, delta=30)
        self.assertTrue(e["data"]["cwd"].endswith(state.rsplit("/", 1)[-1]))

    def test_words_after_the_flags_are_the_command(self):
        r, evs, _ = self.run_hub("run", "ls", "-h", "--only")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(evs[0]["data"]["command"], "ls -h --only")
        self.assertAlmostEqual(evs[0]["data"]["until_at"] - evs[0]["ts"], hubrun.MAX_LENGTH, delta=30)

    def test_the_command_from_stdin(self):
        script = "for x in 'a b' \"c\"; do echo \"$x\"; done\n"
        r, evs, _ = self.run_hub("run", "-", stdin=script)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(evs[0]["data"]["command"], script)

    def test_refusals_put_nothing(self):
        for args, phrase in ((("run", "--until", "25h", "x"), "from 1 minute to 24 hours"),
                             (("run", "--until", "30s", "x"), "from 1 minute to 24 hours"),
                             (("run", "--untill", "4h", "x"), "hub run [--until"),
                             (("run",), "hub run [--until"),
                             (("run", "pkill -f evals"), "is closed to sessions by the hub")):
            r, evs, _ = self.run_hub(*args)
            self.assertNotEqual(r.returncode, 0, args)
            self.assertIn(phrase, r.stderr + r.stdout, args)
            self.assertEqual(evs, [], args)
        r, evs, _ = self.run_hub("run", "sleep 120; echo ok")   # a long sleep is what a run is for
        self.assertEqual((r.returncode, len(evs)), (0, 1), r.stderr)

    def test_a_schedule_command_has_the_same_bans(self):
        """A session cannot set pkill through the schedule: --command and the pre-check --check are Bash commands too."""
        for flag in ("--command", "--check"):
            extra = ("--prompt", "tick", "--session", "maps") if flag == "--check" else ("--id", "j1")
            r, evs, _ = self.run_hub("schedule", "add", "--every", "10m", *extra, flag, "pkill -f evals")
            self.assertNotEqual(r.returncode, 0, flag)
            self.assertIn("is closed to sessions by the hub", r.stderr + r.stdout, flag)
            self.assertEqual(evs, [], flag)
        r, evs, _ = self.run_hub("schedule", "add", "--every", "10m", "--id", "j1", "--command",
                                 "sleep 120; echo ok")   # an ordinary command, a long sleep too, goes
        self.assertEqual((r.returncode, [e["type"] for e in evs]), (0, ["schedule.set"]), r.stderr)
        # the owner's terminal has no hook: its schedule is as before
        r, evs, _ = self.run_hub("schedule", "add", "--every", "10m", "--id", "j2", "--command", "pkill -f evals",
                                 session=None)
        self.assertEqual((r.returncode, [e["type"] for e in evs]), (0, ["schedule.set"]), r.stderr)

    def test_from_the_terminal_it_is_refused(self):
        r, evs, _ = self.run_hub("run", "echo x", session=None)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("from a session", r.stderr)
        self.assertEqual(evs, [])

    def test_stop_and_help(self):
        r, evs, _ = self.run_hub("run", "stop", "run12")
        self.assertEqual([(e["type"], e["entity"]) for e in evs], [("run.stop_requested", "run12")])
        r, evs, _ = self.run_hub("run", "--help")
        self.assertIn("hub run list [--all]", r.stdout)
        self.assertEqual(evs, [])

    def test_minutes_and_a_missing_folder(self):
        import time
        r, evs, _ = self.run_hub("run", "--until", "90min", "make test")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertAlmostEqual(evs[0]["data"]["until_at"], time.time() + 5400, delta=30)
        r, evs, _ = self.run_hub("run", "--cwd", "/nonexistent/folder", "make test")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no folder", r.stderr)
        self.assertEqual(evs, [])


class Took(unittest.TestCase):
    def test_the_wrappers_length_wins_over_the_cores_clock(self):
        run = {"id": "run5", "command": "sleep 6", "ts": 0, "started_at": 0}
        self.assertIn("after 6 s", hubrun.outcome(run, {"reason": "exit", "code": 0, "took": 6.2}, 3600))
        self.assertIn("after 1 h 0 min", hubrun.outcome(run, {"reason": "exit", "code": 0}, 3600))
        for bad in (-1, float("nan"), "6", True, 10 ** 400):
            self.assertIn("after 1 h 0 min", hubrun.outcome(run, {"reason": "exit", "code": 0, "took": bad}, 3600))


class WaitsForItsRun(unittest.TestCase):
    def test_an_executor_waiting_for_its_run_is_not_stuck(self):
        from core import delegations
        st = reducer.empty()
        st["sessions"]["maps"] = {"name": "maps", "state": "idle", "since": T0}
        d = {"id": "d1", "session": "maps", "state": "working", "since": T0, "created": T0}
        st["delegations"]["d1"] = d
        self.assertIsNotNone(delegations.free(st, d, now=T0 + 3600))
        st["hub_runs"] = {"run5": {"id": "run5", "session": "maps", "state": "running", "ts": T0, "command": "x",
                                   "until_at": T0 + 7200}}
        self.assertIsNone(delegations.free(st, d, now=T0 + 3600))
        self.assertIsNone(delegations.stuck(st, d, now=T0 + 3600))

