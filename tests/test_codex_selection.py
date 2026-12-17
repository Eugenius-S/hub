"""Codex Settings, the next start of a long-lived host and the native PreToolUse hook. No real process."""
import tests  # noqa: F401
import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

import platforms
from core import catalog, modellist
from hooks import deny_hint
from hosts import codex, codex_cmds, codex_rules
from modules.web import settings
from modules.web.server import Web

MODELS = [{"id": name, "title": name, "default": i == 0, "efforts": levels, "effort": "low"}
          for i, (name, levels) in enumerate([("sample-a", ["low", "high"]),
                                             ("sample-future", ["low", "high", "ultra"]), ("small", ["low"])])]
IDS = [m["id"] for m in MODELS]


class Base(unittest.TestCase):
    def setUp(self):
        self.state = self.enterContext(tempfile.TemporaryDirectory())
        self.cfg = Path(self.state) / "hub.json"
        self.enterContext(mock.patch.dict(os.environ, {"HUB_CONFIG": str(self.cfg), "HUB_STATE_DIR": self.state,
                                                       "HUB_CONFIG_DIR": self.state, "HUB_CODEX": ""}))
        self.config({"model": "sample-a", "effort": "low", "watch_model": "unchanged"})
        modellist.write(self.state, "codex", MODELS)

    def config(self, own):
        self.cfg.write_text(json.dumps({"host": "codex", **({"codex": own} if own else {})}), encoding="utf-8")


class Settings(Base):
    def test_only_hubs_with_codex_show_both_defaults_and_the_visible_list(self):
        for cfg in ({"host": "codex"}, {"engines": {"default": "claude", "allowed": ["claude", "codex"]}}, {}):
            rows = {r["key"]: r for r in settings.view(cfg, {}, "en", codex_models=IDS)}
            self.assertEqual("model" in rows, "host" not in cfg)
            for key, choices in [("codex.model", ["", *IDS]), ("codex.effort", ["", "low", "high", "ultra"])]:
                if not cfg:
                    self.assertNotIn(key, rows)
                    self.assertIsNotNone(settings.validate(key, "", "en", cfg)[1])
                    continue
                self.assertIn(key, rows)
                self.assertEqual(rows[key]["choices"], choices)
                self.assertEqual((rows[key]["kind"], rows[key]["value"], rows[key]["place"]), ("enum", "", "more"))

    def test_page_changes_and_clears_one_default_without_rewriting_the_other(self):
        web = Web(self.state)
        self.addCleanup(web.stop.set)
        self.enterContext(mock.patch.object(web, "models_of", return_value=MODELS))
        for key in ("codex.model", "codex.effort"):
            for bad in ("not-listed", "abc", -1, 0, None, 10**30, False, [], {}):
                self.assertEqual(web.settings_set(key, bad)[0], 400)
        for key, value in (("codex.model", "small"), ("codex.effort", "high")):
            code, answer = web.settings_set(key, value)
            self.assertEqual(code, 200, answer)
        own = lambda: catalog.load_config(self.state)["codex"]  # noqa: E731
        self.assertEqual(own(), {"model": "small", "effort": "high", "watch_model": "unchanged"})
        self.assertEqual(web.settings_set("codex.model", "")[0], 200)
        self.assertEqual(own(), {"effort": "high", "watch_model": "unchanged"})
        self.assertEqual(web.settings_set("codex.effort", "")[0], 200)
        self.assertEqual(own(), {"watch_model": "unchanged"})


class Recorder:
    """The host writes the real protocol into memory."""
    def __init__(self, cmd, **kw):
        self.pid, self.stdin, self.stdout = 0, io.StringIO(), io.StringIO()

    def poll(self):
        return None

    def request(self, method):
        return next(x for x in map(json.loads, self.stdin.getvalue().splitlines()) if x["method"] == method)


