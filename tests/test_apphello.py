"""The desktop app's contract with the hub (spec of the Mac app, §2.2, §8): who is on the port, and proof on every answer.

Before: the page and "Files" answered on 127.0.0.1 with nothing that tells this hub from any process that took the port
(another account of the same Mac, while the hub was down). Now:
- GET /api/app/hello?nonce=<64 hex> — this machine only, before the page's password: the hub's name, version, language,
  its "Files" address and proof = HMAC-SHA256(<state>/page-local token, nonce);
- every answer of the page and "Files" to a request with X-Hub-Nonce: <32 hex> carries X-Hub-Proof, refusals and
  redirects too; without the header the answers are as before;
- `hub open` opens the app's window of this hub when the app is there (<state>/desktop.json) and it acknowledges within
  10 s; otherwise the browser, as before."""
import tests  # noqa: F401 — keep the machine's settings out (~/.config/hub-core), see tests/__init__.py
import hashlib
import hmac
import http.client
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import threading
import contextlib
import unittest
from unittest import mock

from core import desktop, instance, pagepass
from modules.files.server import Files
from modules.web.server import Web
from platforms import current

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB = os.path.join(ROOT, "bin", "hub")
NONCE = "0123456789abcdef" * 4      # hello: 32 bytes as 64 hex
REQ = "fedcba9876543210" * 2        # X-Hub-Nonce: 16 bytes as 32 hex


def mac(token, nonce, port):
    """What the app computes: the key is the token's ASCII, the message "<nonce>:<the port it asked>"."""
    return hmac.new(token.encode(), f"{nonce}:{port}".encode(), hashlib.sha256).hexdigest()


# s: a guard against a server that never answers, not a measure of its speed — these tests check the headers of an
# answer. A Windows stand under the whole suite (4 processes) let an answer of 0.3 s at rest run past 5 s
HANG = 30


def ask(port, method, path, headers, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=HANG)
    c.request(method, path, body if isinstance(body, (str, bytes)) or body is None else json.dumps(body), headers)
    r = c.getresponse()
    out = r.read()
    c.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, out


class Folder(unittest.TestCase):
    def setUp(self):
        self.cfg = tempfile.mkdtemp(prefix="apphello-cfg-")
        self.addCleanup(current.rmtree, self.cfg)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG_DIR": self.cfg})
        env.start()
        self.addCleanup(env.stop)
        fast = mock.patch.object(pagepass, "ROUNDS", 1000)
        fast.start()
        self.addCleanup(fast.stop)


class Proof(Folder):
    def test_proof_is_the_hmac_of_the_token_of_this_start(self):
        state = tempfile.mkdtemp(prefix="apphello-state-")
        self.addCleanup(current.rmtree, state)
        self.assertEqual(pagepass.proof(state, REQ, 8787), "")   # the page has not started: no token, no proof
        token = pagepass.new_local(state)
        self.assertEqual(pagepass.proof(state, REQ, 8787), mac(token, REQ, 8787))
        self.assertEqual(pagepass.proof(state, NONCE, 8787), mac(token, NONCE, 8787))
        # the page and "Files" share the token: the port keeps one's proof from passing for the other's
        self.assertNotEqual(pagepass.proof(state, REQ, 8787), pagepass.proof(state, REQ, 8788))
        pagepass.new_local(state)   # a new start of the page: another token, another proof
        self.assertNotEqual(pagepass.proof(state, REQ, 8787), mac(token, REQ, 8787))

    def test_the_nonce_forms(self):
        self.assertTrue(pagepass.hello_nonce(NONCE))
        self.assertTrue(pagepass.request_nonce(REQ))
        for bad in ("", NONCE[:-1], NONCE + "0", NONCE.upper(), "g" * 64, " " + NONCE[1:], None, 5):
            self.assertFalse(pagepass.hello_nonce(bad), bad)
        for bad in ("", REQ[:-1], REQ + "0", REQ.upper(), "z" * 32, NONCE, REQ + "\n", None):
            self.assertFalse(pagepass.request_nonce(bad), bad)


