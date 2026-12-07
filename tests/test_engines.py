"""core/engines: one answer to "which engines does this hub have" from the earlier settings (spec d3155086, slice 1) —
and the earlier checks (catalog.codex_host, modelrule.codex_only, codexmodel.on_codex, instancecli._engine) give the
same answers they gave before, now through it."""
import os
import unittest
from unittest import mock

from core import catalog, codexmodel, engines, modelrule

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


class Labels(unittest.TestCase):
    def test_labels_as_the_instances_named_them(self):
        self.assertEqual(engines.label("claude"), "Claude Code")
        self.assertEqual(engines.label("codex"), "Codex")
        self.assertEqual(engines.label("other"), "other")


if __name__ == "__main__":
    unittest.main()
