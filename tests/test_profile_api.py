"""GET /api/profile?agent=<name>: an agent's own CLAUDE.md, item by item as the core counts them (core/profcap.py), read
only — for a page plugin that shows the profile. Nothing written, nothing in the journal."""
import tests  # noqa: F401 — do not see the machine's settings
import hashlib
import http.client
import json
import os
import tempfile
import threading
import unittest

from core import journal, profcap

OWNER = {"channel": "cli", "owner": True}
PROFILE = ("# Agent maps: the map service\n\nThe core's preamble, not an item of the profile.\n\n"
           "## Knowledge\n"
           "- \U0001F4CC Tiles come from the cache first (owner 03.11).\n"
           "- Zoom levels above 18 are refused.\n\n"
           "## Lessons\n"
           "<!-- local -->\n"
           "- A plain lesson\n  with a second line.\n")


def files(folder):
    """{name: (bytes, mtime_ns)} of a folder: what a read-only call must leave as it was."""
    out = {}
    for name in sorted(os.listdir(folder)):
        p = os.path.join(folder, name)
        with open(p, "rb") as f:
            out[name] = (f.read(), os.stat(p).st_mtime_ns)
    return out


class ProfileApi(unittest.TestCase):
    def setUp(self):
        from modules.web.server import Web
        self.state = tempfile.mkdtemp(prefix="profileapi-")
        self.jpath = os.path.join(self.state, "journal.jsonl")
        j = journal.Journal(self.jpath)
        j.append("session.requested", "maps", {"cwd": "/m", "session_id": "s-maps", "role": "agent", **OWNER})
        j.append("session.requested", "plain", {"cwd": "/p", "session_id": "s-plain", **OWNER})
        self.folder = os.path.join(self.state, "agents", "s-maps")
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, profcap.AGENT), "w", encoding="utf-8", newline="") as f:
            f.write(PROFILE)
        its = [it for it in profcap.items(PROFILE) if not it["heading"]]
        self.pinned = next(it for it in its if profcap.PIN in it["text"])
        with open(os.path.join(self.folder, profcap.AGES), "w", encoding="utf-8") as f:
            json.dump({"first": {profcap.item_id(self.pinned["section"], self.pinned["text"]): 1762128000}}, f)
        self.web = Web(self.state)
        self.web.config = lambda: {"agents": {"profile_max_kb": 90, "profile_max_kb_for": {"maps": 40}}}
        self.server = self.web.serve(port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.web.tail.poll()

    def tearDown(self):
        self.web.stop.set()
        self.server.shutdown()
        self.server.server_close()

    def get(self, path):
        port = self.server.server_address[1]
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", path, headers={"Host": f"127.0.0.1:{port}", "X-Hub": "1"})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, json.loads(body or b"null")

    def test_the_items_as_the_core_counts_them(self):
        code, got = self.get("/api/profile?agent=maps")
        self.assertEqual(code, 200)
        self.assertEqual(got["agent"], "maps")
        self.assertEqual(got["cap"], 40)
        self.assertEqual(got["kb"], round(len(PROFILE.encode("utf-8")) / 1024, 1))
        pin_src = "- \U0001F4CC Tiles come from the cache first (owner 03.11)."
        two = "- A plain lesson\n  with a second line."
        self.assertEqual(got["items"], [
            {"h": hashlib.sha1(pin_src.encode("utf-8")).hexdigest(), "sec": "Knowledge", "pin": True, "src": pin_src,
             "ts": 1762128000},
            {"h": hashlib.sha1(b"- Zoom levels above 18 are refused.").hexdigest(), "sec": "Knowledge", "pin": False,
             "src": "- Zoom levels above 18 are refused.", "ts": None},
            {"h": hashlib.sha1(two.encode("utf-8")).hexdigest(), "sec": "Lessons", "pin": False, "src": two, "ts": None}])

    def test_no_such_agent_names_the_agent(self):
        # the agent key tells "no such agent" from an older hub, which answers an unknown GET with a bare 404 {"error"}
        for name in ("nope", "plain", ""):
            code, got = self.get(f"/api/profile?agent={name}")
            self.assertEqual(code, 404, name)
            self.assertEqual(got["agent"], name)
            self.assertTrue(got["error"])

    def test_no_cap_is_null_and_no_file_is_empty(self):
        self.web.config = lambda: {"agents": {"profile_max_kb": 0}}
        os.remove(os.path.join(self.folder, profcap.AGENT))
        code, got = self.get("/api/profile?agent=maps")
        self.assertEqual((code, got), (200, {"agent": "maps", "kb": 0, "cap": None, "items": []}))

    def test_reading_changes_nothing(self):
        before, journal_before = files(self.folder), os.path.getsize(self.jpath)
        for _ in range(2):
            self.assertEqual(self.get("/api/profile?agent=maps")[0], 200)
        self.assertEqual(files(self.folder), before)
        self.assertEqual(os.path.getsize(self.jpath), journal_before)

    def test_a_crlf_file_reads_the_same(self):
        with open(os.path.join(self.folder, profcap.AGENT), "w", encoding="utf-8", newline="") as f:
            f.write(PROFILE.replace("\n", "\r\n"))
        raw = PROFILE.replace("\n", "\r\n")
        its = [it for it in profcap.items(raw) if not it["heading"] and profcap.PIN in it["text"]]
        with open(os.path.join(self.folder, profcap.AGES), "w", encoding="utf-8") as f:
            json.dump({"first": {profcap.item_id(its[0]["section"], its[0]["text"]): 5}}, f)
        got = self.get("/api/profile?agent=maps")[1]
        self.assertEqual([i["src"] for i in got["items"]][2], "- A plain lesson\n  with a second line.")
        self.assertEqual([i["ts"] for i in got["items"]], [5, None, None])


if __name__ == "__main__":
    unittest.main()
