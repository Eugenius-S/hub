"""One listed model in the snapshot's commands (core/modellist, spec d3193556): its name (titles), the engine's words on
it (descriptions) and, for a Claude Code alias, the model id it stands for now (resolved). The model menu names an alias's
row by the list and says when a session still runs an older model until a restart: Claude Code updated, opus stands for a
newer model, the session started before keeps the one it was started on."""


def put(out, key, m):
    """The entry m of an engine's list into out under key (the id the menu offers)."""
    out.setdefault("titles", {})[key] = m["title"]
    if m.get("description"):
        out.setdefault("descriptions", {})[key] = m["description"]
    if m.get("resolved"):
        out.setdefault("resolved", {})[key] = m["resolved"]
