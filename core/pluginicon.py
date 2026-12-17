"""A plugin's icon made by the hub (`hub marketplace icon <folder>`): a 256 tile in one of a fixed set of colors with a
white glyph of one icon pack (Icons8 Forma Filled Regular, 24 grid) in the middle. The author draws nothing.

The deterministic half lives here: the glyph is cleaned of its own paint, placed into the 192 frame of the tile (24 of
the 32 px the page shows it at), moved toward the middle by its center of mass when it leans aside (a crescent, a
paper plane), painted by the tile's filter; the color is the least used one among the
installed plugins and stays in the manifest. Choosing the glyph by the plugin's meaning is the session's part (the
hub-developer skill): without a glyph the hub's general one goes in. The pack may come from a connected catalog
(`--find`, `--pick`: core/marketplaces.glyph_find, glyph), which reads the index and the one chosen svg and shows nothing else.

One glyph — one plugin: a glyph another installed plugin or any entry of the hub's catalogs already wears is refused
(the general glyph excepted). Where a glyph came from is kept twice: `iconSource` in the manifest and `data-icon-source`
on the svg itself, so a catalog's icon file tells it without the plugin's code.
"""
import json
import math
import os
import re
import shutil
import tempfile

from core import i18n

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pluginicons")
PACK = "forma-regular-filled"
DEFAULT_SOURCE = f"icons8:{PACK}/XGBmC4OAWVmG"   # "Plugin" of the same pack: a plugin with no metaphor of its own
FIELD, TILE = 192.0, 256.0                       # the glyph's frame (24 of 32), the tile
LEAN, KEEP, OVER = FIELD / 30, 1 / 3, FIELD / 24  # a center of mass further aside than LEAN keeps KEEP of the lean,
                                                  # moving the glyph at most OVER (1 px at 32) out of the frame
MANIFEST, ICON, SPARE = "hub-plugin.json", "icon.svg", "app-icon.svg"
FORMA = re.compile(rf"icons8:{PACK}/[\w-]+\Z")        # a glyph comes only from this pack, a service's logo too
ATTR = re.compile(r'\bdata-icon-source="([^"]*)"')


def palette():
    with open(os.path.join(HERE, "palette.json"), encoding="utf-8") as f:
        return json.load(f)


def _data(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


# --- the glyph's outline: path data -> polygons ------------------------------------------------------------------------

_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_TOK = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_ARGS = {"m": 2, "l": 2, "h": 1, "v": 1, "c": 6, "s": 4, "q": 4, "t": 2, "a": 7, "z": 0}
STEPS = 12   # segments per curve: enough for a center of mass and a frame


def _arc(x0, y0, rx, ry, phi, large, sweep, x, y):
    """Points of an SVG arc from (x0, y0) to (x, y), the end included (SVG 1.1 F.6.5)."""
    if not rx or not ry or (x0, y0) == (x, y):
        return [(x, y)]
    rx, ry, c, s = abs(rx), abs(ry), math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (x0 - x) / 2, (y0 - y) / 2
    x1, y1 = c * dx + s * dy, -s * dx + c * dy
    k = x1 * x1 / (rx * rx) + y1 * y1 / (ry * ry)
    if k > 1:
        rx, ry = rx * math.sqrt(k), ry * math.sqrt(k)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    f = math.sqrt(max(0.0, num / (rx * rx * y1 * y1 + ry * ry * x1 * x1))) * (-1 if large == sweep else 1)
    cx1, cy1 = f * rx * y1 / ry, -f * ry * x1 / rx
    cx, cy = c * cx1 - s * cy1 + (x0 + x) / 2, s * cx1 + c * cy1 + (y0 + y) / 2
    a0 = math.atan2((y1 - cy1) / ry, (x1 - cx1) / rx)
    da = math.atan2((-y1 - cy1) / ry, (-x1 - cx1) / rx) - a0
    if sweep and da < 0:
        da += 2 * math.pi
    elif not sweep and da > 0:
        da -= 2 * math.pi
    n = max(2, int(abs(da) / (math.pi / 8)) + 1)
    out = []
    for i in range(1, n + 1):
        a = a0 + da * i / n
        out.append((cx + rx * math.cos(a) * c - ry * math.sin(a) * s, cy + rx * math.cos(a) * s + ry * math.sin(a) * c))
    return out


def _bezier(p, steps=STEPS):
    """Points of a quadratic or cubic Bézier given its control points, without the start."""
    out = []
    for i in range(1, steps + 1):
        t, q = i / steps, list(p)
        while len(q) > 1:
            q = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for a, b in zip(q, q[1:])]
        out.append(q[0])
    return out


