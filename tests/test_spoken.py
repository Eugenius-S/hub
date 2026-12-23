"""The owner's words through the page's voice control (core/spoken.py, spec d4041261 section 4). "sent": spoken and sent by
voice — someone nearby could have said it, so it reaches the very session it names or nothing, answers no card and is no
word of the owner's for `--for`. "draft": dictated, sent by a press — his word, but no answer to a card. One client_id is
one message."""
import tests  # noqa: F401 — keep the machine's settings out
import copy
import json
import unittest
from unittest import mock

from core import daemon, layout, liaison, reducer, spoken, tools, views
from tests.test_minihub_bus import ASK, WEB, Base, by


class Fold(Base):
    def send(self, to, text="add the night map", how="sent", **extra):
        """→ (the refusal or None, the message or None)."""
        why = self.ev("message.received", None, src="web", to=to, text=text, **WEB,
                      **({"spoken": how} if how else {}), **extra)
        return why, self.st["messages"].get(f"m{self.seq}")

    def refused(self, *a, **kw):
        before = copy.deepcopy(self.st["messages"])
        why, msg = self.send(*a, **kw)
        self.assertEqual(getattr(why, "code", None), spoken.CODE, why)
        self.assertIsNone(msg)
        self.assertEqual(self.st["messages"], before)   # nothing went anywhere
        return str(why)

    def card(self, name="notes"):
        self.ev("turn.started", name, marker=None, prompt_head="x")
        self.ev("permission.requested", name, request_id="r1", **ASK)
        self.ev("turn.result", name, text="asked")
        self.ev("turn.stopped", name)
        return self.st["sessions"][name]["asks"][-1]["id"]

    def asks(self, name="notes"):
        return [a["id"] for a in self.st["sessions"][name].get("asks") or []]

    def typed(self, mid):
        return next(a["text"] for a in reversed(self.actions) if a.get("do") == "type" and a.get("message") == mid)


class SentByVoice(Fold):
    def test_it_reaches_the_session_with_the_mark_and_the_rule(self):
        why, msg = self.send("notes")
        self.assertIsNone(why)
        self.assertEqual((msg["session"], msg["spoken"], msg["from_owner"], msg.get("no_tty")), ("notes", "sent", True, None))
        text = self.typed(msg["id"])
        self.assertTrue(text.startswith(f"[hub:{msg['id']} from user, sent by voice: someone nearby could have said it] "), text)
        self.assertIn(spoken.RULE, text)

    def test_it_answers_no_card_and_no_form(self):
        q = self.card()
        _, msg = self.send("notes", "A")
        self.assertEqual((msg.get("answers_question"), msg.get("worded"), self.asks()), (None, None, [q]))
        self.ev("turn.started", "api-x", marker=None, prompt_head="x")
        self.ev("permission.requested", "api-x", request_id="r2", **{**ASK, "interactive": False})
        self.assertEqual(self.st["sessions"]["api-x"]["state"], "dialog")
        _, msg = self.send("api-x", "A")
        self.assertEqual((msg.get("answered_form"), self.st["sessions"]["api-x"]["state"]), (None, "dialog"))

    def test_the_next_card_of_the_turn_goes_through(self):
        """The rule tells the session to ask by a card: `no_card_after_words` must not refuse that very card."""
        self.st["owner"]["no_card_after_words"] = True
        self.card()
        _, msg = self.send("notes", "roll it out")
        self.ev("turn.started", "notes", marker=msg["id"])
        self.ev("permission.requested", "notes", request_id="r3", **ASK)
        self.assertEqual(len(self.asks()), 2)

    def test_it_is_not_the_owners_word_for_a_gate(self):
        _, msg = self.send("hub", "roll it out")
        ref = {"for": msg["id"], **by("hub")}
        for cards in (False, True):
            with self.assertRaises(tools.Rejected) as e:
                tools.owner_word(self.st, ref, 1000 + self.seq, cards=cards)
            self.assertIn(spoken.NOT_HIS, str(e.exception))
        self.assertIn(spoken.NOT_HIS, str(self.ev("message.received", None, to="notes", text="roll it out", **ref)))
        self.assertIn(spoken.NOT_HIS, str(self.ev("delegation.created", None, session="notes", context="x", **ref)))
        self.assertIsNotNone(tools.cited_task(msg))
        # the same words typed are: the gate is as it was
        _, msg = self.send("hub", "roll it out", how=None)
        self.assertEqual(tools.owner_word(self.st, {"for": msg["id"], **by("hub")}, 1000 + self.seq)["message"], msg["id"])

    def test_a_turn_on_it_does_not_arrange_the_owners_groups(self):
        for how, may in (("sent", False), ("draft", True), (None, True)):
            _, msg = self.send("notes", how=how)
            self.ev("turn.started", "notes", marker=msg["id"])
            self.assertEqual(layout.on_his_words(self.st, by("notes")), may, how)
            self.ev("turn.result", "notes", text="done")
            self.ev("turn.stopped", "notes")

    def test_a_command_is_refused(self):
        for text in ("/clear", "  /compact now", "/home/x/maps is the folder"):
            self.assertIn("command", self.refused("notes", text))

    def test_an_aimed_message_is_refused(self):
        q = self.card()
        for extra in ({"card": q}, {"quote": "Which?"}, {"reply_to": "d1"}, {"wake": True}, {"action": True}):
            self.refused("notes", **extra)
        self.assertEqual(self.asks(), [q])

    def test_a_copied_card_is_refused(self):
        self.ev("turn.started", "notes", marker=None, prompt_head="x")
        self.ev("permission.requested", "notes", request_id="r1", tool="AskUserQuestion", interactive=True,
                input={"questions": [{"question": "Send the map to the shared folder?", "options": [{"label": "A"}]}]})
        self.refused("notes", "Send the map to the shared folder? yes")
        self.refused("hub", "Send the map to the shared folder? yes")

    def test_a_session_that_is_gone_or_never_was(self):
        self.st["sessions"]["api-x"]["state"] = "removed"
        self.refused("api-x")
        self.refused("nobody-here")
        self.refused("")

    def test_an_executor_of_a_minihub(self):
        self.raised()
        self.assertIn("notes", self.refused("notes-ci"))
        self.st["sessions"]["notes-ci"]["state"] = "retired"
        self.refused("notes-ci")

    def test_the_liaison(self):
        self.st["sessions"][liaison.NAME] = {**copy.deepcopy(self.st["sessions"]["api-x"]), "name": liaison.NAME}
        self.assertIn("other hubs", self.refused(liaison.NAME))

    def test_an_unknown_value_or_not_the_owner(self):
        self.assertIsNotNone(self.send("notes", how="shouted")[0])
        self.assertIsNotNone(self.ev("message.received", None, to="api-x", text="x", spoken="sent", **by("notes")))


