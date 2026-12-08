"""Reasoning level of sessions (owner decision 2026-10-05: make high the default and show it in the status bar).
Hub sessions load settings without the user source (setting_sources), so the owner's effortLevel never reaches them —
the core passes `--effort` itself: from hub.json (`effort`), high by default; an unknown value — no flag, a log entry.
The page gets the level the core started the session with (info.effort)."""
import tests  # noqa: F401 — keep the machine's settings out
import contextlib
import io
import json
import os
import tempfile
import unittest

from core import catalog
from tests.test_tools import HubCase


class EffortFlag(unittest.TestCase):
    def flags(self, **cfg):
        d = tempfile.mkdtemp(prefix="effort-")
        return catalog.launch_flags(tools=[], cfg={**catalog.load_config(d), **cfg}, catalog={}, kind="work", cwd=d,
                                    project="all", state_dir=d, name="s")

    def test_default_is_medium(self):
        # owner decision 2026-10-05: keep medium and add a command to set the effort
        flags = self.flags()
        self.assertEqual(flags[flags.index("--effort") + 1], "medium")

    def test_a_sessions_own_level_wins(self):
        d = tempfile.mkdtemp(prefix="effort-")
        flags = catalog.launch_flags(tools=[], cfg=catalog.load_config(d), catalog={}, kind="work", cwd=d,
                                     project="all", state_dir=d, name="s", effort="xhigh")
        self.assertEqual(flags[flags.index("--effort") + 1], "xhigh")

    def test_from_config(self):
        flags = self.flags(effort="max")
        self.assertEqual(flags[flags.index("--effort") + 1], "max")

    def test_unknown_level_is_not_passed_and_logged(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            flags = self.flags(effort="extreme")
        self.assertNotIn("--effort", flags)
        self.assertIn("extreme", err.getvalue())


class EffortCommand(unittest.TestCase):
    """So that a higher effort can be requested when medium is not enough: the owner, the hub or the session itself
    sets the session's level; an idle session is restarted with its earlier conversation and this level."""

    def test_set_level_then_respawn_with_it(self):
        from core import reducer
        st, seq = reducer.empty(), [0]
        def ev(t, e=None, **d):
            nonlocal st
            seq[0] += 1
            st, acts, why = reducer.reduce(st, {"seq": seq[0], "ts": 100 + seq[0], "type": t, "entity": e, "data": d})
            return acts, why
        owner = {"channel": "cli", "owner": True}
        ev("session.requested", "hub", cwd="/h", session_id="s-h", kind="hub", **owner)
        ev("session.requested", "maps", cwd="/m", session_id="s-m", **owner)
        ev("session.requested", "seo", cwd="/s", session_id="s-s", **owner)
        ev("session.started", "maps")
        _, why = ev("session.effort_set", "maps", level="high", channel="session", owner=False, sender="seo")
        self.assertIsNotNone(why)                                                  # someone else's — no
        _, why = ev("session.effort_set", "maps", level="high low", **owner)
        self.assertIn("medium", why or "")                                         # not a level's form
        # any word an engine may name is the model's to take (d3193556: Codex's ultra); a typo is caught by the CLI
        # and the page against the engines' lists, and the launch fits a level the model lacks
        acts, why = ev("session.effort_set", "maps", level="high", channel="session", owner=False, sender="maps")
        self.assertIsNone(why)                                                     # to itself — allowed
        spawn = [a for a in acts if a.get("do") == "spawn"]
        self.assertEqual([a.get("effort") for a in spawn], ["high"])               # idle — restarted right away, with high
        self.assertEqual(st["sessions"]["maps"]["effort"], "high")
        ev("session.started", "maps")
        acts, why = ev("session.effort_set", "maps", level="default", **owner)
        self.assertIsNone(why)                                                     # back to the default (the page)
        self.assertNotIn("effort", st["sessions"]["maps"])
        self.assertEqual([a.get("effort") for a in acts if a.get("do") == "spawn"], [None])


class ModelAndLevelAtOnce(unittest.TestCase):
    """The model menu picks a model and its level at once (d3193556): one session.model_set with level — both set, one
    restart (two facts gave two: the model's restart, then the level's)."""

    def setUp(self):
        from core import reducer
        self.st, self.seq = reducer.empty(), 0
        self.owner = {"channel": "web", "owner": True}
        self.ev("session.requested", "maps", cwd="/m", session_id="s-m", **self.owner)
        self.ev("session.started", "maps")

    def ev(self, t, e=None, **d):
        from core import reducer
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 100 + self.seq, "type": t, "entity": e,
                                                      "data": d})
        return acts, why

    def spawns(self, acts):
        return [(a.get("model"), a.get("effort")) for a in acts if a.get("do") == "spawn"]

    def test_one_fact_one_restart(self):
        acts, why = self.ev("session.model_set", "maps", model="sonnet", level="xhigh", **self.owner)
        self.assertIsNone(why)
        self.assertEqual(self.spawns(acts), [("sonnet", "xhigh")])
        sess = self.st["sessions"]["maps"]
        self.assertEqual((sess["model"], sess["effort"]), ("sonnet", "xhigh"))

    def test_two_facts_were_two_restarts(self):
        acts, _ = self.ev("session.model_set", "maps", model="sonnet", **self.owner)
        self.assertEqual(self.spawns(acts), [("sonnet", None)])
        self.ev("session.started", "maps")
        acts, _ = self.ev("session.effort_set", "maps", level="xhigh", **self.owner)
        self.assertEqual(self.spawns(acts), [("sonnet", "xhigh")])

    def test_a_bad_level_leaves_the_model(self):
        _, why = self.ev("session.model_set", "maps", model="sonnet", level="hi gh", **self.owner)
        self.assertIsNotNone(why)
        self.assertNotIn("model", self.st["sessions"]["maps"])

    def test_default_level_and_no_level(self):
        self.ev("session.effort_set", "maps", level="high", **self.owner)
        self.ev("session.started", "maps")
        self.ev("session.model_set", "maps", model="opus", **self.owner)   # no level: the level stays (an old page)
        self.assertEqual(self.st["sessions"]["maps"]["effort"], "high")
        self.ev("session.started", "maps")
        self.ev("session.model_set", "maps", model="sonnet", level="default", **self.owner)
        self.assertNotIn("effort", self.st["sessions"]["maps"])

    def test_the_feed_shows_it_as_typed(self):
        from core import views
        ev = {"type": "session.model_set", "data": {"model": "codex/gpt-x", "level": "ultra", **self.owner}}
        self.assertEqual(views._owner_command(ev), "/model codex/gpt-x ultra")
        self.assertEqual(views._owner_command({**ev, "data": {"model": "opus", **self.owner}}), "/model opus")


