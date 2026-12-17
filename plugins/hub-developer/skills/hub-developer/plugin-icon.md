# A plugin's icon

Make or remake one when the owner asks for a plugin's icon: the core does the drawing (`hub marketplace icon`,
EXTENDING.md "An icon the hub makes"), you pick the glyph.

## What a right icon is

- A tile drawn for 32 px: that is the size Settings → Plugins shows it at. The svg is 256 × 256; 8 svg units are 1 px.
- The glyph sits in a 24 px frame in the middle of the tile (192 of 256), 4 px of tile around it; the core scales it in
  and centers it by its weight, you do not move it by hand.
- The glyph is one Icons8 Forma Regular Filled icon (`forma-regular-filled`), white; its own colors and strokes are
  dropped. Only from this pack, a service's logo too: the command refuses any other `--source`.
- The tile is one of the 15 colors of `core/pluginicons/palette.json`: a base with a gradient light at the top and the
  bottom. No other color, no second glyph, no text, no badge.
- Shadow and edge light are drawn for 32 px: the core's tile has them, do not add your own. An icon comes only from the
  generator, never drawn by hand: its effects are built from the glyph's soft alpha (no scaling of the alpha to a hard
  0/1 edge, no `127` in a `feColorMatrix` on `SourceAlpha`), so the edge stays smooth; the glyph is 24 of 32 px.
- The page draws such a tile as it is, without its own radius, frame or backing (the `tile` flag: an svg the hub made,
  with `iconColor` in the manifest), so its outline and light are not cut off.
- Bigger than 32 (a catalog card, a store page) only by scaling the same 32 px tile; do not redraw it with a thinner glyph or
  more detail for a bigger size.

## Making one

1. Read what the plugin does (`description`, `why`, README). A plugin about a known service (Telegram, GitHub, Figma,
   Slack and the like) wears that service's logo from the pack: search by the service's name. A metaphor from the same
   pack only when it has no such logo or the plugin is not about a service: name its job in 1–2 English words. Never
   another pack or style, an svg from the service's site, or a drawing of your own, even for a logo.
   Common ones: voice → microphone, schedule → calendar, terminal → console, stats → bar chart, cleanup → broom, images → magic wand,
   links → link, sound → speaker, mail → email, files → folder, quiet → moon, pin → pin.
2. Icons8 MCP `search_icons` with platform `forma-regular-filled`. Look at several hits and take the one that says the
   plugin's job best, not the first one; nothing fits — another word. Prefer a glyph that reads as a solid shape: thin
   lines and small holes vanish at 24 px.
3. `get_icon_svg` with its id into a file, then
   `hub marketplace icon <plugin folder> --glyph <file> --source icons8:forma-regular-filled/<id>`.
   A service's logo: add `--color N`, the palette color nearest the brand's own (0 orange, 1 violet, 2 azure, 3 lime,
   4 sky, 5 pink, 6 turquoise, 7 orchid, 8 indigo, 9 slate, 10 greige, 11 emerald, 12 coral, 13 pear, 14 sage; a blue
   brand — 2, a black or dark one — 9); it wins over the hub's own pick. A monochrome brand — no `--color`.
4. "taken": another plugin of this hub or of its catalogs wears that glyph — take the next candidate.
5. No Icons8 MCP: a connected catalog may carry the same pack (`glyphs/forma-regular-filled/`). Search it:
   `hub marketplace icon <plugin folder> --find "<1–2 English words>"` (up to 10 lines: id and name; only glyphs whose
   svg is in the catalog), several searches as in step 2; then `hub marketplace icon <plugin folder> --pick <id>`
   (the source and "taken" work as with `--glyph`; add `--color N` for a logo). The pack is licensed: take only the one
   svg through `--pick`, never copy, list or send the files of the pack anywhere. The plugin's repo gets only the
   finished tile (`icon.svg` with its one glyph): that is a use of the icon. The pack, its svg files and `index.json`
   never go into a plugin's repo.
6. Neither the MCP nor a pack in a catalog, or three searches found nothing that fits — `hub marketplace icon <plugin folder>`:
   the shared glyph.

An icon the author drew stays. When the owner asks to remake an older icon the hub made (`iconColor` in the manifest, drawn before the 24-of-32 frame)
remake it with `--redo`: the same command with the same `--glyph` and `--source` (without `--glyph` it puts the shared
glyph); its color stays (`--color N` picks another of the 15). `--redo` overwrites any icon, so not on one the author
drew.

## Checking it

Look at the svg at 32 px and at 64 px, each on a light and on a dark background (`hub shot` of a small html page with the
four, or the plugin row in Settings → Plugins in both themes). Right: the glyph reads at 32 at a glance, it is not
touching the tile's edge, it looks the same weight as the other plugins' tiles, and at 64 nothing looks blurry or
off-center. Wrong glyph (unclear at 32, too thin, looks like another plugin's) — pick another and run the command
again with `--redo`.

The icon reaches other hubs with the plugin's next update, when the owner releases it (raise its version as usual):
the icon file and the manifest's `icon`, `iconColor`, `iconSource` go with it.
