"""Where the hub takes Claude Code and Codex from (core/enginesource): hub.json claude_source / codex_source — "pinned"
(the default: the order as before, byte for byte) or "local" (the person's own install); an environment variable stays
first; "local" with nothing found keeps the pinned copy and says why."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import platforms
from core import codexinstall, enginesource, i18n, ownclaude
from tests.fakes import exe

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hub-enginesource-"))
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.state = os.path.join(self.tmp, "state")
        self.home = os.path.join(self.tmp, "home")
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.state)
        os.makedirs(self.home)
        self.cfg = os.path.join(self.tmp, "hub.json")
        env = mock.patch.dict(os.environ, {"HUB_STATE_DIR": self.state, "HUB_CONFIG": self.cfg, "PATH": self.bin,
                                           "HOME": self.home, "USERPROFILE": self.home,
                                           "HUB_TEST_CLAUDE_RELEASE": "2.1.400"})
        env.start()
        self.addCleanup(env.stop)
        for k in ("HUB_CLAUDE", "HUB_REAL_CLAUDE", "HUB_CODEX_BIN", "HUB_CLAUDE_SWITCHES", *ownclaude.ENV):
            os.environ.pop(k, None)
        put = mock.patch.object(ownclaude, "_PUT", set())   # a run from a hub session imported its HUB_CLAUDE_SWITCHES
        put.start()
        self.addCleanup(put.stop)
        self.exe = platforms.current.CLAUDE_EXE

    def put(self, path, text="#!/bin/sh\necho 9.9.9\n"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)
        return path

    def runs(self, version="9.9.9"):
        """The person's claude on PATH, one that starts on this OS and prints its version (Windows: claude.cmd, as npm
        puts it — a script under the name claude.exe does not start there)."""
        os.makedirs(self.bin, exist_ok=True)
        return exe.script(os.path.join(self.bin, "claude"), f"print({version!r})\n")

    def source(self, **keys):
        with open(self.cfg, "w") as f:
            json.dump(keys, f)
        self.writes = getattr(self, "writes", 0) + 1   # a write within the same mtime tick is still read anew
        os.utime(self.cfg, ns=(0, self.writes * 1_000_000_000))

    def norm(self, p):
        return os.path.normcase(os.path.realpath(p))


class Claude(Base):
    def test_pinned_is_the_order_as_before(self):
        """No key, "pinned" or a value not known: HUB_CLAUDE, the release's copy, PATH, ~/.local/bin — as before."""
        on_path = self.put(os.path.join(self.bin, self.exe))
        mine = self.put(ownclaude.path(self.state, "2.1.400"))
        for keys in ({}, {"claude_source": "pinned"}, {"claude_source": "nightly"}):
            self.source(**keys)
            self.assertEqual(ownclaude.command(), [mine])
            self.assertEqual(enginesource.status("claude", self.state)["source"], "pinned")
        os.remove(mine)
        self.assertEqual(self.norm(ownclaude.command()[0]), self.norm(on_path))

    def test_local_takes_the_persons_claude_and_the_pinned_copy_stays(self):
        on_path = self.runs()
        mine = self.put(ownclaude.path(self.state, "2.1.400"))
        self.source(claude_source="local")
        self.assertEqual(self.norm(ownclaude.command()[0]), self.norm(on_path))
        self.assertTrue(os.path.isfile(mine))   # kept: switching back takes effect at once
        got = enginesource.status("claude", self.state)
        self.assertEqual((got["source"], got["reason"], got["version"]), ("local", None, "9.9.9"))
        self.source(claude_source="pinned")   # the next launch, no restart
        self.assertEqual(ownclaude.command(), [mine])

    def test_local_in_local_bin_when_path_has_none(self):
        home = self.put(platforms.current.claude_installed(self.home))
        self.put(ownclaude.path(self.state, "2.1.400"))
        self.source(claude_source="local")
        self.assertEqual(self.norm(ownclaude.command()[0]), self.norm(home))

    def test_local_with_none_keeps_the_pinned_copy_and_says_why(self):
        mine = self.put(ownclaude.path(self.state, "2.1.400"))
        self.source(claude_source="local")
        self.assertEqual(ownclaude.command(), [mine])
        got = enginesource.status("claude", self.state)
        self.assertEqual((got["source"], got["reason"], got["path"], got["version"]), ("pinned", "missing", mine, "2.1.400"))
        cfg = {"claude_source": "local", "engines": {"default": "claude", "allowed": ["claude"]}}
        rows = enginesource.doctor_rows(self.state, cfg)
        self.assertEqual([r[0] for r in rows], ["warn"])
        self.assertIn(mine, rows[0][2])

    def test_hub_claude_outranks_the_setting(self):
        self.put(os.path.join(self.bin, self.exe))
        given = self.put(os.path.join(self.tmp, "given", self.exe))
        self.source(claude_source="local")
        with mock.patch.dict(os.environ, {"HUB_CLAUDE": given}):
            self.assertEqual(ownclaude.command(), [given])
            got = enginesource.status("claude", self.state)
            self.assertEqual((got["source"], got["reason"]), ("env", "env"))

    def test_a_session_wrapper_on_path_is_not_the_persons_claude(self):
        """Inside a session PATH starts with the core's wrapper (hosts/nested/claude): never taken as the local one."""
        shim = os.path.join(ROOT, "hosts", "nested", "claude")
        wrap = platforms.current.nested(shim, self.state)[0]   # the folder a session gets, as this OS makes it
        real = self.put(os.path.join(self.bin, self.exe))
        self.source(claude_source="local")
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([wrap, self.bin])}):
            self.assertEqual(self.norm(os.path.dirname(shutil.which("claude"))), self.norm(wrap))   # it is found first
            self.assertEqual(self.norm(enginesource.find_claude()), self.norm(real))

    def test_a_call_outside_a_session_follows_the_setting(self):
        from core import realclaude
        mine = self.put(ownclaude.path(self.state, "2.1.400"))
        on_path = self.put(os.path.join(self.bin, self.exe))
        self.assertEqual(realclaude.find(), mine)
        self.source(claude_source="local")
        self.assertEqual(self.norm(realclaude.find()), self.norm(on_path))

    def test_local_below_the_floor_keeps_the_pinned_copy(self):
        mine = self.put(ownclaude.path(self.state, "2.1.400"))
        self.runs("2.0.1")
        self.source(claude_source="local")
        self.assertEqual(ownclaude.command(), [mine])
        got = enginesource.status("claude", self.state)
        self.assertEqual((got["source"], got["reason"], got["tested"]), ("pinned", "old", True))

    def test_the_local_claude_updates_itself(self):
        """The hub's own copy switched Claude Code's updates off in this process; the person's own one gets them back."""
        self.put(ownclaude.path(self.state, "2.1.400"))
        ownclaude.command()
        self.assertEqual({k: os.environ.get(k) for k in ownclaude.ENV}, ownclaude.ENV)
        self.put(os.path.join(self.bin, self.exe))
        self.source(claude_source="local")
        ownclaude.command()
        self.assertEqual([k for k in ownclaude.ENV if k in os.environ], [])

    def test_a_version_that_fails_is_asked_once(self):
        broken = self.put(os.path.join(self.tmp, "npm", self.exe))
        calls = []

        def run(*a, **k):
            calls.append(a)
            raise OSError(8, "exec format error")
        now = [1000.0]
        with mock.patch.object(enginesource.subprocess, "run", run), \
                mock.patch.object(enginesource.time, "monotonic", lambda: now[0]):
            self.assertEqual(enginesource._version(broken, "claude", self.state), "")
            self.assertEqual(enginesource._version(broken, "claude", self.state), "")
            self.assertEqual(len(calls), 1)
            now[0] += enginesource.RETRY + 1   # asked again after a while: a slow first start is not «unknown» for good
            enginesource._version(broken, "claude", self.state)
        self.assertEqual(len(calls), 2)

    def test_local_below_the_floor_is_said_even_when_path_runs_it(self):
        """No pinned copy (a working copy): the PATH fallback runs the same old program — the reason still says so."""
        self.runs("2.0.1")
        self.source(claude_source="local")
        with mock.patch.dict(os.environ, {"HUB_TEST_CLAUDE_RELEASE": ""}):
            got = enginesource.status("claude", self.state)
        self.assertEqual((got["source"], got["reason"]), ("pinned", "old"))

    def test_the_persons_own_switch_stays(self):
        self.put(ownclaude.path(self.state, "2.1.400"))
        self.put(os.path.join(self.bin, self.exe))
        with mock.patch.dict(os.environ, {"DISABLE_AUTOUPDATER": "1"}):
            ownclaude.command()   # the copy: switches on, DISABLE_AUTOUPDATER was the person's already
            self.source(claude_source="local")
            ownclaude.command()
            self.assertEqual(os.environ.get("DISABLE_AUTOUPDATER"), "1")
            self.assertNotIn("DISABLE_UPDATES", os.environ)

    def test_a_child_of_the_hubs_start_gives_the_local_claude_its_updates_back(self):
        """hub-up switched the updates off for the hub's copy and hubd inherits them: hubd, taking the person's own
        claude, takes out what the hub put, not what the person set."""
        self.put(ownclaude.path(self.state, "2.1.400"))
        self.put(os.path.join(self.bin, self.exe))
        probe = ("import os\nfrom core import ownclaude\nownclaude.command()\n"
                 "print(sorted(k for k in ownclaude.ENV if k in os.environ))")
        for own, left in (({}, "[]"), ({"DISABLE_AUTOUPDATER": "1"}, "['DISABLE_AUTOUPDATER']")):
            with mock.patch.dict(os.environ, own), mock.patch.object(ownclaude, "_PUT", set()):   # a fresh hub-up each
                self.source()
                ownclaude.command()   # hub-up: the copy, its switches into the environment hubd starts with
                self.source(claude_source="local")
                r = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, capture_output=True, text=True, timeout=60,
                                   env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            self.assertEqual((r.returncode, r.stdout.strip()), (0, left), r.stderr)

    def test_a_process_of_the_previous_release_still_finds_the_copy(self):
        """core/realclaude comes fresh from the new tree into a process whose core/ownclaude is the previous release's
        (no chosen_local): the critic and the watchdog line take the release's copy as before, not PATH."""
        import core
        from core import realclaude
        mine = self.put(ownclaude.path(self.state, "2.1.400"))
        self.put(os.path.join(self.bin, self.exe))
        old = types.SimpleNamespace(mine=lambda: mine, switches=lambda: None)
        with mock.patch.object(core, "ownclaude", old), mock.patch.dict(sys.modules, {"core.ownclaude": old}):
            self.assertEqual(realclaude.find(), mine)

    def test_pinned_says_nothing_in_the_doctor(self):
        self.source()
        self.assertEqual(enginesource.doctor_rows(self.state, {}), [])


