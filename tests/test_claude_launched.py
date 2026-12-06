"""Which Claude Code a session's process runs: the core knows it from the file it started (core/ownclaude.launched), not
only from the init line of a turn — a session woken with no text starts its process and says nothing until a turn, so its
info kept the version of the process before (a button "Update Claude Code" listed every woken session as still old)."""
import tests  # noqa: F401 — keeps the machine's settings out
import os
import sys
import tempfile
import time
import unittest

import platforms
from core import journal, ownclaude, spool, views
from core.daemon import Hub
from hosts.streamjson import StreamHost

FAKE = os.path.join(os.path.dirname(__file__), "fakes", "fake_claude_stream.py")


def events(raw):
    return [{"seq": i, "ts": r.get("t", i), "src": r.get("src", "test"), "type": r["type"], "entity": r.get("entity"),
             "data": r.get("data", {})} for i, r in enumerate(raw, 1)]


class Layout(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="launched-")
        self.addCleanup(platforms.current.rmtree, self.root)

    def touch(self, *parts):
        p = os.path.join(self.root, *parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w"):
            pass
        return p

    def test_the_hubs_own_copy_names_its_version_by_the_folder(self):
        self.assertEqual(ownclaude.launched(self.touch("state", "claude-code", "2.1.332", "claude")), "2.1.332")

    def test_a_native_install_names_it_by_the_file(self):
        self.assertEqual(ownclaude.launched(self.touch("share", "claude", "versions", "2.1.309")), "2.1.309")

    @unittest.skipIf(os.name == "nt", "a symlink needs a privilege on Windows")
    def test_a_link_is_followed_to_the_version_it_points_at(self):
        target = self.touch("share", "claude", "versions", "2.1.309")
        link = os.path.join(self.root, "bin", "claude")
        os.makedirs(os.path.dirname(link))
        os.symlink(target, link)
        self.assertEqual(ownclaude.launched(link), "2.1.309")

    def test_a_file_that_names_no_version_gives_none(self):
        # an npm or Homebrew install, a wrapper, a fake: the version stays what the turn's init says
        self.assertIsNone(ownclaude.launched(self.touch("opt", "claude")))
        self.assertIsNone(ownclaude.launched(self.touch("state", "something", "2.1.332", "claude")))
        self.assertIsNone(ownclaude.launched(os.path.join(self.root, "missing")))
        self.assertIsNone(ownclaude.launched(None))


class Fold(unittest.TestCase):
    OLD = {"type": "session.info", "entity": "a", "data": {"version": "2.1.309", "model": "m"}}

    def row(self, raw):
        r = views.Reader()
        for ev in events(raw):
            r.feed(ev)
        return {s["name"]: s for s in r.snapshot()["sessions"]}["a"]

    def test_a_wake_with_no_turn_brings_the_version_of_the_new_process(self):
        # the process before ran 2.1.309 (its init); the session parked; a wake started a process on 2.1.332 and no turn
        # has run: the page must not call the session old
        row = self.row([
            {"type": "session.requested", "entity": "a", "data": {"session_id": "s", "cwd": "/w"}},
            {"type": "host.done", "entity": "a", "data": {"do": "spawn", "result": "spawned", "claude": "2.1.309"}},
            {"type": "session.started", "entity": "a", "data": {"session_id": "s", "source": "startup"}},
            self.OLD,
            {"type": "session.parked", "entity": "a", "data": {"why": "idle"}},
            {"type": "session.wake_requested", "entity": "a", "data": {}},
            {"type": "host.done", "entity": "a", "data": {"do": "spawn", "result": "spawned", "claude": "2.1.332"}},
            {"type": "session.started", "entity": "a", "data": {"session_id": "s", "source": "resume"}},
        ])
        self.assertEqual(row["claude"], "2.1.332")
        self.assertEqual(row["info"]["version"], "2.1.309")   # info is what the last init said: not rewritten

    def test_the_init_of_the_process_beats_the_name_of_its_file(self):
        row = self.row([
            {"type": "session.requested", "entity": "a", "data": {"session_id": "s", "cwd": "/w"}},
            {"type": "host.done", "entity": "a", "data": {"do": "spawn", "result": "spawned", "claude": "2.1.332"}},
            {"type": "session.started", "entity": "a", "data": {"session_id": "s", "source": "startup"}},
            {"type": "session.info", "entity": "a", "data": {"version": "2.1.320", "model": "m"}},
        ])
        self.assertEqual(row["claude"], "2.1.320")

    def test_a_host_that_names_no_file_version_gets_no_claude_from_info(self):
        # Codex: session.info's version is Codex's own, not a Claude Code
        row = self.row([
            {"type": "session.requested", "entity": "a", "data": {"session_id": "s", "cwd": "/w"}},
            {"type": "session.started", "entity": "a", "data": {"session_id": "s", "source": "startup"}},
            {"type": "session.info", "entity": "a", "data": {"version": "0.162.1", "model": "m"}},
        ])
        self.assertIsNone(row["claude"])

    def test_a_spawn_that_names_no_version_forgets_the_old_one(self):
        # a launch from a file whose version is not known must not keep the previous file's
        row = self.row([
            {"type": "session.requested", "entity": "a", "data": {"session_id": "s", "cwd": "/w"}},
            {"type": "host.done", "entity": "a", "data": {"do": "spawn", "result": "spawned", "claude": "2.1.309"}},
            {"type": "host.done", "entity": "a", "data": {"do": "spawn", "result": "spawned"}},
        ])
        self.assertIsNone(row["claude"])

    def test_a_journal_from_before_has_no_field_and_reads_as_before(self):
        row = self.row([
            {"type": "session.requested", "entity": "a", "data": {"session_id": "s", "cwd": "/w"}},
            {"type": "host.done", "entity": "a", "data": {"do": "spawn", "result": "spawned"}},
            {"type": "session.started", "entity": "a", "data": {"session_id": "s", "source": "startup"}},
            self.OLD,
        ])
        self.assertIsNone(row["claude"])
        self.assertEqual(row["info"]["version"], "2.1.309")

    def test_a_failed_spawn_is_not_a_version(self):
        row = self.row([
            {"type": "session.requested", "entity": "a", "data": {"session_id": "s", "cwd": "/w"}},
            {"type": "host.done", "entity": "a", "data": {"do": "spawn", "result": "spawned", "claude": "2.1.309"}},
            {"type": "host.done", "entity": "a", "data": {"do": "spawn", "result": "no process", "claude": "2.1.400"}},
        ])
        self.assertEqual(row["claude"], "2.1.309")


@unittest.skipIf(os.name == "nt", "the fake claude is a shell script here")
class Hubd(unittest.TestCase):
    def test_the_spawn_fact_carries_the_version_of_the_file_it_started(self):
        state = tempfile.mkdtemp(prefix="launched-hub-")
        self.addCleanup(platforms.current.rmtree, state)
        exe = os.path.join(state, "claude-code", "2.1.400", "claude")
        os.makedirs(os.path.dirname(exe))
        with open(exe, "w") as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
        os.chmod(exe, 0o755)
        hub = Hub(state, StreamHost(state, claude=(exe,), env={"FAKE_TURN_S": "0.2"}),
                  registry_dir=os.path.join(state, "registry"))
        hub.start()
        self.addCleanup(hub.host.kill_server)
        spool.put(os.path.join(state, "spool"), "session.requested", "a", {"cwd": state, "session_id": "sid-a"})
        end = time.time() + 10
        while time.time() < end and not hub.state["sessions"].get("a", {}).get("claude"):
            hub.tick()
            time.sleep(0.03)
        self.assertEqual(hub.state["sessions"]["a"].get("claude"), "2.1.400")
        done = [e for e in journal.read(hub.journal.path) if e["type"] == "host.done" and e["data"].get("do") == "spawn"]
        self.assertEqual(done[0]["data"]["claude"], "2.1.400")
        self.assertNotIn("version", (hub.state["sessions"]["a"].get("info") or {}))   # no turn has run: nothing from init


if __name__ == "__main__":
    unittest.main()
