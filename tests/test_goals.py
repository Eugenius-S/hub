"""Goals (core/goals.py): the owner's word to a working session opens a goal anchored at his message; the lead names a
term (`hub goal`) or the fallback term holds, and
when the term passes with nothing delivered to the owner along the chain, the lead and the owner get one signal each. A
result counts as delivered only as a file to the owner (owner.file) or a notice of his channel naming a chain session,
never a turn result (to him or only to the raiser); a first turn that handed everything in itself closes the goal."""
import tests  # noqa: F401
import unittest

from core import forms, goals, reducer

OWNER = {"channel": "web", "owner": True}
HUB = {"channel": "session", "owner": False, "sender": "hub"}
HOUR = 3600


class Goals(unittest.TestCase):
    def setUp(self, on=True):
        self.st, self.seq, self.ts, self.actions = reducer.empty(), 0, 1000, []
        if on:
            self.ev("owner.settings", None, timezone="UTC", goals=True)
        for n, kind in (("hub", "hub"), ("w", None), ("y", None)):
            self.ev("session.requested", n, cwd="/w", session_id=f"s-{n}", kind=kind, **OWNER)
            self.ev("session.started", n)

    def ev(self, type, entity=None, at=None, **data):
        self.seq += 1
        self.ts = at if at is not None else self.ts + 1
        self.st, actions, why = reducer.reduce(self.st, {"seq": self.seq, "ts": self.ts, "type": type,
                                                         "entity": entity, "data": data})
        self.actions += actions
        self.why = why
        return self.seq

    def relayed(self, text="make the clip"):
        """The owner writes to the hub, the hub passes his word to w with --for (no task dN at w)."""
        m = self.ev("message.received", None, to="hub", text=text, **OWNER)
        self.ev("turn.started", "hub", marker=f"m{m}")
        r = self.ev("message.received", None, to="w", text=f"from the owner: {text}", **{"for": f"m{m}"}, **HUB)
        self.ev("turn.result", "hub", text="passed it to w")
        return m, r

    def goal(self, m):
        return goals.of(self.st, f"m{m}")

    def fire_due(self):
        """What hubd does: timer.fired for every due deadline."""
        for deadline, tid, attempt in reducer.pending_timers(self.st, self.ts):
            if tid.startswith(goals.TIMER) and deadline <= self.ts:
                self.ev("timer.fired", tid, at=self.ts, attempt=attempt, n=attempt)

    def to_w(self, after):
        return [x for x in self.st["messages"].values() if x["session"] == "w" and x["created"] >= after
                and x.get("origin") == forms.ORIGIN_CORE]

    def owner_signals(self):
        return [a for a in self.actions if a.get("do") == "owner_notice" and a.get("source") == "goals"]

    def test_off_by_default_opens_nothing(self):
        self.setUp(on=False)
        m, _ = self.relayed()
        self.assertIsNone(self.goal(m))
        self.assertEqual([t for t in reducer.pending_timers(self.st, self.ts) if t[1].startswith(goals.TIMER)], [])

    def test_the_hubs_relay_opens_a_goal_at_the_recipient(self):
        m, _ = self.relayed()
        g = self.goal(m)
        self.assertEqual((g["session"], g["state"]), ("w", "open"))
        self.assertFalse(g.get("named"))

    def test_a_first_turn_that_handed_in_everything_itself_closes_the_goal_and_is_not_asked(self):
        m, r = self.relayed("what is the status?")
        self.ev("turn.started", "w", marker=f"m{r}")
        self.ev("turn.result", "w", text="all is going: two clips out of three")
        g = self.goal(m)
        self.assertEqual((g["state"], g["closed_by"]), ("closed", "turn"))
        self.assertNotIn("delivered", g)   # a turn result is never a delivery
        self.assertEqual([x for x in self.to_w(0) if "hub goal" in x["text"]], [])

    def test_a_first_turn_with_its_own_background_work_left_keeps_the_goal_open_without_asking(self):
        m, r = self.relayed()
        self.ev("turn.started", "w", marker=f"m{r}")
        self.ev("session.background", "w", tasks=[{"id": "b1", "kind": "bash", "title": "render"}])
        self.ev("turn.result", "w", text="rendering in the background")
        self.assertEqual(self.goal(m)["state"], "open")
        self.assertEqual(self.to_w(0), [])   # the core never asks for a term

    def test_a_first_turn_that_gave_a_task_keeps_the_goal_open_and_the_task_joins_the_chain(self):
        m, r = self.relayed()
        self.ev("turn.started", "w", marker=f"m{r}")
        d = self.ev("delegation.created", None, session="y", context="render it", sender="w", channel="session")
        self.ev("turn.result", "w", text="—")
        self.assertEqual(self.goal(m)["state"], "open")
        self.assertIn("y", self.goal(m)["chain"])   # its task in the turn on the word joins the chain
        self.ev("turn.started", "w", marker=f"m{d}")
        self.ev("turn.result", "w", text="—")
        self.assertEqual(self.to_w(0), [])

    def test_no_turn_result_of_the_lead_delivers_only_its_file_does(self):
        m, r = self.relayed()
        self.ev("turn.started", "w", marker=f"m{r}")
        d = self.ev("delegation.created", None, session="y", context="render it", sender="w", channel="session",
                    for_session="w")
        self.ev("turn.result", "w", text="gave the clip to y, it renders")   # reaches the owner, but is a status
        self.assertEqual(self.goal(m)["state"], "open")
        self.assertEqual(self.to_w(0), [])
        self.ev("turn.started", "y", marker=f"m{d}")
        rep = self.ev("turn.result", "y", text="the clip: /w/clip.mp4")   # y's result goes to w, not to the owner
        self.assertEqual(self.goal(m)["state"], "open")
        back = [x["id"] for x in self.st["messages"].values() if x["session"] == "w" and x["created"] > self.st[
            "messages"][f"m{d}"]["created"] and "hub goal" not in str(x["text"])]
        self.assertTrue(back)   # y's result came back to w
        self.ev("turn.started", "w", marker=back[-1])
        self.ev("turn.result", "w", text="the clip is ready: /w/clip.mp4")
        self.assertEqual(self.goal(m)["state"], "open", rep)   # a result of the lead is not a delivery, later neither
        f = self.ev("owner.file", None, path="/w/clip.mp4", channel="session", sender="w")
        g = self.goal(m)
        self.assertEqual((g["state"], g["delivered"]["seq"], g["delivered"]["how"]), ("delivered", f, "file"))

    def test_a_named_term_passes_with_nothing_delivered_one_signal_each(self):
        m, r = self.relayed()
        self.ev("turn.started", "w", marker=f"m{r}")
        self.ev("goal.set", None, due=self.ts + HOUR, text="three clips", channel="session", sender="w")
        self.assertIsNone(self.why)
        self.ev("turn.result", "w", text="started, will be ready in an hour")   # the promise itself, not the result
        g = self.goal(m)
        self.assertEqual((g["state"], g["text"], g["named"]), ("open", "three clips", True))
        before = self.ts
        self.ts += HOUR + 1
        self.fire_due()
        self.assertEqual(len(self.owner_signals()), 1)
        sig = self.owner_signals()[0]
        self.assertEqual((sig["id"], sig["about"]), (f"goal:m{m}", "w"))
        self.assertIn("three clips", sig["text"])
        self.assertEqual(len([x for x in self.to_w(before) if f"m{m}" in x["text"]]), 1)
        self.ts += HOUR
        self.fire_due()
        self.assertEqual(len(self.owner_signals()), 1)   # one signal per goal, no repeats
        self.assertEqual(self.goal(m)["state"], "missed")

    def test_a_result_only_to_the_raiser_does_not_deliver_a_file_to_the_owner_does(self):
        m, r = self.relayed()
        self.ev("turn.started", "w", marker=f"m{r}")
        d = self.ev("delegation.created", None, session="y", context="render it", sender="w", channel="session",
                    for_session="w")
        self.ev("goal.set", None, due=self.ts + HOUR, text="the clip", channel="session", sender="w")
        self.ev("turn.result", "w", text="y renders it")
        self.ev("turn.started", "y", marker=f"m{d}")
        self.ev("turn.result", "y", text="rendered: /w/clip.mp4")   # to w only
        self.assertEqual(self.goal(m)["state"], "open")
        f = self.ev("owner.file", None, path="/w/clip.mp4", channel="session", sender="y")
        g = self.goal(m)
        self.assertEqual((g["state"], g["delivered"]), ("delivered", {"seq": f, "how": "file", "session": "y"}))

    def test_the_owner_relay_notice_naming_the_lead_delivers_the_core_own_does_not(self):
        m, r = self.relayed()
        self.ev("turn.started", "w", marker=f"m{r}")
        self.ev("goal.set", None, due=self.ts + HOUR, text="the clip", channel="session", sender="w")
        self.ev("delegation.created", None, session="y", context="render it", sender="w", channel="session",
                for_session="w")
        self.ev("turn.result", "w", text="on it")
        self.ev("owner.notify", None, id=f"goal:m{m}", text="x", session="w", channel="core")
        self.assertEqual(self.goal(m)["state"], "open")
        # the relay of the lead's own turn that named the term is its promise, not the result
        self.ev("owner.notify", None, id="late:0", text="w: on it", session="w", channel="plugin", sender="ext:relay")
        self.assertEqual(self.goal(m)["state"], "open")
        self.assertIn("y", self.goal(m)["chain"])
        n = self.ev("owner.notify", None, id="late:1", text="y: the clip is ready", session="y", channel="plugin",
                    sender="ext:relay")
        self.assertEqual(self.goal(m)["delivered"], {"seq": n, "how": "notify", "session": "y"})

    def test_the_relay_of_the_leads_turn_that_passed_the_work_on_does_not_deliver(self):
        m, r = self.relayed()
        self.ev("turn.started", "w", marker=f"m{r}")
        self.ev("delegation.created", None, session="y", context="redo the frames", sender="w", channel="session",
                for_session="w")
        self.ev("turn.result", "w", text="redoing the frames, y is on it")
        self.ev("owner.notify", None, id="late:2", text="w: redoing the frames", session="w", channel="plugin",
                sender="ext:relay")
        self.assertEqual(self.goal(m)["state"], "open")

    def test_the_hub_never_joins_a_chain_its_other_file_does_not_deliver(self):
        m, r = self.relayed()
        self.ev("turn.started", "w", marker=f"m{r}")
        self.ev("goal.set", None, due=self.ts + HOUR, text="the clip", channel="session", sender="w")
        self.ev("message.received", None, to="hub", text="w: still rendering", root=f"m{m}", channel="session",
                owner=False, sender="w")
        self.ev("turn.result", "w", text="rendering")
        self.assertNotIn("hub", self.goal(m)["chain"])
        self.ev("owner.file", None, path="/w/deck.png", channel="session", sender="hub")   # another work of the hub
        self.assertEqual(self.goal(m)["state"], "open")

    def test_unnamed_goal_falls_back_to_the_default_term(self):
        m, r = self.relayed()
        g = self.goal(m)
        self.assertEqual(g["due"], g["opened"] + 90 * 60)
        self.assertIn((g["due"], f"{goals.TIMER}m{m}", 0), reducer.pending_timers(self.st, self.ts))

    def test_done_by_the_lead_closes_it_another_session_is_refused(self):
        m, r = self.relayed()
        self.ev("goal.done", None, anchor=f"m{m}", channel="session", sender="y")
        self.assertIsNotNone(self.why)
        self.ev("goal.done", None, anchor=f"m{m}", channel="session", sender="w")
        self.assertIsNone(self.why)
        self.assertEqual((self.goal(m)["state"], self.goal(m)["closed_by"]), ("closed", "w"))
        self.assertEqual([t for t in reducer.pending_timers(self.st, self.ts) if t[1].startswith(goals.TIMER)], [])

    def test_a_new_word_of_the_owner_to_the_lead_replaces_its_goal(self):
        m, r = self.relayed()
        n = self.ev("message.received", None, to="w", text="also the cover", **OWNER)
        self.assertEqual((self.goal(m)["state"], self.goal(m)["closed_by"]), ("closed", "owner"))
        self.assertEqual(self.goal(n)["state"], "open")
        self.assertEqual(goals.open_of(self.st, "w")["anchor"], f"m{n}")

    def test_set_without_an_anchor_takes_the_one_open_goal_and_rejects_a_past_term(self):
        m, r = self.relayed()
        self.ev("goal.set", None, due=self.ts - 5, text="x", channel="session", sender="w")
        self.assertIsNotNone(self.why)
        self.ev("goal.set", None, due=self.ts + 600, text="x", channel="session", sender="y")
        self.assertIsNotNone(self.why)   # y has no goal
        due = self.ts + 600
        self.ev("goal.set", None, due=due, text="x", channel="session", sender="w")
        self.assertEqual(self.goal(m)["due"], due)

    def test_the_owner_word_to_the_hub_itself_opens_nothing(self):
        m = self.ev("message.received", None, to="hub", text="hi", **OWNER)
        self.assertIsNone(self.goal(m))

    def test_a_late_fire_after_the_hub_was_off_expires_quietly(self):
        m, r = self.relayed()
        self.ts += goals.STALE + goals.FALLBACK_MIN * 60 + 10
        self.fire_due()
        self.assertEqual(self.owner_signals(), [])
        self.assertEqual(self.goal(m)["state"], "expired")


