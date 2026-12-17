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
            out[name] = (f.read(), os.stat(p).st_mtime_ns)   # portable: compared with itself; a read leaves it as it was
    return out


class ProfileApi(unittest.TestCase):
    def setUp(self):
        from modules.web.server import Web
        self.state = tempfile.mkdtemp(prefix="profileapi-")
        self.jpath = os.path.join(self.state, "journal.jsonl")
        j = journal.Journal(self.jpath)
        j.append("session.requested", "maps", {"cwd": "/m", "session_id": "s-maps", "role": "agent", **OWNER})
        j.append("session.requested", "plain", {"cwd": "/p", "session_id": "s-plain", **OWNER})
        j.append("session.requested", "solo", {"cwd": "/s", "session_id": "s-solo", "role": "agent", **OWNER})
        self.folder = os.path.join(self.state, "agents", "s-maps")
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, profcap.AGENT), "w", encoding="utf-8", newline="") as f:
            f.write(PROFILE)
        its = [it for it in profcap.items(PROFILE) if not it["heading"]]
        self.pinned = next(it for it in its if profcap.PIN in it["text"])
        with open(os.path.join(self.folder, profcap.AGES), "w", encoding="utf-8") as f:
            json.dump({"first": {profcap.item_id(self.pinned["section"], self.pinned["text"]): 1762128000}}, f)
        self.make_package()
        for name, skills in (("maps", [{"name": "geo:tiles", "path": self.skill("geo-set", "tiles", "Tiles from the cache.")},
                                       {"name": "hub-base:hub", "path": self.skill("hub-base", "hub", "Talk to the hub.")},
                                       {"name": "batch", "source": "built-in"}]),
                             ("solo", [{"name": "own:note", "path": self.skill("own", "note", "A private note.")}])):
            j.append("session.kit", name, {"engine": "claude", "skills": skills, "plugin_errors": [], "mcp": []})
        self.web = Web(self.state)
        self.web.config = lambda: {"agents": {"profile_max_kb": 90, "profile_max_kb_for": {"maps": 40}}}
        self.server = self.web.serve(port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.web.tail.poll()

    def skill(self, plugin, name, description):
        """A SKILL.md under the test's own folder; its path."""
        d = os.path.join(self.state, "skills", plugin, name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8") as f:
            f.write(f"---\nname: {name}\ndescription: {description}\n---\n\nbody\n")
        return os.path.join(d, "SKILL.md")

    def make_package(self):
        """The specialist package of "maps" as the specialists plugin leaves it: <state>/specialists/state.json and
        packages/<package>/ (profile, plugins with skills, evals)."""
        root = os.path.join(self.state, "specialists")
        pkg = os.path.join(root, "packages", "geo")
        os.makedirs(os.path.join(pkg, "evals"))
        with open(os.path.join(root, "state.json"), "w", encoding="utf-8") as f:
            json.dump({"installed": {"maps": {
                "package": "geo", "version": "1.2.0", "session_id": "s-maps", "repo": "https://example.test/geo.git",
                "agent_file": os.path.join(self.state, "secret-place", "CLAUDE.md"), "tools": {"asked": []}}}}, f)
        with open(os.path.join(pkg, "CLAUDE.md"), "w", encoding="utf-8", newline="") as f:
            f.write("# Agent geo\n\n## Profile\nMaps expert.\n\n## Knowledge\n- Tiles come from the cache first.\n"
                    "- Zoom levels above 18 are refused.\n\n## Mine\n<!-- specialists:local -->\n- The owner's own line\n"
                    "<!-- /specialists:local -->\n")
        with open(os.path.join(pkg, "hub-plugin.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "geo", "kind": "specialist", "version": "1.2.0"}, f)
        for name, head in (("tiles", "description: Cache tiles.\n"),
                           ("zoom", "description: >\n  Limit the zoom.\n  Second line.\n")):
            d = os.path.join(pkg, "plugins", "geo", "skills", name)
            os.makedirs(d)
            with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8") as f:
                f.write("---\nname: %s\n%s---\n\nbody\n" % (name, head))
        with open(os.path.join(pkg, "evals", "cases.md"), "w", encoding="utf-8") as f:
            f.write("# Cases\n\n1. first\n2. second\n## 3. third\n\nnot a case\n")
        with open(os.path.join(pkg, "evals", "notes.md"), "w", encoding="utf-8") as f:
            f.write("free text, no numbered cases\n")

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

    def test_not_an_agent_and_not_out_of_the_folder(self):
        # an executor carries its raiser's profile, a removed agent is gone, and a profile in the state that names a
        # path is not followed out of agents/: the folder comes from the state, never from the request
        secret = os.path.join(self.state, "secret")
        os.makedirs(secret)
        with open(os.path.join(secret, profcap.AGENT), "w", encoding="utf-8") as f:
            f.write("## Hidden\n- not for the page\n")
        j = journal.Journal(self.jpath)
        j.append("session.requested", "exe", {"cwd": "/m", "session_id": "s-exe", "raised_by": "maps", **OWNER})
        for n, prof in (("up", "../secret"), ("dot", ".."), ("deep", "x/../../secret")):
            j.append("session.requested", n, {"cwd": "/m", "session_id": "s-" + n, "role": "agent", "profile": prof,
                                              **OWNER})
        j.append("session.requested", "gone", {"cwd": "/g", "session_id": "s-gone", "role": "agent", **OWNER})
        j.append("session.ended", "gone", {})   # only a sleeping one is removed
        j.append("session.remove_requested", "gone", {"channel": "cli", "owner": True})
        os.makedirs(os.path.join(self.state, "agents", "s-gone"))
        with open(os.path.join(self.state, "agents", "s-gone", profcap.AGENT), "w", encoding="utf-8") as f:
            f.write(PROFILE)
        self.web.tail.poll()
        for name in ("exe", "up", "dot", "deep", "gone"):
            code, got = self.get(f"/api/profile?agent={name}")
            self.assertEqual((code, got["agent"]), (404, name), name)
            self.assertNotIn("not for the page", json.dumps(got))

    def test_no_cap_is_null_and_no_file_is_empty(self):
        self.web.config = lambda: {"agents": {"profile_max_kb": 0}}
        os.remove(os.path.join(self.folder, profcap.AGENT))
        code, got = self.get("/api/profile?agent=maps")
        got.pop("base")   # the base comes from the package, not from the agent's file (the tests below)
        self.assertEqual((code, got), (200, {"agent": "maps", "kb": 0, "cap": None, "items": []}))

    def test_reading_changes_nothing(self):
        before, journal_before = files(self.folder), os.path.getsize(self.jpath)
        def tree():
            out = []
            for d, _, ns in os.walk(os.path.join(self.state, "specialists")):
                for n in ns:
                    with open(os.path.join(d, n), "rb") as f:
                        out.append((os.path.join(d, n), f.read()))
            return sorted(out)
        pkg_before = tree()
        for _ in range(2):
            self.assertEqual(self.get("/api/profile?agent=maps")[0], 200)
        self.assertEqual(files(self.folder), before)
        self.assertEqual(tree(), pkg_before)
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

    def test_the_base_of_an_agent_with_a_package(self):
        got = self.get("/api/profile?agent=maps")[1]["base"]
        self.assertEqual(got["package"], {"name": "geo", "version": "1.2.0"})
        # the package's own skills (plugin:skill, as the host names them) first, then the set's that the host loaded
        self.assertEqual(got["skills"], [
            {"name": "geo:tiles", "description": "Cache tiles."},
            {"name": "geo:zoom", "description": "Limit the zoom. Second line."},
            {"name": "hub-base:hub", "description": "Talk to the hub."}])
        # the package's profile without the agent's own block (specialists:local), an item as the core counts it
        self.assertEqual(got["principles"], ["Maps expert.", "- Tiles come from the cache first.",
                                             "- Zoom levels above 18 are refused."])
        self.assertEqual(got["evals"], [{"name": "cases", "cases": 3}, {"name": "notes", "cases": None}])

    def test_the_base_of_an_agent_without_a_package(self):
        got = self.get("/api/profile?agent=solo")[1]
        self.assertEqual(got["base"], {"package": None, "principles": [], "evals": [],
                                       "skills": [{"name": "own:note", "description": "A private note."}]})

    def test_the_base_has_no_machine_paths_and_no_record_fields(self):
        raw = json.dumps(self.get("/api/profile?agent=maps")[1], ensure_ascii=False)
        for leak in (self.state, "secret-place", "example.test", "agent_file", "session_id", "tools"):
            self.assertNotIn(leak, raw)

    def test_a_package_that_is_not_where_the_record_says_is_not_followed(self):
        for bad in ("../geo", "a/b", "..", ""):
            with open(os.path.join(self.state, "specialists", "state.json"), "w", encoding="utf-8") as f:
                json.dump({"installed": {"maps": {"package": bad, "version": "9", "session_id": "s-maps"}}}, f)
            got = self.get("/api/profile?agent=maps")[1]["base"]
            self.assertEqual((got["package"], got["principles"], got["evals"]), (None, [], []), bad)
            self.assertEqual([s["name"] for s in got["skills"]], ["geo:tiles", "hub-base:hub"], bad)   # the set only

    def test_a_link_out_of_the_package_is_not_followed(self):
        outside = os.path.join(self.state, "outside.md")
        with open(outside, "w", encoding="utf-8") as f:
            f.write("## Secret\n- not for the page\n1. a case\n")
        pkg = os.path.join(self.state, "specialists", "packages", "geo")
        for rel in ("CLAUDE.md", os.path.join("evals", "linked.md"),
                    os.path.join("plugins", "geo", "skills", "tiles", "SKILL.md")):
            os.remove(os.path.join(pkg, rel)) if os.path.exists(os.path.join(pkg, rel)) else None
            try:
                os.symlink(outside, os.path.join(pkg, rel))
            except (OSError, NotImplementedError):
                self.skipTest("no symbolic links here")
        raw = json.dumps(self.get("/api/profile?agent=maps")[1]["base"])
        self.assertNotIn("not for the page", raw)
        self.assertNotIn("linked", raw)
        self.assertNotIn("a case", raw)
        # the linked SKILL.md is not the package's skill; the set's "geo:tiles" (its own file) is still listed once
        self.assertEqual([s["name"] for s in json.loads(raw)["skills"]].count("geo:tiles"), 1)
        self.assertEqual(json.loads(raw)["skills"][0]["name"], "geo:zoom")

    def test_hostile_files_do_not_fail_the_answer(self):
        pkg = os.path.join(self.state, "specialists", "packages", "geo")
        with open(os.path.join(pkg, "evals", "deep.json"), "w", encoding="utf-8") as f:
            f.write("[" * 200000)
        with open(os.path.join(self.state, "specialists", "state.json"), "w", encoding="utf-8") as f:
            f.write("[" * 200000)
        self.assertEqual(self.get("/api/profile?agent=maps")[0], 200)
        with open(os.path.join(self.state, "specialists", "state.json"), "w", encoding="utf-8") as f:
            json.dump({"installed": {"maps": {"package": "geo", "version": {"agent_file": "/x/y"}, "session_id": "s-maps"}}}, f)
        os.remove(os.path.join(pkg, "evals", "deep.json"))
        # a kit path with a NUL byte
        self.web.tail.reader.state["sessions"]["maps"]["kit"]["skills"].append({"name": "bad:one", "path": "/x\0/SKILL.md"})
        got = self.get("/api/profile?agent=maps")
        self.assertEqual(got[0], 200)
        self.assertEqual(got[1]["base"]["package"], {"name": "geo", "version": "1.2.0"})   # the manifest's, not the dict

    def test_no_state_file_is_no_package(self):
        os.remove(os.path.join(self.state, "specialists", "state.json"))
        self.assertIsNone(self.get("/api/profile?agent=maps")[1]["base"]["package"])


class Listing(unittest.TestCase):
    def listed(self, text):
        folder = tempfile.mkdtemp(prefix="profilelist-")
        with open(os.path.join(folder, profcap.AGENT), "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return [(x["sec"], x["src"]) for x in profcap.listing(folder)[1]]

    def test_every_item_the_cap_counts_is_listed(self):
        # past the first "##" the cap counts every item, a "#" heading's and a paragraph that follows a comment line
        # too; the head above it and an item of comments only are not the profile's items
        text = ("# Agent maps\n- the head\n\n## Knowledge\n- one\n\n<!-- a note -->\nA paragraph under the note.\n\n"
                "<!-- only a note -->\n\n# Archive\n- two\n")
        free = [it["text"] for it in profcap.items(text) if not it["heading"] and not it["fixed"]]
        self.assertEqual(self.listed(text), [("Knowledge", "- one"),
                                             ("Knowledge", "<!-- a note -->\nA paragraph under the note."),
                                             ("Archive", "- two")])
        # an item with a comment line stays where it is (moved out, it would take a block marker with it): listed, not free
        self.assertEqual(free, ["- one", "- two"])


if __name__ == "__main__":
    unittest.main()