class Launch(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(codex_cmds.KNOWN, {}, clear=True))
        self.enterContext(mock.patch.object(codex_rules, "prepare_home"))
        self.host = codex.CodexHost(self.state, codex=(), all_sessions=True, default_model="sample-a", default_effort="low")
        self.enterContext(mock.patch.object(self.host, "end_orphans"))
        self.enterContext(mock.patch.object(self.host, "instructions", return_value="Test."))
        self.enterContext(mock.patch.object(self.host, "tool_flags", return_value=[]))
        self.enterContext(mock.patch.object(self.host, "reader", return_value=lambda: None))
        self.enterContext(mock.patch.object(platforms.current, "oom_first"))
        self.enterContext(mock.patch.object(platforms.current, "session_tree", return_value=None))
        self.enterContext(mock.patch.object(codex_rules, "trusted", return_value=True))
        self.enterContext(mock.patch.object(codex_rules.codex_sandbox, "refusal", return_value=None))
        self.enterContext(mock.patch.object(codex.subprocess, "Popen", Recorder))

    def launch(self, resume=False, **kw):
        self.host.procs.clear()
        if resume:
            self.host._remember("a", "s", "existing")
        self.host.spawn("a", "s", resume=resume, cwd=self.state, **kw)
        proc = self.host.procs["a"]
        start = proc.popen.request("thread/resume" if resume else "thread/start")
        if resume:
            self.assertEqual(start["params"]["threadId"], "existing")
        return proc, start

    def first_turn(self, proc, start):
        thread = {"id": start["params"].get("threadId", "t")}
        result = {"thread": thread, "model": start["params"].get("model", "sample-a")}
        self.host._response("a", proc, {"id": start["id"], "result": result})
        data = [{"id": m["id"], "supportedReasoningEfforts": [{"reasoningEffort": e} for e in m["efforts"]]}
                for m in MODELS]
        listing = proc.popen.request("model/list")
        self.host._response("a", proc, {"id": listing["id"], "result": {"data": data}})
        self.host.type("a", "first")
        turn = proc.popen.request("turn/start")["params"]
        return turn.get("model"), turn.get("effort")

    def test_one_host_reloads_defaults_on_start_and_resume_and_keeps_each_override(self):
        self.config({"model": "sample-future", "effort": "high"})
        for model, effort, want in [(None, None, ("sample-future", "high")),
                                    ("codex/sample-a", None, ("sample-a", "high")),
                                    (None, "low", ("sample-future", "low")),
                                    ("codex/sample-a", "low", ("sample-a", "low"))]:
            with self.subTest(model=model, effort=effort):
                proc, start = self.launch(model=model, effort=effort)
                self.assertEqual((start["params"].get("model"), proc.effort), want)
                self.assertEqual(self.first_turn(proc, start), want)
        self.config({"model": "sample-a", "effort": "high"})
        proc, start = self.launch(True)
        self.assertEqual((start["params"]["model"], proc.effort), ("sample-a", "high"))
        self.assertEqual(self.first_turn(proc, start), ("sample-a", "high"))
        self.config(None)
        proc, start = self.launch(True)
        self.assertEqual((start["params"].get("model"), proc.effort), (None, None))
        self.assertEqual(self.first_turn(proc, start), (None, None))

    def test_unsupported_level_still_fits_at_the_host_and_slash_keeps_working(self):
        self.config({"model": "small", "effort": "high"})
        proc, start = self.launch(True)
        self.assertEqual(self.first_turn(proc, start), ("small", "low"))
        self.host.type("a", "/model codex/sample-future")
        self.host.type("a", "/effort high")
        self.assertEqual((proc.model, proc.effort), ("sample-future", "high"))
        self.assertEqual(catalog.load_config(self.state)["codex"]["effort"], "high")


