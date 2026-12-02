"""File links in session texts — only for what actually opens (owner report 2026-10-11: links often gave no access to the
file, and a bare domain without http was highlighted as a file). The page asks the server where a path leads: a file on
disk in the «Files» folders is a link; a domain is a link to a site; anything else is plain text."""
import tests  # noqa: F401 — do not see the machine's settings (~/.config/hub-core), see tests/__init__.py
import http.client
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import platforms
from modules.files import paths
from modules.web.server import Web
from tests import winsafe


def touch(*parts):
    path = os.path.join(*parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("x\n")
    return path


class Resolve(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="links-"))
        self.a, self.b = os.path.join(self.dir, "a"), os.path.join(self.dir, "b")
        touch(self.a, "docs", "plan.md")
        touch(self.a, "src", "api", "pack.ts")
        touch(self.b, "lib", "only-here.ts")
        touch(self.b, "docs", "plan.md")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_from_the_session_folder(self):
        self.assertEqual(paths.resolve("docs/plan.md", self.a), os.path.join(self.a, "docs", "plan.md"))
        self.assertEqual(paths.resolve("pack.ts", self.a), os.path.join(self.a, "src", "api", "pack.ts"))

    def test_a_file_the_session_read_only_while_it_is_there(self):
        # 164 links pointed at a file once read in a deleted worktree, yet relative to the session folder it exists (analysis 2026-10-11)
        gone = os.path.join(self.dir, "wt-old", "docs", "plan.md")
        self.assertEqual(paths.resolve("docs/plan.md", self.a, hint=gone), os.path.join(self.a, "docs", "plan.md"))
        other = touch(self.dir, "wt-new", "docs", "plan.md")
        self.assertEqual(paths.resolve("docs/plan.md", self.a, hint=other), other)

    def test_a_file_of_another_project_only_when_it_is_the_only_one(self):
        self.assertEqual(paths.resolve("lib/only-here.ts", self.a, projects=[self.a, self.b]),
                         os.path.join(self.b, "lib", "only-here.ts"))
        self.assertIsNone(paths.resolve("lib/only-here.ts", self.a))
        touch(self.dir, "c", "lib", "only-here.ts")
        self.assertIsNone(paths.resolve("lib/only-here.ts", self.a,
                                        projects=[self.a, self.b, os.path.join(self.dir, "c")]))   # two — we do not guess

    def test_nothing_for_what_is_not_there(self):
        self.assertIsNone(paths.resolve("/tmp/no-such-file-here.png", self.a))
        self.assertIsNone(paths.resolve("icons8/icons8-icon", self.a, projects=[self.a, self.b]))
        self.assertIsNone(paths.resolve("claims.roles", self.a))
        self.assertIsNone(paths.resolve("docs/plan.md", None))

    def test_domains_are_web_addresses(self):
        self.assertEqual(paths.web_address("hello.com"), "https://hello.com")
        self.assertEqual(paths.web_address("example.de/icons/set/x--style-color"),
                         "https://example.de/icons/set/x--style-color")
        self.assertEqual(paths.web_address("gitlab.example.com/team/repo"), "https://gitlab.example.com/team/repo")
        self.assertEqual(paths.web_address("example8.de"), "https://example8.de")
        self.assertEqual(paths.web_address("www.example.ca"), "https://www.example.ca")
        for not_web in ("README.md", "hub.json", "v2.60", "os.path", "claims.roles", "run.sh", "main.py",
                        "/icons/set/x", "team/repo", "a.ts", "notes.txt", "translations.de", "session.info", "os.link",
                        "oauthClients.info"):
            self.assertIsNone(paths.web_address(not_web), not_web)


class Api(unittest.TestCase):
    def setUp(self):
        self.state = os.path.realpath(tempfile.mkdtemp(prefix="hubweb-"))
        self.proj = os.path.join(self.state, "work", "proj")
        self.plan = touch(self.proj, "docs", "plan.md")
        subprocess.run(["git", "init", "-q", self.proj], check=True)
        self.outside = touch(self.state, "elsewhere", "notes.md")
        self.web = Web(self.state)
        self.web.config = lambda: {"projects": {"proj": {"path": self.proj}}}
        self.server = self.web.serve(port=0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.web.stop.set()
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.state, ignore_errors=True)

    def post(self, body, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", "/api/paths", json.dumps(body), {"Host": f"127.0.0.1:{self.port}", "X-Hub": "1",
                                                          "Content-Type": "application/json", **(headers or {})})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, json.loads(data)

    def test_only_what_opens_becomes_a_link(self):
        code, out = self.post({"items": [
            {"path": "docs/plan.md", "cwd": self.proj},
            {"path": "plan.md", "cwd": self.proj, "hint": os.path.join(self.state, "gone", "docs", "plan.md")},
            {"path": "/tmp/no-such-file-here.png"},
            {"path": "hello.com"},
            {"path": self.outside},
            {"path": "docs/plan.md"},   # no session folder — nothing to search from
        ]})
        self.assertEqual(code, 200)
        got = out["items"]
        self.assertEqual(got[0], {"open": "#/proj/docs/plan.md"})
        self.assertEqual(got[1], {"open": "#/proj/docs/plan.md"})
        self.assertEqual(got[2], {})
        self.assertEqual(got[3], {"web": "https://hello.com"})
        drive, rest = os.path.splitdrive(self.outside)
        if os.path.normcase(drive) == os.path.normcase(os.path.splitdrive(os.path.abspath(os.sep))[0]):
            # from the machine itself — the whole disk (Windows: the «Mac» root is the drive of the hub's current folder; the tests' temp may be on another)
            self.assertEqual(got[4], {"open": "#/Mac" + rest.replace(os.sep, "/")})
        self.assertEqual(got[5], {})

    def test_only_from_the_page(self):
        code, _ = self.post({"items": []}, headers={"X-Hub": ""})
        self.assertEqual(code, 403)
        code, out = self.post({"items": [{"path": "x.md"}] * 600})
        self.assertEqual((code, len(out["items"])), (200, 500))   # no more than 500 at a time


