"""`hub mcp login` for a session left waiting while another live session has the server connected (core/mcplogincli): one
token per server in Claude Code — reconnect first, a new sign-in only when that does not bring it up."""
import tests  # noqa: F401 — do not see the machine's settings
import unittest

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

    def test_no_token_next_door_asks_nothing(self):
        got, asked, lines = self.run_it(state(sess("maps", auth=["docs"]), sess("notes", auth=["docs"])))
        self.assertEqual((got, asked, lines), (False, [], []))

    def test_a_sleeping_session_is_not_reconnected(self):
        got, asked, _ = self.run_it(state(sess("maps", state="asleep", auth=["docs"]), sess("notes")))
        self.assertEqual((got, asked), (False, []))


if __name__ == "__main__":
    unittest.main()
