"""sess["engine"] (spec d3155086, slice 2): the fold records the engine each session is on wherever its model is written,
the same engine the host routes it to today (reducer._engine); the daemon pins the sessions an earlier core made with
one fact at its start (engines.pinned). Nothing reads the field yet — the routing is as before."""
import tests  # noqa: F401 — do not see the machine's settings (~/.config/hub-core), see tests/__init__.py
import unittest

from core import admit, reducer

OWN = {"channel": "cli", "owner": True}
CORE = {"channel": "core", "owner": False}


class Fold(unittest.TestCase):
    def setUp(self):
        self.st, self.seq = reducer.empty(), 0

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 100 + self.seq, "type": type,
                                                   "entity": entity, "data": data})
        return why

    def engine(self, name):
        return self.st["sessions"][name].get("engine")

    def same_as_routing(self, name):
        sess = self.st["sessions"][name]
        self.assertEqual(sess["engine"], reducer._engine(self.st, sess), name)

    def test_a_claude_hub(self):
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.assertEqual(self.engine("maps"), "claude")
        self.assertIsNone(self.ev("session.model_set", "maps", model="opus", **OWN))
        self.assertEqual(self.engine("maps"), "claude")
        self.same_as_routing("maps")

    def test_a_mixed_hub_follows_the_model_as_the_host_routes_it(self):
        self.ev("codex.host", None, on=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.assertEqual(self.engine("maps"), "claude")
        self.assertIsNone(self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN))
        self.assertEqual(self.engine("maps"), "codex")
        self.same_as_routing("maps")
        self.assertIsNone(self.ev("session.model_set", "maps", model="default", **OWN))
        self.assertEqual(self.engine("maps"), "claude")   # a cleared model goes to claude today (MuxHost by the model)
        self.same_as_routing("maps")

    def test_an_executor_raised_on_a_codex_model(self):
        self.ev("codex.host", None, on=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.ev("session.requested", "maps-1", cwd="/home/x/maps", session_id="s-1", executor=True,
                raised_by="maps", model="codex/gpt-9-astra", **OWN)
        self.assertEqual(self.st["sessions"]["maps-1"].get("model"), "codex/gpt-9-astra")
        self.assertEqual(self.engine("maps-1"), "codex")
        self.same_as_routing("maps-1")

    def test_a_hub_entirely_on_codex_keeps_claude_names_on_codex(self):
        self.ev("codex.host", None, on=True, whole=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.assertEqual(self.engine("maps"), "codex")
        self.assertIsNone(self.ev("session.model_set", "maps", model="opus", **OWN))
        self.assertEqual(self.engine("maps"), "codex")   # CodexHost.pick runs the hub's model for a Claude name
        self.same_as_routing("maps")

    def test_a_hub_kind_change_does_not_move_a_recorded_session(self):
        self.ev("codex.host", None, on=True, whole=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.ev("codex.host", None, on=True, **CORE)   # whole -> mixed: recorded, not recomputed (read from slice 4)
        self.assertEqual(self.engine("maps"), "codex")

    def test_the_liaison_of_a_mixed_hub_stays_on_claude_as_the_host_routes_it(self):
        self.ev("codex.host", None, on=True, **CORE)
        self.ev("session.requested", "liaison", cwd="/home/x/bus", session_id="s-l", liaison=True, **CORE)
        self.assertTrue(self.st["sessions"]["liaison"].get("liaison"))
        self.ev("session.model_set", "liaison", model="codex/gpt-9-astra", **OWN)
        self.assertEqual(self.engine("liaison"), "claude")
        self.same_as_routing("liaison")

    def legacy(self, *names):
        for name in names:   # as a core before this one left them
            self.st["sessions"][name].pop("engine")

    def test_the_pin_fact(self):
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.ev("session.requested", "docs", cwd="/home/x/docs", session_id="s-d", **OWN)
        self.ev("session.requested", "tiles", cwd="/home/x/tiles", session_id="s-t", **OWN)
        self.st["sessions"]["tiles"]["state"] = "removed"
        self.legacy("maps", "docs", "tiles")
        self.st["sessions"]["docs"]["model"] = "codex/gpt-9-astra"
        self.ev("codex.host", None, on=True, **CORE)
        out = reducer.unpinned(self.st)
        self.assertEqual(out, {"maps": "claude", "docs": "codex", "tiles": "claude"})   # a removed one too: revive
        data = reducer.pinned_fact(out)
        self.assertEqual(data, {"rest": "claude", "sessions": {"docs": "codex"}})   # short: only the others by name
        self.assertIsNotNone(self.ev("engines.pinned", None, **data, **OWN))   # the core's only
        self.assertIsNone(self.st["sessions"]["maps"].get("engine"))
        self.assertIsNotNone(self.ev("engines.pinned", None, sessions=["maps"], rest="claude", **CORE))
        self.assertIsNone(self.ev("engines.pinned", None, **data, **CORE))
        self.assertEqual([self.engine(n) for n in ("maps", "docs", "tiles")], ["claude", "codex", "claude"])
        self.assertEqual(reducer.unpinned(self.st), {})
        self.assertIsNone(reducer.pinned_fact({}))
        self.ev("engines.pinned", None, rest="codex", sessions={}, **CORE)   # a pinned one is not moved
        self.assertEqual(self.engine("maps"), "claude")

    def test_the_daemon_pins_by_the_earlier_life_before_its_own_mark(self):
        from core import daemon
        self.ev("codex.host", None, on=True, whole=True, **CORE)   # the earlier life: entirely on Codex
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.legacy("maps")
        st, recorded = self.st, []

        class Hub:
            state = st

            def record(self, type, entity=None, data=None):
                recorded.append((type, data))

        daemon.Hub.engines_pin(Hub())
        self.assertEqual(recorded, [("engines.pinned", {"rest": "codex", "sessions": {}, "channel": "core",
                                                        "owner": False})])
        steps = daemon.Hub.start.__code__.co_names
        self.assertLess(steps.index("engines_pin"), steps.index("codex_mark"))   # before this life's codex.host

    def test_a_revived_session_keeps_the_engine_of_its_conversation(self):
        self.ev("codex.host", None, on=True, whole=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.assertEqual(self.engine("maps"), "codex")
        self.st["sessions"]["maps"]["state"] = "removed"   # as after a stop and hub session remove
        self.ev("codex.host", None, on=True, **CORE)   # whole -> mixed
        self.assertIsNone(self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", revive=True, **OWN))
        self.assertEqual(self.engine("maps"), "codex")
        self.st["sessions"]["maps"]["state"] = "removed"
        self.assertIsNone(self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-new", **OWN))
        self.assertEqual(self.engine("maps"), "claude")   # a new one under the old name: routed by the hub now

    def test_the_mailbox_cannot_write_the_pin(self):
        self.assertIn("engines.pinned", admit.CORE_ONLY)


if __name__ == "__main__":
    unittest.main()
