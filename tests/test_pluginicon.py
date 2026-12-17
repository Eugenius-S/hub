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
from core import codestore, marketplaces, pluginicon
from tests.test_mpinstall import Base, cat, owl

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

    def test_an_arc_whose_flags_run_into_a_decimal_point_is_read(self):
        # "a10 10 0 10.0 20": flags 1 and 0, then .0 20 (svgo writes arcs so); "0.0" is not one flag
        ring = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                '<path d="M12 2a10 10 0 10.0 20 10 10 0 10.0-20z"/></svg>')
        pluginicon.make(self.dir, glyph=ring, source=SRC)
        tx, ty, _ = transform(self.svg())
        self.assertAlmostEqual(tx, 32.0, places=1)
        self.assertAlmostEqual(ty, 32.0, places=1)

    def test_the_effects_follow_the_soft_alpha_of_the_glyph_not_a_hard_edge(self):
        # an alpha scaled by 127 turns the glyph's antialiased edge into a binary one: the inner shadows and
        # strokes then run along a stair-stepped edge at 32 px
        pluginicon.make(self.dir, glyph=SQUARE, source=SRC)
        for text in (self.svg(), pluginicon._data("tile.svg"), pluginicon._data("default.svg")):
            text = text.decode() if isinstance(text, bytes) else text
            for m in re.finditer(r'<feColorMatrix[^>]*in="SourceAlpha"[^>]*values="([^"]*)"', text):
                values = [float(v) for v in m.group(1).split()]
                self.assertEqual(len(values), 20)
                self.assertLessEqual(values[18], 1.0, m.group(0))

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


HEAD = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 24 24">'
SHAPE = '<path d="M2 2h20v20H2z"/>'
HOSTILE = {   # a glyph comes from someone else's plugin; its tile is inline svg in the hub's page
    "single-quoted handler": f"{HEAD}<path d=\"M2 2h20v20H2z\" onclick='alert(1)'/></svg>",
    "unquoted handler": f"{HEAD}<path d=\"M2 2h20v20H2z\" onload=alert(1) /></svg>",
    "mixed-case handler": f'{HEAD}<path d="M2 2h20v20H2z" OnLoad="alert(1)"/></svg>',
    "javascript link": f'{HEAD}<a href="javascript:alert(1)">{SHAPE}</a></svg>',
    "xlink javascript link": f'{HEAD}<a xlink:href="javascript:alert(1)">{SHAPE}</a></svg>',
    "set": f'{HEAD}{SHAPE}<set attributeName="onclick" to="alert(1)"/></svg>',
    "animate": f'{HEAD}<path d="M2 2h20v20H2z"><animate attributeName="href" values="javascript:alert(1)"/></path></svg>',
    "entity-encoded on name": f'{HEAD}<path d="M2 2h20v20H2z" &#111;nclick="alert(1)"/></svg>',
    "entity declared in a doctype": ('<!DOCTYPE svg [<!ENTITY h "onclick">]>'
                                     f'{HEAD}<path d="M2 2h20v20H2z" title="&h;=alert(1)"/></svg>'),
    "script": f"{HEAD}{SHAPE}<Script>alert(1)</Script><script>alert(1)</script></svg>",
    "foreignObject": (f"{HEAD}{SHAPE}<foreignObject><iframe xmlns='http://www.w3.org/1999/xhtml' "
                      f"src='javascript:alert(1)'/></foreignObject></svg>"),
    "style": f'{HEAD}<style>path{{fill:url(javascript:alert(1))}}</style>{SHAPE}</svg>',
}