class Launch(unittest.TestCase):
    """files.open_md_in_app (off by default): a click on a markdown file link on this computer opens the file in the
    computer's own app for it. Only this computer, only a file "Files" would open for it, only markdown, no shell."""

    def setUp(self):
        self.state = os.path.realpath(tempfile.mkdtemp(prefix="hubweb-"))
        self.proj = os.path.join(self.state, "work", "proj")
        self.plan = touch(self.proj, "docs", "plan.md")
        self.odd = touch(self.proj, "My notes ! 1", "отчёт по задаче.md")
        self.script = touch(self.proj, "docs", "run.cmd")
        subprocess.run(["git", "init", "-q", self.proj], check=True)
        self.hidden = touch(self.proj, ".git", "notes.md")
        self.cfg = {"projects": {"proj": {"path": self.proj}}, "files": {"open_md_in_app": True}}
        self.web = Web(self.state)
        self.web.config = lambda: self.cfg
        self.server = self.web.serve(port=0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.opened = []
        for name, value in (("open_file", self.opened.append), ("file_manager", lambda *a, **k: "explorer")):
            p = mock.patch.object(platforms.current, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.web.stop.set()
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.state, ignore_errors=True)

    def post(self, body, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", "/api/launch", json.dumps(body), {"Host": host or f"127.0.0.1:{self.port}", "X-Hub": "1",
                                                           "Content-Type": "application/json"})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status

    def test_a_markdown_file_opens_in_its_app(self):
        self.assertEqual(self.post({"root": "proj", "path": "docs/plan.md"}), 200)   # a link "Files" resolved (#/proj/…)
        self.assertEqual(self.post({"path": self.odd}), 200)                         # an /open link by the full path
        self.assertEqual(self.post({"path": "docs/plan.md", "cwd": self.proj}), 200)  # …and by a path from the session folder
        self.assertEqual(self.opened, [self.plan, self.odd, self.plan])

    def test_off_by_default(self):
        del self.cfg["files"]
        self.assertEqual(self.post({"root": "proj", "path": "docs/plan.md"}), 403)
        self.assertEqual(self.opened, [])
        self.assertNotIn("files.open_md_in_app", self.web.with_clock({})["features"])
        self.cfg["files"] = {"open_md_in_app": True}
        self.assertIn("files.open_md_in_app", self.web.with_clock({})["features"])   # the page intercepts the click

    def test_only_markdown(self):
        self.assertEqual(self.post({"root": "proj", "path": "docs/run.cmd"}), 403)
        self.assertEqual(self.post({"path": self.script}), 403)
        link = os.path.join(self.proj, "docs", "looks.md")   # a .md name that leads to a program: by where it leads
        if winsafe.try_symlink(self.script, link):
            self.assertNotEqual(self.post({"root": "proj", "path": "docs/looks.md"}), 200)
        self.assertEqual(self.opened, [])

    def test_only_what_files_would_open(self):
        for body in ({"root": "proj", "path": "../../elsewhere.md"}, {"root": "proj", "path": ".git/notes.md"},
                     {"path": self.hidden}, {"root": "nope", "path": "plan.md"}, {"path": "docs/plan.md"}, {}):
            self.assertEqual(self.post(body), 404, body)
        self.assertEqual(self.opened, [])

    def test_only_from_this_computer(self):
        from modules.files.server import Files
        files = Files(config=lambda: self.cfg, state_dir=self.state)
        self.assertEqual(files.launch_file({"root": "proj", "path": "docs/plan.md"}, local=False)[0], 403)
        self.assertNotEqual(self.post({"root": "proj", "path": "docs/plan.md"}, host="100.1.2.3:8787"), 200)
        self.assertEqual(self.opened, [])

    def test_no_screen_or_no_app(self):
        with mock.patch.object(platforms.current, "file_manager", lambda *a, **k: None):
            self.assertEqual(self.post({"root": "proj", "path": "docs/plan.md"}), 409)   # a hub on a server

        def fails(path):
            raise OSError(1155, "No application is associated with the specified file")
        with mock.patch.object(platforms.current, "open_file", fails):
            self.assertEqual(self.post({"root": "proj", "path": "docs/plan.md"}), 409)



class OpenFileTest(unittest.TestCase):
    """Outside Launch: there platforms.current.open_file (on Windows — windows.open_file itself) is mocked."""

    def test_open_file_per_os(self):
        from platforms import posix, windows
        with mock.patch("subprocess.Popen") as popen:
            posix.open_file("/p/a b.md", "darwin")
            posix.open_file("/p/a b.md", "linux")
        self.assertEqual([c.args[0] for c in popen.call_args_list], [["open", "/p/a b.md"], ["xdg-open", "/p/a b.md"]])
        self.assertTrue(all(not c.kwargs.get("shell") for c in popen.call_args_list))
        with mock.patch("os.startfile", create=True) as start:
            windows.open_file(r"C:\p\a b.md")
        start.assert_called_once_with(r"C:\p\a b.md")


if __name__ == "__main__":
    unittest.main()
