"""The hub makes a plugin's icon (core/pluginicon.py, `hub marketplace icon <folder>`): a tile in a color of the fixed
palette with a glyph in the 192 frame; without a glyph the general one; the color stays once chosen; the author's own
icon is left alone; one glyph is never the icon of two plugins of the hub and its catalogs."""
import tests  # noqa: F401 — do not see the machine's settings
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import platforms
from core import pluginicon

SQUARE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#000" style="x" d="M2 2h20v20H2z"/></svg>'
WIDE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><rect x="0" y="8" width="24" height="8"/></svg>'
# a crescent-like glyph: all its mass on the right half
RIGHT = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M14 2h8v20h-8z"/></svg>'
SRC = "icons8:forma-regular-filled/abc123"


def transform(svg):
    m = re.search(r'transform="translate\(([-\d.]+) ([-\d.]+)\) scale\(([-\d.]+)\)" fill="#F8F8F8"', svg)
    return tuple(float(v) for v in m.groups())


class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.write({"name": "weather", "version": "1.0.0", "description": "The weather", "web": "main.js"})

    def write(self, man):
        with open(os.path.join(self.dir, "hub-plugin.json"), "w", encoding="utf-8") as f:
            json.dump(man, f, indent=2)

    def man(self):
        with open(os.path.join(self.dir, "hub-plugin.json"), encoding="utf-8") as f:
            return json.load(f)

    def svg(self):
        with open(os.path.join(self.dir, "icon.svg"), encoding="utf-8") as f:
            return f.read()


