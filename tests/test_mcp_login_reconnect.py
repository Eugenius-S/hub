"""`hub mcp login` for a session left waiting while another live session has the server connected (core/mcplogincli): one
token per server in Claude Code — reconnect first, a new sign-in only when that does not bring it up."""
import tests  # noqa: F401 — do not see the machine's settings
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import unittest
from unittest import mock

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
    def run_it(self, st, ask=lambda: True, later=None):
        lines, asked = [], []

        def ask_(*_):
            asked.append(1)
            return ask()
        got = mcplogincli.reconnect_first(st, "maps", "docs", ask_, lambda: later or st, lines.append, wait=0.05, look=0.01)
        return got, asked, lines

    def test_up_after_the_reconnect(self):
        st = state(sess("maps", auth=["docs"]), sess("notes"))
        got, asked, lines = self.run_it(st, later=state(sess("maps"), sess("notes")))
        self.assertTrue(got)
        self.assertEqual(len(asked), 1)
        self.assertEqual(len(lines), 2)

    def test_still_waiting_goes_on_with_the_sign_in(self):
        st = state(sess("maps", auth=["docs"]), sess("notes"))
        got, asked, lines = self.run_it(st)
        self.assertFalse(got)
        self.assertEqual(len(asked), 1)
        self.assertEqual(len(lines), 2)   # what it tried, and that it signs in anew

    def test_a_refused_reconnect_goes_on_with_the_sign_in(self):
        got, asked, _ = self.run_it(state(sess("maps", auth=["docs"]), sess("notes")), ask=lambda: False)
        self.assertFalse(got)
        self.assertEqual(len(asked), 1)

    def test_a_restart_meanwhile_is_not_taken_for_up(self):
        restarted = sess("maps")
        del restarted["info"]["mcp_auth"]   # the list is dropped at every start
        got, _, _ = self.run_it(state(sess("maps", auth=["docs"]), sess("notes")), later=state(restarted, sess("notes")))
        self.assertFalse(got)

    def test_failed_after_the_reconnect_is_not_signed_in(self):
        failed = sess("maps")
        failed["info"]["mcp_failed"] = ["docs"]
        got, _, _ = self.run_it(state(sess("maps", auth=["docs"]), sess("notes")), later=state(failed, sess("notes")))
        self.assertFalse(got)

    def test_an_answer_without_success_does_not_wait_out_the_time(self):
        st = state(sess("maps", auth=["docs"]), sess("notes"))
        due = sess("maps", auth=["docs"])
        due["mcp_reconnect_at"] = [["docs", 1]]
        looks, seen = iter([state(due, sess("notes"))] * 2), []

        def now():
            seen.append(1)
            return next(looks, st)
        got = mcplogincli.reconnect_first(st, "maps", "docs", lambda: True, now, [].append, wait=30, look=0.01)
        self.assertFalse(got)
        self.assertEqual(len(seen), 3)   # the mark went: answered — the next look, not the whole 30 s

    def test_no_token_next_door_asks_nothing(self):
        got, asked, lines = self.run_it(state(sess("maps", auth=["docs"]), sess("notes", auth=["docs"])))
        self.assertEqual((got, asked, lines), (False, [], []))

    def test_a_sleeping_session_is_not_reconnected(self):
        got, asked, _ = self.run_it(state(sess("maps", state="asleep", auth=["docs"]), sess("notes")))
        self.assertEqual((got, asked), (False, []))


class Command(unittest.TestCase):
    """bin/hub's call: the core's refusal of the reconnect is not the command's failure."""

    def test_a_refused_reconnect_leaves_no_failure_and_signs_in_on_a_fresh_state(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "hub")
        loader = importlib.machinery.SourceFileLoader("hub_cli_reconnect", path)
        hub = importlib.util.module_from_spec(importlib.util.spec_from_loader("hub_cli_reconnect", loader))
        loader.exec_module(hub)
        st, fresh = state(sess("maps", auth=["docs"]), sess("notes")), state(sess("maps", auth=["docs"]))

        def put(type, entity=None, data=None, say=True, **_):
            hub.REJECTED.append(7)
            hub.REJECT_WHY[7] = "MCP docs is already reconnecting"
            return 7
        out, core = io.StringIO(), mock.Mock(return_value=True)
        with mock.patch.object(hub, "put", put), mock.patch.object(hub, "current", return_value=fresh), \
                mock.patch.object(hub, "mcp_login_core", core), contextlib.redirect_stdout(out):
            self.assertTrue(hub.mcp_login_first(st, "maps", "docs", None, []))
        self.assertEqual(hub.REJECTED, [])                       # main exits 1 on anything left there
        self.assertIn("already reconnecting", out.getvalue())    # the reason, not a silent fall-through
        self.assertIs(core.call_args[0][0], fresh)


if __name__ == "__main__":
    unittest.main()
