"""The card "a secret from the owner" (spec d3701002, core/secretcard.py) on the fold: a session asks with `hub secret
ask`, the card is the session's own ask of the core (buttons only), the owner's value comes back as secret.saved with the
card's number — no value anywhere — and the session gets the core's message; «Won't give it», the close button, a repeat,
two sessions on one name, a save after a «No», a save of the same name another way, the liaison and a mini-hub's executor,
the hub in away and a deputy, a card gone stale."""
import tests  # noqa: F401 — do not see the machine's settings
import json
import unittest

from core import askexpired, busstate, owner, reducer, secretcard
from modules.telegram import corecards
from tests.test_minihub import OWNER, Delegating, by

VALUE = "zq" + "9" * 30   # a made-up value: it must show up nowhere in the fold
WEB = {"channel": "web", "owner": True}


class Card(Delegating):
    def ask(self, name="notes", item="gitlab-token", **extra):
        data = {"item": item, "why": "open a merge request", "sites": ["https://gitlab.example.com"], "commands": True,
                **extra}
        return self.ev("secret.asked", name, **data, **by(name))

    def card(self, name="notes", item="gitlab-token"):
        got = [a for a in self.st["sessions"][name].get("asks") or [] if secretcard.is_card(a)
               and a["hubbus"]["item"] == item]
        return got[0] if got else None

    def save(self, card, item="gitlab-token", **extra):
        name = card.split(":")[1]
        return self.ev("secret.saved", name, item=item, changed=["new", "value"], card=card, session=name,
                       sites=["https://gitlab.example.com"], commands=True, via="local", **WEB, **extra)

    def told(self, name="notes", since=0):
        return [m["text"] for m in self.to(name, since)]


class Asking(Card):
    def test_the_card_is_the_sessions_own_buttons_only_card(self):
        self.assertIsNone(self.ask())
        a = self.card()
        self.assertEqual(a["id"], f"q{self.seq}")
        self.assertEqual(a["request_id"], f"secret:notes:{self.seq}")
        q = a["input"]["questions"][0]
        self.assertTrue(q["options_only"])
        self.assertEqual([o["label"] for o in q["options"]], ["Won't give it"])
        self.assertIn("gitlab-token", q["question"])
        self.assertIn("open a merge request", q["question"])
        self.assertEqual(q["secret"]["sites"], ["https://gitlab.example.com"])
        self.assertTrue(q["secret"]["commands"])
        self.assertFalse(q["secret"]["exists"])
        self.assertEqual(a["hubbus"], {"kind": "secret", "labels": {"no": "Won't give it"}, "session": "notes",
                                       "of": "notes", "item": "gitlab-token"})

    def test_a_replace_card_names_what_stays(self):
        self.assertIsNone(self.ask(exists=True, rev="0a1b2c3d", now_sites=["https://gitlab.example.com"],
                                   now_commands=True, now_fields=["otp"], sites=["https://gitlab2.example.com"]))
        q = self.card()["input"]["questions"][0]
        self.assertIn("Replace", q["header"])
        self.assertEqual(q["secret"]["rev"], "0a1b2c3d")
        self.assertEqual(q["secret"]["now_fields"], ["otp"])
        self.assertEqual(q["secret"]["more_sites"], ["https://gitlab2.example.com"])

    def test_asked_again_names_the_open_card(self):
        self.ask()
        first = self.card()["id"]
        why = self.ask()
        self.assertIn(f"card {first} for gitlab-token is already open", why)
        self.assertEqual(len([a for a in self.st["sessions"]["notes"]["asks"] if secretcard.is_card(a)]), 1)
        self.assertIsNone(self.ask(item="npm-token"))   # another name: its own card

    def test_who_may_not_ask(self):
        self.assertIn("a session", self.ev("secret.asked", "notes", item="x-1", why="w", **OWNER))
        self.assertIn("a session", self.ev("secret.asked", "notes", item="x-1", why="w", **by("api-x")))
        self.assertIn("--why", self.ask(why=""))
        self.assertIn("--why", self.ask(why="w" * 201))
        self.assertIn("the name", self.ask(item="no/slash"))
        self.assertIn("--site", self.ask(sites=["ftp:/x"]))

    def test_the_liaison_asks_for_no_secret(self):
        name, data = reducer.liaison.spec("/state")
        self.ev("session.requested", name, session_id="s-l", **data)
        self.ev("session.started", name)
        self.assertTrue(reducer.liaison.is_liaison(self.st, name))
        self.assertTrue(self.ask(name))   # its own boundary (busstate.liaison_refusal) or this card's: no card
        self.assertIsNone(self.card(name))


