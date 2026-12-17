"""What reaches the session app-server. No subprocess, sign-in or model call."""
import tests  # noqa: F401
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import platforms
from core import catalog, codexwindow
from hosts import codex, codex_rules


class Window(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="window test ")
        self.addCleanup(platforms.current.rmtree, self.state)
        self.cfg = {"host": "codex", "codex": {"model": "sample"}}
        self.enterContext(mock.patch.object(catalog, "config_or_last", return_value=self.cfg))
        self.enterContext(mock.patch.object(codex_rules, "prepare_home"))
        self.enterContext(mock.patch.object(codex_rules, "features", return_value=()))
        self.enterContext(mock.patch.object(platforms.current, "oom_first"))
        self.enterContext(mock.patch.object(platforms.current, "session_tree", return_value=None))
        codexwindow._prepare.cache_clear()
        self.addCleanup(codexwindow._prepare.cache_clear)
        self.ok = subprocess.CompletedProcess([], 0, "")
        self.enterContext(mock.patch.object(subprocess, "run", return_value=self.ok))
        self.host = codex.CodexHost(self.state, codex=("fixture",), all_sessions=True, default_model="sample")
        self.enterContext(mock.patch.object(self.host, "end_orphans"))
        self.enterContext(mock.patch.object(self.host, "reader"))
        self.enterContext(mock.patch.object(self.host, "user_env", return_value={}))
        self.cache = Path(self.host.home) / "models_cache.json"

    def start(self, value, resume=False, **kw):
        self.cfg["codex"]["context_window"] = value
        self.host.procs.clear()
        if resume:
            self.host._remember("a", "sid", "previous")
        with mock.patch.object(codex.subprocess, "Popen") as launch:
            launch.return_value.stdin = io.StringIO()
            self.assertEqual(self.host.spawn("a", "sid", cwd=self.state, resume=resume, **kw), "spawned")
        self.argv = launch.call_args.args[0]
        self.calls = list(map(json.loads, launch.return_value.stdin.getvalue().splitlines()))
        method = "thread/resume" if resume else "thread/start"
        params, = [msg["params"] for msg in self.calls if msg.get("method") == method]
        self.assertIn("skills", params["config"])
        return params["config"]

    def test_change_and_reset_on_resume_without_restarting_the_host(self):
        for value in (1050000, 100000, "default", None, True, 0, -1, 200, 49999, "abc", 100000.5, {}, 2**53):
            cfg = self.start(value, resume=value != 1050000)
            self.assertEqual(cfg.get("model_context_window"), value if value in (1050000, 100000) else None)
            self.assertFalse(any("model_catalog_json=" in arg for arg in self.argv))

    def test_maximum_is_per_model_even_on_a_switch_and_the_default_catalog_is_intact(self):
        models = [{"slug": "one", "context_window": 100000, "max_context_window": 200000},
                  {"slug": "two", "context_window": 150000, "max_context_window": 300000},
                  {"slug": "three", "context_window": 90000}]
        self.cache.write_text(json.dumps({"models": models}), encoding="utf-8")
        cfg = self.start("max", resume=True, model="codex/one")
        self.assertNotIn("model_context_window", cfg)
        paths = [json.loads(v.split("=", 1)[1]) for v in self.argv if v.startswith("model_catalog_json=")]
        self.assertEqual(len(paths), 1)
        result = json.loads(Path(paths[0]).read_text(encoding="utf-8"))["models"]
        self.assertEqual([m["context_window"] for m in result], [200000, 300000, 90000])
        self.assertEqual(json.loads(self.cache.read_text(encoding="utf-8"))["models"], models)
        self.start("default", resume=True)
        self.assertFalse(any("model_catalog_json=" in arg for arg in self.argv))

    def test_per_name_before_group_before_shared_and_mid_turn_off(self):
        self.host.compact_limit = 250000
        for own, group, expected in (({}, 300000, 300000), ({"a": 210000}, 300000, 210000), ({}, None, 250000)):
            self.host.compact_for = own
            cfg = self.start(None, compact_main=group)
            self.assertIn(f"model_auto_compact_token_limit={expected}", self.argv)
            self.assertNotIn("model_auto_compact_token_limit", cfg)
        self.host.compact_limit = None
        self.start(None, compact_main=300000)
        self.assertFalse(any("model_auto_compact_token_limit" in arg for arg in self.argv))

    def info(self):
        proc = self.host.procs["a"]
        rid = next(c["id"] for c in self.calls if c.get("method") in ("thread/start", "thread/resume"))
        with mock.patch.object(codex, "seams", return_value=()):
            facts = self.host._response("a", proc, {"id": rid, "result": {"thread": {"id": "test"}, "model": "sample"}})
        return next(data for kind, _, data in facts if kind == "session.info")

    def fallback(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            config = self.start("max", resume=True)
        self.assertIn("model default", err.getvalue())
        self.assertNotIn(self.state, err.getvalue())
        self.assertNotIn("model_context_window", config)
        self.assertFalse(any("model_catalog_json=" in arg for arg in self.argv))
        self.assertTrue(self.info().get("context_window_fallback"))

    def test_cold_account_and_a_broken_cache(self):
        raw = json.dumps({"models": [{"slug": "one", "context_window": 100000, "max_context_window": 200000,
                                      "base_instructions": "private"}]})
        with mock.patch.object(subprocess, "run", side_effect=[subprocess.CompletedProcess([], 0, raw), self.ok]) as run:
            self.start("max")
            self.assertEqual(codexwindow.metadata(self.host.home),
                             {"one": {"context_window": 100000, "max_context_window": 200000}})
            for broken in ("invalid", "null", '{"models":[]}', '{"models":[{}]}'):
                self.cache.write_text(broken, encoding="utf-8")
                self.fallback()
                self.assertEqual(codexwindow.metadata(self.host.home), {})
            self.start("default")
            self.assertNotIn("context_window_fallback", self.info())
            self.assertEqual([c.args[0][1:3] for c in run.call_args_list], [["debug", "models"], ["features", "list"]])

    def test_refresh_rechecks_only_changed_models_and_uses_the_new_maximum_on_resume(self):
        model = {"slug": "one", "context_window": 100000, "max_context_window": 200000}
        path = self.cache.parent / "hub-window-max.json"
        with mock.patch.object(subprocess, "run", return_value=self.ok) as run:
            for stamp, maximum, checks in ((0, 200000, 1), (1, 200000, 1), (1, 300000, 2)):
                model["max_context_window"] = maximum
                entry = {"models": [model], "etag": str(stamp), "fetched_at": f"2026-01-01T00:{stamp * 15:02}:00Z"}
                self.cache.write_text(json.dumps(entry, indent=stamp, sort_keys=bool(stamp)), encoding="utf-8")
                self.start("max", resume=bool(stamp))
                self.assertIn("model_catalog_json=" + json.dumps(str(path)), self.argv)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["models"][0]["context_window"], maximum)
                self.assertEqual([c.args[0][1:3] for c in run.call_args_list], [["features", "list"]] * checks)

    def test_incomplete_json_entry_refused_by_codex_falls_back_and_only_success_is_cached(self):
        # A valid JSON object missing display_name makes app-server exit before initialize.
        missing = {"slug": "sample", "max_context_window": 200000}
        self.cache.write_text(json.dumps({"models": [missing]}), encoding="utf-8")
        previous = self.cache.parent / "hub-window-max.json"
        previous.write_text("unchanged", encoding="utf-8")
        probes = []
        # The CLI owns its full schema. Simulate two rejections of the incomplete record, then acceptance.
        replies = iter([1, 1, 0])

        def probe(argv, **kwargs):
            self.assertEqual(argv[:4], ["fixture", "features", "list", "-c"])
            self.assertTrue(0 < kwargs["timeout"] <= 3)
            self.assertEqual(kwargs["cwd"], kwargs["env"]["CODEX_HOME"])
            self.assertNotEqual(kwargs["cwd"], self.host.home)
            path = Path(json.loads(argv[-1].split("=", 1)[1]))
            data = json.loads(path.read_text(encoding="utf-8"))
            probes.append(data["models"][0])
            self.assertEqual(probes[-1]["context_window"], 200000)
            return subprocess.CompletedProcess(argv, next(replies), "")

        with mock.patch.object(subprocess, "run", side_effect=probe):
            self.fallback()
            self.fallback()
            self.assertEqual(previous.read_text(encoding="utf-8"), "unchanged")
            self.assertEqual(len(probes), 2)
            restored = dict(missing, display_name="Sample", context_window=100000, base_instructions="Test.")
            self.cache.write_text(json.dumps({"models": [restored]}), encoding="utf-8")
            for _ in range(2):
                self.start("max")
                self.assertTrue(any("model_catalog_json=" in arg for arg in self.argv))
            self.assertEqual(len(probes), 3)
            self.assertEqual(json.loads(previous.read_text(encoding="utf-8"))["models"], [probes[-1]])

    def test_cold_lookup_and_validation_share_one_timeout_and_retry_after_rejection(self):
        bundled = subprocess.CompletedProcess([], 0, '{"models":[{"slug":"sample","max_context_window":200000}]}')
        # Each preparation checks the remaining time before each CLI command.
        with mock.patch.object(codexwindow, "time") as clock, \
                mock.patch.object(subprocess, "run", side_effect=[bundled, subprocess.TimeoutExpired("fixture", 1),
                                                                 bundled, self.ok]) as run:
            clock.monotonic.side_effect = [0, 0, 2, 5, 5, 6]
            self.fallback()
            self.start("max")
            self.assertTrue(any("model_catalog_json=" in arg for arg in self.argv))
            self.assertEqual([c.kwargs["timeout"] for c in run.call_args_list], [3, 1, 3, 2])

    def test_cold_probe_times_out_and_only_successful_catalogs_are_cached(self):
        ok = subprocess.CompletedProcess([], 0, '{"models":[{"slug":"sample","display_name":"Test","max_context_window":200000}]}')
        for failure in (subprocess.TimeoutExpired("fixture", 1), PermissionError(self.state),
                        subprocess.CompletedProcess([], 1, ""), subprocess.CompletedProcess([], 0, "invalid")):
            codexwindow._prepare.cache_clear()
            with self.subTest(failure=type(failure)), mock.patch.object(subprocess, "run", side_effect=[failure, ok, self.ok]) as run:
                self.fallback()
                self.assertTrue(0 < run.call_args.kwargs.get("timeout", 0) <= 5)
                for _ in range(2):
                    self.start("max")
                    self.assertTrue(any("model_catalog_json=" in arg for arg in self.argv))
                    self.assertNotIn("context_window_fallback", self.info())
                self.assertEqual(run.call_count, 3)
                self.assertLessEqual(run.call_args_list[-1].kwargs["timeout"], run.call_args_list[1].kwargs["timeout"])

    def test_access_denied_on_read_and_both_writes_keeps_the_session_usable(self):
        raw = '{"models":[{"slug":"sample","display_name":"Test","max_context_window":200000}]}'
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, raw)), \
                mock.patch.object(codexwindow, "_write", side_effect=PermissionError(self.state)) as write:
            self.fallback()
            self.assertEqual(Path(write.call_args.args[0]).name, "hub-window-info.json")
            self.cache.write_text(raw, encoding="utf-8")
            self.fallback()
            self.assertEqual(Path(write.call_args.args[0]).name, "hub-window-max.json")
        with mock.patch.object(codexwindow, "open", create=True, side_effect=PermissionError(self.state)):
            self.fallback()
        self.start("max")
        self.assertNotIn("context_window_fallback", self.info())

    def test_take_warns_and_resumes_after_catalog_failure(self):
        from core import codexmodel
        self.host._remember("a", "sid", "previous")
        self.cache.write_text("invalid", encoding="utf-8")
        self.cfg["codex"]["context_window"] = "max"
        with mock.patch.object(codexmodel, "config", return_value=self.cfg), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            cmd, _ = codexmodel.take_command(self.state, "a", "sid", base={}, codex="fixture")
        self.assertIn("model default", err.getvalue())
        self.assertEqual(cmd, ["fixture", "resume", "--dangerously-bypass-approvals-and-sandbox", "previous"])

    def test_bad_catalog_text_leaves_no_partial_file_and_keeps_the_previous_catalog(self):
        home = self.cache.parent
        previous = home / "hub-window-max.json"
        previous.write_text("unchanged", encoding="utf-8")
        for data in ({"slug": "one", "context_window": "bad"}, {"slug": "one", "base_instructions": "\udc80"}):
            self.cache.write_text(json.dumps({"models": [data]}), encoding="utf-8")
            before = set(home.iterdir())
            with mock.patch("sys.stderr", new_callable=io.StringIO):
                self.assertEqual(codexwindow.args(self.host.codex, self.host.home, "max"), [])
            self.assertEqual(previous.read_text(encoding="utf-8"), "unchanged")
            self.assertEqual(set(home.iterdir()), before)

    def test_terminal_resume_preserves_the_window_without_changing_the_model(self):
        from core import codexmodel
        self.host._remember("a", "sid", "previous")
        self.cache.write_text(json.dumps({"models": [{"slug": "one", "max_context_window": 200000}]}), encoding="utf-8")
        for value in (130000, "max", None):
            self.cfg["codex"]["context_window"] = value
            with mock.patch.object(codexmodel, "config", return_value=self.cfg):
                cmd, env = codexmodel.take_command(self.state, "a", "sid", base={}, codex="fixture")
            self.assertEqual(cmd[:2], ["fixture", "resume"])
            self.assertEqual(cmd[-1], "previous")
            self.assertNotIn("--model", cmd)
            self.assertEqual(env["CODEX_HOME"], self.host.home)
            self.assertEqual("model_context_window=130000" in cmd, value == 130000)
            self.assertEqual(any(v.startswith("model_catalog_json=") for v in cmd), value == "max")

    def test_mixed_hub_reads_the_setting_on_each_codex_launch(self):
        self.cfg["engines"] = {"default": "claude", "allowed": ["claude", "codex"]}
        self.cfg.pop("host")
        self.assertEqual(self.start(120000, model="codex/one")["model_context_window"], 120000)
        self.assertEqual(self.start(140000, resume=True, model="codex/two")["model_context_window"], 140000)
