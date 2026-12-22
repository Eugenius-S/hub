"""core/engines: one answer to "which engines does this hub have" from the earlier settings (spec d3155086, slice 1) —
and the earlier checks (catalog.codex_host, modelrule.codex_only, codexmodel.on_codex, instancecli._engine) give the
same answers they gave before, now through it."""
import os
import re
import unittest
from unittest import mock

from core import catalog, codexmodel, engines, i18n, modelrule

# (hub.json, HUB_CODEX) -> (main, allowed): the old settings as the spec lists them (§3.1)
CASES = [
    ({}, None, ("claude", ("claude",))),
    ({"host": "claude"}, None, ("claude", ("claude",))),
    ({}, "1", ("claude", ("claude", "codex"))),
    ({}, "0", ("claude", ("claude",))),
    ({"host": "codex"}, None, ("codex", ("codex",))),
    ({"host": "codex"}, "1", ("codex", ("codex",))),   # the whole hub on Codex wins: no claude half (make_host)
    (None, None, ("claude", ("claude",))),
    ("broken", "1", ("claude", ("claude", "codex"))),
]


def env(flag):
    return {} if flag is None else {"HUB_CODEX": flag}


class Enabled(unittest.TestCase):
    def test_old_settings(self):
        for cfg, flag, want in CASES:
            with self.subTest(cfg=cfg, flag=flag):
                self.assertEqual(engines.enabled(cfg, env(flag)), want)
                self.assertEqual(engines.main(cfg, env(flag)), want[0])
                for e in engines.ENGINES:
                    self.assertEqual(engines.allows(cfg, e, env(flag)), e in want[1])
                    self.assertEqual(engines.only(cfg, e, env(flag)), want[1] == (e,))

    def test_process_environment_by_default(self):
        with mock.patch.dict(os.environ, {"HUB_CODEX": "1"}):
            self.assertTrue(engines.allows({}, "codex"))
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(engines.allows({}, "codex"))


class EarlierChecks(unittest.TestCase):
    """What each earlier check answered on main, by its own rule, for every old setting."""

    def test_same_answers(self):
        for cfg, flag, _ in CASES:
            host = (cfg if isinstance(cfg, dict) else {}).get("host")
            with self.subTest(cfg=cfg, flag=flag), mock.patch.dict(os.environ, env(flag), clear=True):
                self.assertEqual(catalog.codex_host(cfg if isinstance(cfg, dict) else None),
                                 host == "codex" or flag == "1")
                self.assertEqual(modelrule.codex_only(cfg if isinstance(cfg, dict) else None), host == "codex")
                if isinstance(cfg, dict):
                    self.assertEqual(codexmodel.on_codex(cfg=cfg), host == "codex")

    def test_instance_engine_ignores_this_process(self):
        # another hub's settings: this process's HUB_CODEX says nothing about it
        from core import instance, instancecli
        with mock.patch.dict(os.environ, {"HUB_CODEX": "1"}), \
                mock.patch.object(instance, "_settings", return_value={}):
            self.assertEqual(instancecli._engine("/home/x/hub-b"), "claude")
        with mock.patch.object(instance, "_settings", return_value={"host": "codex"}):
            self.assertEqual(instancecli._engine("/home/x/hub-b"), "codex")


MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")
CLAUDE = ("opus", "sonnet", "fable", "haiku")


def old_known(model, codex=False):   # catalog.known_model before slice 3, word for word
    return model in CLAUDE or str(model or "").startswith(("claude-", "codex/") if codex else "claude-")


def old_model_ok(model, cfg, flag):   # modelrule.model_ok before slice 3
    if model == "":
        return True
    if cfg.get("host") == "codex":
        return isinstance(model, str) and model.startswith("codex/") and bool(MODEL_ID.match(model[6:]))
    return old_known(model, cfg.get("host") == "codex" or flag == "1")


NAMES = ["", "default", "opus", "sonnet", "fable", "haiku", "Opus", "claude-opus-5-5", "claude-", "codex/gpt-9-astra",
         "codex/", "codex/a b", "codex/../x", "gpt-9-astra", "opusplan", "sonnet[1m]", None, 5]