class Dictated(Fold):
    def test_the_owners_word_that_closes_no_card(self):
        q = self.card()
        for extra in ({}, {"card": q}):
            why, msg = self.send("notes", "A", how="draft", **extra)
            self.assertIsNone(why)
            self.assertEqual((msg.get("answers_question"), self.asks()), (None, [q]))
            self.assertEqual(msg["origin"], " from user")   # no "someone nearby": a person pressed Send
        self.assertNotIn(spoken.RULE, msg.get("routing_note") or "")

    def test_it_answers_no_form(self):
        self.ev("turn.started", "notes", marker=None, prompt_head="x")
        self.ev("permission.requested", "notes", request_id="r2", **{**ASK, "interactive": False})
        _, msg = self.send("notes", "A", how="draft")
        self.assertEqual((msg.get("answered_form"), self.st["sessions"]["notes"]["state"]), (None, "dialog"))

    def test_a_copied_card_stays_open(self):
        self.ev("turn.started", "notes", marker=None, prompt_head="x")
        self.ev("permission.requested", "notes", request_id="r1", tool="AskUserQuestion", interactive=True,
                input={"questions": [{"question": "Send the map to the shared folder?", "options": [{"label": "A"}]}]})
        _, msg = self.send("hub", "Send the map to the shared folder? yes", how="draft")
        self.assertEqual((msg["session"], len(self.asks())), ("hub", 1))

    def test_the_hub_may_cite_it_but_not_for_a_card(self):
        q = self.card()
        _, msg = self.send("hub", "roll it out", how="draft")
        ref = {"for": msg["id"], **by("hub")}
        self.assertEqual(tools.owner_word(self.st, ref, 1000 + self.seq, cards=True)["message"], msg["id"])
        self.assertIn("dictated", str(self.ev("message.received", None, to="notes", text="roll it out", card=q, **ref)))
        self.assertEqual(self.asks(), [q])
        self.assertIsNone(self.ev("message.received", None, to="notes", text="roll it out", **ref))


