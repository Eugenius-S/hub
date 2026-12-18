"""The page of a session's tools in Chrome (spec d3716993): the band of the hub's advice over the input, "Connect" of a
risky tool in two presses with what will run shown between them, "Not needed", the "Tools" panel of the bundled plugin
and one card for several tools of one session. The journal of 16.12: the owner had to ask a session whether it connected
the design skills; on 09.12 three cards for one executor came within a minute and a half."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest
from unittest import mock

from core import i18n
from tests import test_web_e2e as E

CATALOG = {"design@shop": {"kind": "plugin", "risk": ["code"], "path": "/home/x/shop/design", "plugin_name": "shop",
                           "skills": ["shop-design", "ouch", "shop"], "runs": ["MCP shopmcp: npx shop-mcp"]},
           "notes@kit": {"kind": "plugin", "risk": [], "path": "/home/x/kit/notes", "skills": ["notes-write"],
                         "description": "Notes and docs"},
           "conduit": {"kind": "mcp", "risk": ["owner-data", "prod"], "description": "Read the production data"},
           "outline": {"kind": "mcp", "risk": ["owner-data"], "description": "The wiki"},
           "core:hub-base": {"kind": "plugin", "risk": [], "base": True, "path": "/home/x/core/hub-base", "skills": ["hub"]}}
# where each entry comes from (`source`): the hub's own, the settings' MCP, a set of two plugins and a one-plugin set
GROUPED = {"core:planner": {"kind": "plugin", "risk": [], "source": "core", "description": "Plans a big task in slices."},
           "browser:agents": {"kind": "mcp", "risk": [], "source": "browser", "description": "The agents' Chrome"},
           "tracker": {"kind": "mcp", "risk": ["owner-data"], "source": "config",
                       "description": "ONLY FOR THE TRACKER AGENT; the others ask it. Reads and files the team's tickets (risk: owner-data)."},
           "tiles@shop": {"kind": "plugin", "risk": ["code"], "source": "shop", "runs": ["MCP tiles: npx tiles-mcp"],
                          "description": "Map tiles."},
           "routes@shop": {"kind": "plugin", "risk": [], "source": "shop", "description": "Routes between two points on the map."},
           "notes@kit": {"kind": "plugin", "risk": [], "source": "kit", "skills": ["notes-write"]}}
BAND = "document.querySelectorAll('.suggest-band .suggest-row').length"
SHOTS = os.environ.get("HUB_TEST_SHOTS")
# the bundled plugin is up (its slot of the right panel): before it, "All tools" falls back to "Skills and MCP"
PLUGIN = {"until": "!!document.querySelector('.slot-session-aside[data-plugin=tools]')", "ms": 8000}
# the stand's language, named in its hub.json: the first link of core/i18n.py human. Without it the page's language
# turned on a race — a core.started with no i18n mark makes a hub from before languages (Russian, reducer), and a page
# loaded before the tail folded it was in the tests' HUB_LANG (English)
LANG = "en"


def say(key, **kw):
    """The page's words in the stand's language."""
    return i18n.tr(LANG, key, **kw)


def tap(sel):
    """A press on the element of a selector (cdp.mjs `click` takes a button's text)."""
    return {"eval": f"(document.querySelector({json.dumps(sel)}).click(), 1)"}


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class ToolsPage(E.PageInChrome):
    def setUp(self):
        super().setUp()
        cfg = os.path.join(self.state, "hub.json")   # this test's own hub.json, in the stand's language
        with open(cfg, "w") as f:
            json.dump({"update": {"enabled": False}, "language": LANG}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)

    def stand(self):
        self.web.decide_wait = 0   # no hubd here: the press is a fact in the spool, the test reads it
        self.ev("core.started", None, i18n=1, lead_tools=2, tool_suggest=1, tools_self=1)
        self.j.append("catalog.loaded", None, {"tools": CATALOG})
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/home/x/maps", channel="cli", owner=True)
        self.ev("session.started", "maps", session_id="s-maps")
        self.ev("turn.started", "maps", marker=None, prompt_head="x")
        self.ev("message.received", None, to="maps", text="do it properly, by the shop design skill", channel="web",
                owner=True)

    def url(self, frag="#/s/maps"):
        return f"http://127.0.0.1:{self.port}/{frag}"

    def test_the_band_offers_and_a_risky_tool_is_given_after_what_runs_is_shown(self):
        self.stand()
        got = self.page({"go": self.url()}, {"until": f"{BAND} === 1", "ms": 8000},
                        {"eval": "document.querySelector('.suggest-row').textContent"},
                        tap(".suggest-row .btn.primary"), {"until": "!!document.querySelector('.suggest-open')", "ms": 4000},
                        {"eval": "document.querySelector('.suggest-open').textContent"})
        self.assertIn("shop", got[2]["eval"])
        self.assertIn("shop design", got[2]["eval"])            # the owner's words say why
        self.assertIn("npx shop-mcp", got[-1]["eval"])          # what will run, before the second press
        self.assertFalse([e for e in self.spooled() if e["type"] == "tools.granted"], "the first press gives nothing")
        # a fresh page (the same address with only a hash keeps the old one, its row still open)
        self.page({"go": "about:blank"}, {"go": self.url()}, {"until": f"{BAND} === 1", "ms": 8000}, tap(".suggest-row .btn.primary"),
                  {"until": "!!document.querySelector('.suggest-open')", "ms": 4000}, tap(".suggest-row .btn.primary"),
                  {"sleep": 800})
        (fact,) = [e for e in self.spooled() if e["type"] == "tools.granted"]
        self.assertEqual((fact["entity"], fact["data"]["tool"], fact["data"]["owner"]), ("maps", "design@shop", True))
        self.assertEqual(fact["data"]["fp"], self.snap_catalog()["design@shop"]["fp"])

    def test_not_needed_is_the_owners_word_to_the_core(self):
        self.stand()
        self.page({"go": self.url()}, {"until": f"{BAND} === 1", "ms": 8000},
                  tap(".suggest-row .suggest-acts .btn:not(.primary):not(.quiet)"), {"sleep": 800})
        (fact,) = [e for e in self.spooled() if e["type"] == "tools.suggest_dismissed"]
        self.assertEqual((fact["entity"], fact["data"]["tool"]), ("maps", "design@shop"))

    def test_the_panel_lists_the_advice_the_tools_and_the_catalog(self):
        self.stand()
        self.ev("tools.granted", "maps", tool="notes@kit", channel="cli", owner=True)
        got = self.page({"size": [1440, 900]}, {"go": self.url()}, {"until": f"{BAND} === 1", "ms": 8000},
                        PLUGIN, tap(".suggest-row .btn.quiet"), {"until": "!!document.querySelector('.tl .tl-row')", "ms": 8000},
                        {"sleep": 500},
                        {"eval": "[...document.querySelectorAll('.tl .tl-row')].map((r) => r.dataset.tool)"},
                        {"eval": "[...document.querySelectorAll('.tl .tl-grp')].map((g) => g.textContent)"})
        rows, groups = got[-2]["eval"], got[-1]["eval"]
        self.assertEqual(rows[0], "design@shop")                 # the advice first
        self.assertIn("notes@kit", rows)                          # connected, with a switch
        self.assertIn("conduit", rows)                            # the catalog
        self.assertIn("core:hub-base", rows)                      # every session has it, locked
        self.assertEqual(groups, [say("web.tools.grp_advice"), say("web.tools.grp_on"), say("web.tools.grp_base"),
                                  say("web.tools.grp_svc")])
        if SHOTS:
            for theme, tid in (("classic", "core:classic"), ("clean", "core:clean")):
                for tone in ("light", "dark"):
                    for w, h in ((1440, 900), (390, 844)):
                        self.page({"size": [w, h]}, {"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": tid})}},
                                  {"go": self.url()}, {"until": f"{BAND} === 1", "ms": 8000},
                                  {"shot": os.path.join(SHOTS, f"tools-band-{theme}-{tone}-{w}.png"), "theme": tone,
                                   "width": w, "height": h},
                                  PLUGIN, tap(".suggest-row .btn.quiet"), {"until": "!!document.querySelector('.tl .tl-row')", "ms": 8000},
                                  {"sleep": 600},
                                  {"shot": os.path.join(SHOTS, f"tools-panel-{theme}-{tone}-{w}.png"), "theme": tone,
                                   "width": w, "height": h})

    def test_the_catalog_comes_in_groups_each_row_saying_what_it_gives(self):
        # owner 16.12: "the tools in the panel are lined up so it is unclear — order them and give them descriptions".
        # The catalog came as one alphabet of ids, a description whole (18 lines of one) with the owner's service notes
        self.web.decide_wait = 0
        self.ev("core.started", None, i18n=1, lead_tools=2, tool_suggest=1, tools_self=1)
        self.j.append("catalog.loaded", None, {"tools": GROUPED})
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/home/x/maps", channel="cli", owner=True)
        self.ev("session.started", "maps", session_id="s-maps")
        row = "document.querySelector('.tl-row[data-tool=\"%s\"]')"
        got = self.page({"size": [1440, 900]}, {"go": "about:blank"}, {"go": self.url()}, PLUGIN,
                        {"eval": "(dispatchEvent(new CustomEvent('hub-tools-open', {detail: 'maps', cancelable: true})), 1)"},
                        {"until": "!!document.querySelector('.tl .tl-row')", "ms": 8000}, {"sleep": 400},
                        {"eval": "[...document.querySelectorAll('.tl-add .tl-grp2')].map((g) => g.textContent)"},
                        {"eval": "[...document.querySelectorAll('.tl-add .tl-row')].map((r) => r.dataset.tool)"},
                        {"eval": f"[{row % 'tracker'}.querySelector('.tl-about').textContent,"
                                 f" {row % 'notes@kit'}.querySelector('.tl-about').textContent,"
                                 f" {row % 'notes@kit'}.querySelector('small').textContent,"
                                 f" {row % 'tiles@shop'}.querySelector('.tl-name').textContent]"},
                        # "more" opens the whole description at once, not with the next snapshot
                        {"eval": f"({row % 'tracker'}.querySelector('.tl-more').click(), 1)"},
                        {"until": f"({row % 'tracker'}?.querySelector('.tl-whole')?.textContent || '').includes('ONLY FOR')", "ms": 1500},
                        # so does a risky one's "what runs" before it is given
                        {"eval": f"({row % 'tiles@shop'}.querySelector('.btn').click(), 1)"},
                        {"until": "(document.querySelector('.tl-open')?.textContent || '').includes('npx tiles-mcp')", "ms": 1500},
                        {"eval": "[document.querySelector('.tl').scrollWidth, document.querySelector('.tl').clientWidth]"})
        self.assertEqual(got[7]["eval"], [say("web.tools.grp_hub"), say("web.tools.grp_svc"), say("web.tools.grp_set", name="shop"),
                                          say("web.tools.grp_other")])
        self.assertEqual(got[8]["eval"], ["browser:agents", "core:planner", "tracker", "routes@shop", "tiles@shop", "notes@kit"])
        about, fallback, meta, name = got[9]["eval"]
        self.assertEqual(about, "Reads and files the team's tickets")   # no lead in capitals, no "risk:"
        self.assertEqual((fallback, meta, name), (say("web.tools.about_skills", list="notes-write"),
                                                  say("web.tools.from_set", name="kit"), "tiles"))
        self.assertTrue(got[11]["until"], got)
        self.assertTrue(got[13]["until"], got)
        self.assertEqual(got[14]["eval"][0], got[14]["eval"][1])

    def test_several_tools_of_one_session_are_one_card(self):
        self.stand()
        for tool in ("conduit", "outline"):
            self.ev("tools.requested", "maps", tool=tool, why="count the users", channel="session", owner=False, sender="maps")
            self.ev("tools.granted", "maps", tool=tool, channel="session", owner=False, sender="hub")
        got = self.page({"go": self.url()}, {"until": "document.querySelectorAll('.tools-card .tools-card-row').length === 2", "ms": 8000},
                        {"eval": "[document.querySelectorAll('.tools-card').length, document.querySelectorAll('form.card:not(.tools-card) h3').length]"},
                        tap(".tools-card .tools-card-all .btn.primary"), {"sleep": 800})
        self.assertEqual(got[2]["eval"], [1, 0])   # one card, not one per tool
        facts = [e for e in self.spooled() if e["type"] == "tools.approved"]
        self.assertEqual(sorted(e["data"]["tool"] for e in facts), ["conduit", "outline"])
        self.assertTrue(all(isinstance(e["data"].get("rid"), int) and e["data"].get("fp") for e in facts), facts)
        if SHOTS:
            for theme, tid in (("classic", "core:classic"), ("clean", "core:clean")):
                for w, h in ((1440, 900), (390, 844)):
                    self.page({"size": [w, h]}, {"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": tid})}},
                              {"go": self.url()}, {"until": "!!document.querySelector('.tools-card')", "ms": 8000}, {"sleep": 400},
                              {"shot": os.path.join(SHOTS, f"tools-card-{theme}-{w}.png"), "width": w, "height": h})

    def test_tools_are_an_item_of_more_with_one_left_edge_for_every_item(self):
        """The owner (17.12): "Tools" stood in the header as a plated button beside the plugins' plain ones, and in "More"
        the unticked "Files" stood indented among the core's items. "Tools" is in "More" only, with the number of the
        advice; with no tick seen every item starts at one edge, with "Files" ticked every item keeps the tick's column."""
        self.stand()
        seen = ("[...document.querySelectorAll('main > .head .menu .menu-item')].filter((b) => b.getClientRects().length)"
                ".map((b) => [b.querySelector('.menu-label').firstChild.textContent,"
                " Math.round(b.querySelector('.menu-label').getBoundingClientRect().left - b.closest('.menu').getBoundingClientRect().left),"
                " b.querySelector('.menu-mark')?.textContent || ''])")
        more = {"eval": "(document.querySelector('main > .head .menu-btn').click(), 1)"}
        got = self.page({"size": [1440, 900]}, {"local": {"hub.files.panel": "0"}}, {"go": self.url()}, PLUGIN, {"sleep": 400},
                        {"eval": "[...document.querySelectorAll('main > .head button')].filter((b) => b.getClientRects().length)"
                                 ".map((b) => b.textContent.trim())"},
                        more, {"until": "!!document.querySelector('main > .head .menu')"}, {"sleep": 100}, {"eval": seen},
                        {"eval": "([...document.querySelectorAll('main > .head .menu .menu-item')].find((b) => b.textContent === %s)"
                                 ".click(), 1)" % json.dumps(say("web.library.title"))}, {"sleep": 600}, more,
                        {"until": "!!document.querySelector('main > .head .menu')"}, {"sleep": 100}, {"eval": seen})
        self.assertFalse([b for b in got[5]["eval"] if b.startswith(say("web.tools.panel_title"))], got[5])   # no button in the header
        closed, ticked = got[9]["eval"], got[-1]["eval"]
        self.assertEqual([x[0] for x in closed][:3], [say("web.library.title"), say("web.tools.panel_title"), say("web.kit.open")],
                         closed)
        self.assertEqual(closed[1][2], "1", closed)                     # the advice's number beside "Tools"
        self.assertEqual(len({x[1] for x in closed}), 1, closed)        # one left edge, "Files" unticked
        self.assertEqual(len({x[1] for x in ticked}), 1, ticked)        # one left edge, "Files" ticked
        self.assertGreater(ticked[0][1], closed[0][1], (closed, ticked))   # the tick's column for all of them

    def snap_catalog(self):
        return json.loads(self.req("GET", "/api/snapshot")[1])["catalog"]


def load_tests(loader, standard, pattern):
    """Only its own tests: the class inherits the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(ToolsPage(n) for n in ToolsPage.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
