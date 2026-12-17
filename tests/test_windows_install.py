"""Installation on Windows (deploy/windows): PowerShell finds Python and Claude Code, edits PATH and registers the
scheduler task, while setup.py writes the files, which is what we test without Windows. A reinstall does not overwrite
hub.json (like deploy/mac/install.sh), the hub session is enabled, and the hub's CLAUDE.md arrives even without
permission to create symbolic links."""
import tests  # noqa: F401 — hide the machine's settings
import codecs
import datetime
import json
import ntpath
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

import platforms
from core import zones
from tests import winsafe

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETUP = os.path.join(REPO, "deploy", "windows", "setup.py")
PS1 = os.path.join(REPO, "deploy", "windows", "install.ps1")


def setup():
    return runpy.run_path(SETUP)


class Config(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="win-state-")
        self.cfg = os.path.join(tempfile.mkdtemp(prefix="win-cfg-"), "hub.json")

    def test_hub_session_on_and_state_inside(self):
        self.assertTrue(setup()["write_config"](self.cfg, self.state))
        with open(self.cfg, encoding="utf-8") as f:
            cfg = json.load(f)
        self.assertEqual(cfg["hub"], {"enabled": True, "name": "hub-core", "cwd": os.path.join(self.state, "hub-home")})
        self.assertEqual(cfg["timezone"], "local")
        self.assertEqual(cfg["projects"], {})   # no shared sandbox: a session without a project lives in its own folder

    def test_rerun_keeps_the_owners_settings(self):
        with open(self.cfg, "w", encoding="utf-8") as f:
            json.dump({"title": "my hub"}, f)
        self.assertFalse(setup()["write_config"](self.cfg, self.state))
        with open(self.cfg, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"title": "my hub"})


class HubHome(unittest.TestCase):
    def test_without_links_claude_keeps_its_import_and_the_tour_is_readable(self):
        state = tempfile.mkdtemp(prefix="win-home-")
        self.addCleanup(platforms.current.rmtree, state)
        with mock.patch("os.symlink", side_effect=OSError("privilege not held")):
            setup()["hub_home"](REPO, state)
        home, source = Path(state) / "hub-home", Path(REPO) / "hub-home"
        self.assertEqual((home / "CLAUDE.md").read_text(encoding="utf-8"),
                         f"@{(source / 'CLAUDE.md').as_posix()}\n")
        self.assertIn((source / "ONBOARDING.md").read_bytes(), (home / "ONBOARDING.md").read_bytes())

    def test_rerun_keeps_the_same_rules_readable(self):
        state = tempfile.mkdtemp(prefix="win-home-")
        self.addCleanup(platforms.current.rmtree, state)
        s = setup()
        s["hub_home"](REPO, state)
        path = Path(state) / "hub-home" / "CLAUDE.md"
        first = path.read_bytes()
        s["hub_home"](REPO, state)
        self.assertTrue(first)
        self.assertEqual(path.read_bytes(), first)


