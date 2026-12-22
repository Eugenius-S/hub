"""Each engine's models as the engine lists them (spec d3193556, core/modellist): Claude Code's from its answer to the
SDK's initialize, Codex's from model/list; read anew when old or older than the engine's program or sign-in (the list a
fresh Codex folder gave before its sign-in lasted six hours), and shown with their names, words and levels."""
import tests  # noqa: F401 — do not see the machine's settings (~/.config/hub-core), see tests/__init__.py
import io
import json
import os
import tempfile
import time
import unittest
from unittest import mock

import platforms

INIT = {"models": [
    {"value": "default", "resolvedModel": "claude-opus-5-5", "displayName": "Default (recommended)",
     "description": "Use the default model", "supportedEffortLevels": ["low", "medium", "high", "xhigh", "max"]},
    {"value": "opus", "resolvedModel": "claude-opus-5-5", "displayName": "Opus", "description": "Opus 5.5 · deep",
     "supportsEffort": True, "supportedEffortLevels": ["low", "medium", "high", "xhigh", "max"]},
    {"value": "sonnet[1m]", "resolvedModel": "claude-sonnet-5-5[1m]", "displayName": "Sonnet (1M)",
     "description": "Sonnet 5.5 · long", "supportedEffortLevels": ["low", "high"]},
    {"value": "haiku", "resolvedModel": "claude-haiku-5-5", "displayName": "Haiku", "description": "Haiku 5.5",
     "supportsEffort": False, "supportedEffortLevels": ["low"]},
    {"value": "nope", "displayName": "Nope", "description": "", "disabled": True},
    {"value": "--bad", "displayName": "Bad", "description": ""},
]}


class Proc:
    """A Claude Code that answers initialize with `answer` (after a line of another request and a line of noise)."""

    def __init__(self, answer, silent=False):
        self.answer, self.silent, self.sent, self.killed = answer, silent, [], False
        self.stdin = self
        self.stdout = io.StringIO("" if silent else "\n".join([
            "not json",
            json.dumps({"type": "control_response", "response": {"request_id": "other", "subtype": "success"}}),
            json.dumps({"type": "control_response", "response": {"request_id": "hub-models", **answer}}), ""]))

    def write(self, line):
        self.sent.append(json.loads(line))

    def flush(self):
        pass

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hubml-")
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)