class Make(Folder):
    def test_a_glyph_becomes_a_tile_in_a_palette_color_and_the_manifest_names_it(self):
        done, _ = pluginicon.make(self.dir, glyph=SQUARE, source=SRC)
        self.assertTrue(done)
        man, svg = self.man(), self.svg()
        self.assertEqual((man["icon"], man["iconColor"], man["iconSource"]), ("icon.svg", 0, SRC))
        self.assertEqual(man["name"], "weather")   # the rest of the manifest stays
        self.assertIn(pluginicon.palette()[0]["base"], svg)
        self.assertNotIn("{{", svg)
        self.assertIn(f'data-icon-source="{SRC}"', svg)
        self.assertEqual(pluginicon.svg_source(svg.encode()), SRC)
        self.assertNotIn('fill="#000"', svg)   # the glyph's own paint is gone: the tile paints it
        self.assertLessEqual(os.path.getsize(os.path.join(self.dir, "icon.svg")), 256 * 1024)

    def test_an_icon_svg_the_manifest_does_not_name_stays_and_the_tile_goes_to_app_icon(self):
        mask = '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0h1v1z"/></svg>'   # a button's mask, say
        with open(os.path.join(self.dir, "icon.svg"), "w") as f:
            f.write(mask)
        pluginicon.make(self.dir, glyph=SQUARE, source=SRC)
        with open(os.path.join(self.dir, "icon.svg")) as f:
            self.assertEqual(f.read(), mask)
        self.assertEqual(self.man()["icon"], "app-icon.svg")
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "app-icon.svg")))

    def test_redo_writes_the_svg_the_manifest_names(self):
        pluginicon.make(self.dir, glyph=SQUARE, source=SRC)
        os.rename(os.path.join(self.dir, "icon.svg"), os.path.join(self.dir, "tile.svg"))
        man = self.man()
        man["icon"] = "tile.svg"
        with open(os.path.join(self.dir, "hub-plugin.json"), "w") as f:
            json.dump(man, f)
        pluginicon.make(self.dir, glyph=WIDE, source=SRC, redo=True)
        self.assertEqual(self.man()["icon"], "tile.svg")
        self.assertFalse(os.path.exists(os.path.join(self.dir, "icon.svg")))

    def test_the_glyph_fills_the_192_frame_in_the_middle(self):
        pluginicon.make(self.dir, glyph=SQUARE, source=SRC)
        tx, ty, s = transform(self.svg())
        self.assertAlmostEqual(s, 192 / 24, places=3)   # 24 of the 32 px the page shows the tile at
        self.assertAlmostEqual(tx, 32.0, places=1)
        self.assertAlmostEqual(ty, 32.0, places=1)

    def test_a_wide_glyph_keeps_the_pack_scale(self):
        pluginicon.make(self.dir, glyph=WIDE, source=SRC)
        tx, _, s = transform(self.svg())
        self.assertAlmostEqual(s, 8.0, places=3)
        self.assertAlmostEqual(tx + s * 12, 128.0, places=1)

    def test_a_glyph_leaning_aside_moves_toward_the_middle_keeping_a_third(self):
        pluginicon.make(self.dir, glyph=RIGHT, source=SRC)
        tx, ty, s = transform(self.svg())
        lean = 32 + s * 18 - 128           # its center of mass as the viewBox puts it
        now = tx + s * 18 - 128
        self.assertGreater(lean, 192 / 30)
        self.assertAlmostEqual(now, lean / 3, places=1)
        self.assertAlmostEqual(ty, 32.0, places=1)       # centered up and down: stays

    def test_a_full_width_glyph_leaning_aside_leaves_the_frame_by_one_px_at_most(self):
        # a thin bar across the frame and a heavy block on its right: the lean asks more than the frame gives
        heavy = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M0 11h16v2H0zM16 0h8v24h-8z"/></svg>'
        pluginicon.make(self.dir, glyph=heavy, source=SRC)
        tx, _, _ = transform(self.svg())
        self.assertAlmostEqual(tx, 32 - 8, places=1)   # 8 of 256 = 1 px at 32

    def test_an_arc_whose_flags_run_into_the_next_number_is_read(self):
        # "a2.5 2.5 0 1015.5 15": flags 1 and 0, then 15.5 15 (packs write arcs so); a misread one throws the glyph aside
        ring = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                '<path d="M12 2A10 10 0 1012 22 10 10 0 1012 2z"/></svg>')
        pluginicon.make(self.dir, glyph=ring, source=SRC)
        tx, ty, _ = transform(self.svg())
        self.assertAlmostEqual(tx, 32.0, places=1)
        self.assertAlmostEqual(ty, 32.0, places=1)

    def test_without_a_glyph_the_general_one(self):
        pluginicon.make(self.dir)
        self.assertEqual(self.man()["iconSource"], pluginicon.DEFAULT_SOURCE)
        body, _ = pluginicon.clean(pluginicon._data("default.svg"))
        self.assertIn(body, self.svg())

    def test_the_general_glyph_may_be_worn_by_many(self):
        others = [("timer", pluginicon.DEFAULT_SOURCE, 0)]
        self.assertTrue(pluginicon.make(self.dir, others=others)[0])

    def test_the_color_is_the_least_used_and_stays_on_a_rerun(self):
        others = [("a", "icons8:forma-regular-filled/a", 0), ("b", "icons8:forma-regular-filled/b", 1)]
        pluginicon.make(self.dir, glyph=SQUARE, source=SRC, others=others)
        self.assertEqual(self.man()["iconColor"], 2)
        more = others + [("c", "icons8:forma-regular-filled/c", 2), ("d", "icons8:forma-regular-filled/d", 3)]
        pluginicon.make(self.dir, glyph=SQUARE, source=SRC, redo=True, others=more)
        self.assertEqual(self.man()["iconColor"], 2)
        self.assertIn(pluginicon.palette()[2]["base"], self.svg())

    def test_an_explicit_color_wins(self):
        pluginicon.make(self.dir, glyph=SQUARE, source=SRC, color="16")
        self.assertEqual(self.man()["iconColor"], 16 % len(pluginicon.palette()))

    def test_the_authors_icon_is_left_alone(self):
        with open(os.path.join(self.dir, "logo.png"), "wb") as f:
            f.write(b"\x89PNG")
        self.write({**self.man(), "icon": "logo.png"})
        done, text = pluginicon.make(self.dir, glyph=SQUARE, source=SRC)
        self.assertFalse(done)
        self.assertIn("logo.png", text)
        self.assertEqual(self.man()["icon"], "logo.png")
        self.assertFalse(os.path.exists(os.path.join(self.dir, "icon.svg")))
        self.assertTrue(pluginicon.make(self.dir, glyph=SQUARE, source=SRC, redo=True)[0])
        self.assertEqual(self.man()["icon"], "icon.svg")

    def test_a_glyph_another_plugin_wears_is_refused(self):
        with self.assertRaises(pluginicon.Taken) as got:
            pluginicon.make(self.dir, glyph=SQUARE, source=SRC, others=[("timer", SRC, 3)])
        self.assertIn("timer", str(got.exception))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "icon.svg")))
        # its own earlier icon (the same name: a catalog entry of this very plugin) is not a clash
        self.assertTrue(pluginicon.make(self.dir, glyph=SQUARE, source=SRC, others=[("weather", SRC, 3)])[0])

    def test_a_glyph_only_from_forma_regular_filled_is_placed(self):
        for source in (None, "", "svg:0123456789ab", "icons8:ios-filled/abc123", "icons8:forma-regular-filled/", "https://example.com/logo.svg",
                       "icons8:forma-regular-filled/abc/../x"):
            with self.subTest(source=source):
                with self.assertRaises(pluginicon.Bad) as got:
                    pluginicon.make(self.dir, glyph=SQUARE, source=source)
                self.assertIn("forma-regular-filled", str(got.exception))
                self.assertFalse(os.path.exists(os.path.join(self.dir, "icon.svg")))
        self.assertTrue(pluginicon.make(self.dir, glyph=SQUARE, source="icons8:forma-regular-filled/XGBmC4OAWVmG")[0])

    def test_not_a_glyph(self):
        for bad in ("", "<svg></svg>", '<svg viewBox="0 0 24 24"><text>x</text></svg>'):
            with self.assertRaises(pluginicon.Bad):
                pluginicon.make(self.dir, glyph=bad, source=SRC)


