"""The owner's word put into a turn that ended without it gets a turn of its own, then the hub gets a letter
(core/wordnet.py)."""
import tests  # noqa: F401 — ignore this machine's settings
import unittest
from unittest import mock

from core import reducer, wordnet
from tests.test_insert_back import HUB, Base as InsertBase


class Base(InsertBase):
    MARKS = {"insert_back": 1, "word_net": 1}

    def lost(self, text="and one more thing", to="b", **extra):
        """A word put into a turn that ended, the process alive, with no turn on it."""
        self.busy(to)
        mid = self.now(text, to, **extra)
        self.assertEqual(self.state(mid), "delivered")
        self.end(to)
        return mid

    def due(self):
        return [(t, e, n) for t, e, n in reducer.pending_timers(self.st) if e.startswith(wordnet.TIMER)]

    def run_to(self, ts):
        """hubd: writes timer.fired for the net's terms up to ts."""
        for _ in range(20):
            nearest = [d for d in self.due() if d[0] <= ts]
            if not nearest:
                self.ts = max(self.ts, ts)
                return
            t, entity, attempt = nearest[0]
            self.ts = max(self.ts, t)
            self.ok("timer.fired", entity, attempt=attempt)
        self.fail("the timer goes round")

    def of(self, mid, name="b"):
        return [a for a in self.typed(name) if a["message"] == mid]

    def letters(self, mid):
        return [m for m in self.st["messages"].values() if m["session"] == "hub" and mid in m["text"]]


class Returned(Base):
    def test_a_word_no_turn_took_gets_a_turn_of_its_own_once(self):
        mid = self.lost()
        end = self.ts
        self.run_to(end + wordnet.PAUSE - 1)
        self.assertEqual(self.state(mid), "delivered")   # Claude Code may still begin a turn on it
        self.run_to(end + wordnet.PAUSE)
        self.assertEqual(self.state(mid), "typing")
        self.assertEqual([bool(a.get("again")) for a in self.of(mid)], [False, True])
        self.read(mid)
        self.end()
        self.run_to(end + 3600)
        self.assertEqual((self.state(mid), len(self.of(mid)), self.letters(mid)), ("delivered", 2, []))

    def test_the_next_attempt_of_the_repeat_is_an_ordinary_one(self):
        mid = self.lost()
        self.run_to(self.ts + wordnet.PAUSE)
        m = self.msg(mid)
        self.ts = m["deadline"]
        self.ok("timer.fired", mid, attempt=m["attempt"])
        self.assertEqual([bool(a.get("again")) for a in self.of(mid)], [False, True, False])

    def test_a_turn_with_it_in_the_pause_ends_the_watch(self):
        mid = self.lost()
        self.ts += 32
        self.read(mid)
        self.assertEqual(self.due(), [])
        self.end()
        self.run_to(self.ts + 3600)
        self.assertEqual((len(self.of(mid)), self.letters(mid)), (1, []))

    def test_read_with_another_in_one_input(self):
        self.busy()
        one, two = self.now("one"), self.now("two")
        self.end()
        self.read(one, two)
        self.assertEqual(self.due(), [])

    def test_a_turn_of_a_renamed_session_reads_it(self):
        mid = self.lost()
        self.st["aliases"]["was:old"] = "b"
        self.read(mid, name="old")
        self.assertEqual(self.due(), [])

    def test_one_more_turn_without_it_and_it_goes_next(self):
        mid = self.lost()
        self.ts += 5
        self.busy()
        self.run_to(self.ts + 300)
        self.assertEqual((self.state(mid), len(self.of(mid))), ("delivered", 1))   # not into a turn, nor beside it
        self.end()
        self.assertEqual((self.state(mid), len(self.of(mid))), ("typing", 2))

    def test_his_words_in_one_input_come_back_each(self):
        self.busy()
        one, two = self.now("one"), self.now("two")
        self.end()
        self.run_to(self.ts + wordnet.PAUSE)
        self.read(one)
        self.end()
        self.assertEqual((self.state(one), self.state(two)), ("delivered", "typing"))
        self.read(two)
        self.end()
        self.assertEqual((len(self.of(one)), len(self.of(two)), self.due()), (2, 2, []))

    def test_it_is_not_put_into_a_turn_again(self):
        mid = self.lost()
        self.run_to(self.ts + wordnet.PAUSE)
        self.assertFalse(reducer.injectable(self.msg(mid)))

    def test_a_compaction_in_the_turn_is_not_its_end(self):
        self.busy()
        mid = self.now()
        self.up(source="compact")
        self.run_to(self.ts + 3600)
        self.assertEqual((self.state(mid), len(self.of(mid)), self.letters(mid)), ("delivered", 1, []))
        self.end()
        self.run_to(self.ts + wordnet.PAUSE)
        self.assertEqual(self.state(mid), "typing")

    def test_the_process_ends_in_the_pause(self):
        mid = self.lost()
        self.ts += 5
        self.gone(why="crash")
        self.assertIn(self.state(mid), ("queued", "typing"))

    def test_the_host_says_it_was_read(self):
        mid = self.lost()
        self.run_to(self.ts + wordnet.PAUSE)
        fyi = self.his("for later", fyi=True)
        self.ok("host.done", "b", do="type", message=mid, attempt=self.msg(mid)["attempt"], result="read")
        self.assertEqual((self.state(mid), self.due()), ("delivered", []))
        self.assertNotEqual(self.state(fyi), "delivered")
        self.run_to(self.ts + 3600)
        self.assertEqual((len(self.of(mid)), self.letters(mid)), (2, []))
        nxt = self.his("next")   # the session is free for the next one
        self.assertEqual(self.state(nxt), "typing")

    def test_tmux_gets_no_repeat_only_the_letter(self):
        self.start_core(host="tmux")
        mid = self.lost()
        self.run_to(self.ts + 3600)
        self.assertEqual((len(self.of(mid)), len(self.letters(mid))), (1, 1))