class Sanitize(Folder):
    """The glyph is parsed and rebuilt from an allow list: path, circle, ellipse, rect, line, polyline, polygon, g with
    their geometry only. Anything else — handlers in any quoting or case, links, animation, script, foreign content, a
    doctype or an entity — never reaches the tile."""

    def test_nothing_active_survives(self):
        for what, svg in HOSTILE.items():
            with self.subTest(what):
                try:
                    body = pluginicon.clean(svg)[0].lower()   # what goes into the tile (its own frame has links)
                    pluginicon.tile(svg, 0, SRC)
                except pluginicon.Bad:
                    continue          # refused as a whole: fine too
                for bad in ("alert", "javascript", "onclick", "onload", "<script", "<set", "<animate", "<a ",
                            "foreignobject", "iframe", "href", "<!doctype", "<!entity"):
                    self.assertNotIn(bad, body, what)

    def test_a_doctype_or_an_entity_is_refused(self):
        for what in ("entity-encoded on name", "entity declared in a doctype"):
            with self.subTest(what), self.assertRaises(pluginicon.Bad):
                pluginicon.clean(HOSTILE[what])

    def test_the_shapes_stay_with_their_geometry_only(self):
        svg = (f'{HEAD}<g transform="translate(1 1)" class="x" style="fill:red"><path d="M2 2h20v20H2z" '
               f'fill-rule="evenodd" clip-rule="evenodd" fill="#123" stroke="#000" data-x="1" id="p"/>'
               f'<circle cx="12" cy="12" r="3" opacity=".5"/><text>t</text></g></svg>')
        body, vb = pluginicon.clean(svg)
        self.assertEqual(vb, (0.0, 0.0, 24.0, 24.0))
        self.assertEqual(body, '<g transform="translate(1 1)"><path d="M2 2h20v20H2z" fill-rule="evenodd" '
                               'clip-rule="evenodd"/><circle cx="12" cy="12" r="3"/></g>')

    def test_a_pack_glyph_draws_as_before(self):
        before = pluginicon.tile(SQUARE, 0, SRC)
        self.assertIn('<path d="M2 2h20v20H2z"/>', before)
        self.assertEqual(transform(before), (32.0, 32.0, 8.0))   # 24 viewBox into the 192 frame, in the middle
        body, _ = pluginicon.clean(pluginicon._data("default.svg"))
        self.assertTrue(pluginicon.outline(body))


