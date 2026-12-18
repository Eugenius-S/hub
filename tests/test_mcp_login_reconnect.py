"""`hub mcp login` for a session left waiting while another live session has the server connected (core/mcplogincli): one
token per server in Claude Code — reconnect first, a new sign-in only when that does not bring it up. Whether it did is
the session's own answer (session.mcp_reconnected in the journal after the request), written however the hub is set."""
import tests  # noqa: F401 — do not see the machine's settings
import json
import os
import tempfile
import unittest

import platforms
from core import mcplogincli


def sess(name, state="idle", mcp=("docs",), auth=(), fp=""):
    return {"name": name, "state": state, "info": {"mcp": list(mcp), "mcp_auth": list(auth)},
            **({"mcp_addr": {"docs": {"fp": fp, "host": "203.0.113.5"}}} if fp else {})}


def state(*sessions):
    return {"sessions": {s["name"]: s for s in sessions}}


class Elsewhere(unittest.TestCase):
    def test_a_waiting_session_beside_a_connected_one(self):
        st = state(sess("maps", auth=["docs"]), sess("notes"), sess("old", state="asleep"), sess("down", auth=["docs"]))
        self.assertEqual(mcplogincli.connected_in(st, "maps", "docs"), ["notes"])   # not a sleeping one, not one waiting too

    def test_nothing_when_the_session_itself_does_not_wait(self):
        self.assertEqual(mcplogincli.connected_in(state(sess("maps"), sess("notes")), "maps", "docs"), [])

    def test_another_address_under_the_same_name_is_another_server(self):
        st = state(sess("maps", auth=["docs"], fp="aaaa"), sess("notes", fp="bbbb"), sess("wiki"))
        self.assertEqual(mcplogincli.connected_in(st, "maps", "docs"), ["wiki"])   # an unknown address counts as the same

    def test_a_failed_or_disabled_one_is_not_connected(self):
        failed = sess("notes")
        failed["info"]["mcp_failed"] = ["docs"]
        self.assertEqual(mcplogincli.connected_in(state(sess("maps", auth=["docs"]), failed), "maps", "docs"), [])

    def test_one_still_connecting_or_starting_is_not_connected(self):
        pending = sess("notes")
        pending["info"]["mcp_connected"] = []   # the host names the connected ones: docs is not among them yet
        st = state(sess("maps", auth=["docs"]), pending, sess("wiki", state="starting"))
        self.assertEqual(mcplogincli.connected_in(st, "maps", "docs"), [])

    def test_a_codex_thread_has_its_own_servers(self):
        codex = sess("maps", auth=["docs"])
        codex["info"]["host"] = "codex"
        self.assertEqual(mcplogincli.connected_in(state(codex, sess("notes")), "maps", "docs"), [])
        other = sess("notes")
        other["info"]["mcp_login_pty"] = False
        self.assertEqual(mcplogincli.connected_in(state(sess("maps", auth=["docs"]), other), "maps", "docs"), [])

    def test_a_session_that_cannot_reconnect_in_place_is_left_to_the_sign_in(self):
        stuck = sess("maps", auth=["docs"])
        stuck["mcp_watch"] = {"in_place": False}   # tmux, an old Claude Code: the core would refuse
        self.assertEqual(mcplogincli.connected_in(state(stuck, sess("notes")), "maps", "docs"), [])


