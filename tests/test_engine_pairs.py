"""Executors on a hub with two engines (spec d3155086 §5.1, slice 5): an executor gets the engine of whoever raised it
(the owner's answer 3); the pairs of each kind of work are per engine — `executors.<engine>.<kind>` — and the pairs
without an engine belong to the engine they were written for, moved under it the first time hub.json gets "engines"."""
import tests  # noqa: F401 — do not see the machine's settings (~/.config/hub-core), see tests/__init__.py
import json
import os
import unittest
from unittest import mock

import platforms
from core import budget as budget_mod, modelrule, reducer

BOTH = {"engines": {"default": "claude", "allowed": ["claude", "codex"]}}
OWN = {"channel": "cli", "owner": True}
CORE = {"channel": "core", "owner": False}
CLEAN = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL", "HUB_CODEX")}


class Pairs(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, CLEAN, clear=True))
        self.enterContext(mock.patch.object(modelrule.catalog, "user_env", lambda: {}))

    def test_each_engine_has_its_own_pairs(self):
        cfg = {**BOTH, "executors": {"claude": {"normal": {"model": "opus", "effort": "low"}},
                                     "codex": {"normal": {"model": "codex/gpt-9-sol", "effort": "high"},
                                               "risky": {"model": "opus"}}}}
        self.assertEqual(modelrule.pair("normal", cfg, "claude"), ("opus", "low"))
        self.assertEqual(modelrule.pair("normal", cfg, "codex"), ("codex/gpt-9-sol", "high"))
        # a Claude model under Codex's pairs is not Codex's: its default stays
        self.assertEqual(modelrule.pair("risky", cfg, "codex")[0], modelrule.DEFAULTS(cfg, [], "codex")["risky"][0])
        self.assertEqual(modelrule.pair("risky", cfg, "claude"), ("opus", "medium"))   # nothing set: the default

    def test_the_pairs_without_an_engine_are_the_engine_they_were_written_for(self):
        old = {"executors": {"normal": {"model": "opus", "effort": "low"}}}
        self.assertEqual(modelrule.pair("normal", old), ("opus", "low"))
        self.assertEqual(modelrule.pair("normal", {**old, **BOTH}, "claude"), ("opus", "low"))
        self.assertEqual(modelrule.pair("normal", {**old, **BOTH}, "codex"), ("", "medium"))   # Codex's default
        whole = {"host": "codex", "executors": {"normal": {"model": "codex/gpt-9-sol"}}}
        self.assertEqual(modelrule.pair("normal", whole)[0], "codex/gpt-9-sol")
        self.assertEqual(modelrule.legacy_engine(whole), "codex")

    def test_economy_per_engine(self):
        self.assertEqual(modelrule.economy(BOTH, engine="claude"), {"model": "sonnet", "effort": "medium"})
        self.assertIsNone(modelrule.economy(BOTH, engine="codex"))   # Codex: only what the settings name
        cfg = {**BOTH, "executors": {"codex": {"normal": {"effort": "high"}, "economy": {"effort": "low"}}}}
        self.assertEqual(modelrule.economy(cfg, engine="codex"), {"effort": "low"})

    def test_moved_under_the_engine_the_first_time(self):
        cfg = {"executors": {"normal": {"model": "opus"}, "economy": {"effort": "low"},
                             "agents": {"maps": {"model": "codex/gpt-9-sol"}}}}
        moved = modelrule.moved_under_engine(cfg)
        self.assertEqual(moved["executors"], {"agents": {"maps": {"model": "codex/gpt-9-sol"}},
                                              "claude": {"normal": {"model": "opus"}, "economy": {"effort": "low"}}})
        whole = {"host": "codex", "executors": {"risky": {"model": "codex/gpt-9-astra"}}}
        self.assertEqual(modelrule.moved_under_engine(whole)["executors"], {"codex": {"risky": {"model": "codex/gpt-9-astra"}}})
        done = {**cfg, **BOTH}
        self.assertIs(modelrule.moved_under_engine(done), done)   # "engines" there already: as it is

    def test_hub_engines_moves_them_and_a_new_main_engine_does_not_take_them(self):
        import tempfile
        from core import enginescli
        root = tempfile.mkdtemp(prefix="engine-pairs-")
        self.addCleanup(platforms.current.rmtree, root)
        path = os.path.join(root, "hub.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"executors": {"normal": {"model": "opus", "effort": "low"}}}, f)
        enginescli.write(path, "codex", ["codex", "claude"])
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
        self.assertEqual(cfg["executors"], {"claude": {"normal": {"model": "opus", "effort": "low"}}})
        self.assertEqual(cfg["host"], "codex")
        self.assertEqual(modelrule.pair("normal", cfg, "claude"), ("opus", "low"))   # still Claude's
        self.assertEqual(modelrule.pair("normal", cfg, "codex"), ("", "medium"))


class Inherit(unittest.TestCase):
    """The fold: an executor is on its raiser's engine; a model of its pair that names the other engine takes it there."""

    def setUp(self):
        self.st, self.seq = reducer.empty(), 0
        self.ev("session.requested", "hub", cwd="/home/x/hub", session_id="s-h", kind="hub", **OWN)
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        self.ev("codex.host", None, on=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.assertIsNone(self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN))
        self.ev("session.requested", "docs", cwd="/home/x/docs", session_id="s-d", **OWN)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 100 + self.seq, "type": type,
                                                   "entity": entity, "data": data})
        return why

    def raise_(self, name, by, **pin):
        self.assertIsNone(self.ev("session.requested", name, cwd=f"/home/x/{name}", session_id=f"s-{name}",
                                  executor=True, raised_by=by, **pin, **CORE))
        return self.st["sessions"][name]["engine"]

    def test_as_the_raiser(self):
        self.assertEqual(self.raise_("maps-1", "maps"), "codex")    # no model of its pair (Codex's default)
        self.assertEqual(self.raise_("docs-1", "docs"), "claude")
        self.assertEqual(self.raise_("maps-2", "maps-1"), "codex")  # an executor's executor: the nearest raiser

    def test_a_pair_that_names_the_other_engine_takes_it_there(self):
        self.assertEqual(self.raise_("docs-1", "docs", model="codex/gpt-9-sol"), "codex")
        self.assertEqual(self.raise_("maps-1", "maps", model="sonnet"), "claude")

    def test_an_engine_the_hub_has_not_is_not_inherited(self):
        self.ev("engines.set", None, main="claude", allowed=["claude"], **CORE)
        self.ev("codex.host", None, on=False, **CORE)
        self.assertEqual(self.raise_("maps-1", "maps"), "claude")