class Command(Folder):
    """hub marketplace icon <folder>: the others are the installed plugins and the icons of the hub's catalogs."""

    def run_main(self, argv, cfg, catalogs=None):
        cfg_path = os.path.join(self.dir, "hub.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        catalogs = catalogs or {}
        out = io.StringIO()
        with mock.patch("core.marketplaces._catalogs", return_value={n: {} for n in catalogs}), \
                mock.patch("core.marketplaces._read", side_effect=lambda s, n, m: (
                    {"entries": [{"name": e, "icon": "icon.svg"} for e in catalogs[n]]}, None)), \
                mock.patch("core.marketplaces.icon", side_effect=lambda s, c, n, e: (catalogs[n][e], ".svg")), \
                redirect_stdout(out):
            code = pluginicon.main(argv, self.dir, cfg_path)
        return code, out.getvalue()

    def installed(self, name, source, color):
        other = os.path.join(self.dir, name)
        os.makedirs(other)
        with open(os.path.join(other, "hub-plugin.json"), "w", encoding="utf-8") as f:
            json.dump({"name": name, "icon": "icon.svg", "iconSource": source, "iconColor": color}, f)
        return {name: {"path": other}}

    def test_a_glyph_of_an_installed_plugin_is_refused(self):
        glyph = os.path.join(self.dir, "g.svg")
        with open(glyph, "w") as f:
            f.write(SQUARE)
        code, out = self.run_main([self.dir, "--glyph", glyph, "--source", SRC],
                                  {"extensions": self.installed("timer", SRC, 0)})
        self.assertEqual(code, 1)
        self.assertIn("timer", out)

    def test_a_glyph_of_a_catalog_entry_is_refused(self):
        glyph = os.path.join(self.dir, "g.svg")
        with open(glyph, "w") as f:
            f.write(SQUARE)
        theirs = pluginicon.tile(SQUARE, 1, SRC).encode()
        code, out = self.run_main([self.dir, "--glyph", glyph, "--source", SRC], {},
                                  catalogs={"agents-hub": {"pomodoro": theirs}})
        self.assertEqual(code, 1)
        self.assertIn("pomodoro", out)

    def test_the_color_skips_the_installed_ones(self):
        code, _ = self.run_main([self.dir], {"extensions": self.installed("timer", "icons8:x/1", 0)})
        self.assertEqual(code, 0)
        self.assertEqual(self.man()["iconColor"], 1)

    def test_a_glyph_from_another_pack_or_with_no_source_is_refused(self):
        glyph = os.path.join(self.dir, "g.svg")
        with open(glyph, "w") as f:
            f.write(SQUARE)
        for argv in ([self.dir, "--glyph", glyph], [self.dir, "--glyph", glyph, "--source", "icons8:ios-filled/abc123"]):
            code, out = self.run_main(argv, {})
            self.assertEqual(code, 1)
            self.assertIn("forma-regular-filled", out)
        self.assertNotIn("icon", self.man())

    def test_a_bad_call_prints_the_usage(self):
        code, out = self.run_main([self.dir, "--color", "red"], {})
        self.assertEqual(code, 2)
        self.assertIn("hub marketplace icon", out)


if __name__ == "__main__":
    unittest.main()