class Links(Folder):
    """A plugin's folder comes from someone else's repo: a link in it must not lead the hub's write out of the folder."""

    def setUp(self):
        super().setUp()
        self.out = tempfile.mkdtemp()
        self.addCleanup(platforms.current.rmtree, self.out)
        self.outer = os.path.join(self.out, "keep.txt")
        with open(self.outer, "w", encoding="utf-8") as f:
            f.write("α")

    def link(self, target, at):
        try:
            os.symlink(target, at, target_is_directory=os.path.isdir(target))
        except (OSError, NotImplementedError):
            self.skipTest("this system cannot make a symlink here")

    def outside_untouched(self):
        with open(self.outer, encoding="utf-8") as f:
            self.assertEqual(f.read(), "α")
        self.assertEqual(os.listdir(self.out), ["keep.txt"])

    def test_an_icon_svg_that_links_outside_is_refused_and_nothing_outside_changes(self):
        self.link(self.outer, os.path.join(self.dir, "icon.svg"))
        self.write({**self.man(), "icon": "icon.svg"})
        before = self.man()
        with self.assertRaises(pluginicon.Bad) as caught:
            pluginicon.make(self.dir, glyph=SQUARE, source=SRC, redo=True)
        self.assertIn("link", str(caught.exception))
        self.outside_untouched()
        self.assertEqual(self.man(), before)

    def test_an_icon_svg_the_manifest_names_that_links_inside_the_folder_is_refused_too(self):
        with open(os.path.join(self.dir, "real.svg"), "w", encoding="utf-8") as f:
            f.write("<svg/>")
        self.link(os.path.join(self.dir, "real.svg"), os.path.join(self.dir, "icon.svg"))
        self.write({**self.man(), "icon": "icon.svg"})
        with self.assertRaises(pluginicon.Bad):
            pluginicon.make(self.dir, glyph=SQUARE, source=SRC, redo=True)
        with open(os.path.join(self.dir, "real.svg"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "<svg/>")

    def test_the_spare_icon_that_links_outside_is_refused_too(self):
        with open(os.path.join(self.dir, "icon.svg"), "w", encoding="utf-8") as f:
            f.write("<svg/>")
        self.link(self.outer, os.path.join(self.dir, "app-icon.svg"))
        with self.assertRaises(pluginicon.Bad):
            pluginicon.make(self.dir, glyph=SQUARE, source=SRC)
        self.outside_untouched()

    def test_a_manifest_that_links_outside_is_refused_and_no_icon_is_left_behind(self):
        outer = os.path.join(self.out, "hub-plugin.json")
        os.replace(os.path.join(self.dir, "hub-plugin.json"), outer)
        self.link(outer, os.path.join(self.dir, "hub-plugin.json"))
        with open(outer, encoding="utf-8") as f:
            before = f.read()
        with self.assertRaises(pluginicon.Bad):
            pluginicon.make(self.dir, glyph=SQUARE, source=SRC)
        with open(outer, encoding="utf-8") as f:
            self.assertEqual(f.read(), before)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "icon.svg")))

    def test_a_folder_on_the_way_that_links_outside_is_refused(self):
        self.link(self.out, os.path.join(self.dir, "art"))
        with self.assertRaises(pluginicon.Bad) as caught:
            pluginicon._write_inside(self.dir, "art/icon.svg", "<svg/>")
        self.assertIn("link", str(caught.exception))
        self.outside_untouched()

    def test_a_target_whose_real_path_leaves_the_folder_is_refused(self):
        with self.assertRaises(pluginicon.Bad) as caught:
            pluginicon._write_inside(self.dir, "../" + os.path.basename(self.out) + "/icon.svg", "<svg/>")
        self.assertIn(self.dir, str(caught.exception))
        self.outside_untouched()

    def test_a_folder_named_like_the_plugins_with_a_longer_name_is_not_inside_it(self):
        twin = self.dir + "-twin"
        os.makedirs(twin)
        self.addCleanup(platforms.current.rmtree, twin)
        with self.assertRaises(pluginicon.Bad):
            pluginicon._write_inside(self.dir, "../" + os.path.basename(twin) + "/icon.svg", "<svg/>")
        self.assertEqual(os.listdir(twin), [])

    def test_the_command_says_why_and_exits_with_an_error(self):
        self.link(self.outer, os.path.join(self.dir, "icon.svg"))
        self.write({**self.man(), "icon": "icon.svg"})
        out = io.StringIO()
        with mock.patch("core.pluginicon.others", return_value=[]), redirect_stdout(out):
            code = pluginicon.main([self.dir, "--glyph", self.glyph_file(), "--source", SRC, "--redo"], self.dir, os.path.join(self.dir, "hub.json"))
        self.assertEqual(code, 1)
        self.assertIn("is a link", out.getvalue())
        self.outside_untouched()

    def glyph_file(self):
        path = os.path.join(self.dir, "glyph.svg")
        with open(path, "w", encoding="utf-8") as f:
            f.write(SQUARE)
        return path

    def test_a_plain_write_goes_through_a_temporary_file_and_leaves_none_behind(self):
        pluginicon._write_inside(self.dir, "icon.svg", "<svg/>")
        pluginicon._write_inside(self.dir, "icon.svg", "<svg id='2'/>")
        self.assertEqual(self.svg(), "<svg id='2'/>")
        self.assertEqual(sorted(os.listdir(self.dir)), ["hub-plugin.json", "icon.svg"])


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
        code, out = self.run_main([self.dir, "--glyph", glyph, "--source", SRC, "--redo"],
                                  {"extensions": self.installed("timer", SRC, 0)})
        self.assertEqual(code, 1)
        self.assertIn("timer", out)

    def test_a_glyph_of_a_catalog_entry_is_refused(self):
        glyph = os.path.join(self.dir, "g.svg")
        with open(glyph, "w") as f:
            f.write(SQUARE)
        theirs = pluginicon.tile(SQUARE, 1, SRC).encode()
        code, out = self.run_main([self.dir, "--glyph", glyph, "--source", SRC, "--redo"], {},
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


PACK = "glyphs/forma-regular-filled"


def row(gid, name, common="", category=("Tools",), sub=("Misc",)):
    return {"id": gid, "name": name, "commonName": common or name.lower(), "category": list(category),
            "subcategory": list(sub)}


class Pack(Base):
    """A catalog may carry a glyph pack (glyphs/forma-regular-filled: index.json and <id>.svg): `--find` lists what the
    index offers that has its svg here, `--pick` takes one svg of it as the glyph. The pack goes nowhere else; the test
    pack is a tiny fake one."""

    def setUp(self):
        super().setUp()
        self.folder = tempfile.mkdtemp()
        self.addCleanup(platforms.current.rmtree, self.folder)
        with open(os.path.join(self.folder, "hub-plugin.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "weather", "version": "1.0.0", "description": "The weather", "web": "main.js"}, f)
        rows = [row("door11", "Door", category=("Home",)), row("lock22", "Padlock", "--lock", sub=("Security",)),
                row("nosvg3", "Doorbell")] + [row(f"bulk{i:02d}", f"Bulk {i}") for i in range(12)]
        files = {f"{PACK}/index.json": {"platform": "forma-regular-filled", "count": len(rows), "icons": rows},
                 f"{PACK}/door11.svg": SQUARE, f"{PACK}/lock22.svg": WIDE}
        files.update({f"{PACK}/bulk{i:02d}.svg": SQUARE for i in range(12)})
        self.src.commit(cat(owl()), files)
        lines, ok = marketplaces.update(self.hub.state, self.hub.cfg_path, "shop")
        self.assertTrue(ok, lines)

    def run_main(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = pluginicon.main([self.folder, *argv], self.hub.state, self.hub.cfg_path)
        return code, out.getvalue()

    def man(self):
        with open(os.path.join(self.folder, "hub-plugin.json"), encoding="utf-8") as f:
            return json.load(f)

    def blobs(self, call):
        """The svg files of the pack the core read through git while `call` ran."""
        real, seen = codestore.git, []

        def spy(*a, **k):
            if "cat-file" in a and "blob" in a and a[-1].endswith(".svg"):
                seen.append(a[-1])
            return real(*a, **k)
        with mock.patch.object(codestore, "git", spy):
            out = call()
        return out, seen

    def test_find_lists_matches_by_name_and_tags_that_have_their_svg(self):
        (code, out), seen = self.blobs(lambda: self.run_main("--find", "door"))
        self.assertEqual(code, 0)
        self.assertIn("door11", out)
        self.assertIn("Door", out)
        self.assertNotIn("nosvg3", out)      # in the index, no svg here: it cannot be picked
        self.assertNotIn("lock22", out)
        self.assertEqual(seen, [])           # a search reads the index and the file list, no svg
        code, out = self.run_main("--find", "security padlock")   # every word, in the name or the tags
        self.assertIn("lock22", out)
        self.assertNotIn("door11", out)

    def test_find_gives_at_most_ten_and_says_when_nothing_fits(self):
        code, out = self.run_main("--find", "bulk")
        self.assertEqual((code, len(out.strip().splitlines())), (0, 10))
        code, out = self.run_main("--find", "zeppelin")
        self.assertEqual(code, 1)
        self.assertIn("zeppelin", out)

    def test_pick_takes_the_one_svg_as_the_glyph_with_its_source(self):
        (code, out), seen = self.blobs(lambda: self.run_main("--pick", "lock22"))
        self.assertEqual(code, 0, out)
        man = self.man()
        self.assertEqual((man["iconSource"], man["icon"]), ("icons8:forma-regular-filled/lock22", "icon.svg"))
        with open(os.path.join(self.folder, "icon.svg"), encoding="utf-8") as f:
            svg = f.read()
        self.assertEqual(pluginicon.svg_source(svg), "icons8:forma-regular-filled/lock22")
        self.assertEqual(seen, [f"{self.hub_commit()}:{PACK}/lock22.svg"])   # one svg, no other
        self.assertEqual(sorted(os.listdir(self.folder)), ["hub-plugin.json", "icon.svg"])

    def hub_commit(self):
        return self.hub.cfg()["marketplaces"]["shop"]["commit"]

    def test_pick_of_an_unknown_id_or_one_with_no_svg_is_a_plain_refusal(self):
        for bad in ("nosvg3", "nobody", "../index", "a/b", ""):
            code, out = self.run_main("--pick", bad)
            self.assertEqual(code, 1, bad)
            self.assertIn("hub marketplace icon", out)
        self.assertNotIn("icon", self.man())

    def test_pick_keeps_one_glyph_one_plugin(self):
        self.assertEqual(self.run_main("--pick", "door11")[0], 0)
        cfg = self.hub.cfg()
        cfg["extensions"] = {"weather": {"path": self.folder}}      # the first plugin is installed now
        with open(self.hub.cfg_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        other = tempfile.mkdtemp()
        self.addCleanup(platforms.current.rmtree, other)
        with open(os.path.join(other, "hub-plugin.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "twin", "version": "1.0.0", "description": "x", "web": "main.js"}, f)
        out = io.StringIO()
        with redirect_stdout(out):
            code = pluginicon.main([other, "--pick", "door11"], self.hub.state, self.hub.cfg_path)
        self.assertEqual(code, 1)
        self.assertIn("weather", out.getvalue())
        self.assertEqual(self.run_main("--pick", "door11", "--redo")[0], 0)   # the same plugin remakes its own icon

    def test_a_bad_call_prints_the_usage(self):
        glyph = os.path.join(self.folder, "g.svg")
        for argv in (["--find"], ["--pick"], ["--find", "door", "--pick", "door11"], ["--pick", "door11", "--glyph", glyph],
                     ["--pick", "door11", "--source", "icons8:forma-regular-filled/door11"]):
            code, out = self.run_main(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("--pick", out)

    def test_an_index_that_is_not_a_list_of_rows_is_no_pack_not_a_crash(self):
        # a catalog's file: a number or an unhashable id must not throw out of --find
        for bad in ({"icons": 5}, True, [{"id": ["door11"], "name": "Door"}], [{"id": {"x": 1}}]):
            self.src.commit(cat(owl()), {f"{PACK}/index.json": bad})
            lines, ok = marketplaces.update(self.hub.state, self.hub.cfg_path, "shop")
            self.assertTrue(ok, lines)
            code, out = self.run_main("--find", "door")
            self.assertEqual(code, 1, (bad, out))

    def test_a_glyph_file_that_is_not_text_is_a_plain_refusal(self):
        glyph = os.path.join(self.folder, "g.png")
        with open(glyph, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n\xff\xfe")
        code, out = self.run_main("--glyph", glyph, "--source", "icons8:forma-regular-filled/door11")
        self.assertEqual(code, 1, out)
        self.assertIn("hub marketplace icon", out)

    def test_a_color_outside_the_palette_prints_the_usage(self):
        n = len(pluginicon.palette())
        self.assertEqual(self.run_main("--color", str(n))[0], 2)
        self.assertEqual(self.run_main("--color", str(n - 1))[0], 0)

    def test_the_pack_is_not_shown_served_or_kept_anywhere_else(self):
        marketplaces.update(self.hub.state, self.hub.cfg_path, "shop")
        shown = json.dumps(marketplaces.page(self.hub.state, self.hub.cfg_path))
        self.assertNotIn("door11", shown)
        self.assertNotIn("glyphs", shown)
        self.assertIsNone(marketplaces.icon(self.hub.state, self.hub.cfg_path, "shop", f"{PACK}/door11.svg"))
        self.assertEqual(self.run_main("--pick", "door11")[0], 0)
        for base, _, names in os.walk(self.folder):
            for n in names:   # the plugin gets its tile, not the pack's file
                with open(os.path.join(base, n), encoding="utf-8") as f:
                    self.assertNotIn("door11.svg", f.read())
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.assertFalse(os.path.exists(os.path.join(repo, "glyphs")))


if __name__ == "__main__":
    unittest.main()