HUBS = [({}, None), ({}, "1"), ({"host": "codex"}, None), ({"host": "codex"}, "1")]   # Claude, mixed, on Codex (twice)


class Admission(unittest.TestCase):
    """Slice 3: one rule (engines.model_engine) behind known_model and model_ok — the same answers on the three kinds of
    hub for every kind of name."""

    def test_known_model_as_before(self):
        for codex in (False, True):
            for name in NAMES:
                with self.subTest(name=name, codex=codex):
                    self.assertEqual(catalog.known_model(name, codex), old_known(name, codex))

    def test_model_ok_as_before(self):
        for cfg, flag in HUBS:
            for name in NAMES:
                with self.subTest(name=name, cfg=cfg, flag=flag), mock.patch.dict(os.environ, env(flag), clear=True):
                    self.assertEqual(modelrule.model_ok(name, cfg), old_model_ok(name, cfg, flag))

    def test_which_engine_runs_the_name(self):
        both, claude, codex = ("claude", "codex"), ("claude",), ("codex",)
        for name, allowed, pairs, want in [
                ("opus", both, False, "claude"), ("codex/gpt-9-astra", both, False, "codex"),
                ("codex/gpt-9-astra", claude, False, None), ("opus", codex, False, "codex"),   # CodexHost.pick
                ("opus", codex, True, None), ("codex/a b", codex, True, None), ("codex/a b", both, True, "codex"),
                ("gpt-9-astra", both, False, None), ("", both, False, None), ("default", codex, False, None)]:
            with self.subTest(name=name, allowed=allowed, pairs=pairs):
                self.assertEqual(engines.model_engine(name, allowed, pairs), want)


class Setting(unittest.TestCase):
    """Slice 4: hub.json "engines" {default, allowed} — over the earlier settings when it is whole."""

    def test_the_setting(self):
        for own, flag, want in [
                ({"default": "codex", "allowed": ["claude", "codex"]}, None, ("codex", ("codex", "claude"))),
                ({"default": "claude", "allowed": ["claude"]}, "1", ("claude", ("claude",))),   # over HUB_CODEX
                ({"default": "claude", "allowed": ["claude", "codex", "codex"]}, None, ("claude", ("claude", "codex"))),
                ({"default": "codex", "allowed": ["claude"]}, None, ("claude", ("claude",))),   # not whole: earlier
                ({"default": "gemini", "allowed": ["gemini"]}, None, ("claude", ("claude",))),
                ({"default": "claude", "allowed": [["claude"], 5, "claude"]}, None, ("claude", ("claude",))),
                ({"default": "claude"}, "1", ("claude", ("claude", "codex"))),
                ("codex", None, ("claude", ("claude",)))]:
            with self.subTest(own=own, flag=flag):
                self.assertEqual(engines.enabled({"engines": own}, env(flag)), want)
        self.assertEqual(engines.enabled({"engines": {"default": "claude", "allowed": ["claude"]}, "host": "codex"}, {}),
                         ("claude", ("claude",)))   # the section over an older "host"