class Executor(Card):
    def test_a_mini_hubs_executor_asks_its_lead_in_words(self):
        self.minihub(3)
        self.assertIsNone(self.run_task("notes-a"))
        self.start("notes-a")
        why = self.ask("notes-a")
        self.assertIn("executor of the mini-hub notes", why)
        self.assertIn("hub send notes", why)
        self.assertIsNone(self.card("notes-a"))


class Answering(Card):
    def test_the_save_closes_the_card_and_tells_the_session_without_the_value(self):
        self.ask()
        a = self.card()
        since = self.seq
        self.assertIsNone(self.save(a["request_id"]))
        self.assertIsNone(self.card())
        (text,) = self.told(since=since)
        self.assertIn("put the secret gitlab-token", text)
        self.assertIn("https://gitlab.example.com", text)
        self.assertIn("commands: yes", text)
        rec = self.st["sessions"]["notes"]["answered"][-1]
        self.assertEqual((rec["request_id"], rec["how"], rec["by"]), (a["request_id"], "answered", "owner"))
        self.assertNotIn(VALUE, json.dumps(self.st) + json.dumps(self.events))

    def test_a_repeat_of_the_save_tells_nothing_more(self):
        self.ask()
        rid = self.card()["request_id"]
        self.save(rid)
        since = self.seq
        self.assertIsNone(self.save(rid))
        self.assertEqual(self.told(since=since), [])

    def test_the_button_and_the_close_tell_the_session(self):
        self.ask()
        a = self.card()
        q = a["input"]["questions"][0]["question"]
        since = self.seq
        self.assertIsNone(self.ev("permission.answered", "notes", request_id=a["request_id"], behavior="allow",
                                  answers={q: "Won't give it"}, **WEB))
        self.assertIsNone(self.card())
        self.assertIn("declined the secret gitlab-token", self.told(since=since)[0])
        self.ask(item="npm-token")
        b = self.card(item="npm-token")
        since = self.seq
        self.assertIsNone(self.ev("question.dismissed", "notes", request_id=b["request_id"], **WEB))
        self.assertIn("closed the card for npm-token", self.told(since=since)[0])

    def test_words_never_answer_it(self):
        self.ask()
        a = self.card()
        why = self.ev("permission.answered", "notes", request_id=a["request_id"], behavior="allow",
                      answers={a["input"]["questions"][0]["question"]: "here it is " + VALUE}, **by("notes"))
        self.assertTrue(why)   # only the owner answers a core card
        self.assertIsNotNone(self.card())
        since = self.seq
        why = self.ev("permission.answered", "notes", request_id=a["request_id"], behavior="allow",
                      answers={a["input"]["questions"][0]["question"]: "here it is " + VALUE}, **WEB)
        self.assertIn("never by words", why)   # the owner's own words neither: the card stays, nobody is told "declined"
        self.assertIsNotNone(self.card())
        self.assertEqual(self.told(since=since), [])

    def test_a_save_after_the_no_says_after_all(self):
        self.ask()
        a = self.card()
        self.ev("question.dismissed", "notes", request_id=a["request_id"], **WEB)
        since = self.seq
        self.save(a["request_id"])
        (text,) = self.told(since=since)
        self.assertIn("after all", text)
        since = self.seq
        self.save(a["request_id"])   # and its repeat: nothing
        self.assertEqual(self.told(since=since), [])

    def test_one_save_closes_the_cards_of_two_sessions(self):
        self.ask()
        self.ask("api-x")
        mine, theirs = self.card(), self.card("api-x")
        since = self.seq
        self.save(mine["request_id"])
        self.assertIsNone(self.card("api-x"))
        self.assertIn(f"card {theirs['id']}", self.told("api-x", since)[0])
        self.assertIn("put the secret gitlab-token", self.told("api-x", since)[0])

    def test_a_save_another_way_closes_only_with_the_owners_new_value(self):
        self.ask()
        self.ev("secret.saved", None, item="gitlab-token", changed=["note"], **WEB)
        self.assertIsNotNone(self.card())   # a note is no key
        self.ev("secret.saved", "api-x", item="gitlab-token", changed=["value"], by="session", source="stdin",
                **{"channel": "web", "owner": False})
        self.assertIsNotNone(self.card())   # another session's `hub secret add`: the owner still decides
        since = self.seq
        self.ev("secret.saved", None, item="gitlab-token", changed=["value"], **WEB)   # the owner on the tab
        self.assertIsNone(self.card())
        self.assertIn("hub secret list", self.told(since=since)[0])
        self.ask()   # the owner's own `hub secret add` in the terminal (no session, by terminal) closes it too
        self.ev("secret.saved", None, item="gitlab-token", changed=["value"], by="terminal", source="stdin",
                **{"channel": "web", "owner": False})
        self.assertIsNone(self.card())

    def test_a_deny_is_a_no(self):
        self.ask()
        a = self.card()
        since = self.seq
        self.assertIsNone(self.ev("permission.answered", "notes", request_id=a["request_id"], behavior="deny", **WEB))
        self.assertIsNone(self.card())
        self.assertIn("declined the secret gitlab-token", self.told(since=since)[0])

    def test_a_card_number_of_someone_else_is_not_a_save_of_this_card(self):
        self.ask()
        a = self.card()
        self.save(a["request_id"], item="npm-token")   # the card is for gitlab-token
        self.assertIsNotNone(self.card())
        forged = self.ev("secret.saved", "notes", item="gitlab-token", changed=["value"], card=a["request_id"],
                         **by("notes"))
        self.assertIsNone(forged)
        self.assertIsNotNone(self.card(), "a session's save with the card's number is no owner's answer")


