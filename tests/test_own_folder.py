"""A session without a folder starts in its own folder, not in the shared sandbox (owner decision 2026-10-08: by
default a session starts in a folder named by its ID, so that system agents do not end up in the sandbox)."""
import tests  # noqa: F401 — hide the machine's settings
import os
import subprocess
import sys
import tempfile
import unittest

from core import journal, spool, workspace

HUB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "hub")


class OwnFolder(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="own-")
        journal.Journal(os.path.join(self.state, "journal.jsonl")).append(
            "session.requested", "hub", {"cwd": "/w", "session_id": "h", "kind": "hub"})

    def new(self, *args, me="hub"):
        env = {**os.environ, "HUB_STATE_DIR": self.state, "HUB_CLI_WAIT": "0", "HUB_SESSION": me}
        r = subprocess.run([sys.executable, HUB, "session", "new", *args], env=env, capture_output=True, text=True,
                           cwd=tempfile.mkdtemp(prefix="elsewhere-"))
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        # take() leaves the spool as it is: each command adds exactly one request to the ones before
        evs = [ev for _, ev in spool.take(os.path.join(self.state, "spool")) if ev["type"] == "session.requested"]
        self.assertEqual(len(evs), getattr(self, "count", 0) + 1)
        self.count, ev = len(evs), evs[-1]
        self.data = ev["data"]
        return ev["data"]["cwd"]

    def test_without_a_folder_the_session_gets_its_own(self):
        cwd = self.new("notes", "--agent", "--about", "notes")
        self.assertEqual(cwd, os.path.join(self.state, "workspaces", "notes"))
        self.assertTrue(os.path.isdir(cwd))
        self.assertEqual(workspace.path(self.state, "notes"), cwd)

    def test_the_own_folder_is_born_a_repository_with_an_empty_first_commit(self):
        # 16.12 (q3765345): a session born in its own folder without git was "solo" for good; now the folder is a repo
        # with an empty first commit, and the request says so (own_repo: a mini-hub from the first minute)
        cwd = self.new("notes", "--agent", "--about", "notes")
        self.assertTrue(self.data["own_repo"])
        git = lambda *a: subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True).stdout.strip()  # noqa: E731
        self.assertEqual(git("rev-list", "--count", "HEAD"), "1")
        self.assertEqual(git("ls-tree", "-r", "HEAD"), "")                    # nothing of the folder in it
        self.assertEqual(git("status", "--short"), "")

    def test_an_own_folder_with_files_gets_no_silent_commit(self):
        old = workspace.path(self.state, "notes")
        with open(os.path.join(old, "draft.md"), "w") as f:                    # a name used before
            f.write("x\n")
        cwd = self.new("notes", "--agent")
        self.assertNotIn("own_repo", self.data)
        self.assertFalse(os.path.exists(os.path.join(cwd, ".git")))            # the card asks the owner (core/repocard.py)

    def test_the_hub_naming_the_own_folder_of_another_sessions_request_keeps_it_a_repository(self):
        # a working session's `hub session new` becomes a message to the hub, which runs it with --cwd <its own folder>
        first = self.new("notes", "--agent", me="maps")
        self.assertTrue(self.data["own_repo"])
        self.assertEqual(self.new("notes", "--agent", "--cwd", first), first)
        self.assertTrue(self.data["own_repo"])

    def test_an_own_folder_inside_another_repository_is_not_its_own_repo(self):
        parent = tempfile.mkdtemp(prefix="outer-")
        subprocess.run(["git", "-C", parent, "init", "-q"], check=True)
        subprocess.run(["git", "-C", parent, "-c", "user.name=x", "-c", "user.email=x@example.test", "commit", "-q",
                        "--allow-empty", "-m", "outer"], check=True)
        state = os.path.join(parent, "state")
        os.makedirs(os.path.join(state, "workspaces", "notes"))
        with open(os.path.join(state, "workspaces", "notes", "old.md"), "w") as f:
            f.write("x\n")
        self.assertEqual(workspace.own(state, "notes"), {"cwd": os.path.join(state, "workspaces", "notes")})
        self.assertFalse(workspace.empty_repo(os.path.join(state, "workspaces", "notes")))   # files: left as they are

    def test_a_named_folder_stays(self):
        repo = tempfile.mkdtemp(prefix="repo-")
        self.assertEqual(self.new("maps", "--cwd", repo), repo)
        self.assertNotIn("own_repo", self.data)
        self.assertFalse(os.path.exists(os.path.join(repo, ".git")))

    def test_an_executor_without_a_repo_works_in_its_own_folder_too(self):
        from core.daemon import Hub
        h = Hub(self.state, type("H", (), {"alive": lambda s, n: True, "spawn": lambda *a, **k: None})(),
                registry_dir=tempfile.mkdtemp())
        self.assertEqual(h.executor_base({}, {}, "fix-notes"), os.path.join(self.state, "workspaces", "fix-notes"))
        self.assertEqual(h.executor_base({"repo": "/r"}, {}, "x"), "/r")
        self.assertEqual(h.executor_base({}, {"cwd": "/w"}, "x"), "/w")