class Letter(Base):
    def silent(self, mid):
        """The session takes nothing: every attempt runs out."""
        for _ in range(10):
            m = self.msg(mid)
            if m["state"] != "typing":
                return
            self.ts = m["deadline"]
            self.ok("timer.fired", mid, attempt=m["attempt"])

    def test_one_letter_after_15_minutes(self):
        mid = self.lost("the start of the words " + "x" * 500)
        end = self.ts
        self.run_to(end + wordnet.PAUSE)
        self.silent(mid)
        self.run_to(end + wordnet.TERM - 1)
        self.assertEqual(self.letters(mid), [])
        self.run_to(end + 5 * 3600)
        (one,) = self.letters(mid)
        for part in (mid, "session b", "the start of the words", "15 minutes"):
            self.assertIn(part, one["text"])
        self.assertLess(len(one["text"]), 700)

    def test_a_restart_inside_the_term_keeps_it(self):
        mid = self.lost()
        end = self.ts
        self.run_to(end + wordnet.PAUSE)
        self.start_core(after=300)
        self.silent(mid)
        self.run_to(end + wordnet.TERM)
        self.assertEqual(len(self.letters(mid)), 1)
        self.start_core(after=60)
        self.run_to(self.ts + 3600)
        self.assertEqual(len(self.letters(mid)), 1)

    def test_after_a_long_stop_the_sessions_come_up_first(self):
        mid = self.lost()
        self.start_core(after=10 * 3600)
        self.gone()
        self.run_to(self.ts + wordnet.GRACE - 1)
        self.assertEqual(self.letters(mid), [])
        self.up()
        self.read(mid)
        self.run_to(self.ts + 3600)
        self.assertEqual(self.letters(mid), [])

    def test_a_word_the_restart_returned_is_watched_too(self):
        self.busy()
        mid = self.now()
        self.gone()
        end = self.ts
        self.run_to(end + wordnet.TERM)
        self.assertEqual(len(self.letters(mid)), 1)

    def test_a_long_turn_after_a_refusal_is_not_silence(self):
        self.busy()
        mid = self.now()
        self.fails(self.of(mid)[0])
        self.assertEqual(self.state(mid), "queued")
        self.run_to(self.ts + 3600)
        self.assertEqual(self.letters(mid), [])
        self.end()
        self.read(mid)
        self.run_to(self.ts + 3600)
        self.assertEqual(self.letters(mid), [])

    def test_no_letter_to_the_hub_about_its_own(self):
        mid = self.lost(to="hub")
        self.run_to(self.ts + 3600)
        self.assertEqual((len(self.of(mid, "hub")), self.letters(mid)), (2, []))