class OwnersOwn(Card):
    def test_the_hub_in_away_and_a_deputy_do_not_take_it(self):
        self.ask()
        a = self.card()
        self.assertIsNone(self.ev("owner.away", None, hours=None, **OWNER))
        why = self.ev("permission.answered", "notes", request_id=a["request_id"], behavior="allow", why="the owner is away",
                      answers={a["input"]["questions"][0]["question"]: "Won't give it"}, **by("hub"))
        self.assertTrue(why)   # the hub does not answer it for the owner
        self.assertIsNotNone(self.card())
        self.assertTrue(busstate.is_card(a))   # deputyroute.bus_gate: no deputy

    def test_stale_it_is_raised_with_its_own_row_and_asked_again_replaces_it(self):
        self.ask()
        a = self.card()
        later = a["since"] + owner.ASK_TTL + 5
        self.assertEqual([c["id"] for c, _ in askexpired.stale(self.st["sessions"]["notes"], later,
                                                                 self.st["delegations"])], [a["id"]])
        self.assertIn("hub secret ask gitlab-token", askexpired.question(a))
        self.assertIn("never with a form", askexpired.question(a))
        old_key = f"q:notes:{a['request_id']}"
        self.st["owner"]["reminders"][old_key] = 1   # a reminder of the stale card came due (owner.remind)
        self.assertIsNone(self.ev("secret.asked", "notes", ts=later, item="gitlab-token", why="again",
                                  **by("notes")))
        cards = [x for x in self.st["sessions"]["notes"]["asks"] if secretcard.is_card(x)]
        self.assertEqual([c["id"] for c in cards], [f"q{self.seq}"])
        self.assertNotIn(old_key, self.st["owner"]["reminders"])   # the replaced card's reminder goes with it


class Telegram(Card):
    def test_the_bot_shows_it_and_drops_the_buttons_of_every_card_the_core_closed(self):
        closed = []

        class Bot:
            st = {"asks": {}}

            def close_ask(self, name, data, seq=None, rejected=False):
                closed.append((name, data["request_id"]))
                next(a for a in self.st["asks"].values() if a["request_id"] == data["request_id"])["done"] = True
        bot = Bot()
        self.ask()
        self.ask("api-x")
        mine, theirs = self.card(), self.card("api-x")
        kind, name, data = corecards.core_card(bot, self.st, "secret.asked", {}, {"seq": self.seq})
        self.assertEqual((kind, name, data["request_id"]), ("permission.requested", "api-x", theirs["request_id"]))
        self.assertTrue(data["input"]["questions"][0]["options_only"])
        for i, (who, a) in enumerate((("notes", mine), ("api-x", theirs))):   # the bot shows both
            bot.st["asks"][str(i)] = {"session": who, "request_id": a["request_id"]}
        self.save(mine["request_id"])   # one save on the page closes both in the core
        self.assertIsNone(corecards.core_card(bot, self.st, "secret.saved", {"card": mine["request_id"],
                                                                             "item": "gitlab-token"}, {"seq": self.seq}))
        self.assertEqual(sorted(closed), sorted([("notes", mine["request_id"]), ("api-x", theirs["request_id"])]))
        closed.clear()
        corecards.core_card(bot, self.st, "secret.saved", {"item": "x"}, {"seq": 99})
        self.assertEqual(closed, [])   # nothing open is closed twice

    def test_the_bot_names_the_cards_own_key_leaves_other_closings_to_its_sweep_and_waits_for_its_outbox(self):
        lines = []

        class Bot:
            outbox = []
            st = {"asks": {}}

            def close_ask(self, name, data, seq=None, rejected=False):
                lines.append((data["request_id"], data["answers"][""]))
        bot = Bot()
        self.ask()
        self.ask(item="aws-key")
        token, aws = self.card(), self.card(item="aws-key")
        bot.st["asks"] = {"1": {"session": "notes", "request_id": token["request_id"]},
                          "2": {"session": "notes", "request_id": aws["request_id"]}}
        self.ev("question.withdrawn", "notes", request_id=aws["request_id"], **by("notes"))   # gone, not by a value
        self.save(token["request_id"])
        bot.outbox = ["a half-sent event"]
        corecards.core_card(bot, self.st, "secret.saved", {"item": "other"}, {"seq": self.seq})
        self.assertEqual(lines, [])   # the outbox holds an event: later
        bot.outbox = []
        corecards.core_card(bot, self.st, "secret.saved", {"item": "other"}, {"seq": self.seq})
        self.assertEqual(lines, [(token["request_id"], "🔑 gitlab-token")])   # its own name; the withdrawn one: the sweep's