class Claude(Temp):
    def test_the_models_of_its_initialize(self):
        from core import modellist
        got = modellist.claude_models(INIT)
        self.assertEqual([m["id"] for m in got], ["opus", "sonnet[1m]", "haiku"])   # no default, disabled, bad name
        self.assertEqual(got[0], {"id": "opus", "title": "Opus", "description": "Opus 5.5 · deep",
                                  "efforts": ["low", "medium", "high", "xhigh", "max"], "notes": {}, "effort": None,
                                  "default": True, "resolved": "claude-opus-5-5"})   # "default" stands for it
        self.assertEqual([m["default"] for m in got], [True, False, False])
        self.assertEqual(got[2]["efforts"], [])   # supportsEffort false: no level to pick

    def test_one_request_its_answer_and_the_process_stopped(self):
        from core import modellist
        procs = []
        got = modellist.fetch_claude(spawn=lambda cmd, env: procs.append(Proc({"subtype": "success", "response": INIT}))
                                     or procs[-1])
        self.assertEqual([m["id"] for m in got], ["opus", "sonnet[1m]", "haiku"])
        self.assertEqual(procs[0].sent, [{"type": "control_request", "request_id": "hub-models",
                                          "request": {"subtype": "initialize"}}])
        self.assertTrue(procs[0].killed)

    def test_a_refusal_or_silence_is_nothing(self):
        from core import modellist
        self.assertEqual(modellist.fetch_claude(spawn=lambda c, e: Proc({"subtype": "error", "error": "x"})), [])
        p = Proc({}, silent=True)
        self.assertEqual(modellist.fetch_claude(spawn=lambda c, e: p, timeout=0.2), [])
        self.assertTrue(p.killed)

    def test_no_claude_is_started_in_the_tests(self):
        from core import modellist
        with mock.patch("subprocess.Popen") as popen:
            self.assertEqual(modellist.fetch_claude(), [])
        popen.assert_not_called()

    def test_the_command_reads_nothing_of_the_person(self):
        from core import modellist
        cmd = modellist.claude_command("claude")
        for flag in ("--strict-mcp-config", "--no-session-persistence"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")

    def test_kept_as_a_file(self):
        from core import modellist
        self.assertEqual(modellist.read(self.state, "claude"), (None, None))
        with mock.patch.object(modellist, "fetch_claude", return_value=modellist.claude_models(INIT)):
            modellist.fetch(self.state, "claude")
        listed, ts = modellist.read(self.state, "claude")
        self.assertEqual([m["id"] for m in listed], ["opus", "sonnet[1m]", "haiku"])
        with mock.patch.object(modellist, "fetch_claude", return_value=[]):   # nothing read: the list stays
            modellist.fetch(self.state, "claude")
        self.assertEqual(modellist.read(self.state, "claude")[1], ts)


class Stale(Temp):
    def setUp(self):
        super().setUp()
        self.codex = os.path.join(self.tmp, "codex")
        with open(self.codex, "w") as f:
            f.write("")
        os.utime(self.codex, (time.time() - 3600,) * 2)
        patch = mock.patch.dict(os.environ, {"HUB_CODEX_BIN": self.codex})
        patch.start()
        self.addCleanup(patch.stop)

    def test_age_and_the_files_it_depends_on(self):
        from core import codexcli, modellist
        now = time.time()
        self.assertTrue(modellist.stale(self.state, "codex", None))
        self.assertTrue(modellist.stale(self.state, "codex", now - modellist.FRESH - 1))
        self.assertFalse(modellist.stale(self.state, "codex", now - 60))
        home = codexcli.home_of(self.state)   # the sign-in after the list was read (06:33, d3193556 §1)
        os.makedirs(home, exist_ok=True)
        with open(os.path.join(home, "auth.json"), "w") as f:
            f.write("{}")
        self.assertTrue(modellist.stale(self.state, "codex", now - 60))
        self.assertFalse(modellist.stale(self.state, "codex", time.time() + 1))
        os.utime(self.codex, None)   # a new codex
        self.assertTrue(modellist.stale(self.state, "codex", now - 60))

    def test_another_pool_account_reads_claude_codes_list_again(self):
        from core import modellist
        with mock.patch.object(modellist, "fetch_claude", return_value=modellist.claude_models(INIT)):
            modellist.fetch(self.state, "claude", account="a1")
        ts = modellist.read(self.state, "claude")[1]
        self.assertEqual(modellist.account_of(self.state, "claude"), "a1")
        with mock.patch.object(modellist, "sources", return_value=[]):
            self.assertFalse(modellist.stale(self.state, "claude", ts, account="a1"))
            self.assertTrue(modellist.stale(self.state, "claude", ts, account="a2"))
            self.assertFalse(modellist.stale(self.state, "claude", ts))   # no pool: not compared

    def test_a_sign_in_after_the_reading_reads_the_list_again(self):
        # the list read at 06:33 from a fresh Codex folder lasted six hours past the sign-in at 06:3x: now the snapshot
        # after the sign-in reads it anew
        from core import codexcli, modellist
        from modules.web.server import Web
        modellist.write(self.state, "codex", [{"id": "gpt-old", "title": "GPT-Old", "efforts": [], "default": True}])
        w = Web(self.state)
        self.addCleanup(w.stop.set)
        with mock.patch.object(Web, "read_models") as read:
            w.codex_models()
        read.assert_not_called()
        home = codexcli.home_of(self.state)
        os.makedirs(home, exist_ok=True)
        with open(os.path.join(home, "auth.json"), "w") as f:
            f.write("{}")
        os.utime(os.path.join(home, "auth.json"), (time.time() + 5,) * 2)
        w.MODELS_CHECK = 0
        with mock.patch.object(Web, "read_models") as read:
            w.codex_models()
        read.assert_called_once_with("codex")


class Lists(Temp):
    def web(self):
        from modules.web.server import Web
        w = Web(self.state)
        self.addCleanup(w.stop.set)
        return w

    def test_a_claude_hub_shows_claude_codes_list(self):
        from core import modellist
        with mock.patch.object(modellist, "fetch_claude", return_value=modellist.claude_models(INIT)):
            modellist.fetch(self.state, "claude")
        with mock.patch.object(modellist, "fetch_claude") as fetch:
            got = self.web().model_lists({})
        fetch.assert_not_called()   # fresh
        # sonnet[1m] is not a name the fold takes yet (catalog.known_model): not offered
        self.assertEqual(got["models"], ["opus", "haiku", "default"])
        self.assertEqual(got["titles"], {"opus": "Opus", "haiku": "Haiku"})
        self.assertEqual(got["descriptions"], {"opus": "Opus 5.5 · deep", "haiku": "Haiku 5.5"})
        # what each alias stands for now: the menu says when a session still runs an older one until a restart
        self.assertEqual(got["resolved"], {"opus": "claude-opus-5-5", "haiku": "claude-haiku-5-5"})
        self.assertEqual(got["model_efforts"], {"opus": ["low", "medium", "high", "xhigh", "max"],
                                                "default": ["low", "medium", "high", "xhigh", "max"]})   # opus's
        self.assertNotIn("groups", got)

    def test_two_engines_each_its_own_list(self):
        from core import codexcli, modellist
        from tests.test_codex_models import LISTED, Listing
        codexcli.fetch_models(self.state, rpc=Listing.Rpc([{"data": LISTED}]))
        with mock.patch.object(modellist, "fetch_claude", return_value=modellist.claude_models(INIT)):
            modellist.fetch(self.state, "claude")
        w = self.web()
        with mock.patch.object(w, "hub_engines", return_value=("claude", ("claude", "codex"))):
            got = w.model_lists({})
        self.assertEqual(got["groups"], {"claude": ["opus", "haiku"], "codex": ["codex/gpt-a", "codex/gpt-old"]})
        self.assertEqual(got["models"], ["opus", "haiku", "codex/gpt-a", "codex/gpt-old", "default"])
        self.assertEqual(got["descriptions"]["codex/gpt-a"], "Fast, go-to model.")
        self.assertEqual(got["effort_notes"], {"codex/gpt-a": {"low": "Lighter reasoning"}})
        self.assertEqual(got["effort_defaults"], {"codex/gpt-a": "medium"})
        # "default" is Claude's here (the main engine): the levels of Claude Code's default model, not Codex's ultra
        self.assertEqual(got["model_efforts"]["default"], ["low", "medium", "high", "xhigh", "max"])


if __name__ == "__main__":
    unittest.main()