class _Pen:
    """Walks path commands: one method per command (lower case), its numbers v already made absolute by the offset o."""

    def __init__(self):
        self.x = self.y = self.sx = self.sy = 0.0
        self.ctrl, self.last, self.cur, self.shapes = None, "", [], []

    def close(self):
        if self.cur:
            self.shapes.append(self.cur)
        self.cur = []

    def _to(self, x, y):
        self.x, self.y, self.ctrl = x, y, None
        self.cur.append((x, y))

    def _mirror(self, kinds):
        c = self.ctrl
        return (2 * self.x - c[0], 2 * self.y - c[1]) if c and self.last.lower() in kinds else (self.x, self.y)

    def _curve(self, pts):
        self.cur += _bezier([(self.x, self.y), *pts])
        self.ctrl, (self.x, self.y) = pts[-2], pts[-1]

    def z(self, v, o):
        self.close()
        self.x, self.y, self.ctrl = self.sx, self.sy, None

    def m(self, v, o):
        self.close()
        self.x, self.y = self.sx, self.sy = v[0] + o[0], v[1] + o[1]
        self.cur, self.ctrl = [(self.x, self.y)], None

    def l(self, v, o):  # noqa: E743
        self._to(v[0] + o[0], v[1] + o[1])

    def h(self, v, o):
        self._to(v[0] + o[0], self.y)

    def v(self, v, o):
        self._to(self.x, v[0] + o[1])

    def c(self, v, o):
        self._curve([(v[k] + o[0], v[k + 1] + o[1]) for k in range(0, 6, 2)])

    def q(self, v, o):
        self._curve([(v[k] + o[0], v[k + 1] + o[1]) for k in range(0, 4, 2)])

    def s(self, v, o):
        self._curve([self._mirror("cs"), (v[0] + o[0], v[1] + o[1]), (v[2] + o[0], v[3] + o[1])])

    def t(self, v, o):
        self._curve([self._mirror("qt"), (v[0] + o[0], v[1] + o[1])])

    def a(self, v, o):
        end = (v[5] + o[0], v[6] + o[1])
        self.cur += _arc(self.x, self.y, v[0], v[1], v[2], bool(v[3]), bool(v[4]), *end)
        self.x, self.y, self.ctrl = end[0], end[1], None


def _split_flags(toks, i):
    """An arc's flags may run into what follows: "0 1015.5" = 0 1 0 15.5 (the tokens from i on are split in place)."""
    for f in (i + 3, i + 4):
        if f < len(toks) and toks[f][:1] in ("0", "1") and len(toks[f]) > 1:   # a flag is one digit: "00.5" = 0 0.5
            toks[f:f + 1] = [toks[f][0], toks[f][1:]]


def polygons(d):
    """Closed polygons of SVG path data (every subpath closes for filling)."""
    toks, pen, i = _TOK.findall(d or ""), _Pen(), 0
    while i < len(toks):
        if toks[i].isalpha():
            cmd, i = toks[i], i + 1
        elif pen.last and pen.last not in "zZ":   # numbers go on with the last command (after M: L)
            cmd = {"M": "L", "m": "l"}.get(pen.last, pen.last)
        else:
            break
        n = _ARGS[cmd.lower()]
        if cmd in "aA":
            _split_flags(toks, i)
        v = toks[i:i + n]
        if len(v) < n or any(t.isalpha() for t in v):
            break
        i += n
        getattr(pen, cmd.lower())([float(t) for t in v], (pen.x, pen.y) if cmd.islower() else (0.0, 0.0))
        pen.last = cmd
    pen.close()
    return [s for s in pen.shapes if len(s) > 2]


