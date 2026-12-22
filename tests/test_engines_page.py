"""The page part of two engines in one hub (spec d3155086, slice 6), server side: snap.engines, GET/POST /api/engines
(the same change as `hub engines`), the model lists by engine, the executor pairs per engine in «Settings». A hub with one
engine gets what it got before."""
import tests  # noqa: F401 — keeps the machine's settings out
import json
import os
import unittest
from unittest import mock

from modules.web import settings
from tests import test_web

OWN = {"channel": "cli", "owner": True}
CORE = {"channel": "core", "owner": False}


class Page(test_web.WebTest):
    def hub(self, engines=None, extra=None):
        from core import codexcli
        self.cfg = os.path.join(self.state, "hub.json")
        with open(self.cfg, "w") as f:
            json.dump({**({"engines": engines} if engines else {}), **(extra or {})}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": self.cfg})
        env.start()
        self.addCleanup(env.stop)

        class Rpc:
            def call(self, method, params):
                return {"data": [{"model": "gpt-a", "displayName": "GPT-A", "isDefault": True,
                                  "supportedReasoningEfforts": [{"reasoningEffort": e} for e in ("low", "high")]}]}
        codexcli.fetch_models(self.state, rpc=Rpc())
        self.j.append("session.requested", "hub", {"cwd": "/home/x/hub", "session_id": "s-h", "kind": "hub", **OWN})
        if engines and len(engines["allowed"]) > 1:
            self.j.append("engines.set", None, {"main": engines["default"], "allowed": engines["allowed"], **CORE})
            self.j.append("codex.host", None, {"on": True, **CORE})
        self.j.append("session.requested", "maps", {"cwd": "/home/x/maps", "session_id": "s-m", **OWN})
        if engines and "codex" in engines["allowed"]:
            self.j.append("session.model_set", "maps", {"model": "codex/gpt-a", **OWN})
        self.j.append("session.started", "maps", {"session_id": "s-m"})
        self.settle()

    def written(self):
        with open(self.cfg) as f:
            return json.load(f)

    def test_one_engine_lists_and_rows_as_before(self):
        self.hub()
        snap = self.snap()
        self.assertEqual(snap["commands"]["models"], ["opus", "sonnet", "fable", "haiku", "default"])
        self.assertNotIn("groups", snap["commands"])
        self.assertEqual([(e["id"], e["allowed"], e["default"]) for e in snap["engines"]],
                         [("claude", True, True), ("codex", False, False)])
        keys = [r["key"] for r in snap["settings"] if r["key"].startswith("executors.")]
        self.assertIn("executors.normal.model", keys)
        self.assertFalse([k for k in keys if settings.ENGINE_KEY.match(k)])

    def test_two_engines_list_both_groups_main_first(self):
        self.hub({"default": "claude", "allowed": ["claude", "codex"]})
        cmd = self.snap()["commands"]
        self.assertEqual(cmd["groups"], {"claude": ["opus", "sonnet", "fable", "haiku"], "codex": ["codex/gpt-a"]})
        self.assertEqual(cmd["main"], "claude")
        self.assertEqual(cmd["models"][-1], "default")
        self.assertEqual(cmd["titles"], {"codex/gpt-a": "GPT-A"})
        self.assertNotIn("codex", cmd)   # the mark of a hub entirely on Codex stays its own
        self.assertNotIn("default", cmd["model_efforts"])   # "default" is Claude's here: every level

    def test_snapshot_engines_rows(self):
        self.hub({"default": "claude", "allowed": ["claude", "codex"]})
        self.j.append("account.limits", None, {"engine": "codex", "status": "allowed",
                                               "windows": {"five_hour": {"used": 0.63, "resets": 4e9}}})
        self.settle()
        rows = {e["id"]: e for e in self.snap()["engines"]}
        self.assertEqual((rows["claude"]["sessions"], rows["codex"]["sessions"]), (1, 1))   # hub, maps
        self.assertEqual(rows["codex"]["limits"]["windows"]["five_hour"]["used"], 0.63)
        self.assertNotEqual(rows["claude"]["limits"].get("engine"), "codex")   # Codex's reading is not Claude's
        self.assertEqual((rows["claude"]["label"], rows["codex"]["label"]), ("Claude Code", "Codex"))

    def test_get_engines_has_each_program_and_sign_in(self):
        self.hub({"default": "claude", "allowed": ["claude", "codex"]})
        code, body = self.req("GET", "/api/engines")
        self.assertEqual(code, 200)
        got = json.loads(body)
        self.assertEqual([e["id"] for e in got["engines"]], ["claude", "codex"])
        self.assertIn("program", got["engines"][0])
        self.assertFalse(got["codex_only_host"])

    def test_the_source_of_each_engine_is_read_and_set_from_the_page(self):
        # core/enginesource: «Settings → Accounts» shows where each engine's program comes from (only an engine that is
        # on) and sets it through the settings' allowlist — "pinned" or "local", nothing else
        from core import enginesource
        self.hub({"default": "claude", "allowed": ["claude"]})
        seen = {"setting": "pinned", "source": "pinned", "path": "/home/x/claude", "reason": None, "version": "2.1.400"}
        with mock.patch.object(enginesource, "status", lambda engine, state, cfg=None: {**seen, "engine": engine}):
            got = {e["id"]: e for e in json.loads(self.req("GET", "/api/engines")[1])["engines"]}
        self.assertEqual(got["claude"]["source"], {**seen, "engine": "claude"})
        self.assertIsNone(got["codex"]["source"])   # off on this hub
        self.assertEqual(self.req("POST", "/api/settings/set", {"key": "claude_source", "value": "local"})[0], 200)
        self.assertEqual(self.written()["claude_source"], "local")
        self.assertEqual(self.req("POST", "/api/settings/set", {"key": "claude_source", "value": "/home/x/claude"})[0], 400)
        self.assertNotIn("claude_source", [r["key"] for r in self.snap()["settings"] if r.get("place") != "hidden"])

    def test_get_engines_says_whether_the_browser_is_on_this_machine_with_a_screen(self):
        # «Settings → Accounts» signs Claude Code in: on the hub's machine with a screen its local link, elsewhere
        # Anthropic's page and a code to paste (as the setup band)
        self.hub()
        screens = []

        class Setup(test_web.ReadySetup):
            def has_screen(self, local):
                screens.append(local)
                return screen
        self.web._setup = Setup()
        for screen, here in ((True, True), (False, False)):
            code, body = self.req("GET", "/api/engines")
            self.assertEqual((code, json.loads(body)["here"]), (200, here))
        self.assertEqual(screens, [True, True])   # the test's request is from this machine

    def test_post_turns_codex_off_moving_its_sessions_and_keeps_host_in_step(self):
        self.hub({"default": "claude", "allowed": ["claude", "codex"]}, {"executors": {"normal": {"model": "opus"}}})
        code, body = self.req("POST", "/api/engines", {"do": "deny", "engine": "codex", "move": True})
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["moved"], ["maps"])
        self.assertEqual(self.written()["engines"], {"default": "claude", "allowed": ["claude"]})
        self.assertNotIn("host", self.written())
        facts = [(e["type"], e["entity"], e["data"].get("model")) for e in self.spooled()]
        self.assertIn(("session.model_set", "maps", "default"), facts)
        self.assertIn(("settings.changed", None, None), facts)

    def test_post_main_codex_writes_host_and_refuses_the_main_one_off(self):
        self.hub({"default": "claude", "allowed": ["claude", "codex"]})
        self.assertEqual(self.req("POST", "/api/engines", {"do": "main", "engine": "codex"})[0], 200)
        self.assertEqual((self.written()["engines"]["default"], self.written()["host"]), ("codex", "codex"))
        code, _ = self.req("POST", "/api/engines", {"do": "deny", "engine": "codex"})
        self.assertEqual(code, 409)
        for bad in ({"do": "drop", "engine": "codex"}, {"do": "allow", "engine": "gpt"}, {"do": "allow", "engine": "codex", "move": True},
                    {"do": "deny", "engine": "codex", "move": "yes"}):
            self.assertEqual(self.req("POST", "/api/engines", bad)[0], 400, bad)

    def test_executor_pairs_are_a_group_per_engine_and_written_under_it(self):
        self.hub({"default": "claude", "allowed": ["claude", "codex"]}, {"executors": {"normal": {"model": "opus", "effort": "low"}}})
        rows = {r["key"]: r for r in self.snap()["settings"] if r["key"].startswith("executors.")}
        self.assertNotIn("executors.normal.model", rows)
        self.assertEqual(rows["executors.claude.normal.model"]["value"], "opus")   # the pair without an engine is Claude's
        self.assertIn("codex/gpt-a", rows["executors.codex.normal.model"]["choices"])
        self.assertNotIn("opus", rows["executors.codex.normal.model"]["choices"])
        self.assertNotEqual(rows["executors.claude.normal.model"]["group"], rows["executors.codex.normal.model"]["group"])
        # a write of the legacy engine's pair moves the pair without an engine under it, both halves
        self.assertEqual(self.req("POST", "/api/settings/set", {"key": "executors.claude.normal.model", "value": "sonnet"})[0], 200)
        self.assertEqual(self.written()["executors"], {"claude": {"normal": {"model": "sonnet", "effort": "low"}}})
        self.assertEqual(self.req("POST", "/api/settings/set", {"key": "executors.codex.normal.model", "value": "codex/gpt-a"})[0], 200)
        self.assertEqual(self.req("POST", "/api/settings/set", {"key": "executors.codex.risky.model", "value": "opus"})[0], 400)
        from core import modelrule
        cfg = self.written()
        self.assertEqual(modelrule.pair("normal", cfg, "codex")[0], "codex/gpt-a")
        self.assertEqual(modelrule.pair("normal", cfg, "claude"), ("sonnet", "low"))

    def test_a_pair_row_without_an_engine_writes_under_the_engine_once_pairs_live_there(self):
        # review: once `hub engines` moved the pairs under their engine, the page's row without an engine wrote the old key
        # and its one half hid the engine's other half (the owner's effort "low" gone)
        self.hub({"default": "claude", "allowed": ["claude"]}, {"executors": {"claude": {"normal": {"model": "opus", "effort": "low"}}}})
        self.assertEqual(self.req("POST", "/api/settings/set", {"key": "executors.normal.model", "value": "sonnet"})[0], 200)
        from core import modelrule
        self.assertEqual(self.written()["executors"], {"claude": {"normal": {"model": "sonnet", "effort": "low"}}})
        self.assertEqual(modelrule.pair("normal", self.written()), ("sonnet", "low"))
        whats = [e["data"]["what"] for e in self.spooled() if e["type"] == "settings.changed"]
        self.assertEqual(whats, ["executors.normal.model", "executors"])   # the section is the page's edit (configwatch)

    def test_a_failed_engine_write_moves_no_session(self):
        self.hub({"default": "claude", "allowed": ["claude", "codex"]})
        with mock.patch("core.enginescli.write", side_effect=OSError("disk full")):
            code, _ = self.req("POST", "/api/engines", {"do": "deny", "engine": "codex", "move": True})
        self.assertNotEqual(code, 200)
        self.assertEqual([e for e in self.spooled() if e["type"] == "session.model_set"], [])
        self.assertEqual(self.written()["engines"]["allowed"], ["claude", "codex"])

    def test_an_engine_change_marks_the_executors_section_the_pages_edit(self):
        self.hub({"default": "claude", "allowed": ["claude"]})
        self.assertEqual(self.req("POST", "/api/engines", {"do": "allow", "engine": "codex"})[0], 200)
        whats = [e["data"]["what"] for e in self.spooled() if e["type"] == "settings.changed"]
        self.assertEqual(whats, ["engines", "executors"])

    def test_a_lost_codex_sign_in_is_said_on_its_row(self):
        self.hub({"default": "claude", "allowed": ["claude", "codex"]})
        self.j.append("codex.login", None, {"email": "a@example.test", "plan": "pro", **CORE})
        self.j.append("codex.auth_lost", None, {"why": "401", **CORE})
        self.settle()
        row = next(e for e in self.snap()["engines"] if e["id"] == "codex")
        self.assertTrue(row.get("lost"), row)

    def test_one_engine_shows_the_pair_in_effect_after_hub_engines_moved_it(self):
        # `hub engines` moved the pair under its engine (enginescli.write): the row shows that one, not the default
        self.hub({"default": "claude", "allowed": ["claude"]}, {"executors": {"claude": {"normal": {"model": "opus"}}}})
        rows = {r["key"]: r for r in self.snap()["settings"]}
        self.assertEqual(rows["executors.normal.model"]["value"], "opus")


def load_tests(loader, standard, pattern):
    """Only our own: WebTest's run in test_web."""
    suite = unittest.TestSuite()
    suite.addTests(Page(n) for n in Page.__dict__ if n.startswith("test"))
    return suite


if __name__ == "__main__":
    unittest.main()
