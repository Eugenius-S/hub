"""A lead's tools and its executors (core/tools.lead_of). An executor is born with its raiser's set; after the bring-up
the same holds: what the lead holds passes to its executor without the owner, and the owner's card for an executor's
tool is its lead's — the lead gets it once, its executors from it. The journal of 09.12: a mini-hub without tools, three
of its executors each asked for conduit, and the owner got a card for every one of them."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from core import executors, owner, reducer
from tests.test_executors import OWNER, by

CATALOG = {"conduit": {"kind": "mcp", "risk": ["owner-data", "prod"]},
           "mail": {"kind": "mcp", "risk": ["owner-data"]},
           "stripe": {"kind": "mcp", "risk": ["money"], "only": ["maps"]},
           "stripe-own": {"kind": "mcp", "risk": ["money"], "only": ["maps-a"]},
           "tg": {"kind": "mcp", "risk": ["external"], "exclusive": True},
           "notes@kit": {"kind": "plugin", "risk": []}}


class Live:
    """A session of the test's current state (a fold returns a new state: a dict taken earlier is stale)."""

    def __init__(self, test, name):
        self.test, self.name = test, name

    def __getitem__(self, key):
        return self.test.st["sessions"][self.name][key]

    def __setitem__(self, key, value):
        self.test.st["sessions"][self.name][key] = value