def _shape_path(tag, attrs):
    """A circle, ellipse, rect, polygon or polyline as path data (a path stays as it is)."""
    g = {k: v for k, v in re.findall(r'([\w:-]+)="([^"]*)"', attrs)}
    num = lambda k: float(_NUM.match(g.get(k) or "0").group(0)) if _NUM.match(g.get(k) or "0") else 0.0
    if tag == "path":
        return g.get("d", "")
    if tag in ("circle", "ellipse"):
        cx, cy = num("cx"), num("cy")
        rx, ry = (num("r"), num("r")) if tag == "circle" else (num("rx"), num("ry"))
        return f"M{cx - rx} {cy}A{rx} {ry} 0 1 0 {cx + rx} {cy}A{rx} {ry} 0 1 0 {cx - rx} {cy}z"
    if tag == "rect":
        x, y, w, h = num("x"), num("y"), num("width"), num("height")
        return f"M{x} {y}h{w}v{h}h{-w}z"
    pts = _NUM.findall(g.get("points", ""))
    return ("M" + " ".join(pts) + ("z" if tag == "polygon" else "")) if pts else ""


def outline(body):
    """[(polygons, evenodd)] of every shape of a glyph's markup."""
    out = []
    for tag, attrs in re.findall(r"<(path|circle|ellipse|rect|polygon|polyline)\b([^>]*)>", body):
        polys = polygons(_shape_path(tag, attrs))
        if polys:
            out.append((polys, "evenodd" in attrs))
    return out


def measure(shapes, rows=192):
    """(bbox (x0, y0, x1, y1), center of mass (x, y), area) of filled shapes, by horizontal scanlines (nonzero or even-odd per
    shape; overlapping shapes count once per row span they cover)."""
    box = _bbox(shapes)
    if not box:
        return None
    x0, y0, x1, y1 = box
    edges = [_edges(polys) for polys, _ in shapes]
    area = moment = ymoment = 0.0
    h = (y1 - y0) / rows or 1.0
    for r in range(rows):
        y = y0 + (r + 0.5) * h
        spans = [sp for (_, evenodd), es in zip(shapes, edges) for sp in _spans(es, evenodd, y)]
        for s, e in _merge(spans):
            area += (e - s) * h
            moment += (e - s) * h * (s + e) / 2
            ymoment += (e - s) * h * y
    if not area:
        return (x0, y0, x1, y1), ((x0 + x1) / 2, (y0 + y1) / 2), area
    return (x0, y0, x1, y1), (moment / area, ymoment / area), area


def _bbox(shapes):
    pts = [p for polys, _ in shapes for poly in polys for p in poly]
    if not pts:
        return None
    return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)


def _edges(polys):
    """The non-horizontal edges of a shape's closed polygons."""
    return [(a, b) for poly in polys for a, b in zip(poly, poly[1:] + poly[:1]) if a[1] != b[1]]


def _spans(edges, evenodd, y):
    """The filled spans of one shape on the scanline y."""
    cross = sorted((a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1]), 1 if b[1] > a[1] else -1)
                   for a, b in edges if min(a[1], b[1]) <= y < max(a[1], b[1]))
    out, wind, start = [], 0, None
    for cx, w in cross:
        before = (wind % 2) if evenodd else wind
        wind += w
        after = (wind % 2) if evenodd else wind
        if not before and after:
            start = cx
        elif before and not after and start is not None:
            out.append((start, cx))
    return out


def _merge(spans):
    """Overlapping spans as one."""
    merged = []
    for s, e in sorted(spans):
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return merged


# --- the glyph -> the tile ---------------------------------------------------------------------------------------------

class Bad(ValueError):
    """Not a glyph the hub can place."""


# The glyph comes from someone else's plugin and its tile is inline svg in the hub's page: it is parsed and rebuilt from
# an allow list — these shapes with their geometry only; any other element (with all inside it) or attribute is dropped.
SHAPES = {"path", "circle", "ellipse", "rect", "line", "polyline", "polygon", "g"}
GEOMETRY = ("d", "cx", "cy", "r", "rx", "ry", "x", "y", "width", "height", "points", "x1", "y1", "x2", "y2",
            "transform", "fill-rule", "clip-rule")
_VALUE = re.compile(r"[-\w\s.,+()%]*\Z")   # numbers, path commands, transform functions, nonzero/evenodd


def _local(name):
    return name.rsplit("}", 1)[-1] if isinstance(name, str) else ""


def _rebuild(el):
    """An allowed element as markup, its children rebuilt the same way; anything else -> ""."""
    tag = _local(el.tag)
    if tag not in SHAPES:
        return ""
    attrs = "".join(f' {k}="{el.attrib[k]}"' for k in GEOMETRY
                    if k in el.attrib and _VALUE.match(el.attrib[k]))
    inner = "".join(_rebuild(c) for c in el) if tag == "g" else ""
    return f"<{tag}{attrs}>{inner}</{tag}>" if inner else f"<{tag}{attrs}/>"