class PageServer(Folder):
    def setUp(self):
        super().setUp()
        self.state = tempfile.mkdtemp(prefix="apphello-web-")
        self.addCleanup(current.rmtree, self.state)
        self.web = Web(self.state)
        self.web.decide_wait = 0
        self.server = self.web.serve(port=0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.web.stop.set)
        self.token = pagepass.local_token(self.state)

    def req(self, method, path, extra=None, body=None, host=None):
        h = {"Host": host or f"localhost:{self.port}", "X-Hub": "1", "Content-Type": "application/json", **(extra or {})}
        return ask(self.port, method, path, h, body)

    def hello(self, nonce=NONCE, **kw):
        return self.req("GET", f"/api/app/hello?nonce={nonce}", **kw)

    def test_hello_names_the_hub_with_proof(self):
        self.assertTrue(self.token)   # the page's start wrote it
        code, head, body = self.hello()
        self.assertEqual(code, 200)
        got = json.loads(body)
        self.assertEqual(got["v"], 1)
        self.assertEqual(got["hub"], "main")
        self.assertEqual(got["proof"], mac(self.token, NONCE, self.port))
        self.assertEqual(got["files"], f"http://127.0.0.1:{instance.port('files', self.state)}")
        self.assertIsInstance(got["name"], str)
        self.assertTrue(got["name"])
        self.assertIsInstance(got["lang"], str)
        self.assertIn("version", got)
        self.assertEqual(head["cache-control"], "no-store")
        self.assertEqual(self.hello(host=f"127.0.0.1:{self.port}")[0], 200)

    def test_hello_names_the_codes_own_floor_of_the_app_and_nothing_of_its_releases(self):
        # the app learns of its releases from GitHub (desktop/src/update.mjs); a record a build of the app's branch left
        # behind (layers/desktop-release.json, the delivery server's floor) is not read
        os.makedirs(os.path.join(self.state, "layers"), exist_ok=True)
        with open(os.path.join(self.state, "layers", "desktop-release.json"), "w") as f:
            json.dump({"version": "1.3.0", "desktop_min": "1.1.0", "desktop_ok": "1.2.1"}, f)
        got = json.loads(self.hello()[2])
        self.assertEqual({k: v for k, v in got.items() if k.startswith("desktop")}, {"desktop_min": None})
        with mock.patch.object(desktop, "APP_MIN", "0.2.0"):   # a layer that needs something new of the app (0.x: alpha)
            self.assertEqual(json.loads(self.hello()[2])["desktop_min"], "0.2.0")
        self.assertTrue(desktop.VERSION.fullmatch("0.1.0"))
        self.assertTrue(desktop.APP_MIN is None or desktop.VERSION.fullmatch(desktop.APP_MIN))

    def test_hello_takes_the_hubs_own_title_and_files_port(self):
        self.web.config = lambda: {"title": "Μάπες"}
        with mock.patch.dict(os.environ, {"HUB_FILES_PORT": "18799"}):
            got = json.loads(self.hello()[2])
        self.assertEqual(got["name"], "Μάπες")
        self.assertEqual(got["files"], "http://127.0.0.1:18799")

    def test_hello_refuses_a_wrong_nonce(self):
        for bad in ("", NONCE[:-1], NONCE + "0", NONCE.upper(), "g" * 64, REQ):
            self.assertEqual(self.hello(bad)[0], 400, bad)
        self.assertEqual(self.req("GET", "/api/app/hello")[0], 400)
        self.assertEqual(self.req("GET", f"/api/app/hello?nonce={NONCE}&nonce={REQ}")[0], 400)

    def test_hello_is_for_this_machine_only(self):
        self.assertEqual(self.hello(extra={"X-Forwarded-For": "203.0.113.7"})[0], 403)   # passed on by a proxy
        self.assertEqual(self.hello(host="maps.example.test")[0], 403)   # a foreign name: DNS rebinding
        self.assertEqual(self.hello(extra={"Sec-Fetch-Site": "cross-site", "Origin": "https://example.test"})[0], 403)

    def test_hello_comes_before_the_password_and_tells_nothing_else(self):
        pagepass.set_password("correct horse battery")
        self.assertEqual(self.req("GET", "/api/snapshot")[0], 401)
        code, _, body = self.hello()
        self.assertEqual(code, 200)
        self.assertEqual(set(json.loads(body)), {"v", "hub", "name", "version", "lang", "files", "desktop_min",
                                                  "proof"})

    def test_no_token_no_hello(self):
        os.remove(os.path.join(self.state, pagepass.LOCAL))
        code, head, body = self.hello()
        self.assertEqual(code, 503)
        # the app tells "the hub is starting" from "its server is out of threads" by this code (desktop/src/proof.mjs)
        self.assertEqual(json.loads(body)["code"], "starting")

    def test_every_answer_carries_the_proof(self):
        want = mac(self.token, REQ, self.port)
        nonce = {"X-Hub-Nonce": REQ}
        for path in ("/", "/static/js/main.js", "/api/snapshot", "/api/no-such", "/static/no-such.js", "/signin",
                     "/favicon.svg", f"/api/app/hello?nonce={NONCE}", "/api/app/hello?nonce=x"):
            code, head, _ = self.req("GET", path, nonce)
            self.assertEqual(head.get("x-hub-proof"), want, f"{path} {code}")
        code, head, _ = self.req("POST", "/api/paths", nonce, {"items": []})
        self.assertEqual((code, head.get("x-hub-proof")), (200, want))
        code, head, _ = self.req("GET", "/api/snapshot", {**nonce, "Sec-Fetch-Site": "cross-site"})
        self.assertEqual((code, head.get("x-hub-proof")), (403, want))   # a refusal too
        pagepass.set_password("correct horse battery")
        for path in ("/", "/api/snapshot", "/static/js/main.js"):
            code, head, _ = self.req("GET", path, nonce)
            self.assertEqual(head.get("x-hub-proof"), want, f"{path} {code}")

    def test_the_stream_carries_the_proof(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=HANG)
        self.addCleanup(c.close)
        c.request("GET", "/api/stream", headers={"Host": f"localhost:{self.port}", "X-Hub-Nonce": REQ})
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("X-Hub-Proof"), mac(self.token, REQ, self.port))

    def test_the_proof_names_the_port_that_answers_not_the_asked_host(self):
        # a process on another port that passes the app's request on with Host of this port gets this port's proof,
        # which is not what the app expects from the port it asked
        code, head, _ = self.req("GET", "/api/snapshot", {"X-Hub-Nonce": REQ}, host="localhost:8787")
        self.assertEqual(head.get("x-hub-proof"), mac(self.token, REQ, self.port))
        if self.port != 8787:
            self.assertNotEqual(head.get("x-hub-proof"), mac(self.token, REQ, 8787))
        got = json.loads(self.hello(host="localhost:8787")[2])
        self.assertEqual(got["proof"], mac(self.token, NONCE, self.port))

    def test_without_a_nonce_the_answers_are_as_before(self):
        for extra in ({}, {"X-Hub-Nonce": REQ.upper()}, {"X-Hub-Nonce": REQ[:-1]}, {"X-Hub-Nonce": NONCE}):
            code, head, _ = self.req("GET", "/api/snapshot", extra)
            self.assertEqual(code, 200)
            self.assertNotIn("x-hub-proof", head, extra)