class Lead(unittest.TestCase):
    def setUp(self):
        self.st, self.seq, self.actions = reducer.empty(), 0, []
        self.ev("core.started", None, lead_tools=2)
        self.ev("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        self.ev("session.started", "hub")
        for name in ("maps", "docs"):
            self.ev("session.requested", name, cwd=f"/{name}", session_id=f"s-{name}", role="agent", **OWNER)
            self.ev("session.started", name)
        self.ev("catalog.loaded", tools=CATALOG)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type,
                                                      "entity": entity, "data": data})
        self.actions += acts
        return why

    def raise_(self, name, by_="maps", **extra):
        self.assertIsNone(self.ev("task.run_requested", name, task="count the shops", **by(by_), **extra))
        for type, entity, data in executors.events_for(self.st, name, self.st["runs"][name], cwd=f"/{by_}/x",
                                                       worktree=None):
            self.assertIsNone(self.ev(type, entity, **data), (type, data))
        self.ev("session.started", name)
        return Live(self, name)

    def owner_gives(self, name, tool):
        self.assertIsNone(self.ev("tools.granted", name, tool=tool, **OWNER))

    def cards(self):
        return sorted((s, q.split(":tool:")[1]) for q, s, _, _ in owner.questions(self.st) if ":tool:" in q)

    def to(self, who, since):
        return [m for m in self.st["messages"].values() if m["session"] == who and int(m["id"][1:].split("x")[0]) > since]

    def reqs(self, name):
        return [(r["tool"], r["state"], r.get("lead")) for r in self.st["sessions"][name]["requests"]]

    # --- the lead holds it -----------------------------------------------------------------------------------------

    def test_a_request_for_the_leads_tool_is_granted_without_a_card_or_the_hub(self):
        a = self.raise_("maps-a")
        self.owner_gives("maps", "conduit")
        mark = self.seq
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="conduit", why="read the orders", **by("maps-a")))
        self.assertIn("conduit", a["tools"])
        self.assertEqual(self.reqs("maps-a"), [("conduit", "granted", "maps")])
        self.assertEqual(self.cards(), [])
        self.assertEqual(self.to("hub", mark), [])
        self.assertTrue(a["respawn_now"])                                   # it asked and waits: restarts with it

    def test_the_lead_grants_its_tool_to_its_executor(self):
        a = self.raise_("maps-a")
        self.owner_gives("maps", "conduit")
        self.assertIsNone(self.ev("tools.granted", "maps-a", tool="conduit", **by("maps")))
        self.assertIn("conduit", a["tools"])
        self.assertEqual(self.cards(), [])

    def test_an_executor_born_after_the_lead_has_it_asks_nothing(self):
        self.owner_gives("maps", "conduit")
        self.assertIsNone(self.ev("task.run_requested", "maps-b", task="count", tools=["conduit"], **by("maps")))
        self.assertEqual(self.st["runs"]["maps-b"]["ask"], [])
        self.assertEqual(self.st["runs"]["maps-b"]["tools"], ["conduit"])

    def test_another_leads_executor_does_not_get_it(self):
        self.owner_gives("maps", "conduit")
        d = self.raise_("docs-a", by_="docs")
        self.assertIsNone(self.ev("tools.granted", "docs-a", tool="conduit", **by("maps")))
        self.assertNotIn("conduit", d["tools"])
        self.assertEqual(self.cards(), [("docs", "conduit")])               # the card is its own lead's
        self.assertIsNone(self.ev("tools.requested", "docs-a", tool="mail", why="x", **by("docs-a")))
        self.assertNotIn("mail", d["tools"])

    def test_the_hubs_executor_keeps_the_old_way(self):
        h = self.raise_("hub-a", by_="hub")
        mark = self.seq
        self.assertIsNone(self.ev("tools.requested", "hub-a", tool="conduit", why="x", **by("hub-a")))
        self.assertEqual(self.reqs("hub-a"), [("conduit", "requested", None)])
        self.assertTrue([m for m in self.to("hub", mark) if "hub-a asks for the tool conduit" in m["text"]])
        self.ev("tools.granted", "hub-a", tool="conduit", **by("hub"))
        self.assertEqual(self.cards(), [("hub-a", "conduit")])
        self.assertNotIn("conduit", h["tools"])

    # --- the lead does not have it: it decides, the card is its own -----------------------------------------------

    def test_a_request_the_lead_cannot_answer_goes_to_the_lead_not_the_hub(self):
        a = self.raise_("maps-a")
        mark = self.seq
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="mail", why="ask a colleague", **by("maps-a")))
        self.assertEqual(self.reqs("maps-a"), [("mail", "requested", "maps")])
        self.assertEqual(self.to("hub", mark), [])
        (note,) = self.to("maps", mark)
        self.assertIn("maps-a asks for mail: ask a colleague", note["text"])
        self.assertIn('hub tools request mail "<why>"', note["text"])
        # the lead asks for itself: the hub, then one card — the lead's
        self.assertIsNone(self.ev("tools.requested", "maps", tool="mail", why="maps-a asks a colleague", **by("maps")))
        self.assertIsNone(self.ev("tools.granted", "maps", tool="mail", **by("hub")))
        self.assertEqual(self.cards(), [("maps", "mail")])
        b = self.raise_("maps-b")                                          # a second one asks while the card waits
        self.assertIsNone(self.ev("tools.requested", "maps-b", tool="mail", why="too", **by("maps-b")))
        self.assertEqual(self.cards(), [("maps", "mail")])
        self.assertIsNone(self.ev("tools.approved", "maps", tool="mail", **OWNER))
        self.assertEqual((("mail" in a["tools"]), ("mail" in b["tools"])), (True, True))
        self.assertEqual(self.reqs("maps-a"), [("mail", "granted", "maps")])
        self.assertTrue(a["respawn_now"] and a["dirty"])
        self.assertEqual(self.cards(), [])

    def test_a_grant_to_the_executor_puts_the_card_on_the_lead(self):
        a = self.raise_("maps-a")
        b = self.raise_("maps-b")
        self.assertIsNone(self.ev("tools.granted", "maps-a", tool="mail", **by("hub")))
        self.assertIsNone(self.ev("tools.granted", "maps-b", tool="mail", **by("hub")))
        self.assertEqual(self.cards(), [("maps", "mail")])                  # one card for both
        self.assertEqual(self.reqs("maps-a"), [("mail", "requested", "maps")])
        self.assertIsNone(self.ev("tools.approved", "maps", tool="mail", **OWNER))
        self.assertEqual(("mail" in a["tools"], "mail" in b["tools"], "mail" in self.st["sessions"]["maps"]["tools"]),
                         (True, True, True))

    def test_task_run_tools_the_lead_lacks_is_the_leads_card(self):
        b = self.raise_("maps-b", tools=["mail"])
        self.assertEqual(self.cards(), [("maps", "mail")])
        self.assertEqual(self.reqs("maps-b"), [("mail", "requested", "maps")])
        (d,) = [d for d in self.st["delegations"].values() if d["session"] == "maps-b"]
        self.assertIn("Waiting for the owner's yes: mail", d["context"])
        self.assertIn("maps-b: count the shops", self.st["sessions"]["maps"]["requests"][0]["why"])
        self.assertIsNone(self.ev("tools.approved", "maps", tool="mail", **OWNER))
        self.assertIn("mail", b["tools"])

    def test_the_owner_refuses_the_lead_and_the_waiting_executor_is_told(self):
        a = self.raise_("maps-a")
        self.ev("tools.granted", "maps-a", tool="mail", **by("hub"))
        mark = self.seq
        self.assertIsNone(self.ev("tools.denied", "maps", tool="mail", reason="not now", **OWNER))
        self.assertEqual(self.reqs("maps-a"), [("mail", "denied", "maps")])
        self.assertNotIn("mail", a["tools"])
        self.assertTrue([m for m in self.to("maps-a", mark) if "maps did not get mail: not now" in m["text"]])

    def test_the_lead_refuses_its_executor(self):
        self.raise_("maps-a")
        self.ev("tools.requested", "maps-a", tool="mail", why="x", **by("maps-a"))
        self.assertIsNone(self.ev("tools.denied", "maps-a", tool="mail", reason="not for this task", **by("maps")))
        self.assertEqual(self.reqs("maps-a"), [("mail", "denied", "maps")])

    def test_a_sleeping_executor_gets_it_without_a_wake(self):
        a = self.raise_("maps-a")
        self.ev("tools.requested", "maps-a", tool="mail", why="x", **by("maps-a"))
        a["state"] = "asleep"
        self.ev("tools.requested", "maps", tool="mail", why="x", **by("maps"))
        self.ev("tools.granted", "maps", tool="mail", **by("hub"))
        n = len(self.actions)
        self.assertIsNone(self.ev("tools.approved", "maps", tool="mail", **OWNER))
        self.assertEqual((a["tools"][-1], self.reqs("maps-a")[-1][1]), ("mail", "granted"))
        self.assertFalse([x for x in self.actions[n:] if x.get("session") == "maps-a"])

    # --- revocation, only, one for all, drop_tools, an old core ----------------------------------------------------

    def test_a_revoke_from_the_lead_takes_it_from_its_executors(self):
        self.owner_gives("maps", "conduit")
        a = self.raise_("maps-a")                                           # born with it
        c = self.raise_("maps-c")
        c["tools"].remove("conduit")
        self.assertIsNone(self.ev("tools.requested", "maps-c", tool="conduit", why="x", **by("maps-c")))
        o = self.raise_("maps-o")
        o["tools"].remove("conduit")
        self.owner_gives("maps-o", "conduit")                               # the owner's own decision for it
        n = len(self.actions)
        self.assertIsNone(self.ev("tools.revoked", "maps", tool="conduit", **by("hub")))
        self.assertEqual(("conduit" in a["tools"], "conduit" in c["tools"], "conduit" in o["tools"]),
                         (False, False, True))
        released = {x["session"] for x in self.actions[n:] if x["do"] == "release"}   # at once, without it
        self.assertEqual(released & {"maps-a", "maps-c", "maps-o"}, {"maps-a", "maps-c"})

    def test_only_naming_the_lead_covers_its_executors(self):
        a = self.raise_("maps-a")
        self.owner_gives("maps", "stripe")
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="stripe", why="x", **by("maps-a")))
        self.assertIn("stripe", a["tools"])
        d = self.raise_("docs-a", by_="docs")
        self.assertIn("granted only to: maps", self.ev("tools.requested", "docs-a", tool="stripe", why="x",
                                                       **by("docs-a")))
        self.assertNotIn("stripe", d["tools"])

    def test_only_naming_the_executor_keeps_the_old_way(self):
        self.raise_("maps-a")
        mark = self.seq
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="stripe-own", why="x", **by("maps-a")))
        self.assertEqual(self.reqs("maps-a"), [("stripe-own", "requested", None)])
        self.assertTrue(self.to("hub", mark))
        self.ev("tools.granted", "maps-a", tool="stripe-own", **by("hub"))
        self.assertEqual(self.cards(), [("maps-a", "stripe-own")])

    def test_one_for_all_stays_out(self):
        self.owner_gives("maps", "tg")
        a = self.raise_("maps-a")
        a["tools"].remove("tg")
        mark = self.seq
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="tg", why="x", **by("maps-a")))
        self.assertEqual(self.reqs("maps-a"), [("tg", "requested", None)])
        self.assertTrue(self.to("hub", mark))
        self.assertIn("tg", self.st["sessions"]["maps"]["tools"])

    def test_a_dropped_tool_passes_by_the_leads_name_only(self):
        self.ev("owner.settings", None, timezone="UTC", drop_tools={"maps": ["conduit"]}, channel="core")
        self.owner_gives("maps", "conduit")
        a = self.raise_("maps-a")
        self.assertNotIn("conduit", a["tools"])                             # not inherited
        mark = self.seq
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="conduit", why="x", **by("maps-a")))
        self.assertNotIn("conduit", a["tools"])
        (note,) = self.to("maps", mark)
        self.assertIn("hub tools grant maps-a conduit", note["text"])
        self.assertIsNone(self.ev("tools.granted", "maps-a", tool="conduit", **by("maps")))
        self.assertIn("conduit", a["tools"])

    def test_a_dropped_tool_waits_for_the_leads_word_through_a_bring_up(self):
        # the executor asked, the lead was told to grant or refuse; a bring-up (of either) before it answers is not its
        # answer: the tool does not pass by itself
        self.ev("owner.settings", None, timezone="UTC", drop_tools={"maps": ["conduit"]}, channel="core")
        self.owner_gives("maps", "conduit")
        a = self.raise_("maps-a")
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="conduit", why="x", **by("maps-a")))
        self.ev("session.started", "maps-a")
        self.ev("session.started", "maps")
        self.assertNotIn("conduit", a["tools"])
        self.assertEqual(self.reqs("maps-a"), [("conduit", "requested", "maps")])
        self.assertIsNone(self.ev("tools.denied", "maps-a", tool="conduit", **by("maps")))   # the lead can still refuse
        # a core of the first rules (lead_tools=1) passed it at a bring-up: its journal folds so
        self.ev("core.started", None, lead_tools=1)
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="conduit", why="x", **by("maps-a")))
        self.ev("session.started", "maps-a")
        self.assertIn("conduit", a["tools"])

    def test_a_dropped_tool_the_lead_asked_for_passes_when_it_lands_without_a_grant(self):
        # the lead lacked it and was asked to get it for itself: once it has it (here a request closed as "had"), the
        # executor waiting on it gets it, dropped or not — the lead asked on its behalf
        self.ev("owner.settings", None, timezone="UTC", drop_tools={"maps": ["conduit"]}, channel="core")
        a = self.raise_("maps-a")
        self.ev("tools.requested", "maps-a", tool="conduit", why="x", **by("maps-a"))
        self.ev("tools.requested", "maps", tool="conduit", why="x", **by("maps"))
        self.st["sessions"]["maps"]["tools"].append("conduit")
        self.ev("session.started", "maps")
        self.assertIn("conduit", a["tools"])

    def test_a_base_tool_is_not_the_leads_to_decide(self):
        # every session has a base tool: the executor's request takes the old way, not a "you do not have it" to its lead
        self.ev("catalog.loaded", tools={**CATALOG, "kit": {"kind": "plugin", "risk": [], "base": True}})
        self.raise_("maps-a")
        mark = self.seq
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="kit", why="x", **by("maps-a")))
        self.assertEqual(self.to("maps", mark), [])
        self.assertEqual(self.reqs("maps-a"), [("kit", "requested", None)])
        self.assertTrue([m for m in self.to("hub", mark) if "maps-a asks for the tool kit" in m["text"]])
        self.ev("core.started", None, lead_tools=1)   # the first rules sent it to the lead: their journal folds so
        self.raise_("maps-b")
        self.assertIsNone(self.ev("tools.requested", "maps-b", tool="kit", why="x", **by("maps-b")))
        self.assertEqual(self.reqs("maps-b"), [("kit", "requested", "maps")])

    def test_a_dropped_tool_the_hub_grants_is_the_owners_card_for_the_executor(self):
        # the lead has it and does not pass it by itself: no lead card to wait on (it has it), the old card
        self.ev("owner.settings", None, timezone="UTC", drop_tools={"maps": ["conduit"]}, channel="core")
        self.owner_gives("maps", "conduit")
        self.raise_("maps-a")
        self.assertIsNone(self.ev("tools.granted", "maps-a", tool="conduit", **by("hub")))
        self.assertEqual(self.cards(), [("maps-a", "conduit")])

    def test_the_hubs_tool_does_not_close_its_executors_card(self):
        self.raise_("hub-a", by_="hub")
        self.ev("tools.granted", "hub-a", tool="mail", **by("hub"))
        self.assertEqual(self.cards(), [("hub-a", "mail")])
        self.owner_gives("hub", "mail")
        self.assertEqual(self.cards(), [("hub-a", "mail")])                  # still his to answer

    def test_a_queued_run_whose_lead_lost_the_tool_asks_at_bring_up(self):
        self.owner_gives("maps", "conduit")
        self.assertIsNone(self.ev("task.run_requested", "maps-x", task="count", tools=["conduit"], **by("maps")))
        self.assertEqual(self.st["runs"]["maps-x"]["ask"], [])
        self.ev("tools.revoked", "maps", tool="conduit", **by("hub"))
        for type, entity, data in executors.events_for(self.st, "maps-x", self.st["runs"]["maps-x"], cwd="/maps/x",
                                                       worktree=None):
            self.assertIsNone(self.ev(type, entity, **data))
        self.assertNotIn("conduit", self.st["sessions"]["maps-x"]["tools"])
        self.assertEqual(self.cards(), [("maps", "conduit")])

    def test_the_owners_own_grant_to_a_waiting_executor_survives_the_leads_revoke(self):
        a = self.raise_("maps-a")
        self.ev("tools.requested", "maps-a", tool="mail", why="x", **by("maps-a"))
        self.owner_gives("maps-a", "mail")
        self.owner_gives("maps", "mail")
        self.ev("tools.revoked", "maps", tool="mail", **by("hub"))
        self.assertIn("mail", a["tools"])

    def test_waiting_on_a_lead_that_has_not_asked_is_not_the_owners_yes(self):
        self.raise_("maps-a")
        self.ev("tools.requested", "maps-a", tool="mail", why="x", **by("maps-a"))
        self.ev("delegation.created", None, session="maps-a", context="T2", **by("maps"))
        d = max((d for d in self.st["delegations"].values() if d["session"] == "maps-a"), key=lambda d: d["created"])
        self.assertNotIn("Waiting for the owner's yes", d.get("context") or "")
        self.ev("tools.requested", "maps", tool="mail", why="x", **by("maps"))
        self.ev("tools.granted", "maps", tool="mail", **by("hub"))
        self.ev("delegation.created", None, session="maps-a", context="T3", **by("maps"))
        d = max((d for d in self.st["delegations"].values() if d["session"] == "maps-a"), key=lambda d: d["created"])
        self.assertIn("Waiting for the owner's yes: mail", d["context"])

    def test_only_naming_the_lead_is_no_way_around_it_while_the_lead_lacks_it(self):
        self.ev("catalog.loaded", tools={**CATALOG, "wiki": {"kind": "mcp", "risk": [], "only": ["maps"]}})
        a = self.raise_("maps-a")
        self.assertIn("granted only to: maps", self.ev("tools.granted", "maps-a", tool="wiki", **by("hub")))
        self.assertNotIn("wiki", a["tools"])

    def test_a_lead_that_has_not_asked_does_not_hold_its_executors_reminders(self):
        from core import tools
        self.raise_("maps-a")
        self.ev("tools.requested", "maps-a", tool="mail", why="x", **by("maps-a"))
        s = self.st["sessions"]["maps-a"]
        (r,) = s["requests"]
        self.assertFalse(tools.waits(self.st, s, r))                        # maps has not asked: reminders go on
        self.ev("tools.requested", "maps", tool="mail", why="x", **by("maps"))
        s = self.st["sessions"]["maps-a"]
        self.assertTrue(tools.waits(self.st, s, s["requests"][0]))

    def test_a_lead_that_got_it_without_a_grant_event_passes_it_on(self):
        # its request closed as "had" (a revive, a bring-up with the set): the executors waiting on it get it too
        a = self.raise_("maps-a")
        self.ev("tools.requested", "maps-a", tool="mail", why="x", **by("maps-a"))
        self.ev("tools.requested", "maps", tool="mail", why="x", **by("maps"))
        self.st["sessions"]["maps"]["tools"].append("mail")
        self.ev("session.started", "maps")
        self.assertIn("mail", a["tools"])

    def test_a_sleeping_executor_is_told_with_its_next_message(self):
        a = self.raise_("maps-a")
        self.ev("tools.requested", "maps-a", tool="mail", why="x", **by("maps-a"))
        a["state"] = "asleep"
        self.ev("tools.requested", "maps", tool="mail", why="x", **by("maps"))
        self.ev("tools.granted", "maps", tool="mail", **by("hub"))
        mark = self.seq
        self.ev("tools.approved", "maps", tool="mail", **OWNER)
        (note,) = self.to("maps-a", mark)
        self.assertTrue(note.get("fyi"))
        self.assertIn("maps connected mail while the process was not up", note["text"])

    def test_a_request_waiting_on_a_gone_lead_can_be_made_again(self):
        self.raise_("maps-a")
        self.ev("tools.requested", "maps-a", tool="mail", why="x", **by("maps-a"))
        self.st["sessions"]["maps"]["state"] = "removed"
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="mail", why="x", **by("maps-a")))
        self.assertEqual([r[1] for r in self.reqs("maps-a")], ["denied", "requested"])

    def test_an_earlier_cores_facts_fold_by_its_rules(self):
        self.ev("core.started", None)                                       # a core without the mark (a rollback)
        a = self.raise_("maps-a")
        self.owner_gives("maps", "conduit")
        mark = self.seq
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="conduit", why="x", **by("maps-a")))
        self.assertEqual(self.reqs("maps-a"), [("conduit", "requested", None)])
        self.assertNotIn("conduit", a["tools"])
        self.assertTrue(self.to("hub", mark))