class Cli(unittest.TestCase):
    """hub task run takes the pair of the raiser's engine: a session on Codex names Codex's, one on Claude Claude's."""

    def setUp(self):
        import tempfile
        from core import journal
        self.state = tempfile.mkdtemp(prefix="engine-pairs-cli-")
        self.addCleanup(platforms.current.rmtree, self.state)
        self.cfg = os.path.join(self.state, "hub.json")
        with open(self.cfg, "w") as f:
            json.dump({**BOTH, "executors": {"codex": {"normal": {"model": "codex/gpt-9-sol", "effort": "low"}}}}, f)
        j = journal.Journal(os.path.join(self.state, "journal.jsonl"))
        j.append("session.requested", "hub", {"cwd": "/home/x/hub", "session_id": "s-h", "kind": "hub", **OWN})
        j.append("engines.set", None, {"main": "claude", "allowed": ["claude", "codex"], **CORE})
        j.append("codex.host", None, {"on": True, **CORE})
        for name in ("maps", "docs"):
            j.append("session.requested", name, {"cwd": f"/home/x/{name}", "session_id": f"s-{name}", **OWN})
        j.append("session.model_set", "maps", {"model": "codex/gpt-9-astra", **OWN})

    def run_(self, me):
        import subprocess
        import sys
        from core import spool
        env = {**CLEAN, "HUB_STATE_DIR": self.state, "HUB_CONFIG": self.cfg, "HUB_CLI_WAIT": "0", "HUB_SESSION": me}
        bin_hub = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "hub")
        r = subprocess.run([sys.executable, bin_hub, "task", "run", f"{me}-1", "summary", "--work", "normal"],
                           env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [ev for _, ev in spool.take(os.path.join(self.state, "spool"))][-1]["data"]

    def test_the_pair_of_the_raisers_engine(self):
        got = self.run_("maps")
        self.assertEqual((got["model"], got["effort"]), ("codex/gpt-9-sol", "low"))
        self.assertNotIn("economy", got)   # Codex's saving: only what the settings name
        got = self.run_("docs")
        self.assertEqual((got["model"], got["effort"]), ("sonnet", "high"))


from tests import test_economy   # noqa: E402 — the economy fold harness (notes becomes a mini-hub); the module, not
#                                    its classes: a TestCase under a name here would run its tests twice (test_suite_once)


class Budget(test_economy.Core):
    """Spec §7: each engine's pool has its own saving mode; a request waits only on its executor's engine, the card
    names the engine and its buttons raise only that engine's queue. A fact without an engine is home's (Claude here)."""

    def setUp(self):
        super().setUp()
        self.eco()
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        self.ev("codex.host", None, on=True, **CORE)
        self.assertIsNone(self.ev("session.model_set", "notes", model="codex/gpt-9-astra", **OWN))
        self.assertEqual(reducer.engine_of(self.st, self.st["sessions"]["notes"]), "codex")
        self.assertTrue(budget_mod.mode(self.st, "codex"))

    def test_each_engine_its_own_mode(self):
        self.mode("economy", engine="codex")
        self.assertEqual((budget_mod.mode(self.st, "codex"), budget_mod.mode(self.st, "claude")), ("economy", None))
        self.assertEqual(self.st["budget"]["engines"]["codex"]["mode"], "economy")
        self.assertNotEqual(self.st["budget"].get("mode"), "economy")   # Claude's record (home) is untouched
        self.held()   # notes (Codex) asks: its executor waits on Codex's economy
        texts = self.hub_texts()
        self.assertTrue(any(t.startswith("Codex executors — ") and "--engine codex" in t for t in texts), texts)

    def test_a_claude_economy_does_not_hold_a_codex_request(self):
        self.mode("economy")   # no engine: home, Claude
        self.session_task_turn()
        self.assertIsNone(self.run_task("notes-a"))
        self.assertEqual(self.state_of("notes-a"), "ready")

    def test_both_pools_at_once_one_card_each(self):
        live = self.live()
        self.assertIsNone(self.folder("api-x"))   # a mini-hub on Claude too (as eco makes notes one)
        self.respawned()
        self.unpark(live)
        self.assertTrue(budget_mod.mode(self.st, "claude"), self.st["sessions"]["api-x"])
        self.mode("economy", engine="codex")
        self.mode("economy")
        self.held("notes-1")   # Codex's
        texts = self.hub_texts()
        self.assertEqual(sum(t.startswith("Codex executors — ") for t in texts), 1, texts)
        self.assertFalse(any(t.startswith("Claude Code executors — ") for t in texts), texts)   # nothing of Claude's held
        self.assertEqual(budget_mod.saving(self.st), True)

    def test_a_request_of_its_own_engine(self):
        # a wake or a revive of an executor: the engine of its conversation, not its raiser's
        self.assertEqual(budget_mod.run_engine(self.st, "notes", None, "claude"), "claude")
        self.assertEqual(budget_mod.run_engine(self.st, "notes"), "codex")
        self.assertEqual(budget_mod.run_engine(self.st, "notes", None, "nope"), "codex")

    def test_the_page_sees_another_engines_mode(self):
        self.assertIsNone(budget_mod.view(self.st))
        self.mode("economy", engine="codex")
        got = budget_mod.view(self.st)
        self.assertEqual((got["mode"], got["engine"]), ("economy", "Codex"))

    def test_each_record_keeps_its_engine_when_the_home_one_changes(self):
        self.mode("economy", engine="codex")
        self.mode("owner")   # home: Claude
        self.ev("engines.set", None, main="codex", allowed=["codex"], **CORE)   # Codex is home now
        self.assertEqual(self.st["budget"]["mode"], "economy")
        self.assertEqual(self.st["budget"]["engines"]["claude"]["mode"], "owner")
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        self.assertEqual((self.st["budget"]["mode"], self.st["budget"]["engines"]["codex"]["mode"]),
                         ("owner", "economy"))

    def test_hub_task_go_judges_a_wake_by_its_own_engine(self):
        """A queued wake of an executor whose conversation is on Claude, raised by a Codex mini-hub: the hub's
        `hub task go` checks it against Claude's mode, not its raiser's (Codex waits for the owner's word here)."""
        self.mode("owner", engine="codex")
        self.held("notes-1")
        self.st["runs"]["notes-1"]["engine"] = "claude"   # as _raiser_wakes records a sleeper's own engine
        self.assertIsNone(self.ev("task.run_go", "notes-1", **test_economy.by("hub")))
        self.assertEqual(self.st["runs"]["notes-1"]["state"], "ready")

    def test_the_queue_of_one_engine_is_raised_by_its_card(self):
        self.mode("economy", engine="codex")
        self.held("notes-1")
        self.assertEqual(budget_mod.run_engine(self.st, "notes", self.st["runs"]["notes-1"].get("model")), "codex")
        self.assertEqual([n for n, _ in budget_mod.held_runs(self.st, "codex")], ["notes-1"])
        self.assertEqual(budget_mod.held_runs(self.st, "claude"), [])


OWNER = test_economy.OWNER


class BudgetDaemon(unittest.TestCase):
    """The daemon reads each engine's pool: Codex's limits put Codex's executors in economy (a fact with its engine),
    Claude's mode stays as it is."""

    setUp = test_economy.Daemon.setUp   # its hub (notes is an agent), not its tests

    def test_codex_by_its_own_limits(self):
        from core import journal
        core = {"channel": "core", "owner": False}
        self.h.record("engines.set", None, {"main": "claude", "allowed": ["claude", "codex"], **core})
        self.h.record("codex.host", None, {"on": True, **core})
        self.h.record("session.model_set", "notes", {"model": "codex/gpt-9-astra", **OWNER})
        self.h.record("session.started", "notes", {})   # its relaunch on Codex
        self.h.record("session.folder", "notes", {"git": "ok", "dirty": 0, "channel": "core"})
        self.assertTrue(budget_mod.mode(self.h.state, "codex"))
        self.h.record("account.limits", None, {"engine": "codex", "windows": {
            "five_hour": {"used": 0.9, "resets": self.h.clock() + 3600}}}, src="host")
        self.h.budget_mode()
        self.h.budget_mode()
        facts = [e["data"] for e in journal.read_tail(os.path.join(self.h.state_dir, "journal.jsonl"))
                 if e["type"] == "budget.mode"]
        self.assertEqual([(f["mode"], f.get("engine")) for f in facts], [("economy", "codex")])
        self.assertEqual(budget_mod.mode(self.h.state, "codex"), "economy")
        self.assertIsNone(budget_mod.mode(self.h.state, "claude"))   # no mini-hub on Claude
        # Codex turned off with its mode on: back to normal, its card withdrawn
        self.h.record("engines.set", None, {"main": "claude", "allowed": ["claude"], **core})
        self.h.budget_mode()
        self.h.budget_mode()
        facts = [e["data"] for e in journal.read_tail(os.path.join(self.h.state_dir, "journal.jsonl"))
                 if e["type"] == "budget.mode"]
        self.assertEqual([(f["mode"], f.get("engine")) for f in facts], [("economy", "codex"), ("normal", "codex")])


if __name__ == "__main__":
    unittest.main()