class Born(unittest.TestCase):
    """A session in its own folder the command made a repository is a mini-hub from the first minute (core/minihub.born)."""

    def setUp(self):
        import types
        from core.daemon import Hub
        self.state = tempfile.mkdtemp(prefix="born-")
        self.h = Hub(self.state, types.SimpleNamespace())
        self.h.execute = lambda a: None
        self.h.record("session.requested", "hub", {"cwd": tempfile.mkdtemp(), "session_id": "h", "kind": "hub"})
        self.h.record("owner.settings", None, {"parallel": 3, "channel": "core"})

    def raise_(self, name, **extra):
        self.h.record("session.requested", name, {"cwd": os.path.join(self.state, "workspaces", name),
                                                  "session_id": "s-" + name, "role": "agent", **extra})
        return self.h.state["sessions"][name]

    def test_own_repo_is_a_mini_hub_at_once_and_without_it_after_the_task(self):
        self.assertTrue(self.raise_("launch", own_repo=True).get("minihub_since"))
        self.assertFalse(self.raise_("plain").get("minihub_since"))

    def test_a_folder_the_check_finds_not_git_takes_the_mark_back(self):
        sess = self.raise_("launch", own_repo=True)
        self.h.record("session.folder", "launch", {"channel": "core", "git": "none"})
        self.assertFalse(sess.get("minihub_since"))
        self.assertTrue(sess.get("solo_auto"))


class HubFolder(unittest.TestCase):
    """Which folders are the hub's own (no repository is ever made there) — and a session's own one is not."""

    def test_the_boundary(self):
        from hosts import worktree
        state = os.path.realpath(tempfile.mkdtemp(prefix="hubf-"))
        home = os.path.join(state, "hub-home")
        for rel in ("workspaces/notes/sub", "sandbox/notes", "hub-home"):
            os.makedirs(os.path.join(state, *rel.split("/")))
        mine = lambda rel: worktree.hub_folder(os.path.join(state, *rel.split("/")) if rel else state, state, home)  # noqa: E731
        self.assertFalse(mine("workspaces/notes"))                              # a session's own folder
        self.assertFalse(mine("workspaces/notes/sub"))
        self.assertTrue(mine("workspaces"))                                     # all of them together: the hub's
        self.assertTrue(mine("sandbox/notes"))                                  # other people's secret files
        self.assertTrue(mine("hub-home"))
        self.assertTrue(mine(""))
        self.assertTrue(worktree.hub_folder(os.path.dirname(state), state))     # a folder that holds the state
        inner = os.path.join(state, "workspaces", "notes")
        self.assertTrue(worktree.hub_folder(inner, state, inner))               # the hub session's own folder, wherever
        from unittest import mock
        with mock.patch.object(os.path, "relpath", side_effect=ValueError("path is on mount 'D:'")):   # Windows, another drive
            self.assertIsNone(workspace.whose(os.path.join(os.path.dirname(state), "elsewhere"), state, home))


if __name__ == "__main__":
    unittest.main()