class ShownByAnEarlierCore(Lead):
    """The journal of 16.12: hubd ran the core of the day before (no check of what the owner was shown), the page's server
    had just been restarted on the new one. An executor asked for conduit, its lead asked the hub, the hub granted it — a
    card for the owner. The page sent his press with the card's request id; hubd granted. The page's reader had taken the
    state from hubd's file — a request without an id, made by the earlier core — and folded the press by its own rules:
    "nothing waits for the owner", in place, on a fact the core accepted. Its snapshot kept the card and the band "waits
    for you"; every press after that the core refused, and the card stayed until hubd's file passed the press."""

    def card_up(self):
        a = self.raise_("maps-a")
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="conduit", why="check the stage", **by("maps-a")))
        self.assertIsNone(self.ev("tools.requested", "maps", tool="conduit", why="for maps-a", **by("maps")))
        self.assertIsNone(self.ev("tools.granted", "maps", tool="conduit", **by("hub")))
        self.assertEqual(self.cards(), [("maps", "conduit")])
        return a, self.seq

    def press(self, known=None, **shown):
        from core import toolsuggest
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {
            "seq": self.seq, "ts": 1000 + self.seq, "type": "tools.approved", "entity": "maps",
            "data": {"tool": "conduit", "fp": toolsuggest.fingerprint(self.st, "conduit"), **shown,
                     "channel": "web", "owner": True}}, known)
        return why, acts

    def test_a_press_the_earlier_core_accepted_closes_the_card_in_the_pages_reader(self):
        a, rid = self.card_up()
        for r in self.st["sessions"]["maps"]["requests"]:
            r.pop("rid", None)   # the state as the earlier core wrote it into its file: its requests have no id
        why, _ = self.press(known="accepted", rid=rid)
        self.assertIsNone(why)
        self.assertIn("conduit", self.st["sessions"]["maps"]["tools"])
        self.assertIn("conduit", a["tools"])
        self.assertEqual(self.reqs("maps"), [("conduit", "granted", None)])
        self.assertEqual(self.reqs("maps-a"), [("conduit", "granted", "maps")])
        self.assertEqual(self.cards(), [])
        # the press again, on a card a page still showed: refused, no bring-up of either session
        mark = len(self.actions)
        for _ in range(3):
            why, acts = self.press()
            self.assertIn("nothing waits", str(why))
            self.assertEqual(acts, [])
        self.assertEqual(self.actions[mark:], [])

    # a core that checks keeps refusing a press on a card the owner did not see: a lead's card has no id, so a request
    # without one is no sign of an earlier core

    def test_a_current_core_refuses_a_stale_press_on_the_leads_card_that_replaced_it(self):
        self.ev("core.started", None, lead_tools=2, tools_self=1)
        self.raise_("maps-a")
        self.assertIsNone(self.ev("tools.requested", "maps", tool="conduit", why="x", **by("maps")))
        self.assertIsNone(self.ev("tools.granted", "maps", tool="conduit", **by("hub")))
        rid = self.seq
        self.assertIsNone(self.ev("tools.denied", "maps", tool="conduit", channel="web", owner=True))
        # the executor asks, the hub grants: its lead's card, made without an id
        self.assertIsNone(self.ev("tools.requested", "maps-a", tool="conduit", why="y", **by("maps-a")))
        self.assertIsNone(self.ev("tools.granted", "maps-a", tool="conduit", **by("hub")))
        self.assertEqual(self.cards(), [("maps", "conduit")])
        why, _ = self.press(rid=rid)   # a page still showing the first card
        self.assertIn("nothing waits", str(why))
        self.assertNotIn("conduit", self.st["sessions"]["maps"]["tools"])

    def test_a_current_core_still_refuses_a_press_on_a_replaced_request(self):
        self.ev("core.started", None, lead_tools=2, tools_self=1)
        _, rid = self.card_up()
        why, _ = self.press(rid=rid - 1)
        self.assertIn("nothing waits", str(why))
        self.assertEqual(self.cards(), [("maps", "conduit")])


if __name__ == "__main__":
    unittest.main()