class FilesServer(Folder):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp(prefix="apphello-files-")
        self.addCleanup(current.rmtree, self.dir)
        self.files = Files(config=lambda: {"projects": {}}, state_dir=self.dir)
        self.server = self.files.serve(port=0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def req(self, method, path, extra=None, body=None):
        h = {"Host": f"127.0.0.1:{self.port}", "X-Hub": "1", "Content-Type": "application/json", **(extra or {})}
        return ask(self.port, method, path, h, body)

    def test_files_prove_with_the_token_of_their_hub(self):
        nonce = {"X-Hub-Nonce": REQ}
        self.assertNotIn("x-hub-proof", self.req("GET", "/api/roots", nonce)[1])   # its page has not started
        token = pagepass.new_local(self.dir)
        want = mac(token, REQ, self.port)   # its own port: not a proof the page's port would give
        for path in ("/", "/api/roots", "/api/no-such", "/open?path=%2Fnowhere"):
            code, head, _ = self.req("GET", path, nonce)
            self.assertEqual(head.get("x-hub-proof"), want, f"{path} {code}")
        code, head, _ = self.req("GET", "/api/roots", {**nonce, "X-Forwarded-For": "203.0.113.7"})
        self.assertEqual((code, head.get("x-hub-proof")), (403, want))
        pagepass.set_password("correct horse battery")
        code, head, _ = self.req("GET", "/api/roots", nonce)
        self.assertEqual((code, head.get("x-hub-proof")), (401, want))
        self.assertNotIn("x-hub-proof", self.req("GET", "/api/roots")[1])   # no nonce: as before


class NoAppReleases(Folder):
    """The delivery server is the line's only (06.12): the app's releases are GitHub's, the app asks there itself. A
    hub keeps nothing of them — not from a releases.json that still names a "desktop" — and "About the hub" names none."""

    def setUp(self):
        super().setUp()
        self.state = tempfile.mkdtemp(prefix="apphello-state-")
        self.addCleanup(current.rmtree, self.state)

    def test_the_update_pass_keeps_nothing_of_the_apps_releases(self):
        from modules.update import layer
        up = layer.LayerUpdater.__new__(layer.LayerUpdater)
        up.state_dir = self.state
        os.makedirs(os.path.join(self.state, "layers"))
        doc = {"channels": {}, "desktop": {"version": "1.3.0", "desktop_min": "1.0.0", "desktop_ok": "1.2.0"}}
        up.small = lambda url, private=None: (200, json.dumps(doc).encode())
        self.assertEqual(up._releases({"url": "https://deliver.example.test", "key": "a-build-key-0123456789"}), doc)
        self.assertEqual(os.listdir(os.path.join(self.state, "layers")), [])

    def test_the_core_has_no_word_on_the_apps_versions(self):
        for name in ("release", "installed_version", "broken", "RELEASE"):
            self.assertFalse(hasattr(desktop, name), name)
        self.assertFalse(hasattr(Web, "desktop_broken"))


class OpenTheApp(unittest.TestCase):
    """core/desktop.open_app: the app's window by icons8-hub://open, acknowledged by the app in <state>/desktop-open.ack."""
    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="apphello-open-")
        self.addCleanup(current.rmtree, self.state)
        self.app = os.path.join(self.state, "Applications", "Hub.app")
        os.makedirs(self.app)
        self.calls = []

    def link(self, data):
        with open(os.path.join(self.state, desktop.LINK), "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))

    def runner(self, ack=True, code=0, nonce=None):
        def run(cmd, **kw):
            self.calls.append(cmd)
            url = cmd[-1]
            if ack:
                with open(os.path.join(self.state, desktop.ACK), "w") as f:
                    f.write((nonce or url.rsplit("ack=", 1)[1]) + "\n")
            return subprocess.CompletedProcess(cmd, code, "", "")
        return run

    def opened(self, run=None, name=None, os_name="mac", wait=10):
        return desktop.open_app(self.state, name, run=run or self.runner(), os_name=os_name, wait=wait, step=0.01)

    def test_no_app_no_open(self):
        self.assertIsNone(self.opened())   # no desktop.json
        self.assertEqual(self.calls, [])
        for bad in ("{", "[]", {"path": 5}, {"bundle_id": "com.example.hub"}, {"path": "Hub.app"},
                    {"path": os.path.join(self.state, "nowhere", "Hub.app")}, {"path": self.state}):
            self.link(bad)
            self.assertIsNone(self.opened(), bad)
        self.assertEqual(self.calls, [])

    def test_only_on_a_mac(self):
        self.link({"bundle_id": "com.example.hub", "path": self.app})
        self.assertIsNone(self.opened(os_name="linux"))
        self.assertIsNone(self.opened(os_name="windows"))
        self.assertEqual(self.calls, [])

    def test_the_app_acknowledges_its_window(self):
        self.link({"bundle_id": "com.example.hub", "path": self.app})
        self.assertEqual(self.opened(), desktop.OPENED)
        (cmd,) = self.calls
        self.assertEqual(cmd[:3], ["open", "-a", self.app])
        url = cmd[3]
        self.assertRegex(url, r"^icons8-hub://open\?hub=main&ack=[0-9a-f]{32}$")
        self.assertEqual(self.opened(name="maps"), desktop.OPENED)
        self.assertRegex(self.calls[-1][3], r"^icons8-hub://open\?hub=maps&ack=[0-9a-f]{32}$")
        self.assertNotEqual(self.calls[0][3], self.calls[1][3])   # a new nonce each time

    def test_silence_or_a_stale_ack_is_the_browser(self):
        self.link({"bundle_id": "com.example.hub", "path": self.app})
        self.assertEqual(self.opened(self.runner(ack=False), wait=0.2), desktop.SILENT)
        self.assertEqual(self.opened(self.runner(nonce="0" * 32), wait=0.2), desktop.SILENT)   # someone else's ack
        self.assertEqual(self.opened(self.runner(ack=False, code=1), wait=0.2), desktop.FAILED)

        def broken(cmd, **kw):
            raise OSError("no open")
        self.assertEqual(self.opened(broken, wait=0.2), desktop.FAILED)

        def hangs(cmd, **kw):
            self.calls.append(kw.get("timeout"))
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
        self.assertEqual(self.opened(hangs, wait=0.2), desktop.SILENT)
        self.assertLessEqual(self.calls[-1], 0.2)   # one wait for the whole step, not `open`'s and then the ack's

    def test_an_old_ack_does_not_count(self):
        self.link({"bundle_id": "com.example.hub", "path": self.app})
        self.assertEqual(self.opened(), desktop.OPENED)
        with open(os.path.join(self.state, desktop.ACK)) as f:
            old = f.read().strip()
        self.assertEqual(self.opened(self.runner(nonce=old), wait=0.2), desktop.SILENT)


class Release(unittest.TestCase):
    """The release both hellos name — the desktop app's and the phone's — is read one way (modules/web/apphello.py)."""

    def test_a_hub_of_a_layer_names_its_release_to_the_phone_too(self):
        from core import appwatch
        from modules.connect import web as connectweb
        from modules.web import apphello
        state = tempfile.mkdtemp(prefix="apphello-release-")
        self.addCleanup(current.rmtree, state)
        apphello._release.pop(state, None)
        # a layer has no git tags: its manifest says the release (the phone's hello said null here before)
        with mock.patch.object(appwatch, "layer", return_value=True), \
                mock.patch.object(appwatch, "manifest", return_value={"version": "v1.13.0"}):
            self.assertEqual(connectweb.release(state), "1.13.0")
            self.assertEqual(apphello.release_now(state), "1.13.0")
        other = tempfile.mkdtemp(prefix="apphello-release-")   # kept per state folder, not one for the process
        self.addCleanup(current.rmtree, other)
        with mock.patch.object(appwatch, "layer", return_value=True), \
                mock.patch.object(appwatch, "manifest", return_value={"version": "1.14.0"}):
            self.assertEqual(apphello.release_now(other), "1.14.0")


class HubOpen(unittest.TestCase):
    """`hub open`: the app's window first, the browser when there is no app or it did not answer."""
    def load(self):
        loader = importlib.machinery.SourceFileLoader("hub_cli", HUB)
        hub = importlib.util.module_from_spec(importlib.util.spec_from_loader("hub_cli", loader))
        loader.exec_module(hub)
        hub.STATE, hub.ME, hub.OUTSIDER = tempfile.mkdtemp(prefix="apphello-cli-"), None, None
        self.addCleanup(current.rmtree, hub.STATE)
        return hub

    def run_open(self, app, printing=False):
        hub = self.load()
        browser, out, err = [], io.StringIO(), io.StringIO()
        with mock.patch.object(hub.platforms.current, "service_unit", return_value=None), \
                mock.patch.object(hub, "page_answers", return_value=True), \
                mock.patch.object(hub.platforms.current, "has_browser", return_value=True), \
                mock.patch.object(desktop, "open_app", return_value=app) as opened, \
                mock.patch("webbrowser.open", side_effect=lambda url: browser.append(url) or True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            hub.service_cmd("open", printing=printing)
        return opened, browser, err.getvalue()

    def test_the_app_opens_the_window(self):
        opened, browser, err = self.run_open(desktop.OPENED)
        opened.assert_called_once()
        self.assertEqual((browser, err), ([], ""))

    def test_no_app_is_the_browser(self):
        opened, browser, err = self.run_open(None)
        opened.assert_called_once()
        self.assertEqual((len(browser), err), (1, ""))   # no app: the browser as before, nothing to say

    def test_an_app_that_did_not_come_is_said_then_the_browser(self):
        for got in (desktop.SILENT, desktop.FAILED):
            opened, browser, err = self.run_open(got)
            self.assertEqual(len(browser), 1, got)
            self.assertIn("Hub", err)
        self.assertNotEqual(self.run_open(desktop.SILENT)[2], self.run_open(desktop.FAILED)[2])

    def test_print_does_not_open_the_app(self):
        opened, browser, _ = self.run_open(desktop.OPENED, printing=True)
        opened.assert_not_called()
        self.assertEqual(browser, [])


if __name__ == "__main__":
    unittest.main()
