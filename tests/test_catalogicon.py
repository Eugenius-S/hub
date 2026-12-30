"""The icon of a plugin installed from a marketplace is the one of its catalog entry (modules/web/catalogicon.py): a
catalog gives its plugins new icons at once, and the list of the installed shows them without a new version of each
plugin. No catalog, entry, icon or file — the icon of the plugin's own folder, as before."""
import tests  # noqa: F401 — keep the machine's settings out of the test
import json
import os
import unittest
from unittest import mock

from core import codestore, marketplaces, pluginicon
from tests import test_web
from tests.test_marketplace import Catalog

OLD = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><rect width="8" height="8"/></svg>'
GLYPH = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M4 4h16v16H4z"/></svg>'
TILE = pluginicon.tile(GLYPH, 0, "forma-regular-filled/box")
OWN = "/api/plugins/icon?name=shop:owl"


def owl(**extra):
    return {"name": "owl", "source": {"github": "bob/owl", "sha": "a" * 40}, "version": "1.0.0", **extra}


class Installed(test_web.WebTest):
    def setUp(self):
        super().setUp()
        self.cfg_path = os.path.join(self.state, "hub.json")
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": self.cfg_path})
        env.start()
        self.addCleanup(env.stop)
        self.write({})
        self.src = Catalog(self, {"name": "shop", "plugins": [owl(icon="icons/owl.svg")]}, {"icons/owl.svg": TILE})
        marketplaces.add(self.state, self.cfg_path, self.src.bare)
        self.put("shop:owl")

    def write(self, cfg):
        with open(self.cfg_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def cfg(self):
        with open(self.cfg_path, encoding="utf-8") as f:
            return json.load(f)

    def put(self, key, man=None, svg=OLD, **rec):
        """An installed plugin: its folder with a manifest and an icon, and its record in hub.json."""
        path = os.path.join(self.state, "plugins", key.replace(":", "-"))
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "hub-plugin.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "owl", "web": "main.js", "icon": "owl.svg", "version": "1.0.0", **(man or {})}, f)
        with open(os.path.join(path, "owl.svg"), "w", encoding="utf-8") as f:
            f.write(svg)
        cfg = self.cfg()
        rec = {"path": path, "web": "main.js", "source": "bob/owl", "market": "shop", "entry": "owl", "commit": "a" * 40, **rec}
        cfg.setdefault("extensions", {})[key] = {k: v for k, v in rec.items() if v is not None}
        self.write(cfg)

    def release(self, *entries, files=None):
        self.src.commit({"name": "shop", "plugins": list(entries)}, files or {})
        lines, ok = marketplaces.update(self.state, self.cfg_path, "shop")
        self.assertTrue(ok, lines)

    def row(self, key="shop:owl"):
        (p,) = [x for x in self.web.plugins() if x["name"] == key]
        return p

    def served(self, url):
        code, body = self.req("GET", url)
        return body.decode().replace("\r\n", "\n") if code == 200 else code   # the test repo writes text files

    def assertOwn(self, key="shop:owl", tile=False):
        p = self.row(key)
        self.assertEqual((p["icon"], p["tile"]), (f"/api/plugins/icon?name={key}", tile))
        self.assertNotIn("icon_own", p)

    def test_a_new_tile_of_the_catalog_replaces_the_old_picture_of_the_plugin(self):
        p = self.row()
        self.assertEqual((self.served(p["icon"]), p["tile"]), (TILE, True))
        self.assertEqual((p["icon_own"], p["tile_own"], self.served(p["icon_own"])), (OWN, False, OLD))

    def test_an_old_picture_of_the_catalog_is_no_tile_even_when_the_manifest_has_a_color(self):
        self.put("shop:owl", {"iconColor": 3})
        picture = OLD.replace("8 8", "9 9")
        self.release(owl(icon="icons/owl.svg"), files={"icons/owl.svg": picture})
        p = self.row()
        self.assertEqual((self.served(p["icon"]), p["tile"], p["tile_own"]), (picture, False, True))

    def test_the_authors_new_version_with_the_old_icon_keeps_the_catalogs_one(self):
        self.row()
        self.put("shop:owl", {"version": "2.0.0"}, commit="b" * 40)
        p = self.row()
        self.assertEqual((p["version"], self.served(p["icon"]), p["tile"]), ("2.0.0", TILE, True))

    def test_a_catalog_commit_with_another_icon_is_another_address(self):
        before = self.row()["icon"]
        other = pluginicon.tile(GLYPH, 1, "forma-regular-filled/box")
        self.release(owl(icon="icons/owl.svg"), files={"icons/owl.svg": other})
        after = self.row()["icon"]
        self.assertNotEqual(before, after)
        self.assertEqual(self.served(after), other)

    def test_no_entry_no_icon_no_file_or_no_catalog_leaves_the_plugins_own(self):
        self.release(owl(name="fox", icon="icons/owl.svg"))
        self.assertOwn()
        self.release(owl())
        self.assertOwn()
        self.release(owl(icon="icons/gone.svg"))
        self.assertOwn()
        self.release(owl(icon="icons/owl.svg"))
        self.assertIn("icon_own", self.row())
        cfg = self.cfg()
        cfg["marketplaces"] = {}
        self.write(cfg)
        self.assertOwn()

    def test_a_plugin_not_from_the_catalog_keeps_its_own(self):
        self.put("bob:owl", {"iconColor": 3}, market=None, entry=None)
        self.assertOwn("bob:owl", tile=True)

    def test_a_namesake_from_another_repo_does_not_get_the_icon(self):
        self.put("shop:owl", source="eve/owl")
        self.assertOwn()
        self.put("shop:owl", source="eve/owl", entry=None)
        self.assertOwn()

    def test_an_icon_over_the_limit_is_not_taken(self):
        self.release(owl(icon="icons/owl.svg"), files={"icons/owl.svg": OLD + " " * marketplaces.ICON_MAX})
        self.assertOwn()

    def test_several_icons_each_go_to_their_own_plugin(self):
        fox, shared = pluginicon.tile(GLYPH, 2, "forma-regular-filled/fox"), "icons/copy.svg"
        self.release(owl(icon="icons/owl.svg"), owl(name="fox", source={"github": "bob/fox", "sha": "c" * 40}, icon="icons/fox.svg"),
                     owl(name="bat", source={"github": "bob/bat", "sha": "d" * 40}, icon=shared),
                     files={"icons/fox.svg": fox, shared: TILE})
        self.put("shop:fox", source="bob/fox", entry="fox")
        self.put("shop:bat", source="bob/bat", entry="bat")
        self.assertEqual([self.served(self.row(f"shop:{n}")["icon"]) for n in ("owl", "fox", "bat")], [TILE, fox, TILE])

    def test_git_is_read_once_per_catalog_commit_not_per_plugin_or_request(self):
        self.release(owl(icon="icons/owl.svg"), owl(name="fox", source={"github": "bob/fox", "sha": "c" * 40}, icon="icons/fox.svg"),
                     files={"icons/fox.svg": OLD})
        self.put("shop:fox", source="bob/fox", entry="fox")
        with mock.patch.object(codestore, "git", side_effect=codestore.git) as git:
            icons = [self.row(k)["icon"] for k in ("shop:owl", "shop:fox")]
            first = git.call_count
            for _ in range(5):
                self.web.plugins()
            [self.served(i) for i in icons]
        self.assertLessEqual(first, 6)
        self.assertEqual(git.call_count, first)

    def test_a_failed_read_is_tried_again_later_not_on_every_request(self):
        from modules.web import catalogicon
        with mock.patch.object(codestore, "git", side_effect=RuntimeError("git does not start")) as git:
            self.assertOwn()
            calls = git.call_count
            self.assertOwn()
            self.assertEqual(git.call_count, calls)
        with mock.patch.object(catalogicon, "RETRY", 0):
            self.assertIn("icon_own", self.row())


def load_tests(loader, standard, pattern):
    suite = unittest.TestSuite()
    suite.addTests(Installed(n) for n in Installed.__dict__ if n.startswith("test"))
    return suite
