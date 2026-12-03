"""The liaison needs no memory — its rules are the core's and come with each message (owner q1471777) — yet its turns
carried a median of 231 thousand tokens of an old conversation (four days, the owner's hub). After a turn past
liaison.CLEAR_AT the core types /clear into it, as the owner would: not while its own question is open, not while other
messages wait for it, not twice (spec d2505378, part B, /clear)."""
import tests  # noqa: F401 — keeps the machine's settings out
import unittest

from tests.test_hubbus import need_lib, need_ssh
from tests import test_hubbus_s1 as base
from core import i18n, liaison, views

Q = {"questions": [{"question": "Answer them?", "header": "Answer", "multiSelect": False,
                    "options": [{"label": "Yes", "description": "y"}, {"label": "No", "description": "n"}]}]}


def turn(a, context):
    a.rec("turn.started", {"marker": "x"}, entity=liaison.NAME)
    a.rec("turn.result", {"text": "—", "subtype": "success", "turns": 1, "context": context}, entity=liaison.NAME)


def clears(a):
    return [m for m in a.st["messages"].values() if m.get("session") == liaison.NAME and m.get("text") == "/clear"]


@need_lib
@need_ssh
class Clear(unittest.TestCase):
    def test_a_long_conversation_gets_clear_once(self):
        a = base.LiveHub("Hub A")
        turn(a, liaison.CLEAR_AT - 1)
        self.assertEqual(clears(a), [])
        turn(a, liaison.CLEAR_AT + 1)
        (m,) = clears(a)
        self.assertTrue(m.get("command") and m.get("builtin"))
        self.assertFalse(m.get("from_owner"))
        turn(a, liaison.CLEAR_AT + 2)                     # the /clear on its way: not a second one
        self.assertEqual(len(clears(a)), 1)

    def test_the_feed_row_says_what_the_core_did_and_why(self):
        # the owner saw a bare "/clear" from the core and asked what it was: the message carries the cause and the
        # numbers (`auto`), the row shows them in his language; the text the session gets stays /clear
        a = base.LiveHub("Hub A")
        turn(a, liaison.CLEAR_AT + 1_234)
        (m,) = clears(a)
        self.assertEqual(m["auto"], {"kind": "clear", "context": liaison.CLEAR_AT + 1_234, "limit": liaison.CLEAR_AT})
        row = views.core_row(m, 9, 109, a.st)
        self.assertEqual(row["text"], "/clear")
        self.assertEqual(row["label"], "the core cleared the liaison’s conversation: 62k tokens, the limit is 60k — "
                                       "it needs no memory, its rules come with every message")   # rounded up: 61 234 → 62k
        ru = i18n.tr("ru", "core.views.feed_auto_clear", used=62, limit=60)   # translated, with both numbers filled
        self.assertNotEqual(ru, row["label"])
        self.assertTrue("62" in ru and "60" in ru and "{" not in ru)
        # the unit is the page's own ("thousand" in the language), not a Latin k, as in the page's token counter
        thousand = "".join(chr(c) for c in (0x442, 0x44B, 0x441)) + "."   # the catalog's own abbreviation
        self.assertIn(f"62 {thousand} ", ru)
        self.assertIn(f"60 {thousand} ", ru)
        self.assertNotIn("k", i18n.tr("ru", "core.views.feed_auto_clear", used=62, limit=60).split("—")[0])
        # only the core's own message explains itself this way: a field on anyone else's words is not shown
        self.assertNotIn("label", views.core_row({**m, "origin": "session:maps", "from": {"kind": "session", "name": "maps"}},
                                                 9, 109, a.st))

    def test_a_message_without_the_field_keeps_its_old_row(self):
        old = {"id": "m5", "session": liaison.NAME, "text": "/clear", "origin": "", "command": True, "builtin": True}
        self.assertNotIn("label", views.core_row(old, 9, 109, {}))
        self.assertNotIn("label", views.core_row({**old, "auto": {"kind": "clear", "context": "x"}}, 9, 109, {}))
        self.assertNotIn("label", views.core_row({**old, "auto": "clear"}, 9, 109, {}))

    def test_not_while_its_question_is_open(self):
        a = base.LiveHub("Hub A")
        a.rec("turn.started", {"marker": "x"}, entity=liaison.NAME)
        a.rec("permission.requested", {"request_id": "r1", "tool": "AskUserQuestion", "interactive": True, "input": Q},
              entity=liaison.NAME)
        a.rec("turn.result", {"text": "—", "subtype": "success", "turns": 1, "context": liaison.CLEAR_AT + 1},
              entity=liaison.NAME)
        self.assertEqual(clears(a), [])

    def test_not_while_messages_wait_for_it(self):
        a = base.LiveHub("Hub A")
        a.up("api")
        a.rec("turn.started", {"marker": "x"}, entity=liaison.NAME)
        a.say("api", "please pass this on", bus_to=None)
        a.rec("turn.result", {"text": "—", "subtype": "success", "turns": 1, "context": liaison.CLEAR_AT + 1},
              entity=liaison.NAME)
        self.assertEqual(clears(a), [])

    def test_not_on_a_commands_result_and_the_old_length_goes_with_clear(self):
        a = base.LiveHub("Hub A")
        a.rec("turn.result", {"text": "", "subtype": "success", "turns": 0, "context": liaison.CLEAR_AT + 1},
              entity=liaison.NAME)                      # a built-in command's result (no model turn) never asks for /clear
        self.assertEqual(clears(a), [])
        self.assertEqual(a.st["sessions"][liaison.NAME]["context"], liaison.CLEAR_AT + 1)
        a.rec("session.started", {"source": "clear"}, entity=liaison.NAME)
        self.assertIsNone(a.st["sessions"][liaison.NAME].get("context"))   # a new conversation: not the old length

    def test_not_while_it_holds_an_item_it_took(self):
        a, b, wire = base.acquainted()
        _, bid = base.sent_through(b, a, wire, "hello", session="maps", contact=next(iter(b.bus["contacts"])))
        m = a.bus["inbox"][bid]["message"]
        a.rec("turn.started", {"marker": m}, entity=liaison.NAME)
        a.rec("turn.result", {"text": "—", "subtype": "success", "turns": 1, "context": liaison.CLEAR_AT + 1},
              entity=liaison.NAME)
        self.assertEqual(clears(a), [])                 # b… is open and the liaison read it: its conversation may matter
        a.as_liaison("bus.done_requested", {"inbox": bid})
        turn(a, liaison.CLEAR_AT + 1)
        self.assertEqual(len(clears(a)), 1)

    def test_another_session_is_never_cleared(self):
        a = base.LiveHub("Hub A")
        a.up("api")
        a.rec("turn.started", {"marker": "x"}, entity="api")
        a.rec("turn.result", {"text": "—", "subtype": "success", "turns": 1, "context": 10 * liaison.CLEAR_AT},
              entity="api")
        self.assertEqual([m for m in a.st["messages"].values() if m.get("text") == "/clear"], [])


if __name__ == "__main__":
    unittest.main()