class First(unittest.TestCase):
    """reconnect_first over a journal file: ask() records the request, each look of the state may bring a line."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="mcprc-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.path, self.seq, self.looks = os.path.join(self.dir, "journal.jsonl"), 100, 0
        self.line({"type": "core.started"})

    def line(self, ev, partial=False):
        self.seq += 1
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"seq": self.seq, "ts": self.seq, **ev}) + ("" if partial else "\n"))
        return self.seq

    def answer(self, entity="maps", server="docs", **data):
        return {"type": "session.mcp_reconnected", "entity": entity, "data": {"server": server, **data}}

    def run_it(self, st, before=(), after=(), ask=True, later=None, wait=0.3):
        """before — lines recorded before the request (after the mark), after — one per look."""
        lines, asked, todo = [], [], list(after)

        def ask_():
            for ev in before:
                self.line(ev)
            asked.append(1)
            return self.line({"type": "mcp.reconnect_requested", "entity": "maps"}) if ask else None

        def now():
            self.looks += 1
            if todo:
                self.line(todo.pop(0))
            return later or st
        got = mcplogincli.reconnect_first(st, self.dir, "maps", "docs", ask_, now, lines.append, wait=wait, look=0.01)
        return got, asked, lines

    def st(self):
        return state(sess("maps", auth=["docs"]), sess("notes"))

    def test_the_sessions_ok_is_signed_in(self):
        got, asked, lines = self.run_it(self.st(), after=[{"type": "turn.started", "entity": "notes"},
                                                          self.answer(ok=True)])
        self.assertTrue(got)
        self.assertEqual(len(asked), 1)
        self.assertEqual(len(lines), 2)   # what it tried, and "signed in"

    def test_an_answer_without_success_ends_the_wait_at_once(self):
        for data in ({"ok": False, "error": "needs-auth"}, {"ok": False, "unsupported": True}):
            got, _, lines = self.run_it(self.st(), after=[self.answer(**data)], wait=30)
            self.assertFalse(got)
            self.assertEqual(len(lines), 2)   # and that it signs in anew
        self.assertEqual(self.looks, 2)       # one look each (it brings the answer): the next pass ends it, not 30 s

    def test_no_answer_runs_out_and_signs_in(self):
        got, asked, lines = self.run_it(self.st())
        self.assertFalse(got)
        self.assertEqual((len(asked), len(lines)), (1, 2))

    def test_an_answer_to_an_earlier_request_or_another_session_or_server_is_not_this_ones(self):
        got, _, _ = self.run_it(self.st(), before=[self.answer(ok=True)],
                                after=[self.answer(entity="notes", ok=True), self.answer(server="wiki", ok=True)])
        self.assertFalse(got)

    def test_a_half_written_line_waits_for_its_end(self):
        seq =self.line(self.answer(ok=True), partial=True)
        data, at = mcplogincli.answer(self.path, (os.stat(self.path).st_ino, 0), "maps", "docs", 0)
        self.assertIsNone(data)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write("\n")
        data, _ = mcplogincli.answer(self.path, at, "maps", "docs", seq - 1)
        self.assertEqual(data, {"server": "docs", "ok": True})

    def test_a_session_gone_meanwhile_ends_the_wait(self):
        got, _, _ = self.run_it(self.st(), later=state(sess("maps", state="asleep"), sess("notes")), wait=30)
        self.assertFalse(got)
        self.assertEqual(self.looks, 1)

    def test_a_request_not_taken_goes_on_with_the_sign_in(self):
        got, asked, _ = self.run_it(self.st(), ask=False)
        self.assertEqual((got, len(asked), self.looks), (False, 1, 0))

    def test_no_token_next_door_asks_nothing(self):
        got, asked, lines = self.run_it(state(sess("maps", auth=["docs"]), sess("notes", auth=["docs"])))
        self.assertEqual((got, asked, lines), (False, [], []))

    def test_a_sleeping_session_is_not_reconnected(self):
        got, asked, _ = self.run_it(state(sess("maps", state="asleep", auth=["docs"]), sess("notes")))
        self.assertEqual((got, asked), (False, []))


class Asker(unittest.TestCase):
    """The command's request: the core's refusal is not the command's failure."""

    def test_a_refusal_prints_its_reason_and_leaves_no_failure(self):
        rejected, reasons, lines = [], {}, []

        def put(type, entity=None, data=None, say=True):
            self.assertEqual((type, entity, data, say), ("mcp.reconnect_requested", "maps", {"server": "docs"}, False))
            rejected.append(7)
            reasons[7] = "MCP docs is already reconnecting"
            return 7
        self.assertIsNone(mcplogincli.asker(put, rejected, reasons, "maps", "docs", lines.append)())
        self.assertEqual(rejected, [])                    # bin/hub exits 1 on anything left there
        self.assertIn("already reconnecting", lines[0])   # the reason, not a silent fall-through

    def test_taken_or_not_recorded_in_time(self):
        self.assertEqual(mcplogincli.asker(lambda *a, **k: 9, [], {}, "maps", "docs", print)(), 9)
        self.assertIsNone(mcplogincli.asker(lambda *a, **k: None, [], {}, "maps", "docs", print)())


if __name__ == "__main__":
    unittest.main()