class Codex(Base):
    def setUp(self):
        super().setUp()
        self.own = codexinstall.own_place(self.state)
        self.name = "codex" + os.path.splitext(self.exe)[1]

    def bin_(self):
        from hosts.codex import codex_bin
        return codex_bin(self.state)

    def test_pinned_is_the_order_as_before(self):
        theirs = self.put(os.path.join(self.bin, self.name))
        self.put(self.own)
        for keys in ({}, {"codex_source": "pinned"}):
            self.source(**keys)
            self.assertEqual(self.bin_(), self.own)
        os.remove(self.own)
        self.assertEqual(self.norm(self.bin_()), self.norm(theirs))

    def test_local_takes_the_persons_codex_past_the_hubs_own(self):
        theirs = self.put(os.path.join(self.bin, self.name))
        self.put(self.own)
        self.source(codex_source="local")
        # the hub's start puts <state>/bin first in PATH: its own copy there is not the person's
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([os.path.dirname(self.own), self.bin])}):
            self.assertEqual(self.norm(self.bin_()), self.norm(theirs))
        with mock.patch.object(enginesource, "_version", lambda *a: "0.170.0"):
            got = enginesource.status("codex", self.state)
        self.assertEqual((got["source"], got["reason"], got["version"]), ("local", None, "0.170.0"))

    def test_local_with_none_keeps_the_hubs_copy_and_says_why(self):
        self.put(self.own)
        self.source(codex_source="local")
        self.assertEqual(self.bin_(), self.own)
        with mock.patch.object(enginesource, "_version", lambda *a: ""):
            got = enginesource.status("codex", self.state)
            cfg = {"codex_source": "local", "engines": {"default": "claude", "allowed": ["claude", "codex"]}}
            rows = enginesource.doctor_rows(self.state, cfg)
        self.assertEqual((got["source"], got["reason"]), ("pinned", "missing"))
        self.assertEqual([(r[0], r[1]) for r in rows],
                         [("warn", i18n.t("cli.doctor.what_source", engine="Codex"))])

    def test_hub_codex_bin_outranks_the_setting(self):
        self.put(os.path.join(self.bin, self.name))
        self.source(codex_source="local")
        with mock.patch.dict(os.environ, {"HUB_CODEX_BIN": "/home/x/codex"}):
            self.assertEqual(self.bin_(), "/home/x/codex")

    def test_a_codex_hub_off_says_nothing_in_the_doctor(self):
        self.assertEqual(enginesource.doctor_rows(self.state, {"codex_source": "local"}), [])


if __name__ == "__main__":
    unittest.main()