if __name__ == "__main__":
    unittest.main()


class Switch(unittest.TestCase):
    """hub.json `goals` reaches the state only as set: a hub that never set it keeps its journal as it was."""

    def hub(self, cfg):
        import platforms
        import tempfile
        from core.daemon import Hub
        state, registry = tempfile.mkdtemp(prefix="goals-"), tempfile.mkdtemp()
        for path in (state, registry):
            self.addCleanup(platforms.current.rmtree, path)
        h = Hub(state, type("H", (), {"alive": lambda s, n: True})(), registry_dir=registry)
        h.read_config = lambda: cfg
        h.load_catalog()
        return h

    def test_off_by_default_and_nothing_in_the_state(self):
        h = self.hub({})
        self.assertNotIn("goals", h.state["owner"])
        self.assertFalse(goals.on(h.state))

    def test_the_key_turns_it_on_with_its_fallback_and_off(self):
        cfg = {"goals": {"fallback_minutes": 45}}
        h = self.hub(cfg)
        self.assertEqual(h.state["owner"]["goals"], 45)
        cfg["goals"] = True
        h.load_catalog()
        self.assertEqual(h.state["owner"]["goals"], goals.FALLBACK_MIN)
        cfg["goals"] = False
        h.load_catalog()
        self.assertFalse(goals.on(h.state))
