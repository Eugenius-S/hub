"""A plugin of Claude Code or Codex by a GitHub link, on the page in Chrome: the link pasted into the search of the
"Tools" panel is read by itself, the block says what the plugin holds and what it may run, one press installs it and
gives it to this session as the owner with the fingerprint shown; Settings -> Plugins takes the same link and installs
without a session. The owner's words that started it (17.12): put plugins in "right from the interface with the tools";
the hub had installed one by link with three commands. HUB_TEST_SHOTS=<folder> — the snapshots (Classic and Clean, light
and dark, 1440 and 390); on a core without the link points (main before them) only the "before" ones."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest
from unittest import mock

from tests import test_web_e2e as E
from tests.test_modapi_sources import Source

try:
    from core import catalog, linkadd, redact
except ImportError:   # an earlier core: the "before" snapshots only
    linkadd = None

SKILL = "---\nname: {n}\ndescription: what {n} does\n---\nDo it.\n"
SEO = {".claude-plugin/plugin.json": {"name": "seo", "description": "Search checks: technical audit, schema, links",
                                      "version": "1.2.0"},
       "skills/audit/SKILL.md": SKILL.format(n="audit"), "skills/schema/SKILL.md": SKILL.format(n="schema"),
       "skills/audit/scripts/check.py": "print(1)\n", "skills/audit/scripts/fetch.sh": "#!/bin/sh\necho\n",
       "hooks/hooks.json": {"hooks": {"PreToolUse": [{"matcher": "Read|Edit|Write", "hooks": [
           {"type": "command", "command": "node", "args": ["${CLAUDE_PLUGIN_ROOT}/hooks/guard.js"]}]}]}},
       "hooks/guard.js": "1\n", "agents/crawler.md": "crawls\n"}
LINK = "https://github.com/alice/seo"
CATALOG = {"notes@kit": {"kind": "plugin", "risk": [], "path": "/home/x/kit/notes", "skills": ["notes-write"],
                         "description": "Notes and docs"},
           "browser:agents": {"kind": "mcp", "risk": [], "source": "browser", "description": "The agents' Chrome"}}
SHOTS = os.environ.get("HUB_TEST_SHOTS")
PLUGIN = {"until": "!!document.querySelector('.slot-session-aside[data-plugin=tools]')", "ms": 8000}
OPEN = {"eval": "(dispatchEvent(new CustomEvent('hub-tools-open', {detail: 'maps', cancelable: true})), 1)"}
# a paste into the panel's search: the value and the input event a paste gives
PASTE = {"eval": "(() => { const q = document.querySelector('.tl-q'); q.focus(); q.value = %s;"
                 " q.dispatchEvent(new InputEvent('input', {inputType: 'insertFromPaste', bubbles: true})); return 1; })()"
                 % json.dumps(LINK)}
READ = "(document.querySelector('.tl-gh')?.textContent || '')"


# the stand's language, named in its hub.json: the first link of core/i18n.py human. Without it the page's language
# turned on a race — a core.started with no i18n mark makes a hub from before languages (Russian, reducer), and a page
# loaded before the tail folded it was in the tests' HUB_LANG (English)
LANG = "ru"


def say(key, **kw):
    """The page's words in the stand's language."""
    from core import i18n
    return i18n.tr(LANG, key, **kw)


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class ToolsLink(E.PageInChrome):
    def setUp(self):
        super().setUp()
        cfg = os.path.join(self.state, "hub.json")   # this test's own hub.json: the install writes into it
        with open(cfg, "w") as f:
            json.dump({"language": LANG}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)
        self.src = Source(self, SEO)
        if linkadd:
            patch = mock.patch.object(linkadd, "source", lambda repo: self.src.bare)
            patch.start()
            self.addCleanup(patch.stop)
        self.web.decide_wait = 0   # no hubd here: the press is a fact in the spool, the test reads it
        self.ev("core.started", None, i18n=1, lead_tools=2, tool_suggest=1, tools_self=1)
        self.j.append("catalog.loaded", None, {"tools": CATALOG})
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/home/x/maps", channel="cli", owner=True)
        self.ev("session.started", "maps", session_id="s-maps")

    def url(self, frag="#/s/maps"):
        return f"http://127.0.0.1:{self.port}/{frag}"

    def arrive(self, web, tool, code):
        """In place of hubd: the catalog read again with the plugin just installed."""
        catalog._runs_cache.clear()
        built = catalog.build({**catalog.DEFAULTS, **catalog.read_settings(catalog.config_path(self.state)), "base": []})
        self.j.append("catalog.loaded", None, {"tools": {**CATALOG, **redact.public_catalog(built)}})
        self.web.tail.poll()
        return True

    def opened(self, *more):
        return self.page({"size": [1440, 900]}, {"go": "about:blank"}, {"go": self.url()}, PLUGIN, OPEN,
                         {"until": "!!document.querySelector('.tl-q')", "ms": 8000}, PASTE, *more)

    @unittest.skipIf(linkadd is None, "the link points are not in this core")
    def test_a_pasted_link_shows_what_runs_and_one_press_installs_and_gives_it(self):
        got = self.opened({"until": f"{READ}.includes('node guard.js')", "ms": 15000},
                          {"eval": READ},
                          {"eval": "document.querySelector('.tl-q').placeholder"},
                          {"eval": "[document.querySelector('.tl').scrollWidth, document.querySelector('.tl').clientWidth]"})
        self.assertTrue(got[7]["until"], got)
        text = got[8]["eval"]
        # the page speaks the stand's language; the hook's script counts among the programs
        for words in ("seo", say("web.dom.risk_code"), say("web.tools.link_n_skills", count=2), say("web.tools.link_n_agents", count=1),
                      say("web.tools.link_hooks", count=1, events="PreToolUse"), "node guard.js",
                      say("web.tools.link_programs", count=3, exts="js, py, sh"), say("web.tools.link_third_party"),
                      say("web.tools.link_install_to", name="maps")):
            self.assertIn(words, text)
        self.assertEqual(got[9]["eval"], say("web.tools.search_link"))
        self.assertEqual(got[10]["eval"][0], got[10]["eval"][1])          # nothing wider than the panel
        self.assertFalse([e for e in self.spooled() if e["type"] == "tools.granted"], "a look gives nothing")
        self.assertFalse((catalog.read_settings(catalog.config_path(self.state)).get("marketplaces") or {}), "nor installs")
        with mock.patch("modules.web.linkweb._arrived", side_effect=self.arrive):
            got = self.page({"eval": "(document.querySelector('.tl-gh .btn.primary').click(), 1)"},
                            {"until": "!document.querySelector('.tl-gh') && !!document.querySelector('.tl-note')", "ms": 15000},
                            {"eval": "document.querySelector('.tl-q').value"},
                            # in "Connected", connecting, once the snapshot has the catalog with it
                            {"until": "!!document.querySelector('.tl-top .tl-row[data-tool=\"seo@seo\"].tl-wait')", "ms": 8000})
        self.assertTrue(got[1]["until"], got)
        self.assertEqual(got[2]["eval"], "")                               # the field is empty again
        self.assertTrue(got[3]["until"], got)
        (fact,) = [e for e in self.spooled() if e["type"] == "tools.granted"]
        self.assertEqual((fact["entity"], fact["data"]["tool"], fact["data"]["owner"], fact["data"]["channel"]),
                         ("maps", "seo@seo", True, "web"))
        self.assertEqual(fact["data"]["fp"], json.loads(self.req("GET", "/api/snapshot")[1])["catalog"]["seo@seo"]["fp"])

    @unittest.skipIf(linkadd is None, "the link points are not in this core")
    def test_settings_take_the_same_link_and_install_without_a_session(self):
        got = self.page({"size": [1440, 900]}, {"go": "about:blank"}, {"go": self.url("#/settings/plugins")},
                        {"until": "!!document.querySelector('.plugin-filter')", "ms": 8000},
                        {"eval": "(() => { const q = document.querySelector('.plugin-filter'); q.value = %s;"
                                 " q.dispatchEvent(new Event('input')); return 1; })()" % json.dumps(LINK)},
                        {"until": "!!document.querySelector('.plugin-link .btn.primary')", "ms": 15000},
                        {"eval": "document.querySelector('.plugin-link').textContent"},
                        {"eval": "([...document.querySelectorAll('.plugin-link .btn.primary')][0].click(), 1)"},
                        {"until": "(document.querySelector('.plugin-link')?.textContent || '').includes('seo@seo')", "ms": 15000})
        self.assertTrue(got[5]["until"], got)
        self.assertIn(say("web.tools.link_may_run"), got[6]["eval"])
        self.assertTrue(got[8]["until"], got)
        cfg = catalog.read_settings(catalog.config_path(self.state))
        self.assertEqual([s["entry"] for s in cfg.get("sets") or [] if s.get("plugin")], ["seo"])
        self.assertFalse([e for e in self.spooled() if e["type"] == "tools.granted"])

    @unittest.skipUnless(SHOTS, "HUB_TEST_SHOTS: the snapshots")
    def test_snapshots(self):
        read = {"until": f"{READ}.includes('node guard.js') || !document.querySelector('.tl-gh')", "ms": 15000}
        for theme, tid in (("classic", "core:classic"), ("clean", "core:clean")):
            for tone in ("light", "dark"):
                for w, h in ((1440, 900), (390, 844)):
                    self.page({"size": [w, h]}, {"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": tid})}},
                              {"go": self.url()}, PLUGIN, OPEN, {"until": "!!document.querySelector('.tl-q')", "ms": 8000},
                              PASTE, read, {"sleep": 500},
                              {"eval": "(document.querySelector('.tl-q').blur(), 1)"},
                              {"shot": os.path.join(SHOTS, f"tools-link-{theme}-{tone}-{w}.png"), "theme": tone,
                               "width": w, "height": h})
                    # Settings -> Plugins with the same link in its search
                    self.page({"size": [w, h]}, {"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": tid})}},
                              {"go": self.url("#/settings/plugins")},
                              {"until": "!!document.querySelector('.plugin-filter')", "ms": 8000},
                              {"eval": "(() => { const q = document.querySelector('.plugin-filter'); q.value = %s;"
                                       " q.dispatchEvent(new Event('input')); q.blur(); return 1; })()" % json.dumps(LINK)},
                              {"until": "!!document.querySelector('.plugin-link .btn')", "ms": 15000}, {"sleep": 500},
                              {"shot": os.path.join(SHOTS, f"settings-link-{theme}-{tone}-{w}.png"), "theme": tone,
                               "width": w, "height": h})


def load_tests(loader, standard, pattern):
    """Only its own tests: the class inherits the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(ToolsLink(n) for n in ToolsLink.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