class CodexHubHome(unittest.TestCase):
    """Codex reads AGENTS.md first and takes a Claude @import literally."""
    def setUp(self):
        self.state = Path(tempfile.mkdtemp(prefix="hub state "))
        self.addCleanup(platforms.current.rmtree, str(self.state))
        self.repo = self.state / "git clone"
        self.source = self.repo / "hub-home" / "CLAUDE.md"
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(b"# Hub\r\nFirst step\r\n")
        self.guide = self.source.with_name("ONBOARDING.md")
        self.guide.write_bytes(b"First tour\n")
        self.home = self.state / "hub-home"
        self.home.mkdir()
        self.claude = self.home / "CLAUDE.md"
        self.agents = self.home / "AGENTS.md"
        self.tour = self.home / "ONBOARDING.md"

    def install(self, repo=None, **options):
        with mock.patch("os.symlink", side_effect=OSError("privilege not held")):
            setup()["hub_home"](str(repo or self.repo), str(self.state), **options)

    def restart(self, repo=None):
        from hosts import codex, common
        # A normal host start after an update, without starting Codex for hook trust.
        with (mock.patch.object(platforms.current, "APP_OS", "windows"),
              mock.patch.object(common, "REPO", str(repo or self.repo)),
              mock.patch.object(codex.codex_rules, "prepare_home")):
            codex.CodexHost(str(self.state), codex=("unused",))

    def test_setup_and_reinstall_give_codex_the_full_document_once(self):
        self.install()
        self.assertTrue(self.agents.is_file())
        first = self.agents.read_bytes()
        self.assertEqual(first.count(self.source.read_bytes()), 1)
        self.assertEqual(self.claude.read_text(encoding="utf-8"), f"@{self.source.as_posix()}\n")
        self.install()
        self.assertEqual(self.agents.read_bytes(), first)
        self.source.write_bytes(b"Second step\n")
        self.install()
        self.assertIn(self.source.read_bytes(), self.agents.read_bytes())
        self.assertNotIn(b"First step", self.agents.read_bytes())

    def test_reinstall_from_another_repo_retargets_live_and_broken_imports(self):
        for old in (self.repo, self.state / "removed clone"):
            for path in (self.claude, self.tour):
                path.write_bytes(f"@{old.as_posix()}/hub-home/{path.name}\r\n".encode("utf-8"))
            new = self.state / "new clone"
            source = new / "hub-home"
            source.mkdir(parents=True, exist_ok=True)
            (source / "CLAUDE.md").write_bytes(b"New rules\n")
            (source / "ONBOARDING.md").write_bytes(b"New tour\n")
            self.install(new)
            self.assertEqual(self.claude.read_text(encoding="utf-8"), f"@{source.as_posix()}/CLAUDE.md\n")
            self.assertIn(b"New rules\n", self.agents.read_bytes())
            self.assertIn(b"New tour\n", self.tour.read_bytes())

    def test_parent_steps_in_the_setup_path_do_not_make_the_import_personal(self):
        self.install(self.repo / "hub-home" / "..")
        self.assertEqual(self.claude.read_text(encoding="utf-8"), f"@{self.source.as_posix()}\n")
        self.assertIn(self.source.read_bytes(), self.agents.read_bytes())
        self.assertIn(self.guide.read_bytes(), self.tour.read_bytes())
        self.source.write_bytes(b"Changed rules\n")
        self.restart()
        self.assertIn(b"Changed rules\n", self.agents.read_bytes())

    def test_reinstall_retargets_a_link_and_a_dangling_link(self):
        winsafe.symlink(self, self.state / "gone" / "hub-home" / "CLAUDE.md", self.claude)
        winsafe.symlink(self, self.guide, self.tour)
        new = self.state / "other repo"
        shutil.copytree(self.source.parent, new / "hub-home")
        setup()["hub_home"](str(new), str(self.state))
        for path in (self.claude, self.tour):
            self.assertTrue(path.is_symlink())
            self.assertTrue(path.samefile(new / "hub-home" / path.name))
        self.assertFalse(self.agents.exists())

    def test_windows_drive_and_unc_link_targets_are_recognized_without_opening_them(self):
        from core import hubhome
        # A Windows file link need not be creatable here. Only its readlink result matters.
        self.claude.write_bytes(b"Personal\n")
        for raw, expected in (
            (r"\\?\D:\old clone\hub-home\CLAUDE.md", r"D:\old clone\hub-home\CLAUDE.md"),
            (r"\\?\UNC\server\share\hub-home\CLAUDE.md", r"\\server\share\hub-home\CLAUDE.md"),
            (r"\\?\UNC\server\share\private\CLAUDE.md", None),
        ):
            with (self.subTest(raw=raw), mock.patch("os.readlink", return_value=raw),
                  mock.patch.object(Path, "is_symlink", return_value=True)):
                with (mock.patch.object(platforms.current, "APP_OS", "windows"),
                      mock.patch.object(hubhome, "Path", PureWindowsPath)):
                    want = ("link", PureWindowsPath(expected)) if expected else ("personal", None)
                    self.assertEqual(hubhome._entry(self.claude), want)
                with mock.patch.object(platforms.current, "APP_OS", "linux"):
                    self.assertEqual(hubhome._link_target(self.claude), Path(raw))
        self.install()
        self.assertEqual(self.claude.read_bytes(), b"Personal\n")
        self.assertFalse(self.agents.exists())

    def test_only_a_whole_installer_import_counts(self):
        for line in ("@relative/hub-home/CLAUDE.md\n", f"@{self.repo.as_posix()}/private/CLAUDE.md\n",
                     f"@{self.repo.as_posix()}/other/../hub-home/CLAUDE.md\n", f"@{self.guide.as_posix()}\n",
                     f"@{self.source.as_posix()}\n\n", "@other.md\n"):
            self.claude.write_bytes(line.encode("utf-8"))
            self.tour.write_bytes(b"My own tour\n")
            self.install()
            self.restart()
            self.assertEqual(self.claude.read_bytes(), line.encode("utf-8"))
            self.assertFalse(self.agents.exists())
            self.assertEqual(self.tour.read_bytes(), b"My own tour\n")

    def test_tour_from_an_old_import_updates_independently_of_personal_agents(self):
        self.agents.write_bytes(b"Personal\n")
        self.tour.write_bytes(f"@{self.guide.as_posix()}\n".encode("utf-8"))
        self.restart()
        self.assertIn(self.guide.read_bytes(), self.tour.read_bytes())
        self.guide.write_bytes(b"Later tour\n")
        self.restart()
        self.assertIn(self.guide.read_bytes(), self.tour.read_bytes())
        edited = self.tour.read_bytes().replace(b"Later", b"Personal")
        self.tour.write_bytes(edited)
        self.install()
        self.restart()
        self.assertEqual(self.tour.read_bytes(), edited)
        self.assertEqual(self.agents.read_bytes(), b"Personal\n")

    @staticmethod
    def fake_service(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def app_move(self):
        from core import appmove
        cfg = self.state / "settings"
        cfg.mkdir()
        conf = cfg / "hub.json"
        conf.write_text(json.dumps({"hub": {"cwd": str(self.home)}}), encoding="utf-8")
        layer = self.state / "layers" / "2.0.0-open"
        (layer / "hub-home").mkdir(parents=True)
        (layer / "hub-home" / "CLAUDE.md").write_bytes(b"App rules\n")
        (layer / "hub-home" / "ONBOARDING.md").write_bytes(b"App tour\n")
        # The default hub-home belongs to setup. The move saves it for undo and handles other folders itself.
        state, repo = str(self.state), str(self.repo)
        unit = {"kind": "task", "id": "test", "path": str(self.state / "hub-up.cmd")}
        with (mock.patch.object(appmove, "find", return_value={"repo": repo, "unit": unit}),
              mock.patch.object(appmove, "edits_copy", return_value=None),
              mock.patch.dict(os.environ, HUB_STATE_DIR=state, HUB_CONFIG_DIR=str(cfg))):
            appmove.move(state, str(cfg), repo, str(self.state / "app"), "windows", layer=str(layer),
                         run=self.fake_service, wait=lambda *a, **kw: [], stopper=lambda *a: True, say=lambda line: None)
        self.install(self.state / "code", run=str(layer))
        appmove.done(state)

    def app_undo(self, state=None):
        from core import appmove
        rec = appmove.undo(str(state or self.state), run=self.fake_service, stopper=lambda *a: True)
        self.assertEqual(rec["left"], [])

    def test_app_move_and_undo_follow_the_clone_and_the_package(self):
        self.install()
        before = {p: p.read_bytes() for p in (self.claude, self.agents, self.tour)}
        self.app_move()
        self.assertIn(b"App rules\n", self.agents.read_bytes())
        self.assertIn(b"App tour\n", self.tour.read_bytes())
        self.app_undo()
        self.assertEqual({p: p.read_bytes() for p in before}, before)

    def test_undo_keeps_edits_made_after_the_move(self):
        self.install()
        self.app_move()
        for path in (self.claude, self.agents, self.tour):
            path.write_bytes(b"Edited after the move\n")
        # A different spelling of the state folder must not bypass the ownership check.
        self.app_undo(self.state / "bin" / "..")
        for path in (self.claude, self.agents, self.tour):
            self.assertEqual(path.read_bytes(), b"Edited after the move\n")

    def test_a_failed_move_restores_only_the_files_setup_still_owns(self):
        from core import appmove
        self.install()
        original = self.agents.read_bytes()

        def fail(*args):
            self.tour.write_bytes(b"Personal tour\n")
            self.agents.unlink()
            raise OSError("disk full")

        with mock.patch.object(appmove, "rewrite_config", side_effect=fail), self.assertRaises(appmove.Refused):
            self.app_move()
        self.assertEqual(self.tour.read_bytes(), b"Personal tour\n")
        self.assertEqual(self.agents.read_bytes(), original)
        self.assertEqual(appmove.record(str(self.state))["status"], "failed")

    def test_move_leaves_personal_files_out_of_the_restore_plan(self):
        from core import appmove
        self.install()
        for path in (self.claude, self.agents, self.tour):
            path.write_bytes(b"Personal\n")
        paths = appmove.artefacts(str(self.state), str(self.state / "cfg"), None, "windows")
        self.assertFalse(set(map(str, self.home.iterdir())).intersection(paths))

    def test_only_windows_manages_local_copies_on_move_or_host_start(self):
        from core import appmove
        from hosts import common, streamjson
        self.install()
        before = {path: path.read_bytes() for path in (self.agents, self.tour)}
        self.source.write_bytes(b"New release\n")
        self.guide.write_bytes(b"New tour\n")
        for system in ("mac", "linux"):
            paths = appmove.artefacts(str(self.state), str(self.state / "cfg"), None, system)
            self.assertIn(str(self.claude), paths)
            self.assertIn(str(self.tour), paths)
            self.assertNotIn(str(self.agents), paths)
            with mock.patch.object(platforms.current, "APP_OS", system), mock.patch.object(common, "REPO", str(self.repo)):
                streamjson.StreamHost(str(self.state))
            self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_export_skips_only_the_unedited_generated_agents_document(self):
        from core import hubexport
        self.install()
        nested = self.home / "notes" / "AGENTS.md"
        nested.parent.mkdir()
        nested.write_bytes(self.agents.read_bytes())
        for body in (self.agents.read_bytes(), self.agents.read_bytes() + b"Extra\n", b"Personal\n"):
            self.agents.write_bytes(body)
            for full in (False, True):
                files = dict(hubexport.plan_state(str(self.state), full).files)
                self.assertEqual("state/hub-home/AGENTS.md" in files, body != nested.read_bytes())
                self.assertIn("state/hub-home/notes/AGENTS.md", files)

    def test_start_upgrades_the_installers_import_and_tracks_git_updates(self):
        original = f"@{self.source.as_posix()}\r\n".encode("utf-8")
        self.claude.write_bytes(original)
        self.restart()
        self.assertTrue(self.agents.is_file())
        self.assertIn(self.source.read_bytes(), self.agents.read_bytes())
        self.source.write_bytes(b"Git update\n")
        self.restart()
        self.assertIn(self.source.read_bytes(), self.agents.read_bytes())
        self.assertEqual(self.claude.read_bytes(), original)

    def test_setup_reads_run_and_restart_follows_the_new_layer(self):
        from core import appcode
        # Setup.exe cannot enter the pointer. The running host sees the real layer path.
        pointer = self.state / "code"
        args = [SETUP, str(pointer), str(self.state), str(self.state / "hub.json"), "--run", str(self.repo)]
        with (mock.patch("os.symlink", side_effect=OSError("privilege not held")),
              mock.patch.object(sys, "argv", args), mock.patch.object(sys, "path", sys.path.copy()),
              mock.patch.object(sys, "stdout")):
            runpy.run_path(SETUP, run_name="__main__")
        self.assertTrue(self.agents.is_file())
        self.assertIn(self.source.read_bytes(), self.agents.read_bytes())
        layer = self.state / "layers" / "2.0.0-open"
        (layer / "hub-home").mkdir(parents=True)
        (layer / appcode.MANIFEST).write_bytes(b"{}")
        (layer / "hub-home" / "CLAUDE.md").write_bytes(b"Package update\n")
        (layer / "hub-home" / "ONBOARDING.md").write_bytes(b"Package tour\n")
        appcode.point(str(pointer), str(layer.parent), layer.name)
        self.restart(layer)
        self.assertIn(b"Package update\n", self.agents.read_bytes())
        self.assertIn(b"Package tour\n", self.tour.read_bytes())
        self.assertEqual(self.claude.read_text(encoding="utf-8"), f"@{pointer.as_posix()}/hub-home/CLAUDE.md\n")

    def test_a_personal_agents_file_survives(self):
        self.agents.write_bytes(b"Local rules\n")
        self.install()
        self.restart()
        self.assertEqual(self.agents.read_bytes(), b"Local rules\n")

    def test_an_edit_to_the_copy_survives(self):
        self.install()
        self.assertTrue(self.agents.is_file())
        edited = self.agents.read_bytes().replace(b"First step", b"Personal step")
        self.agents.write_bytes(edited)
        self.source.write_bytes(b"New rules\n")
        self.restart()
        self.install()
        self.assertEqual(self.agents.read_bytes(), edited)

    def test_personal_claude_is_neither_replaced_nor_hidden(self):
        self.install()
        for personal in (b"Local rules\n", b"@other.md\n", self.claude.read_bytes() + b"Extra\n"):
            self.claude.write_bytes(personal)
            self.restart()
            self.assertFalse(self.agents.exists())
            self.install()
            self.assertEqual(self.claude.read_bytes(), personal)
            self.assertFalse(self.agents.exists())

    def test_links_including_a_dangling_one_are_left_alone(self):
        winsafe.symlink(self, self.source, self.claude)
        winsafe.symlink(self, self.state / "missing", self.agents)
        winsafe.symlink(self, self.state / "private" / "ONBOARDING.md", self.tour)
        links = (self.claude, self.agents, self.tour)
        targets = [p.readlink() for p in links]
        self.install()
        self.restart()
        self.assertEqual([p.readlink() for p in links], targets)

    def test_setup_and_restart_do_not_write_through_a_linked_home(self):
        elsewhere = self.state / "other folder"
        self.home.rename(elsewhere)
        platforms.current.link_dir(str(elsewhere), str(self.home))
        original = f"@{self.source.as_posix()}\n".encode("utf-8")
        (elsewhere / "CLAUDE.md").write_bytes(original)
        self.install()
        self.restart()
        self.assertEqual(list(elsewhere.iterdir()), [elsewhere / "CLAUDE.md"])
        self.assertEqual(self.claude.read_bytes(), original)

    def test_hard_links_are_not_replaced(self):
        self.install()
        self.assertTrue(self.agents.is_file())
        for path in (self.claude, self.agents):
            os.link(path, self.state / path.name)
        self.source.write_bytes(b"Changed\n")
        self.install()
        self.restart()
        for path in (self.claude, self.agents):
            self.assertTrue(path.samefile(self.state / path.name))
        self.assertIn(b"First step", self.agents.read_bytes())

    def test_failed_replace_keeps_the_last_copy_and_the_next_start_retries(self):
        self.install()
        self.assertTrue(self.agents.is_file())
        before = self.agents.read_bytes()
        self.source.write_bytes(b"Changed\n")
        replace = platforms.current.replace

        def busy(src, dst):
            if Path(dst) == self.agents:
                raise PermissionError("busy")
            return replace(src, dst)

        with mock.patch.object(platforms.current, "replace", busy), mock.patch.object(sys, "stderr"):
            self.guide.write_bytes(b"New tour\n")
            self.install()
            self.assertIn(b"New tour\n", self.tour.read_bytes())
            self.restart()
        self.assertEqual(self.agents.read_bytes(), before)
        self.restart()
        self.assertIn(self.source.read_bytes(), self.agents.read_bytes())


class Scripts(unittest.TestCase):
    def test_hub_command_and_launcher_use_the_hubs_python(self):
        state = tempfile.mkdtemp(prefix="win-bin-")
        py = r"C:\Program Files\Python312\python.exe"
        hub_cmd, launcher = setup()["scripts"](r"C:\x\agents-hub-core", state, py, encoding="utf-8")
        with open(hub_cmd, encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), f'@"{py}" "C:\\x\\agents-hub-core\\bin\\hub" %*\r\n')
        with open(launcher, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(f'"{py}" "C:\\x\\agents-hub-core\\bin\\hub-up"', text)
        self.assertIn(ntpath.join(state, "logs", "hub-up.log"), text)

    def test_a_user_folder_outside_the_code_page_goes_through_its_variable(self):
        # a non-Latin user name on an English Windows (OEM 437): the install stopped with UnicodeEncodeError
        name = "\u0395\u03bb\u03ad\u03bd\u03b7 \u03a0\u03b1\u03c0\u03ac"   # Greek letters: no code page of an English Windows holds them
        user = "C:\\Users\\" + name   # the folder and the name apart: the public-tree pattern reads "Users\\u…" as a user's name
        env = {"LOCALAPPDATA": user + "\\AppData\\Local", "APPDATA": user + "\\AppData\\Roaming", "USERPROFILE": user}
        state = tempfile.mkdtemp(prefix="win-bin-")
        with open(os.path.join(state, "instance.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "work2", "ports": {"web": 8790}}, f)
        repo, py = env["LOCALAPPDATA"] + "\\hub-core\\code", env["LOCALAPPDATA"] + "\\hub-core\\app\\python.exe"
        hub_cmd, launcher = setup()["scripts"](repo, state, py, encoding="cp437", environ=env,
                                               config=env["APPDATA"] + "\\hub-core", instance="work2")
        for path in (hub_cmd, launcher):
            with open(path, "rb") as f:
                text = f.read().decode("cp437")
            self.assertNotIn("\\Users\\", text.replace(state, ""), path)
            self.assertIn('"%LOCALAPPDATA%\\hub-core\\app\\python.exe" ', text)
        self.assertIn('set "HUB_CONFIG_DIR=%APPDATA%\\hub-core"', text)
        # read back by the move of a hub from git (core/appmove): the folder as it is
        from core import appmove
        with mock.patch.dict(os.environ, env):
            self.assertEqual(appmove.repo_from_cmd(launcher, "cp437"), repo)
        with self.assertRaises(UnicodeEncodeError):   # a folder of no variable stays a refusal, never a "?" in a path
            setup()["scripts"]("D:\\" + user[9:], state, py, encoding="cp437", environ=env)

    def test_paths_the_pipe_cannot_hold_do_not_fail_the_install(self):
        # install.ps1 pipes setup.py's output away (| Out-Null): Python writes a pipe in the ANSI code page, and the
        # paths of a user named in other letters stopped the install after the files were written
        d = tempfile.mkdtemp(prefix="win-pipe-")
        self.addCleanup(platforms.current.rmtree, d)
        local = os.path.join(d, "Ελένη")   # the .cmd files name it as %LOCALAPPDATA% on Windows
        state = os.path.join(local, "hub-core")
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8",)}
        r = subprocess.run([sys.executable, SETUP, REPO, state, os.path.join(d, "cfg", "hub.json")], capture_output=True,
                           env={**env, "PYTHONIOENCODING": "cp1252", "LOCALAPPDATA": local}, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(state, "hub-up.cmd")))

    def test_launcher_does_not_redirect_into_the_log(self):
        """The `>>` redirection in cmd does not open a file while someone else is writing to it (hub alive: its parts
        write; hub killed: whatever inherited the handle and outlived it), and the command does not run, so a
        scheduler task retry would not bring the hub up (20.10). hub-up opens the log itself, with the --log key and
        shared access."""
        state = tempfile.mkdtemp(prefix="win-bin-")
        _, launcher = setup()["scripts"](r"C:\x\agents-hub-core", state, r"C:\py\python.exe", encoding="utf-8")
        with open(launcher, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn(">", text)
        self.assertIn(f'--log "{ntpath.join(state, "logs", "hub-up.log")}"', text)

    def test_launcher_tells_hub_up_it_is_the_scheduler(self):
        """The launcher is only for the scheduler task: --scheduled, so that the retry every 5 minutes does not start
        a hub the owner stopped (`hub stop` / `hub off`; tests/test_hub_stop)."""
        state = tempfile.mkdtemp(prefix="win-bin-")
        _, launcher = setup()["scripts"](r"C:\x\agents-hub-core", state, r"C:\py\python.exe", encoding="utf-8")
        with open(launcher, encoding="utf-8") as f:
            self.assertIn(" --scheduled", f.read())


class Installer(unittest.TestCase):
    """install.ps1 runs without administrator rights and takes the user name from whoami (06.10, test stand: under SSH
    USERDOMAIN is not the right account, Register-ScheduledTask 0x80070534)."""

    def setUp(self):
        with open(PS1, encoding="utf-8-sig") as f:
            self.text = f.read()

    def test_no_admin_and_user_from_whoami(self):
        self.assertNotIn("RunAs", self.text)
        self.assertNotIn("-RunLevel Highest", self.text)
        self.assertNotIn("$env:USERDOMAIN", self.text)
        self.assertIn("whoami", self.text)

    def test_task_brings_the_hub_back_after_it_was_killed(self):
        """A session ran `taskkill /IM python.exe`: hub-up, its supervisor and all parts died, and the hub stayed down
        until a manual start. The scheduler's RestartCount does not help: the task "succeeded" (a conhost code) rather
        than failing to start. A retry every 5 minutes: if the task is still running, IgnoreNew skips it; if the hub was
        started outside the task, the second hub-up exits by itself (tests/test_hub_stop)."""
        self.assertIn("-RepetitionInterval (New-TimeSpan -Minutes 5)", self.text)
        self.assertIn("-Trigger @($trigger, $again)", self.text)
        self.assertIn("-MultipleInstances IgnoreNew", self.text)

    def test_reinstall_lifts_the_stop_before_starting_the_task(self):
        # a reinstall stops the live hub with `hub stop`, which leaves a mark; a launcher with --scheduled would exit
        # at once because of it, and the hub would stay down after the install
        lift = self.text.index('Remove-Item (Join-Path $State "stopped")')
        self.assertLess(self.text.index('& $Python "$Run\\bin\\hub" stop'), lift)
        self.assertLess(lift, self.text.index("Start-ScheduledTask -TaskName $Task"))

    def test_paths_are_not_read_back_from_pythons_output(self):
        """Windows PowerShell 5.1 reads a program's output in the console code page, Python writes it in the ANSI one:
        for a user with a non-ASCII name the PATH entry and the task came back garbled (winstand) — the hub command was not found
        and the hub did not start at sign-in. The paths are where setup.py writes them."""
        self.assertNotRegex(self.text, r"\$HubCmd,\s*\$Launcher\s*=\s*&")
        self.assertIn('$HubCmd = Join-Path $State "bin\\hub.cmd"', self.text)
        self.assertIn('$Launcher = Join-Path $State "hub-up.cmd"', self.text)
        s = runpy.run_path(os.path.join(REPO, "deploy", "windows", "setup.py"))
        state = tempfile.mkdtemp(prefix="win-bin-")
        self.assertEqual(s["scripts"](r"C:\x\core", state, r"C:\py\python.exe", encoding="utf-8"),
                         (os.path.join(state, "bin", "hub.cmd"), os.path.join(state, "hub-up.cmd")))

    def test_a_line_on_stderr_does_not_stop_the_reinstall(self):
        # under $ErrorActionPreference = "Stop" PowerShell 5.1 turns stderr of a command with 2>$null into an exception:
        # the reinstall over a running task died on `hub stop` saying hub-up is not running (winstand)
        self.assertIn('try { & $Python "$Run\\bin\\hub" stop 2>$null | Out-Null } catch { }', self.text)

    def test_powershell_51_reads_it_as_utf8(self):
        with open(PS1, "rb") as f:
            self.assertTrue(f.read().startswith(b"\xef\xbb\xbf"))   # without a BOM Windows PowerShell 5.1 reads ANSI


def task_xml(arguments, encoding="utf-8", errors="strict"):
    """A scheduler task as `schtasks /Query /XML` prints it: the action install.ps1 registers."""
    text = ('<?xml version="1.0" encoding="UTF-16"?>\r\n<Task version="1.4" '
            'xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\r\n  <Actions Context="Author">\r\n'
            '    <Exec>\r\n      <Command>conhost.exe</Command>\r\n'
            f'      <Arguments>{arguments}</Arguments>\r\n      <WorkingDirectory>C:\\hub</WorkingDirectory>\r\n'
            '    </Exec>\r\n  </Actions>\r\n</Task>\r\n')
    return text.encode(encoding, errors)


class TheTaskOfThisHub(unittest.TestCase):
    """The scheduler task «Agents Hub» is one name per machine: `hub uninstall` of a second hub (another state folder)
    deleted the first one's task, `hub on` ran it, and install.ps1 overwrote any task of that name with -Force (tests
    research 03.11). The task is this hub's only if its action runs this state folder's launcher."""
    STATE = r"C:\Users\a\AppData\Local\hub-core"
    OURS = r'--headless cmd.exe /c "C:\Users\a\AppData\Local\hub-core\hub-up.cmd"'

    def unit(self, state, xml, code=0):
        from platforms import windows
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            return mock.Mock(returncode=code, stdout=xml)
        with mock.patch.object(windows.subprocess, "run", run):
            got = windows.service_unit(state)
        self.assertEqual([c[:4] for c in calls], [["schtasks", "/Query", "/TN", "Agents Hub"]])
        return got

    def test_the_task_of_this_state_folder_is_ours(self):
        self.assertEqual(self.unit(self.STATE, task_xml(self.OURS))["id"], "Agents Hub")
        self.assertEqual(self.unit(self.STATE.upper() + "\\", task_xml(self.OURS))["id"], "Agents Hub")
        self.assertIsNotNone(self.unit(self.STATE, task_xml(self.OURS.replace('"', "&quot;"))))   # XML may escape

    def oem(self):
        """The console's OEM code page (`schtasks` writes in it); outside Windows — cp866 in its place."""
        try:
            codecs.lookup("oem")
        except LookupError:
            def find(name):
                return codecs.lookup("cp866") if name == "oem" else None
            codecs.register(find)
            self.addCleanup(codecs.unregister, find)

    def test_the_console_code_page_of_schtasks(self):
        # schtasks prints the task in the console's OEM code page, not in the UTF-16 it declares; a letter that page
        # lacks comes as «?» (winstand 03.11)
        self.oem()
        ours = rf'--headless cmd.exe /c "{self.STATE}\hub-up.cmd"'
        self.assertIsNotNone(self.unit(self.STATE, task_xml(ours, "utf-16")))     # if it ever does write UTF-16
        letter = next((c for c in "\u4e2d\u0e01" if c.encode("oem", "replace") == b"?"), None)
        if letter:
            state = self.STATE.replace("\\a\\", f"\\{letter}\\")
            xml = task_xml(f'--headless cmd.exe /c "{state}\\hub-up.cmd"', "oem", "replace")
            self.assertIn(b"?", xml)
            self.assertIsNotNone(self.unit(state, xml))
            self.assertIsNone(self.unit(state.replace(letter, letter * 2), xml))   # another hub's folder
        # Cyrillic in cp866 that is valid UTF-8 as well (the bytes E1 A0 AF are three cp866 letters): read as UTF-8 only, the path was lost
        state = self.STATE.replace("\\a\\", "\\" + bytes([0xE1, 0xA0, 0xAF]).decode("cp866") + "\\")
        self.assertIsNotNone(self.unit(state, task_xml(f'--headless cmd.exe /c "{state}\\hub-up.cmd"', "oem", "replace")))

    def test_the_task_of_another_hub_is_not_ours(self):
        from core import uninstall
        for state in (r"C:\dev\hub-state", r"C:\Users\a\AppData\Local\hub", r"C:\Users\a\AppData\Local\hub-core\x"):
            self.assertIsNone(self.unit(state, task_xml(self.OURS)), state)
        longer = r'--headless cmd.exe /c "C:\Users\a\AppData\Local\hub-core\hub-up.cmd.old"'
        self.assertIsNone(self.unit(self.STATE, task_xml(longer)))
        self.assertIsNone(self.unit(self.STATE, task_xml(self.OURS), code=1))   # no such task
        # without a unit `hub uninstall` only stops this hub: no step deletes a scheduler task
        with tempfile.TemporaryDirectory() as home:
            steps = uninstall.plan(r"C:\dev\hub-state", os.path.join(home, "cfg"), home=home, unit=None)
        self.assertFalse([s for s in steps if "schtasks" in s.get("argv", [])])

    def test_uninstall_deletes_the_task_then_waits_for_the_hub(self):
        # `hub stop` as a step failed on a hub already stopped (`hub off`, then `hub uninstall`: «not everything came
        # off») and returned before hub-up had gone, so --purge met the files it still held
        import platforms
        from core import uninstall
        from platforms import windows
        unit = {"kind": "task", "id": "Agents Hub", "path": None}
        with mock.patch.object(platforms.current, "uninstall_service", windows.uninstall_service), \
                mock.patch.object(platforms.current, "uninstall_path", return_value=[]), \
                tempfile.TemporaryDirectory() as home:
            steps = uninstall.plan(self.STATE, os.path.join(home, "cfg"), home=home, unit=unit)
        self.assertEqual([(s["do"], s.get("argv", [""])[0]) for s in steps[:2]], [("run", "schtasks"), ("halt", "")])
        self.assertFalse([s for s in steps if "stop" in s.get("argv", [])])

    def test_install_leaves_a_task_of_another_hub_alone(self):
        with open(PS1, encoding="utf-8-sig") as f:
            text = f.read()
        check = text.index("windows.service_unit(sys.argv[2])")
        # the root folder only, where Register-ScheduledTask puts it and `schtasks /TN` looks: a task of the same name
        # in a subfolder is not in the way
        self.assertIn('if (Get-ScheduledTask -TaskPath "\\" -TaskName $Task', text[check - 300:check])
        # before anything is written: the files (setup.py), PATH, the task
        for later in ('& $Python "$Run\\deploy\\windows\\setup.py"', 'Set-ItemProperty "HKCU:\\Environment"',
                      "Register-ScheduledTask -TaskName $Task"):
            self.assertLess(check, text.index(later), later)
        self.assertRegex(text[check:check + 200], r"\$Run \$State\s+if \(\$LASTEXITCODE -eq 3\) \{")
        self.assertIn("exit 1", text[check:text.index('& $Python "$Run\\deploy\\windows\\setup.py"')])


@unittest.skipUnless(os.name == "nt" and shutil.which("powershell.exe"), "Windows PowerShell 5.1")
class OutputReadBack(unittest.TestCase):
    """install.ps1's output read by a program (deploy/oneline/setup.py writes it into install.log) is UTF-8, its own and
    its Pythons': a dash came out as "?" and a non-Latin user name as "????" (the one-line install's log, 16.11)."""

    def test_a_dash_and_other_letters_come_back_as_they_are(self):
        with open(PS1, encoding="utf-8-sig") as f:
            text = f.read()
        head = text[:text.index("$Run = ")]
        d = tempfile.mkdtemp(prefix="win-ps-out-")
        self.addCleanup(platforms.current.rmtree, d)
        path = os.path.join(d, "probe.ps1")
        word = "\u2014 \u0395\u03bb\u03ad\u03bd\u03b7"
        py = "import sys; print('\\u2014 \\u0395'); print('\\u2014', file=sys.stderr)"
        with open(path, "w", encoding="utf-8-sig") as f:   # with its BOM, as install.ps1: PowerShell 5.1 reads it so
            # what PowerShell reads from a Python and says itself (install.ps1: "Python: ... (3.14.8)")
            f.write(head + f'Write-Host "{word}"\n$v = & "{sys.executable}" -c "{py}"\nWrite-Host "py: $v"\n')
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                            path], capture_output=True, stdin=subprocess.DEVNULL, timeout=120,
                           env={**env, "HUB_INSTALL_OUTPUT": "utf-8"},
                           creationflags=0x08000000)   # its own console, as setup.py starts it
        out, err = (r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"))
        self.assertEqual(out.splitlines(), [word, "py: \u2014 \u0395"], out + err)
        self.assertEqual(err.splitlines(), ["\u2014"], out + err)   # a Python's own stderr goes to the reader as it is


class LocalZone(unittest.TestCase):
    def test_local_is_the_machines_time(self):
        # on Windows the IANA zone name cannot be found without extra packages: the installer writes "local", the
        # machine's local time
        self.assertEqual(datetime.datetime.now(zones.zone("local")).utcoffset(),
                         datetime.datetime.now().astimezone().utcoffset())


if __name__ == "__main__":
    unittest.main()