class LeftAlone(Base):
    def test_words_from_before_the_update(self):
        self.MARKS = {"insert_back": 1}
        self.start_core()
        self.assertNotIn(wordnet.NET, self.st)
        old = self.lost()
        self.busy()
        mid = self.now("put in before, its turn ends after")
        self.MARKS = Base.MARKS
        self.start_core(after=10, host="stream")
        self.end()
        self.run_to(self.ts + 3600)
        for m in (old, mid):
            self.assertEqual((len(self.of(m)), self.letters(m)), (1, []))

    def test_an_older_core_drops_the_net(self):
        self.lost()
        self.start_core(word_net=0)
        self.assertEqual(self.due(), [])

    def test_another_sessions_message(self):
        self.busy()
        self.ok("message.received", None, to="b", text="report", now=True, **HUB)
        mid = f"m{self.seq}"
        self.end()
        self.run_to(self.ts + 3600)
        self.assertEqual(self.letters(mid), [])
        self.assertLessEqual(len(self.of(mid)), 1)

    def test_a_cancelled_one(self):
        self.busy()
        mid = self.now()
        self.fails(self.of(mid)[0])
        self.ok("message.cancel", mid, **{"channel": "web", "owner": True})
        self.assertEqual(self.state(mid), "failed")
        self.end()
        self.run_to(self.ts + 3600)
        self.assertEqual((len(self.of(mid)), self.letters(mid)), (1, []))

    def test_a_late_timer_is_a_fact_with_no_consequences(self):
        mid = self.lost()
        self.ok("timer.fired", wordnet.TIMER + mid, attempt=0)
        self.ok("timer.fired", wordnet.TIMER + "m99999", attempt=0)
        self.assertEqual(self.state(mid), "delivered")


class Hosts(unittest.TestCase):
    def test_claude_line_it_took_is_not_written_again(self):
        from hosts.streamjson import HookWatch, StreamHost
        host, wrote = StreamHost.__new__(StreamHost), []
        proc = type("P", (), {"sent": {"m5"}, "hooks": HookWatch(), "write": lambda self, line: wrote.append(line)})()
        host.procs, host.alive = {"b": proc}, lambda name: True
        self.assertEqual(host.type("b", "[hub:m5] words", message="m5"), "already sent")
        self.assertEqual(host.type("b", "[hub:m5] words", message="m5", again=True), "sent")
        proc.hooks.line({"type": "user", "isReplay": True, "message": {"content": "[hub:m5] words"}}, "s", proc.sent)
        self.assertEqual(host.type("b", "[hub:m5] words", message="m5", again=True), wordnet.READ)
        self.assertEqual(len(wrote), 1)

    def test_codex_repeats_what_it_no_longer_holds(self):
        from hosts.codex import CodexHost
        host, flushed = CodexHost.__new__(CodexHost), []
        proc = type("P", (), {"sent": {"m5"}, "message_of": {1: "m5"}, "backlog": []})()
        host.procs, host.alive = {"b": proc}, lambda name: True
        host.mod_input, host._flush = lambda name, text, message=None: text, lambda p: flushed.append(p.backlog.pop())
        with mock.patch("hosts.codex.codex_cmds.intercept", return_value=None), \
                mock.patch("hosts.codex.codex_cmds.input", side_effect=lambda proc, inp, text: inp):
            self.assertEqual(host.type("b", "words", message="m5", again=True), "already sent")   # still waits here
            proc.message_of.clear()
            self.assertEqual(host.type("b", "words", message="m5"), "already sent")
            self.assertEqual(host.type("b", "words", message="m5", again=True), "sent")
        self.assertEqual(len(flushed), 1)


if __name__ == "__main__":
    unittest.main()