def clean(svg):
    """(the glyph's markup: its shapes with their geometry only, viewBox (x, y, w, h)). A doctype or an entity, markup
    that is not well-formed xml or a root other than svg is not a glyph."""
    import xml.etree.ElementTree as ET
    text = (svg or "").strip()
    if re.search(r"<!(DOCTYPE|ENTITY)", text, re.I):
        raise Bad(i18n.t("core.pluginicon.bad_glyph"))
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise Bad(i18n.t("core.pluginicon.bad_glyph")) from None
    if _local(root.tag) != "svg":
        raise Bad(i18n.t("core.pluginicon.bad_glyph"))
    nums = _viewbox(root)
    body = "".join(_rebuild(c) for c in root)
    if not outline(body):
        raise Bad(i18n.t("core.pluginicon.bad_glyph"))
    return body, nums


def _viewbox(root):
    """(x, y, w, h) of the svg root's viewBox, else of its width and height; Bad when there is neither."""
    nums = [float(v) for v in _NUM.findall(root.get("viewBox") or "")]
    if len(nums) != 4:
        w, h = (_NUM.match(root.get(k) or "") for k in ("width", "height"))
        nums = [0.0, 0.0, float(w.group(0)), float(h.group(0))] if w and h else []
    if len(nums) != 4 or nums[2] <= 0 or nums[3] <= 0:
        raise Bad(i18n.t("core.pluginicon.bad_glyph"))
    return tuple(nums)


def place(body, vb):
    """The glyph's transform in the tile: (scale, tx, ty). The viewBox fills the 192 frame in the middle; on each axis a
    center of mass further than LEAN from the middle keeps a third of the lean, the glyph leaving the frame by OVER at
    most."""
    (bx0, by0, bx1, by1), (mx, my), _ = measure(outline(body))
    s = FIELD / max(vb[2], vb[3])
    mid, lo, hi = TILE / 2, (TILE - FIELD) / 2 - OVER, (TILE + FIELD) / 2 + OVER
    out = []
    for t, m, a, b in ((mid - s * (vb[0] + vb[2] / 2), mx, bx0, bx1), (mid - s * (vb[1] + vb[3] / 2), my, by0, by1)):
        lean = t + s * m - mid
        if abs(lean) > LEAN:
            t = max(lo - s * a, min(hi - s * b, t - lean * (1 - KEEP)))
        out.append(t)
    return s, out[0], out[1]


def _stops(svg, key, value):
    a, b = (value, value) if isinstance(value, str) else value
    return svg.replace("{{%s}}" % key, a, 1).replace("{{%s}}" % key, b, 1)


def tile(glyph_svg, color, source):
    """The icon's svg: the tile in palette()[color] with the glyph."""
    body, vb = clean(glyph_svg)
    s, tx, ty = place(body, vb)
    c = palette()[color]
    out = _stops(_stops(_data("tile.svg").replace("{{BASE}}", c["base"]), "TOP", c["top"]), "BOTTOM", c["bottom"])
    out = out.replace("{{TRANSFORM}}", f"translate({tx:.2f} {ty:.2f}) scale({s:.4f})").replace("{{ICON_PATHS}}", body)
    safe = re.sub(r'[^\w:/.-]', "", source)
    return out.replace("<svg ", f'<svg data-icon-source="{safe}" ', 1)


def svg_source(data):
    """data-icon-source of an icon file (bytes or str), or None."""
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data or "")
    m = ATTR.search(text[:4096])
    return m.group(1) if m else None


# --- the plugin's folder -----------------------------------------------------------------------------------------------

def _manifest(folder):
    path = os.path.join(folder, MANIFEST)
    try:
        with open(path, encoding="utf-8") as f:
            man = json.load(f)
    except (OSError, ValueError):
        man = None
    if not isinstance(man, dict):
        raise Bad(i18n.t("core.pluginicon.no_manifest", folder=folder))
    return path, man


def next_color(taken, n):
    """The least used palette index among taken ones (ties — the first)."""
    counts = [0] * n
    for c in taken:
        if isinstance(c, int) and not isinstance(c, bool) and 0 <= c < n:
            counts[c] += 1
    return counts.index(min(counts))