class Command(unittest.TestCase):
    """`hub secret ask` (modules/secrets/askcli.py): a session's fact with the vault's metadata, never a value."""

    def setUp(self):
        import os
        import tempfile
        self.state = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.state, True)
        self.spool = os.path.join(self.state, "spool")

    def run_ask(self, argv, session="maps", items=None, status="ok", on=True):
        import contextlib
        import io
        from unittest import mock
        from modules.secrets import askcli, vault
        out = io.StringIO()
        with mock.patch.object(vault, "status", lambda s: status), \
                mock.patch.object(vault, "items", lambda s: items or {}), contextlib.redirect_stdout(out):
            code = askcli.main(argv, {"secrets": {"enabled": on}}, session, self.state, wait=0)
        return code, out.getvalue()

    def facts(self):
        import os
        if not os.path.isdir(self.spool):
            return []
        return [json.load(open(os.path.join(self.spool, n))) for n in sorted(os.listdir(self.spool))]

    def test_the_fact_names_the_request_and_what_is_there(self):
        code, out = self.run_ask(["gitlab-token", "--why", "open a MR", "--site", "gitlab.example.com", "--commands"],
                                 items={"gitlab-token": {"rev": "0a1b2c3d", "sites": ["https://gitlab.example.com"],
                                                         "commands": False, "fields": [
                                                             {"key": "password", "main": True}, {"key": "otp"}]}})
        self.assertEqual(code, 0)
        self.assertIn("the core has not answered yet", out)
        (f,) = self.facts()
        self.assertEqual((f["type"], f["entity"], f["src"]), ("secret.asked", "maps", "session"))
        d = f["data"]
        self.assertEqual((d["item"], d["why"], d["sites"], d["commands"], d["exists"], d["rev"], d["now_fields"]),
                         ("gitlab-token", "open a MR", ["https://gitlab.example.com"], True, True, "0a1b2c3d", ["otp"]))
        self.assertEqual((d["channel"], d["owner"], d["sender"]), ("session", False, "maps"))

    def test_refusals_before_any_fact(self):
        self.assertEqual(self.run_ask(["x-1"])[0], 2)                               # no --why
        self.assertEqual(self.run_ask(["x-1", "--why", "w"], session=None)[0], 2)   # the terminal, a plugin
        self.assertEqual(self.run_ask(["x-1", "--why", "w"], on=False)[0], 2)
        code, out = self.run_ask(["x-1", "--why", "w"], status="lost")
        self.assertEqual(code, 2)
        self.assertIn("lost", out)
        self.assertEqual(self.run_ask(["x-1", "--why", "w", "--site", "ftp://x"])[0], 2)
        self.assertEqual(self.facts(), [])


class OldJournal(unittest.TestCase):
    def test_the_old_secret_facts_fold_as_before(self):
        st, seq = reducer.empty(), 0
        evs = [("secret.requested", "maps", {"item": "aws", "origin": "https://a.example.com"}),
               ("secret.filled", "maps", {"item": "aws", "origin": "https://a.example.com"}),
               ("secret.saved", None, {"item": "aws", "changed": ["note"], **WEB}),
               ("secret.removed", None, {"item": "gone", **WEB})]
        for kind, ent, data in evs:
            seq += 1
            st, _, why = reducer.reduce(st, {"seq": seq, "ts": 1000 + seq, "type": kind, "entity": ent, "data": data})
            self.assertIsNone(why, kind)
        self.assertEqual(st["secrets_last"]["aws"]["outcome"], "ok")


if __name__ == "__main__":
    unittest.main()
