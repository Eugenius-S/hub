# A plugin's icon

The hub makes it, as soon as the plugin exists; the core does the drawing (`hub marketplace icon`, EXTENDING.md "An icon
the hub makes"), you pick the glyph.

1. Read what the plugin does (`description`, `why`, README). A plugin about a known service (Telegram, GitHub, Figma,
   Slack and the like) wears that service's recognizable logo from the pack: search by the service's name. A metaphor
   only when the pack has no such logo or the plugin is not about a service: name its job in 1–2 English words.
   Common ones: voice → microphone, schedule → calendar, terminal → console, stats → bar chart, cleanup → broom, images → magic wand,
   links → link, sound → speaker, mail → email, files → folder, quiet → moon, pin → pin.
2. Icons8 MCP `search_icons` with platform `forma-regular-filled`. Look at several hits and take the one that says the
   plugin's job best, not the first one; nothing fits — another word.
3. `get_icon_svg` with its id into a file, then
   `hub marketplace icon <plugin folder> --glyph <file> --source icons8:forma-regular-filled/<id>`.
4. "taken": another plugin of this hub or of its catalogs wears that glyph — take the next candidate.
5. No Icons8 MCP, or three searches found nothing that fits — `hub marketplace icon <plugin folder>`: the shared glyph.

An icon the author drew stays. `--redo` remakes the hub's one; its color stays (`--color N` picks another of the 15).
Publish the plugin's update as usual: the icon file and the manifest's `icon`, `iconColor`, `iconSource` go with it.