class FitToTheModel(unittest.TestCase):
    """A level the model lacks (Codex's ultra on a Claude session) goes as the strongest it has: Claude Code's list."""

    def test_fit(self):
        from core import modellist
        self.assertEqual(modellist.fit(["low", "medium", "high", "xhigh", "max"], "ultra"), "max")
        self.assertEqual(modellist.fit(["low", "high"], "medium"), "low")
        self.assertEqual(modellist.fit(["medium", "high"], "low"), "medium")
        self.assertEqual(modellist.fit([], "ultra"), "ultra")
        self.assertIsNone(modellist.fit(["low", "high"], "auto"))   # no level: the engine's own default, not its weakest

    def test_the_launch_fits_by_claude_codes_list(self):
        from unittest import mock
        from core import modellist, runtime
        d = tempfile.mkdtemp(prefix="effort-")
        modellist.write(d, "claude", [{"id": "haiku", "title": "Haiku", "efforts": ["low", "high"], "default": False},
                                      {"id": "opus", "title": "Opus", "efforts": ["low", "high", "max"], "default": True}])
        with mock.patch.object(runtime, "state_dir", return_value=d):
            self.assertEqual(catalog.effort_flags({}, "ultra", "haiku"), ["--effort", "high"])
            self.assertEqual(catalog.effort_flags({}, "ultra"), ["--effort", "max"])   # the list's default model
            self.assertEqual(catalog.effort_flags({}, "xhigh", "claude-x-9"), ["--effort", "xhigh"])   # not listed
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(catalog.effort_flags({}, "hihg", "haiku"), [])   # a typo: no flag, not "low"

    def test_a_typed_level_claude_code_has_not_is_not_kept(self):
        # /effort auto typed to Claude Code: it took or refused it itself; kept, it would come back at the next start
        from core import reducer
        sess = {"name": "b", "info": {}}
        reducer._remember_choice({}, sess, "effort", ["auto"])
        self.assertNotIn("effort", sess)
        reducer._remember_choice({}, sess, "effort", ["max"])
        self.assertEqual(sess["effort"], "max")


class EffortInSnapshot(HubCase):
    def setUp(self):
        super().setUp()
        self.hub.host.kill_server()
        cfg = json.load(open(os.environ["HUB_CONFIG"]))
        with open(os.environ["HUB_CONFIG"], "w") as f:
            json.dump({**cfg, "effort": "xhigh"}, f)
        self.hub = self.new_hub()
        self.hub.start()

    def test_launch_line_and_session_info_carry_the_level(self):
        self.put("session.requested", "a", cwd=self.project, session_id="sid-a")
        self.until(lambda: (self.sess("a").get("info") or {}).get("effort"))
        argv = self.argvs("a")[0]
        self.assertEqual(argv[argv.index("--effort") + 1], "xhigh")
        self.assertEqual(self.sess("a")["info"]["effort"], "xhigh")


if __name__ == "__main__":
    unittest.main()