def made(man):
    """Is the manifest's icon a tile this module made (an svg with iconColor)? Such a tile carries its own smooth outline
    and edge light, so the page shows it as is, with no box radius or frame of its own."""
    c, icon = man.get("iconColor"), man.get("icon")
    return isinstance(c, int) and not isinstance(c, bool) and isinstance(icon, str) and icon.lower().endswith(".svg")


def make(folder, glyph=None, source=None, color=None, redo=False, others=()):
    """Write the plugin's icon.svg and its manifest fields -> (written, text). others: [(plugin name, iconSource,
    iconColor)] of the hub's other plugins and catalog entries. Raises Bad on a glyph it cannot place and Taken on one
    another plugin wears."""
    if glyph is not None and not FORMA.match(source or ""):
        raise Bad(i18n.t("core.pluginicon.only_forma", pack=PACK))
    _, man = _manifest(folder)
    name = man.get("name")
    have = man.get("icon")
    if not redo and isinstance(have, str) and have and os.path.isfile(os.path.join(folder, have)):
        return False, i18n.t("core.pluginicon.kept", icon=have)
    glyph_svg = glyph if glyph is not None else _data("default.svg")
    source = source or DEFAULT_SOURCE
    others = [o for o in others if o[0] != name]
    _check_free(source, others)
    color = _color(man.get("iconColor"), color, [o[2] for o in others])
    target = _target(folder, have)
    svg = tile(glyph_svg, color, source)
    _check_inside(folder, target)     # both checks before the first write: a refusal leaves the folder as it was
    _check_inside(folder, MANIFEST)
    _write_inside(folder, target, svg)
    man.update(icon=target, iconColor=color, iconSource=source)
    _write_manifest(folder, man)
    return True, i18n.t("core.pluginicon.written", icon=os.path.join(folder, target),
                        color=palette()[color]["name"], source=source)


def _check_free(source, others):
    """Taken when another plugin (others: [(name, iconSource, iconColor)]) wears the glyph; the general one may be worn by many."""
    worn = sorted({o[0] for o in others if o[1] == source}) if source != DEFAULT_SOURCE else []
    if worn:
        raise Taken(i18n.t("core.pluginicon.taken", source=source, by=", ".join(worn)))


def _color(kept, asked, taken):
    """The tile's palette index: the one asked for, else the plugin's own, else the least used one."""
    n = len(palette())
    if asked is not None:
        return int(asked) % n
    if isinstance(kept, int) and not isinstance(kept, bool) and 0 <= kept < n:
        return kept
    return next_color(taken, n)


def _target(folder, have):
    """The file the tile goes to: the svg the manifest's icon already names, else icon.svg, else (icon.svg is another
    file of the plugin, a button's mask for one) app-icon.svg."""
    if isinstance(have, str) and have.lower().endswith(".svg") and "/" not in have and "\\" not in have:
        return have
    return ICON if not os.path.exists(os.path.join(folder, ICON)) else SPARE


def _check_inside(folder, rel):
    """The file folder/rel is safe to write: no part of its way (the file itself too) is a link, and the real path is
    inside the plugin's real folder. A plugin comes from someone else's repo: a link there must not lead a write out."""
    root = os.path.realpath(folder)
    here = folder
    for part in rel.replace("\\", "/").split("/"):
        here = os.path.join(here, part)
        if os.path.islink(here):
            raise Bad(i18n.t("core.pluginicon.link", path=here))
    real = os.path.realpath(os.path.join(folder, rel))
    if not real.startswith(root.rstrip(os.sep) + os.sep):
        raise Bad(i18n.t("core.pluginicon.outside", path=os.path.join(folder, rel), folder=root))


