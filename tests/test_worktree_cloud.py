"""An executor's working copy of a repo inside a folder a cloud client syncs (OneDrive, Dropbox, Google Drive, iCloud and
the like) goes outside that folder, under the hub's state: inside the repo the client uploads every copy (hundreds of MB
each), and every copy removed after the hand-in lands in the cloud's trash. A repo outside such a folder keeps its copies
where they were, and copies already made inside a synced repo live out their life there."""
import tests  # noqa: F401 — ignore the machine's settings
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import platforms
from core import executors, mine, reducer
from hosts import common, worktree

OWNER = {"channel": "cli", "owner": True}


def git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], check=True, capture_output=True, text=True).stdout


class Cloud(unittest.TestCase):
    def test_a_synced_folder_is_told_by_a_segment_of_the_path(self):
        for path in ("/Users/x/Dropbox/repo", "/Users/x/Dropbox (Work)/repo", "C:\\Users\\x\\OneDrive - Org\\repo",
                     "G:\\My Drive\\repo", "/Users/x/Library/CloudStorage/GoogleDrive-x/repo",
                     "/Users/x/Library/Mobile Documents/com~apple~CloudDocs/repo", "D:\\Box Sync\\repo",
                     "/home/x/Google Drive/repo"):
            self.assertTrue(worktree.cloud(path), path)
        for path in ("/Users/x/code/repo", "D:\\work\\repo", "/home/x/dropbox-tools/repo", "/srv/drive/repo"):
            self.assertFalse(worktree.cloud(path), path)

    def test_the_onedrive_variables_and_the_owners_list_name_synced_folders_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            synced, own, plain = (os.path.join(tmp, x) for x in ("Docs", "Mine", "Code"))
            with mock.patch.dict(os.environ, {"OneDriveCommercial": synced}):
                self.assertTrue(worktree.cloud(os.path.join(synced, "repo")))
                self.assertFalse(worktree.cloud(os.path.join(plain, "repo")))
            self.assertTrue(worktree.cloud(os.path.join(own, "repo"), [own]))
            self.assertFalse(worktree.cloud(os.path.join(tmp, "Mine2", "repo"), [own]))


    def test_only_the_folders_above_the_repo_tell_a_synced_folder(self):
        # review of PR #110, point 8: a plain clone named dropbox is not in a synced folder
        for path in ("/home/x/code/dropbox", "D:\\work\\OneDrive", "/home/x/code/Google Drive"):
            self.assertFalse(worktree.cloud(path), path)
        self.assertTrue(worktree.cloud("/home/x/Dropbox/dropbox"))

    def test_a_synced_folder_reached_through_a_link_is_matched_by_its_real_path(self):
        # review of PR #110, point 8: top is a realpath; copies_outside and the OneDrive* roots were compared as written
        with tempfile.TemporaryDirectory() as tmp:
            real, link = os.path.join(tmp, "Real"), os.path.join(tmp, "Link")
            os.makedirs(os.path.join(real, "repo"))
            try:
                if os.name == "nt":
                    import _winapi
                    _winapi.CreateJunction(real, link)
                else:
                    os.symlink(real, link)
            except OSError as e:
                self.skipTest(f"no link here: {e}")
            top = os.path.realpath(os.path.join(link, "repo"))
            self.assertTrue(worktree.cloud(top, [link]))
            with mock.patch.dict(os.environ, {"OneDrive": link}):
                self.assertTrue(worktree.cloud(top))
            os.rmdir(link) if os.name == "nt" else os.remove(link)


