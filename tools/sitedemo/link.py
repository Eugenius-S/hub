"""The two hubs of the site demo linked as people link theirs: a relay of this tree on a free local port (relay/server.py,
its database in the pass's folder), the first hub joins it with the operator's invitation, makes a link, the second
pastes it; both owners then confirm the pair code ("Codes match"). Everything through the page server's own requests
(modules/web/busweb.py), as the page itself asks.

The bus needs the cryptography library (>= 47): HUB_TEST_PYLIB, else the tree's .pylib, else the one the machine's hub
installed (<its state>/pylib, only read)."""
import http.client
import json
import os
import socket
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SERVER = os.path.join(ROOT, "relay", "server.py")


def pylib():
    """A folder with cryptography (>= 47) for the stands, or "" when none is found. Never the network: a stand without
    it would install it (the bus's own setup step), so the build refuses instead (require). Looked for where it is
    kept, whatever the environment says about the home and the state (a test run replaces both): HUB_TEST_PYLIB, the
    .pylib of this tree or of its main checkout, the one the machine's hub installed (<its state>/pylib)."""
    import subprocess
    found = [os.environ.get("HUB_TEST_PYLIB"), os.path.join(ROOT, ".pylib")]
    try:
        common = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=ROOT, capture_output=True, text=True,
                                timeout=20).stdout.strip()
        if common:
            found.append(os.path.join(os.path.dirname(os.path.abspath(os.path.join(ROOT, common))), ".pylib"))
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        import pwd
        found.append(os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".hub-core", "pylib"))
    except (ImportError, KeyError, AttributeError):   # no pwd (Windows): the home the environment names
        found.append(os.path.join(os.path.expanduser("~"), ".hub-core", "pylib"))
    return next((p for p in found if p and os.path.isfile(os.path.join(p, "cryptography", "__init__.py"))), "")


def require():
    """The library folder, or a stop with what to do."""
    got = pylib()
    if not got:
        raise SystemExit("the site demo's hubs need the cryptography library (>= 47) for their bus and nothing may be "
                         "downloaded: put it into .pylib of the tree or name its folder in HUB_TEST_PYLIB")
    return got


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Relay:
    """relay/server.py serve on a free port, its database in `folder`."""

    def __init__(self, folder):
        port = free_port()
        self.url = f"http://127.0.0.1:{port}"
        # a hub's pace on this relay as on the load stand: a stand polls it at every step (a few times a second, no long
        # poll), and a long scene spent the 120 a minute of a hub — 429 for the rest of the pass
        self.env = {**os.environ, "HUB_RELAY_DB": os.path.join(folder, "relay.sqlite3"), "HUB_RELAY_PORT": str(port),
                    "HUB_RELAY_HOST": "127.0.0.1", "HUB_RELAY_URL": self.url, "PYTHONPATH": pylib(),
                    "HUB_RELAY_HUB_MINUTE": "100000", "HUB_RELAY_HUB_BURST": "100000"}
        self.proc = subprocess.Popen([sys.executable, SERVER, "serve"], env=self.env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT)
        line = self.proc.stdout.readline().decode()
        if "listening" not in line:
            self.stop()
            raise SystemExit(f"the relay did not start: {line[:300]}")

    def invite(self):
        r = subprocess.run([sys.executable, SERVER, "invite"], env=self.env, capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise SystemExit(f"the relay gave no invitation: {r.stderr[:300]}")
        return r.stdout.strip()

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(10)
        self.proc.stdout.close()


def ask(port, path, body):
    """A request of the page to its server (the X-Hub header of the page's own POSTs)."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    c.request("POST", path, json.dumps(body), {"Host": f"127.0.0.1:{port}", "Content-Type": "application/json",
                                               "X-Hub": "1"})
    r = c.getresponse()
    got = r.read()
    c.close()
    return r.status, json.loads(got or b"{}")


def job(port, seconds=180):
    """The page's bus job (join, link) once it ended: its "done" and, for a link, its "value" (the link's text)."""
    end = time.time() + seconds
    while time.time() < end:
        got = ask(port, "/api/bus/job", {})[1].get("job") or {}
        if got.get("done"):
            return got
        time.sleep(0.5)
    raise SystemExit("a bus job of a stand did not end")


def until(fn, seconds=180):
    end = time.time() + seconds
    while time.time() < end:
        got = fn()
        if got:
            return got
        time.sleep(0.5)
    raise SystemExit("the hubs did not get each other's word through the relay")


def contact(port):
    contacts = ask(port, "/api/bus/act", {"op": "view"})[1].get("contacts") or []
    return contacts[0] if contacts and contacts[0].get("code") else None


def link(a_port, b_port, relay):
    """Hub A on the relay, A's link pasted into B, both confirm the code. -> (A's name of B, B's name of A)."""
    ask(a_port, "/api/bus/start", {"what": "join", "text": relay.invite()})
    if job(a_port)["done"].get("code") != "ok":
        raise SystemExit("the first hub did not join the relay")
    ask(a_port, "/api/bus/start", {"what": "link", "consent": True})
    made = job(a_port)
    if made["done"].get("code") != "ok":
        raise SystemExit(f"no link was made: {made['done']}")
    ask(b_port, "/api/bus/start", {"what": "join", "text": "take it: " + made["value"]})
    if job(b_port)["done"].get("state") != "linked":
        raise SystemExit("the second hub did not take the link")
    ca, cb = until(lambda: contact(a_port)), until(lambda: contact(b_port))
    for port, c in ((a_port, ca), (b_port, cb)):
        ask(port, "/api/bus/act", {"op": "verify", "name": c["name"], "code": c["code"]})
    return ca["name"], cb["name"]
