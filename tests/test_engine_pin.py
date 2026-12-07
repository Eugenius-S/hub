"""sess["engine"] (spec d3155086, slices 2 and 4): the engine each session is on — the core's record, written wherever
its model is written; the daemon pins the sessions an earlier core made with one fact at its start (engines.pinned);
the hub's main engine and the ones it has come as engines.set, and a new main one takes the hub and the system
sessions with it. The host's half and the account pool follow the record (reducer._engine)."""
import tests  # noqa: F401 — do not see the machine's settings (~/.config/hub-core), see tests/__init__.py
import unittest

from core import admit, reducer

OWN = {"channel": "cli", "owner": True}
CORE = {"channel": "core", "owner": False}


class Folding:
    def setUp(self):
        self.st, self.seq = reducer.empty(), 0

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, self.acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 100 + self.seq, "type": type,
                                                           "entity": entity, "data": data})
        return why

    def engine(self, name):
        return self.st["sessions"][name].get("engine")

    def same_as_routing(self, name):
        sess = self.st["sessions"][name]
        self.assertEqual(sess["engine"], reducer._engine(self.st, sess), name)


class Fold(Folding, unittest.TestCase):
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
        self.assertIn("engines.set", admit.CORE_ONLY)


class MainEngine(Folding, unittest.TestCase):
    """Slice 4: engines.set — the main engine and the ones the hub has; what follows a new main one."""

    def setUp(self):
        super().setUp()
        self.ev("session.requested", "hub", cwd="/home/x/hub", session_id="s-h", kind="hub", **OWN)
        self.ev("session.requested", "liaison", cwd="/home/x/bus", session_id="s-l", liaison=True, **CORE)
        self.ev("agents.system", None, names=["hub-dev", "agent-dev"], trainer="agent-dev", **CORE)
        self.ev("session.requested", "hub-dev", cwd="/home/x/dev", session_id="s-d", **OWN)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.assertIsNone(self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE))

    def engines_of(self, *names):
        return [self.engine(n) for n in names]

    def test_only_the_core_and_a_whole_fact(self):
        self.assertIsNotNone(self.ev("engines.set", None, main="codex", allowed=["claude", "codex"], **OWN))
        self.assertIsNotNone(self.ev("engines.set", None, main="codex", allowed=["claude"], **CORE))
        self.assertEqual(reducer.hub_engines(self.st), ("claude", ("claude", "codex")))

    def test_a_new_main_engine_takes_the_hub_and_the_system_sessions(self):
        self.ev("session.started", "hub")
        self.assertIsNone(self.ev("engines.set", None, main="codex", allowed=["codex", "claude"], **CORE))
        self.assertEqual(self.engines_of("hub", "liaison", "hub-dev", "maps"), ["codex", "codex", "codex", "claude"])
        spawned = [a.get("engine") for a in self.acts if a.get("do") == "spawn"]
        self.assertIn("codex", spawned)   # a free one comes up again at once, on Codex (a busy one — after its turn)
        self.assertEqual(self.engines_of("maps"), ["claude"])   # a work session stays where it is

    def test_a_system_session_moved_by_its_model_stays(self):
        self.ev("session.model_set", "hub-dev", model="opus", **OWN)
        self.ev("engines.set", None, main="codex", allowed=["codex", "claude"], **CORE)
        self.assertEqual(self.engines_of("hub-dev", "hub"), ["claude", "codex"])

    def test_a_new_session_and_the_cleared_model(self):
        self.ev("engines.set", None, main="codex", allowed=["codex", "claude"], **CORE)
        self.ev("session.requested", "docs", cwd="/home/x/docs", session_id="s-o", **OWN)
        self.assertEqual(self.engine("docs"), "codex")   # no model of its own: the main engine
        self.ev("session.model_set", "docs", model="sonnet", **OWN)
        self.assertEqual(self.engine("docs"), "claude")
        self.ev("session.model_set", "docs", model="default", **OWN)
        self.assertEqual(self.engine("docs"), "codex")   # default: the main engine's own model

    def test_an_engine_turned_off_keeps_its_sessions(self):
        self.ev("codex.host", None, on=True, **CORE)   # the daemon writes it with engines.set (codex_mark)
        self.assertIsNone(self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN))
        self.ev("engines.set", None, main="claude", allowed=["claude"], **CORE)
        self.assertEqual(self.engine("maps"), "codex")   # it sleeps on its engine, not moved (spec §3.2)
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        self.assertEqual(self.engine("maps"), "codex")