class Copies(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="wtc-"))
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)

    def repo(self, *where):
        repo = os.path.join(self.tmp, *where)
        os.makedirs(repo)
        git(self.tmp, "init", "-q", repo)
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init")
        git(repo, "branch", "-M", "main")
        return repo

    def test_a_repo_outside_the_cloud_keeps_its_copies_in_place_to_the_byte(self):
        repo = self.repo("code", "maps")
        cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertIsNone(err)
        self.assertEqual(cwd, os.path.join(repo, ".claude", "worktrees", "maps-1"))
        self.assertEqual(info["path"], cwd)
        self.assertFalse(os.path.exists(os.path.join(self.state, worktree.OUTSIDE)))

    def test_a_synced_repo_gets_its_copy_outside_and_the_hand_in_and_cleanup_work(self):
        repo = self.repo("Dropbox", "maps")
        cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertIsNone(err)
        want = os.path.join(self.state, worktree.OUTSIDE, worktree.repo_id(repo), "maps-1")
        self.assertEqual((cwd, info["path"], info["branch"], info["repo"]), (want, want, "task/maps-1", repo))
        self.assertTrue(all(ok for _, ok in info["checks"]), info["checks"])
        self.assertFalse(os.path.exists(os.path.join(repo, ".claude")))
        self.assertTrue(worktree.is_copy(cwd))
        self.assertEqual(worktree.repo_of(cwd), repo)
        self.assertFalse(worktree.is_copy(repo))
        # the id is short and stable: the folder's name and a hash of its path
        self.assertEqual(worktree.repo_id(repo), worktree.repo_id(repo))
        self.assertTrue(worktree.repo_id(repo).startswith("maps-"))
        self.assertNotEqual(worktree.repo_id(repo), worktree.repo_id(self.repo("Dropbox", "x", "maps")))
        # the hand-in: the executor's commit goes into main by a fast-forward
        with open(os.path.join(cwd, "a.txt"), "w") as f:
            f.write("a")
        git(cwd, "add", "a.txt")
        git(cwd, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "a")
        git(repo, "merge", "--ff-only", "-q", "task/maps-1")
        self.assertTrue(os.path.isfile(os.path.join(repo, "a.txt")))
        # the cleanup: the removed session's copy is found and goes, its merged branch too
        st = reducer.empty()
        st["sessions"]["maps-1"] = {"name": "maps-1", "state": "removed", "worktree": info, "cwd": cwd}
        self.assertEqual([s["name"] for s in executors.worktrees_to_clean(st)], ["maps-1"])
        ok, why = worktree.remove(info)
        self.assertTrue(ok, why)
        self.assertFalse(os.path.exists(cwd))
        self.assertEqual(git(repo, "branch", "--list", "task/maps-1"), "")

    def test_a_copy_made_from_an_outside_copy_lands_outside_beside_the_others(self):
        repo = self.repo("OneDrive", "maps")
        first = worktree.prepare(repo, "maps-1", state=self.state)[0]
        second = worktree.prepare(first, "maps-2", state=self.state)[0]
        self.assertEqual(os.path.dirname(second), os.path.dirname(first))
        self.assertEqual(git(second, "branch", "--show-current").strip(), "task/maps-2")

    def test_an_old_copy_inside_a_synced_repo_is_still_found_cleaned_and_handed_in(self):
        repo = self.repo("Dropbox", "maps")
        old, info, err = worktree.prepare(repo, "maps-0")   # made before: no state given, the copy in the repo
        self.assertIsNone(err)
        self.assertEqual(old, os.path.join(repo, ".claude", "worktrees", "maps-0"))
        self.assertTrue(worktree.is_copy(old))
        self.assertEqual(worktree.repo_of(old), repo)
        git(old, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "b")
        git(repo, "merge", "--ff-only", "-q", "task/maps-0")
        st = reducer.empty()
        st["sessions"]["maps-0"] = {"name": "maps-0", "state": "removed", "worktree": info, "cwd": old}
        self.assertEqual([s["name"] for s in executors.worktrees_to_clean(st)], ["maps-0"])
        self.assertTrue(worktree.remove(info)[0])
        self.assertFalse(os.path.exists(old))

    def test_a_gone_outside_copy_starts_its_session_in_the_repo(self):
        repo = self.repo("Dropbox", "maps")
        cwd, info, _ = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertTrue(worktree.remove(info)[0])
        self.assertEqual(common.existing_cwd(cwd), repo)
        self.assertTrue(worktree.is_copy(cwd))

    def test_an_outside_copy_is_no_project_of_the_owner(self):
        repo = self.repo("Dropbox", "maps")
        cwd = worktree.prepare(repo, "maps-1", state=self.state)[0]
        self.assertTrue(mine._a_project(repo, self.tmp + "-other"))
        self.assertFalse(mine._a_project(cwd, self.tmp + "-other"))
        # review of PR #110, point 8: as before, the copies' folder in the repo itself is no project, in any case
        for folder in ((".claude", "worktrees"), (".claude", "worktrees", "@two")):
            self.assertFalse(mine._a_project(os.path.join(repo, *folder), self.tmp + "-other"), folder)
        if os.path.normcase("A") == "a":
            self.assertFalse(mine._a_project(os.path.join(repo, ".Claude", "Worktrees", "x"), self.tmp + "-other"))

    def test_a_subfolder_of_an_outside_copy_is_known_as_the_copy(self):
        # review of PR #110, point 2: the raiser works in a subfolder, the executor's cwd is <copy>/<rel>
        from modules.coach import coach
        repo = self.repo("Dropbox", "maps")
        os.makedirs(os.path.join(repo, "apps", "web"))
        with open(os.path.join(repo, "apps", "web", "a.txt"), "w") as f:
            f.write("a")
        git(repo, "add", "apps")
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "apps")
        owner = {"state": self.state, "hub": "hub-two"}
        for space in (None, "two"):
            name = f"maps-{space or 'one'}"
            cwd, info, err = worktree.prepare(os.path.join(repo, "apps", "web"), name, space=space,
                                              owner=owner if space else None, state=self.state)
            self.assertIsNone(err)
            self.assertEqual(cwd, os.path.join(info["path"], "apps", "web"))
            for at in (cwd, os.path.dirname(cwd)):
                self.assertEqual(worktree.repo_of(at), repo, at)
                self.assertTrue(worktree.is_copy(at), at)
                self.assertFalse(mine._a_project(at, self.tmp + "-other"), at)
                self.assertEqual(coach.repo(at), repo, at)
            self.assertTrue(worktree.remove(info)[0])
            self.assertEqual(common.existing_cwd(cwd), repo)
        self.assertIsNone(worktree.repo_of(os.path.join(repo, "apps", "web")))

    def test_a_restored_outside_copy_is_known_as_a_copy_after_its_folder_was_cleaned_by_hand(self):
        # review of PR #110, point 3: <state>/worktrees/<repo>-<hash>/ removed by hand, restore brings the copy back
        repo = self.repo("Dropbox", "maps")
        cwd, info, _ = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertTrue(worktree.remove(info)[0])
        platforms.current.rmtree(os.path.dirname(cwd))
        ok, why = worktree.restore(info)
        self.assertTrue(ok, why)
        self.assertTrue(os.path.isdir(cwd))
        self.assertTrue(worktree.is_copy(cwd))
        self.assertEqual(worktree.repo_of(cwd), repo)

    def test_a_copy_left_in_the_repo_under_the_same_name_is_taken_again(self):
        # review of PR #110, point 4: a removed session's dirty copy kept at <repo>/.claude/worktrees/maps-1 before the
        # update; a new maps-1 reuses it, as before, instead of failing `git worktree add` on the branch it holds
        repo = self.repo("Dropbox", "maps")
        old, _, err = worktree.prepare(repo, "maps-1")
        self.assertIsNone(err)
        with open(os.path.join(old, "work.txt"), "w") as f:
            f.write("unfinished")
        git(old, "add", "work.txt")
        git(old, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "merged nowhere")
        cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertIsNone(err)
        self.assertEqual((cwd, info["path"]), (old, old))
        self.assertTrue(os.path.isfile(os.path.join(cwd, "work.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.state, worktree.OUTSIDE)))

    def test_the_room_for_an_outside_copy_is_measured_on_the_states_disk(self):
        # review of PR #110, point 5: the repo on one disk, the hub's state on a full other one
        repo = self.repo("Dropbox", "maps")
        seen = []

        def free(path):
            seen.append(os.path.realpath(path))
            return 1 << 20 if os.path.realpath(path).startswith(os.path.realpath(self.state)) else 1 << 40
        with mock.patch.object(worktree, "free_space", free):
            cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
            self.assertIsNone(cwd)
            self.assertTrue(worktree.says_disk_full(err), err)
            self.assertFalse(any(p == os.path.realpath(repo) for p in seen), seen)
            # and a repo outside the cloud is measured where its copy goes, in the repo, as before
            plain = self.repo("code", "maps")
            self.assertIsNone(worktree.prepare(plain, "maps-2", state=self.state)[2])

    def test_the_outside_copies_are_out_of_the_state_folders_inventories(self):
        # review of PR #110, point 6: perms.tighten walked every copy on each start, `hub export` measured them as an
        # unknown folder (and --full archived them with their .env), the support bundle listed them
        from core import hubexport, perms, supportbundle
        for name, skip in (("perms.SKIP", perms.SKIP), ("hubexport.NOT_NEEDED", hubexport.NOT_NEEDED),
                           ("supportbundle.SKIP_LIST", supportbundle.SKIP_LIST)):
            self.assertIn(worktree.OUTSIDE, skip, name)

    def test_an_outside_copy_gets_the_repos_ignored_claude_local_md(self):
        # review of PR #110, point 7: from <repo>/.claude/worktrees/x Claude Code's walk up reached <repo>/CLAUDE.local.md;
        # from <state>/worktrees/... it does not
        for where, outside in ((("Dropbox", "maps"), True), (("code", "maps"), False)):
            repo = self.repo(*where)
            with open(os.path.join(repo, ".gitignore"), "w") as f:
                f.write("CLAUDE.local.md\n")
            git(repo, "add", ".gitignore")
            git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "ignore")
            with open(os.path.join(repo, "CLAUDE.local.md"), "w") as f:
                f.write("# this machine\n")
            cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
            self.assertIsNone(err)
            self.assertTrue(all(ok for _, ok in info["checks"]), info["checks"])
            got = os.path.join(cwd, "CLAUDE.local.md")
            self.assertEqual(os.path.isfile(got), outside, where)   # inside the repo Claude Code reaches it by itself
            if outside:
                with open(got) as f:
                    self.assertEqual(f.read(), "# this machine\n")
                self.assertIsNone(worktree.unfinished(info))   # an ignored file of the repo: the copy is finished
                os.remove(got)
                self.assertTrue(worktree.remove(info)[0])
                self.assertTrue(worktree.restore(info)[0])   # a restored copy gets it again
                self.assertTrue(os.path.isfile(got))

    def test_an_untracked_claude_local_md_that_git_does_not_ignore_stays_in_the_repo(self):
        repo = self.repo("Dropbox", "maps")
        with open(os.path.join(repo, "CLAUDE.local.md"), "w") as f:
            f.write("x")
        cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertIsNone(err)
        self.assertFalse(os.path.exists(os.path.join(cwd, "CLAUDE.local.md")))   # it would make the copy dirty

    def test_purge_keeps_the_outside_copies_while_one_is_unfinished_and_names_it(self):
        # review of PR #110, point 1: `hub uninstall --purge` took <state> whole, outside copies with it; such a copy in
        # its repo survived a purge before
        from core import uninstall
        repo = self.repo("Dropbox", "maps")
        done = worktree.prepare(repo, "maps-1", state=self.state)[0]
        dirty = worktree.prepare(repo, "maps-2", state=self.state)[0]
        with open(os.path.join(dirty, "work.txt"), "w") as f:
            f.write("unfinished")
        with open(os.path.join(self.state, "journal.jsonl"), "w") as f:
            f.write("")
        home, cfg = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "cfg")
        os.makedirs(home)

        def tree():
            steps = uninstall.plan(self.state, cfg, home=home, repo=self.tmp, purge=True)
            return steps, next(s for s in steps if s["do"] == "tree" and s["path"] == self.state)
        steps, step = tree()
        self.assertEqual(step.get("hold"), worktree.OUTSIDE)
        stays = [s["what"] for s in steps if s["do"] == "keep" and dirty in s["what"]]
        self.assertEqual(len(stays), 1, steps)
        self.assertFalse([s for s in steps if s["do"] == "keep" and done in s["what"]])
        said = []
        self.assertEqual(uninstall.execute([dict(step, keep=None)], say=said.append), 0)
        self.assertEqual(os.listdir(self.state), [worktree.OUTSIDE])
        self.assertTrue(os.path.isfile(os.path.join(dirty, "work.txt")))
        self.assertTrue(any(dirty in line for line in said), said)
        # all finished: the purge takes the folder whole, as before
        os.remove(os.path.join(dirty, "work.txt"))
        self.assertNotIn("hold", tree()[1])

    def test_an_instance_drops_its_outside_copies_on_uninstall(self):
        repo = self.repo("Dropbox", "maps")
        owner = {"state": self.state, "hub": "hub-two"}
        cwd, info, err = worktree.prepare(repo, "maps-1", space="two", owner=owner, state=self.state)
        self.assertIsNone(err)
        self.assertEqual(os.path.basename(os.path.dirname(cwd)), "@two")
        got = worktree.drop_space("two", [info], owner, state=self.state)
        self.assertEqual(got["removed"], [cwd])
        self.assertFalse(os.path.exists(cwd))


if __name__ == "__main__":
    unittest.main()
