"""A hub that knows no hub-connect server sees nothing of the phone module and asks the network nothing for it
(spec d3121692 §4.4, §18): every hub gets the module with the release, and most of them have no server.

- the page's state says `available` false: no address set, none in the build, none from the pages, no device, off;
  it says true for any one of them;
- neither showing the state nor the page's start asks the network: the open build's pages are asked only when the
  owner turns the channel on (`hub remote connect on`), only on a hub installed from them; a found address is kept for
  the process, a miss is asked again at the next `on`;
- Telegram's command menu names /devices only on a hub where the module is available."""
import tests  # noqa: F401 — keeps the machine's settings out
import json
import os
import tempfile
import types
import unittest
from unittest import mock

from platforms import current


class Quiet(unittest.TestCase):
    def setUp(self):
        from modules.connect import keys, web
        self.keys, self.web = keys, web
        self.state = tempfile.mkdtemp(prefix="connect-quiet-")
        self.addCleanup(current.rmtree, self.state)
        self.cfg = tempfile.mkdtemp(prefix="connect-quiet-cfg-")
        self.addCleanup(current.rmtree, self.cfg)
        # connect.json sits next to hub.json: HUB_CONFIG too, or the tests of one run share the temp folder's
        env = mock.patch.dict(os.environ, {"HUB_CONFIG_DIR": self.cfg, "HUB_CONFIG": os.path.join(self.cfg, "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        getattr(keys, "_pages", {}).clear()
        self.addCleanup(lambda: getattr(keys, "_pages", {}).clear())
        self.asked = []
        self.pages = None             # the pages the hub was installed from; None — a hub from git or of the team build
        self.answer = (404, b"")
        for target, fn in (("core.fetch.small", self.fetch), ("core.busflow._source", lambda state_dir: self.pages),
                           ("core.embed.file", lambda rel, repo=None: None)):
            p = mock.patch(target, fn)
            p.start()
            self.addCleanup(p.stop)

    def fetch(self, url, **kw):
        self.asked.append(url)
        return self.answer

    def status(self):
        return self.web.status(types.SimpleNamespace(state_dir=self.state))

    def test_no_server_no_section_no_network(self):
        for self.pages in (None, "https://pages.example.test"):
            for _ in range(3):                                   # the page asks every ten seconds
                self.assertFalse(self.status()["available"])
            self.assertFalse(self.keys.available(self.state))
        self.assertEqual(self.asked, [])

    def test_the_page_s_start_asks_no_one(self):
        from modules.connect import link
        self.pages = "https://pages.example.test"
        server = types.SimpleNamespace(conn_timeout=5, process_request=lambda *a: None)
        lk = link.start_in(self.state, "page", server)
        self.addCleanup(lk.close)
        lk.stop.wait(0.5)
        self.assertFalse(self.status()["available"])
        self.assertEqual(self.asked, [])

    def test_the_pages_are_asked_only_when_the_owner_turns_it_on(self):
        self.assertEqual(self.keys.server_of(self.state), (None, None))   # a hub from git: no pages, no request
        self.assertEqual(self.asked, [])
        self.pages = "https://pages.example.test"
        self.assertEqual(self.keys.server_of(self.state), (None, None))   # no answer: asked again at the next `on`
        for bad in ([("https://x.example.test")], 5, "http://x.example.test"):
            self.answer = (200, json.dumps({"server": bad}).encode())
            self.assertEqual(self.keys.server_of(self.state), (None, None), bad)
        self.answer = (200, json.dumps({"server": "https://connect.example.test/"}).encode())
        self.assertEqual(self.keys.server_of(self.state), ("https://connect.example.test", "pages"))
        self.assertEqual(self.keys.server_of(self.state), ("https://connect.example.test", "pages"))
        self.assertEqual(len(self.asked), 5)                              # a found address is kept
        st = self.status()
        self.assertEqual((st["available"], st["server"]), (True, "https://connect.example.test"))
        self.assertEqual(len(self.asked), 5)

    def test_any_of_these_makes_it_available(self):
        s = self.keys.read(self.state)
        s["server"] = "https://connect.example.test"
        self.keys.write(self.state, s)
        self.assertTrue(self.status()["available"])
        s["server"] = None
        s["devices"]["d" * 26] = {"name": "Pixel"}
        self.keys.write(self.state, s)
        self.assertTrue(self.status()["available"])
        s["devices"] = {}
        s["enabled"] = True
        self.keys.write(self.state, s)
        self.assertTrue(self.status()["available"])
        s["enabled"] = False
        self.keys.write(self.state, s)
        p = os.path.join(self.cfg, "private.json")
        with open(p, "w") as f:
            json.dump({"connect": "https://connect.example.test"}, f)
        with mock.patch("core.embed.file", lambda rel, repo=None: p):
            self.assertTrue(self.status()["available"])
        self.assertEqual(self.asked, [])

    def test_telegram_names_devices_only_where_the_module_is(self):
        from modules.telegram.bot import Bot
        for server, want in ((None, False), ("https://connect.example.test", True)):
            s = self.keys.read(self.state)
            s["server"] = server
            self.keys.write(self.state, s)
            sent = []
            bot = Bot.__new__(Bot)
            bot.state_dir = self.state
            bot.api = types.SimpleNamespace(call=lambda method, **kw: sent.append((method, kw)))
            bot.register_commands()
            ((method, kw),) = sent
            self.assertEqual("devices" in [c["command"] for c in kw["commands"]], want, server)
        self.assertEqual(self.asked, [])


class OpenTree(unittest.TestCase):
    """The open build carries no embed: the core's own tree names no server, so a hub of it shows no "Phone" section
    until the owner names one (the core's file lookup itself, not a fake of it)."""

    def test_no_embed_no_server(self):
        from modules.connect import keys, web
        state, cfg = tempfile.mkdtemp(prefix="connect-open-"), tempfile.mkdtemp(prefix="connect-open-cfg-")
        self.addCleanup(current.rmtree, state)
        self.addCleanup(current.rmtree, cfg)
        keys._pages.clear()
        self.addCleanup(keys._pages.clear)
        with mock.patch.dict(os.environ, {"HUB_CONFIG_DIR": cfg, "HUB_CONFIG": os.path.join(cfg, "hub.json")}), \
                mock.patch("core.embed.roots", lambda repo=None: []), \
                mock.patch("core.fetch.small", lambda *a, **kw: self.fail("no network")):
            self.assertEqual(keys.known_server(state), (None, None))
            self.assertFalse(keys.available(state))
            self.assertFalse(web.status(types.SimpleNamespace(state_dir=state))["available"])


if __name__ == "__main__":
    unittest.main()