class Around(Fold):
    def test_without_the_field_nothing_changes(self):
        q = self.card()
        data = {"to": "notes", "text": "A", **WEB}
        self.assertIs(spoken.admitted(self.st, data, 0), data)
        _, msg = self.send("notes", "A", how=None)
        self.assertEqual((msg["answers_question"], self.asks()), (q, []))
        self.assertNotIn("spoken", msg)

    def test_the_feed_row_carries_the_mark_only_of_words_sent_by_voice(self):
        for how, want in (("sent", "sent"), ("draft", None), (None, None)):
            _, msg = self.send("notes", how=how)
            ((_, row),) = views._items(self.st, self.events[-1])
            self.assertEqual((row["id"], row.get("spoken")), (msg["id"], want))

    def test_one_number_is_one_message(self):
        self.assertIsNone(self.send("notes", client_id="v-1")[0])
        n = len(self.st["messages"])
        why, _ = self.send("notes", client_id="v-1")
        self.assertEqual((why.code, len(self.st["messages"])), ("duplicate", n))

    def test_the_running_core_says_it_knows_the_field(self):
        self.assertEqual(daemon.Hub.started_data(mock.Mock(app_release=lambda: None, config={}))[spoken.MARK], 1)
        self.assertNotIn(spoken.MARK, self.st)
        self.ev("core.started", None, src="core", spoken=1)
        self.assertTrue(self.st[spoken.MARK])
        self.ev("core.started", None, src="core")   # rolled back to an earlier core
        self.assertNotIn(spoken.MARK, self.st)


class Page(unittest.TestCase):
    def setUp(self):
        from tests.test_web import WebTest
        self.t = WebTest("test_send_goes_to_spool_with_web_channel")
        self.t.setUp()
        self.addCleanup(self.t.tearDown)
        self.t.seed()

    def knows(self):
        self.t.j.append("core.started", None, {"spoken": 1}, src="core")
        self.t.settle()

    def send(self, **body):
        code, out = self.t.req("POST", "/api/send", {"session": "a", "text": "add the night map", **body})
        return code, json.loads(out)

    def messages(self):
        return reducer.fold(reducer.empty(), views.journal.read(self.t.j.path))["messages"]

    def test_accepted_and_a_repeat_is_the_same_message(self):
        self.knows()
        self.t.core_decides()
        code, got = self.send(spoken="sent", client_id="v-1")
        self.assertEqual((code, got["receipt"]), (202, "accepted"))
        code, again = self.send(spoken="sent", client_id="v-1")
        self.assertEqual((code, again["already"], again["id"]), (202, True, got["id"]))
        self.assertEqual([m["spoken"] for m in self.messages().values()], ["sent"])
        code, out = self.t.req("GET", "/api/send/receipt?session=a&client_id=v-1")
        self.assertEqual((code, json.loads(out)["receipt"]), (200, "accepted"))
        code, out = self.t.req("GET", "/api/send/receipt?session=a&client_id=v-2")
        self.assertEqual(json.loads(out)["receipt"], "unknown")

    def test_a_refusal_has_the_code_and_its_reason(self):
        self.knows()
        self.t.core_decides()
        for body in ({"text": "/clear"}, {"session": "nobody-here"}, {"quote": "a line"}):
            code, got = self.send(spoken="sent", client_id="v-1", **body)
            self.assertEqual((code, got["receipt"], got["code"]), (409, "refused", spoken.CODE), body)
            self.assertTrue(got["error"])
        self.assertEqual(self.messages(), {})

    def test_the_field_needs_a_known_value_and_a_number(self):
        self.knows()
        for body in ({"spoken": "shouted", "client_id": "v-1"}, {"spoken": True, "client_id": "v-1"}, {"spoken": "sent"},
                     {"spoken": "draft"}):
            self.assertEqual(self.send(**body)[0], 400, body)

    def test_an_earlier_core_gets_no_words_by_voice(self):
        """The page server was restarted, hubd was not: it would take the words for typed ones and close a card."""
        self.assertNotIn(spoken.FEATURE, json.loads(self.t.req("GET", "/api/snapshot")[1])["features"])
        code, got = self.send(spoken="sent", client_id="v-1")
        self.assertEqual((code, got["code"]), (409, spoken.CODE))
        self.knows()
        self.assertIn(spoken.FEATURE, json.loads(self.t.req("GET", "/api/snapshot")[1])["features"])


del Base   # a base with no tests of its own, not a suite of this module


if __name__ == "__main__":
    unittest.main()