class Native(Base):
    def setUp(self):
        super().setUp()
        self.home = Path(self.state) / "codex-home"
        self.home.mkdir()
        self.enterContext(mock.patch.dict(os.environ, {"HUB_ON_CODEX": "1", "HUB_SESSION": "a",
                                                       "HUB_CODEX_BIN": str(self.home / "codex"),
                                                       "CODEX_HOME": str(self.home), "HUB_CORE_MODEL": ""}))
        codex_rules.thread({}, name="a", state_dir=self.state)
        self.index = self.home / "state_5.sqlite"

    def database(self, path=None):
        db = self.enterContext(contextlib.closing(sqlite3.connect(path or self.index)))
        db.execute("create table threads (id text primary key, model text, reasoning_effort text)")
        db.executemany("insert into threads values (?, ?, ?)", [
            ("root", "sample-a", "high"), ("child", "sample-future", "low"), ("old", None, None)])
        db.commit()
        return db

    def hook(self, tool="collaborationspawn_agent", parent="root", agent=None, **kw):
        hook = {"tool_name": tool, "tool_input": {"message": "test", "task_name": "sub", **kw},
                "session_id": parent, "cwd": self.state}
        if agent is not None:
            hook.update(agent_id=agent, agent_type="default")
        with mock.patch.object(deny_hint, "GIVEN", json.dumps(hook)), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(deny_hint.run(), 0)
        return json.loads(out.getvalue() or "{}").get("hookSpecificOutput", {})

    def test_each_missing_value_comes_from_the_immediate_parent(self):
        db = self.database()
        for parent, model, effort in (("root", "sample-a", "high"), ("child", "sample-future", "low")):
            for name in ("collaborationspawn_agent", "collaboration.spawn_agent", "spawn_agent", "Agent"):
                for args in ({}, {"model": "sample-a"}, {"reasoning_effort": "ultra"}):
                    out = self.hook(name, parent, fork_turns="none", agent_type="worker", **args)
                    self.assertEqual(out.get("permissionDecision"), "allow", out)
                    self.assertEqual(out["updatedInput"], {"model": model, "reasoning_effort": effort,
                                     "fork_turns": "none", "task_name": "sub", "message": "test",
                                     "agent_type": "worker", **args})
        db.execute("update threads set reasoning_effort='low' where id='root'")
        db.commit()
        self.assertEqual(self.hook()["updatedInput"]["reasoning_effort"], "low")

    def test_history_does_not_change_which_parent_settings_are_inherited(self):
        self.database()
        # MultiAgentV2 defaults to all and accepts old turn counts as strings.
        for history in ({}, {"fork_turns": "all"}, {"fork_turns": "3"}, {"fork_turns": "none"}):
            for selection in ({}, {"model": "sample-a"}, {"reasoning_effort": "high"}):
                with self.subTest(history=history, selection=selection):
                    out = self.hook(agent="child", agent_type="worker", **history, **selection)
                    self.assertEqual(out.get("updatedInput"), {
                        "message": "test", "task_name": "sub", "agent_type": "worker", **history,
                        "model": "sample-future", "reasoning_effort": "low", **selection})
            self.assertFalse(self.hook(model="sample-future", reasoning_effort="low", **history))

    def test_followups_use_the_native_path(self):
        self.database()
        for tool in ("collaborationfollowup_task", "send_message", "send_input", "resume_agent", "other_agent"):
            self.assertFalse(self.hook(tool, target="child"))

    def test_explicit_model_only_inherits_a_level_it_lists(self):
        db = self.database()
        db.execute("update threads set model='gpt-6-sol', reasoning_effort='ultra' where id='root'")
        db.commit()
        modellist.write(self.state, "codex", [
            {"id": "gpt-6-sol", "efforts": ["high", "ultra"]},
            {"id": "gpt-5.5", "efforts": ["low", "medium", "high", "xhigh"], "effort": "medium"}])
        self.assertFalse(self.hook(model="gpt-5.5"))
        self.assertFalse(self.hook(model="gpt-5.5", reasoning_effort="ultra"))
        self.assertEqual(self.hook().get("updatedInput"), {"message": "test", "task_name": "sub",
                                                           "model": "gpt-6-sol", "reasoning_effort": "ultra"})
        db.execute("update threads set reasoning_effort='high' where id='root'")
        db.commit()
        self.assertEqual(self.hook(model="gpt-5.5").get("updatedInput"), {
            "message": "test", "task_name": "sub", "model": "gpt-5.5", "reasoning_effort": "high"})

    def test_an_old_list_still_confirms_supported_effort_without_refreshing(self):
        self.database()
        path = Path(modellist.path(self.state, "codex"))
        models = [*MODELS, {"id": "gpt-5.5", "efforts": ["low", "medium", "high", "xhigh"], "effort": "medium"}]
        fetch = self.enterContext(mock.patch("core.codexcli.fetch_models", return_value=[]))
        for ts in (time.time() - 20 * 60, 1):
            with self.subTest(ts=ts):
                path.write_text(json.dumps({"ts": ts, "models": models}), encoding="utf-8")
                self.assertEqual(self.hook(model="gpt-5.5").get("updatedInput"), {
                    "message": "test", "task_name": "sub", "model": "gpt-5.5", "reasoning_effort": "high"})
                self.assertFalse(self.hook(model="small"))
                self.assertFalse(self.hook(model="unlisted"))
                self.assertFalse(self.hook(model="gpt-5.5", reasoning_effort="low"))
        fetch.assert_not_called()

    def test_unknown_model_or_unavailable_levels_leave_the_spawn_untouched(self):
        self.database()
        for model in ("unlisted", ""):
            with self.subTest(model=model):
                self.assertFalse(self.hook(model=model))
        modellist.write(self.state, "codex", [{"id": "sample-a", "efforts": []}])
        self.assertFalse(self.hook(model="sample-a"))
        path = Path(modellist.path(self.state, "codex"))
        for ts in ("NaN", 10**400):
            with self.subTest(ts=ts):
                path.write_text(json.dumps({"ts": ts, "models": MODELS}), encoding="utf-8")
                self.assertFalse(self.hook(model="sample-a"))
        path.write_text("broken", encoding="utf-8")
        self.assertFalse(self.hook(model="sample-a"))
        path.unlink()
        self.assertFalse(self.hook(model="sample-a"))
        self.assertEqual(self.hook(reasoning_effort="low").get("updatedInput"), {
            "message": "test", "task_name": "sub", "model": "sample-a", "reasoning_effort": "low"})

    def test_nested_spawn_uses_agent_id_even_though_session_id_still_names_the_root(self):
        self.database()
        out = self.hook(parent="root", agent="child", fork_turns="none")
        self.assertEqual(out.get("updatedInput"), {"message": "test", "task_name": "sub", "fork_turns": "none",
                                                  "model": "sample-future", "reasoning_effort": "low"})
        self.assertFalse(self.hook(parent="root", agent="missing"))
        self.assertFalse(self.hook(parent="root", agent="old"))

    def test_missing_changed_or_locked_index_leaves_the_call_untouched(self):
        self.assertFalse(self.hook())
        self.assertFalse(self.index.exists())
        db = self.database()
        self.assertFalse(self.hook(parent="old"))
        self.assertFalse(self.hook(parent="unknown"))
        db.execute("begin exclusive")
        self.assertFalse(self.hook())
        db.rollback()
        self.assertEqual(self.hook().get("permissionDecision"), "allow")
        db.execute("alter table threads rename column reasoning_effort to other_level")
        db.commit()
        self.assertFalse(self.hook())
        self.assertFalse(self.hook(model="sample-a", reasoning_effort="high"))

    def test_no_stale_fallback_after_an_index_upgrade(self):
        self.database()
        (self.home / "state_6.sqlite").touch()
        self.assertFalse(self.hook())
        self.assertFalse(self.hook(model="sample-future", reasoning_effort="low"))

    def test_newest_compatible_index_wins_even_with_a_previous_version_beside_it(self):
        self.database()
        db = self.database(self.home / "state_10.sqlite")
        db.execute("update threads set model='new-model', reasoning_effort='ultra' where id='root'")
        db.execute("delete from threads where id='child'")
        db.commit()
        out = self.hook()
        self.assertEqual(out.get("updatedInput"), {"message": "test", "task_name": "sub",
                                                  "model": "new-model", "reasoning_effort": "ultra"})
        self.assertFalse(self.hook(agent="child"))
        self.assertFalse(self.hook(agent="child", fork_turns="all"))
        self.assertFalse(self.hook(fork_turns="all", model="sample-a"))  # no ultra on sample-a

    def test_unreadable_or_corrupt_index_does_not_change_the_call(self):
        self.index.write_bytes(b"corrupt")
        self.assertFalse(self.hook())
        with mock.patch.object(sqlite3, "connect", side_effect=sqlite3.OperationalError("unavailable")):
            self.assertFalse(self.hook(reasoning_effort="low"))
        with mock.patch.object(sqlite3, "connect", side_effect=AssertionError("unexpected index access")):
            self.assertFalse(self.hook(fork_turns="all", model="sample-a", reasoning_effort="low"))
            self.assertFalse(self.hook(model="sample-future", reasoning_effort="high"))

    def test_existing_denials_win(self):
        self.database()
        with mock.patch.object(deny_hint, "reason", return_value="blocked"):
            self.assertEqual(self.hook()["permissionDecision"], "deny")