class Daemon(Folding, unittest.TestCase):
    """The daemon's engines.set: from the settings, bounded by this life's host, written only on a change."""

    def hub(self, host, config):
        from core import daemon
        test, recorded = self, []

        class Hub:
            state = property(lambda self: test.st)

            def record(self, type, entity=None, data=None):
                recorded.append((type, dict(data)))
                test.ev(type, entity, **data)

        h = Hub()
        h.host, h.config = host, config
        h.host_engines = lambda main, allowed: daemon.Hub.host_engines(h, main, allowed)
        h.codex_half = lambda allowed: None
        return (lambda: daemon.Hub.engines_mark(h)), recorded

    def test_written_only_on_a_change(self):
        from hosts.codex import MuxHost
        mux = MuxHost(object(), make_codex=object)
        mark, recorded = self.hub(mux, {})
        mark()
        self.assertEqual(recorded, [])   # a Claude hub with no setting: nothing new, as in main
        mark, recorded = self.hub(mux, {"engines": {"default": "claude", "allowed": ["claude", "codex"]}})
        mark()
        mark()
        self.assertEqual([d["allowed"] for _, d in recorded], [["claude", "codex"]])

    def test_the_host_bounds_them(self):
        import types
        from hosts.codex import CodexHost
        tmux = types.SimpleNamespace()   # no Codex half
        mark, recorded = self.hub(tmux, {"engines": {"default": "claude", "allowed": ["claude", "codex"]}})
        mark()
        self.assertEqual(recorded, [])   # Claude only: the same as the earlier marks
        whole = CodexHost.__new__(CodexHost)
        whole.all_sessions = True
        mark, recorded = self.hub(whole, {"engines": {"default": "codex", "allowed": ["codex", "claude"]}})
        mark()
        self.assertEqual([(d["main"], d["allowed"]) for _, d in recorded], [("codex", ["codex"])])   # claude: a restart


class Waits(Folding, unittest.TestCase):
    """daemon.wait_engine: a spawn on a turned-off engine waits; one on Codex waits while the half is being made."""

    def hub(self, host):
        from core import daemon
        test = self

        class Hub:
            state = property(lambda self: test.st)
            delayed = []

            def clock(self):
                return 100.0

        h = Hub()
        h.host = host
        h.delayed = []
        return h, (lambda action: daemon.Hub.wait_engine(h, action))

    def test_a_turned_off_engine_holds_the_spawn(self):
        self.ev("engines.set", None, main="claude", allowed=["claude"], **CORE)
        h, wait = self.hub(object())
        self.assertTrue(wait({"do": "spawn", "session": "maps", "engine": "codex"}))
        self.assertEqual(len(h.delayed), 1)
        self.assertFalse(wait({"do": "spawn", "session": "docs", "engine": "claude"}))
        self.assertFalse(wait({"do": "spawn", "session": "old"}))   # an action of a core before the record

    def test_the_codex_half_in_the_making_holds_the_spawn(self):
        from hosts.codex import MuxHost
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        started = []
        mux = MuxHost(object(), make_codex=object)
        object.__setattr__(mux, "codex_start", lambda: started.append(1))   # past MuxHost's own __setattr__
        h, wait = self.hub(mux)
        self.assertTrue(wait({"do": "spawn", "session": "maps", "engine": "codex"}))
        self.assertEqual(started, [1])
        mux.codex   # made
        self.assertFalse(wait({"do": "spawn", "session": "maps", "engine": "codex"}))


class Mux(unittest.TestCase):
    """The host: the session's engine picks the half; the Codex half is made at its first use only."""

    def test_the_half_by_the_engine(self):
        from hosts.codex import MuxHost
        self.assertEqual(MuxHost.half("codex", "opus"), "codex")      # the record wins over the model
        self.assertEqual(MuxHost.half("claude", "codex/gpt-9"), "stream")
        self.assertEqual(MuxHost.half(None, "codex/gpt-9"), "codex")   # an action of a core before the record
        self.assertEqual(MuxHost.half(None, "codex/gpt-9", liaison=True), "stream")

    def test_a_claude_hub_never_makes_the_codex_half(self):
        from hosts.codex import MuxHost
        made = []

        class Stream:
            procs = {}

            def stamped(self):
                return 5.0, [(1.0, "turn.started", "maps", {})]

            def sessions(self):
                return ["maps"]

            def leaving(self, name, session_id=None):
                return False

            def reap(self, pid, session_id):
                return False

            def shutdown(self, wait=8.0, final=False):
                pass

            def kill_server(self):
                pass

            def resumable(self, name, sess):
                return None

        mux = MuxHost(Stream(), make_codex=lambda: made.append(1))
        mux.modules = "mods"
        self.assertEqual(mux.stamped(), (5.0, [(1.0, "turn.started", "maps", {})]))
        self.assertEqual(mux.sessions(), ["maps"])
        self.assertFalse(mux.leaving("maps") or mux.reap(1, "s"))
        self.assertIsNone(mux.resumable("maps", {"engine": "claude", "model": "codex/x"}))
        mux.shutdown()
        mux.kill_server()
        self.assertEqual(made, [])

    def test_the_codex_half_gets_what_was_plugged_in_before_it(self):
        from hosts.codex import MuxHost

        class Half:
            procs = {}

        mux = MuxHost(Half(), make_codex=Half)
        mux.modules = "mods"
        self.assertEqual(mux.codex.modules, "mods")
        self.assertIs(mux.codex, mux.codex)


if __name__ == "__main__":
    unittest.main()