def _write_inside(folder, rel, text):
    """Text into folder/rel through a temporary file of the same folder and os.replace (the target is never opened)."""
    _check_inside(folder, rel)
    path = os.path.join(folder, rel)
    fd, tmp = tempfile.mkstemp(prefix=".icon-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.chmod(tmp, 0o644)
        if os.path.exists(path):
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _write_manifest(folder, man):
    """The manifest back in its own indent."""
    with open(os.path.join(folder, MANIFEST), encoding="utf-8") as f:
        indent = re.search(r"\n([ \t]+)\"", f.read())
    _write_inside(folder, MANIFEST, json.dumps(man, ensure_ascii=False, indent=indent.group(1) if indent else 2) + "\n")


class Taken(Bad):
    """Another plugin wears this glyph."""


def others(state_dir, cfg_path):
    """[(name, iconSource, iconColor)] of the installed plugins (their manifests) and of every entry of the hub's
    catalogs that has an icon file the hub made (its data-icon-source)."""
    from core import catalog, marketplaces
    cfg = catalog.read_settings(cfg_path)
    out = []
    exts = cfg.get("extensions") if isinstance(cfg.get("extensions"), dict) else {}
    for key, ext in exts.items():
        folder = os.path.expanduser(str((ext or {}).get("path") or "")) if isinstance(ext, dict) else ""
        try:
            _, man = _manifest(folder)
        except Bad:
            continue
        out.append((man.get("name") or key, man.get("iconSource"), man.get("iconColor")))
    for cat, meta in sorted(marketplaces._catalogs(cfg).items()):
        got, _ = marketplaces._read(state_dir, cat, meta)
        for e in (got or {}).get("entries", []):
            if e.get("icon") and str(e["icon"]).lower().endswith(".svg"):
                data = marketplaces.icon(state_dir, cfg_path, cat, e["name"])
                src = svg_source(data[0]) if data else None
                if src:
                    out.append((e["name"], src, None))
    return out


USAGE = ("hub marketplace icon <folder> [--glyph <svg> --source icons8:forma-regular-filled/<id> | "
         "--find \"<words>\" | --pick <id>] [--color N] [--redo]")


def _args(argv):
    """(folder arguments, options) of a command line, or None when it is not a valid call."""
    args, opts = [], {}
    it = iter(argv)
    for a in it:
        if a in ("--glyph", "--source", "--color", "--find", "--pick"):
            opts[a] = next(it, None)
        elif a == "--redo":
            opts[a] = True
        else:
            args.append(a)
    chosen = [k for k in ("--glyph", "--find", "--pick") if k in opts]
    color = str(opts.get("--color", "0"))
    if (len(args) != 1 or None in opts.values() or not color.isdecimal() or int(color) >= len(palette())
            or len(chosen) > 1 or ("--source" in opts and chosen != ["--glyph"])
            or ("--find" in opts and not str(opts["--find"]).split())):
        return None
    return args, opts


def _find(state_dir, cfg_path, words):
    """--find: the pack's glyphs that fit the words, printed -> exit code."""
    from core import marketplaces
    found = marketplaces.glyph_find(state_dir, cfg_path, PACK, str(words).split())
    if not found:
        print(i18n.t("core.pluginicon.find_none", words=words, pack=PACK))
        return 1
    print("\n".join(f"{gid}  {name}" for gid, name in found))
    return 0


def _glyph_of(state_dir, cfg_path, opts):
    """(glyph svg or None, source) of --glyph (a file) or --pick (a glyph of the catalogs' pack)."""
    from core import marketplaces
    glyph, source = None, opts.get("--source")
    if "--glyph" in opts:
        with open(os.path.expanduser(opts["--glyph"]), encoding="utf-8") as f:
            glyph = f.read()
    elif "--pick" in opts:
        glyph = marketplaces.glyph(state_dir, cfg_path, PACK, opts["--pick"])
        if glyph is None:
            raise Bad(i18n.t("core.pluginicon.no_pick", id=opts["--pick"], pack=PACK))
        source = f"icons8:{PACK}/{opts['--pick']}"
    return glyph, source


def main(argv, state_dir=None, cfg_path=None):
    """hub marketplace icon … -> exit code. --find lists glyphs of the catalogs' pack, --pick takes one of them."""
    from core import catalog, daemon
    state_dir = state_dir or daemon.default_state_dir()
    cfg_path = cfg_path or catalog.config_path(state_dir)
    parsed = _args(argv)
    if parsed is None:
        print(USAGE)
        return 2
    args, opts = parsed
    try:
        if "--find" in opts:
            return _find(state_dir, cfg_path, opts["--find"])
        glyph, source = _glyph_of(state_dir, cfg_path, opts)
        _, text = make(os.path.abspath(os.path.expanduser(args[0])), glyph=glyph, source=source,
                       color=opts.get("--color"), redo=bool(opts.get("--redo")), others=others(state_dir, cfg_path))
    except (OSError, RuntimeError, ValueError) as e:   # ValueError: Bad, and a --glyph file that is not utf-8 text
        print(f"hub marketplace icon: {e}")
        return 1
    print(text)
    return 0