class Command(unittest.TestCase):
    """hub engines: the list for anyone, a change only from the owner's terminal; hub.json keeps "host" in step."""

    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp(prefix="engines-")
        self.path = os.path.join(self.dir, "hub.json")

    def run_cli(self, *rest, me=None, cfg=None, engines=None):
        import contextlib
        import io
        import json
        from core import enginescli
        if cfg is not None:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(cfg, f)
        out, err = io.StringIO(), io.StringIO()
        state = {"sessions": {"maps": {"state": "idle", "engine": "codex"}, "docs": {"state": "idle"}},
                 **({"engines": engines} if engines else {})}
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(catalog, "config_or_last", lambda _d: self.read()), \
                mock.patch.object(enginescli, "found", lambda e, _d: f"/home/x/bin/{e}" if e == "claude" else None), \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HUB_CODEX", None)
            code = enginescli.main(list(rest), self.dir, state, me=me, path=self.path)
        return code, out.getvalue(), err.getvalue()

    def read(self):
        import json
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        except OSError:
            return {}

    def test_the_list(self):
        code, out, _ = self.run_cli(cfg={})
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("Claude Code: "), lines)
        self.assertIn("/home/x/bin/claude", lines[0])
        self.assertTrue(lines[1].startswith("Codex: "), lines)

    def test_only_the_owner_changes_them(self):
        code, _, err = self.run_cli("allow", "codex", me="maps", cfg={})
        self.assertEqual(code, 1)
        self.assertNotIn("engines", self.read())

    def test_source_is_the_owners_and_only_pinned_or_local(self):
        # core/enginesource: `hub engines source <engine> pinned|local` writes the setting; the list says "local" only
        from core import enginesource
        seen = {"setting": "local", "source": "pinned", "path": "/home/x/claude", "reason": "missing", "version": "2.1.400"}
        with mock.patch.object(enginesource, "status", lambda engine, state, cfg=None: seen):
            self.assertEqual(self.run_cli("source", "claude", "local", me="maps", cfg={})[0], 1)
            self.assertEqual(self.read(), {})
            for bad in (("source", "claude"), ("source", "claude", "nightly"), ("source", "gpt", "local")):
                self.assertEqual(self.run_cli(*bad)[0], 2, bad)
            code, out, _ = self.run_cli("source", "claude", "local")
        self.assertEqual((code, self.read()), (0, {"claude_source": "local"}))
        self.assertIn(i18n.t("cli.doctor.source_missing", path="/home/x/claude"), out)   # the pinned copy runs, and why
        self.assertIn(i18n.t("cli.engines.source_local"), self.run_cli()[1].splitlines()[0])
        self.assertNotIn(i18n.t("cli.engines.source_local"), self.run_cli(cfg={})[1])

    def test_allow_main_deny_keep_host_in_step(self):
        self.run_cli(cfg={"model": "opus"})
        self.assertEqual(self.run_cli("allow", "codex")[0], 0)
        self.assertEqual(self.read(), {"model": "opus", "engines": {"default": "claude", "allowed": ["claude", "codex"]}})
        self.assertEqual(self.run_cli("main", "codex")[0], 0)
        self.assertEqual(self.read()["engines"], {"default": "codex", "allowed": ["codex", "claude"]})
        self.assertEqual(self.read()["host"], "codex")   # a core before this one comes up on Codex too
        self.assertEqual(self.run_cli("deny", "codex")[0], 1)   # the main one is not turned off
        self.assertEqual(self.run_cli("deny", "claude")[0], 0)
        self.assertEqual(self.read()["engines"], {"default": "codex", "allowed": ["codex"]})
        self.assertEqual(self.run_cli("main", "claude")[0], 0)
        self.assertEqual(self.read()["engines"], {"default": "claude", "allowed": ["claude", "codex"]})
        self.assertNotIn("host", self.read())

    def test_the_running_cores_engines_not_this_shells(self):
        """Codex next to Claude by HUB_CODEX=1 in the core's own environment, not in the owner's shell: the command
        starts from the engines the running core recorded — it does not turn Codex off by writing the section."""
        both = {"main": "claude", "allowed": ["claude", "codex"]}
        code, out, _ = self.run_cli(cfg={}, engines=both)
        self.assertIn("Codex: " + i18n.t("cli.engines.on"), out)
        self.assertEqual(self.run_cli("main", "claude", engines=both)[0], 0)
        self.assertEqual(self.read()["engines"], {"default": "claude", "allowed": ["claude", "codex"]})
        # once the section is written, it is what counts (the core records it on its next look)
        self.assertEqual(self.run_cli("deny", "codex", engines=both)[0], 0)
        self.assertEqual(self.read()["engines"], {"default": "claude", "allowed": ["claude"]})
        self.assertEqual(self.run_cli("allow", "codex", engines=both)[0], 0)
        self.assertEqual(self.read()["engines"]["allowed"], ["claude", "codex"])

    def test_bad_words(self):
        self.assertEqual(self.run_cli("allow", "gemini", cfg={})[0], 2)
        self.assertEqual(self.run_cli("drop", "codex")[0], 2)


class Labels(unittest.TestCase):
    def test_labels_as_the_instances_named_them(self):
        self.assertEqual(engines.label("claude"), "Claude Code")
        self.assertEqual(engines.label("codex"), "Codex")
        self.assertEqual(engines.label("other"), "other")


if __name__ == "__main__":
    unittest.main()
