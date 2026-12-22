"""`hub engines` — the engines of this hub (spec d3155086 §3.3): which are on, which is the main one (the hub itself,
the system sessions, the core's own model and a new session with no model of its own run on it), whether its program
is found and how many sessions are on it.

    hub engines                 the list (anyone)
    hub engines allow <engine>  turn an engine on (the owner)
    hub engines deny <engine>   turn it off: new launches on it are closed, its sessions sleep (the owner; not the main one)
    hub engines main <engine>   the main engine (the owner; turns it on too)
    hub engines source <engine> pinned|local   where its program comes from (the owner; core/enginesource)

The setting is hub.json "engines": {"default": …, "allowed": […]} (core/engines.enabled); "host" is kept in step with
it, so that a core before it, after a rollback, comes up on the same main engine: "codex" for a main Codex, none
otherwise."""
import os
import shutil
import sys

from core import catalog, enginesource, engines, i18n


def write(path, main, allowed):
    """hub.json: "engines" and "host" in step with it (a core before this one reads "host"). The first time: the executor
    pairs without an engine go under the engine they were written for, before "host" changes (modelrule)."""
    from core import modelrule
    with catalog.edit_settings(path) as cfg:
        moved = modelrule.moved_under_engine(cfg)
        if moved is not cfg:
            cfg["executors"] = moved["executors"]
        cfg["engines"] = {"default": main, "allowed": list(allowed)}
        if main == engines.CODEX:
            cfg["host"] = engines.CODEX
        else:
            cfg.pop("host", None)


def found(engine, state_dir):
    """The program of an engine this hub would run, or None."""
    if engine == engines.CODEX:
        from hosts.codex import codex_bin
        got = codex_bin(state_dir)
        return got if got and (os.path.isfile(got) or shutil.which(got)) else None
    from core import ownclaude
    got = (ownclaude.command() or [""])[0]
    return got if got and (os.path.isfile(got) or shutil.which(got)) else None


def current(cfg, state):
    """(main, allowed) as the running core has them. The "engines" section or "host" of hub.json decide by themselves;
    without them HUB_CODEX=1 of the core's own environment does, and this shell may not have it (a service's
    environment): then the core's record (engines.set) says it — writing the section from this shell's view would turn
    Codex off."""
    if engines.enabled(cfg, env={}) == engines.enabled(cfg, env={"HUB_CODEX": "1"}) or not (state or {}).get("engines"):
        return engines.enabled(cfg)
    from core import reducer
    return reducer.hub_engines(state)


def rows(cfg, state, state_dir):
    """One row per engine: (engine, on, main, program or None, sessions on it)."""
    main, allowed = current(cfg, state)
    count = {}
    for sess in ((state or {}).get("sessions") or {}).values():
        if sess.get("state") != "removed":
            e = sess.get("engine") or engines.CLAUDE
            count[e] = count.get(e, 0) + 1
    return [(e, e in allowed, e == main, found(e, state_dir), count.get(e, 0)) for e in engines.ENGINES]


def listing(state_dir, state):
    """`hub engines`: a line per engine — on or off, the main one, its program, its sessions, "local" when chosen."""
    cfg = catalog.config_or_last(state_dir)
    for engine, on, is_main, program, n in rows(cfg, state, state_dir):
        bits = [i18n.t("cli.engines.on" if on else "cli.engines.off")]
        if is_main:
            bits.append(i18n.t("cli.engines.main"))
        bits.append(program or i18n.t("cli.engines.missing"))
        bits.append(i18n.t("cli.engines.sessions", count=n))
        if on and enginesource.setting(engine, state_dir, cfg) == enginesource.LOCAL:   # "pinned" prints as before
            bits.append(i18n.t("cli.engines.source_local"))
        print(f"{engines.label(engine)}: " + " · ".join(bits))
    return 0


def main(rest, state_dir, state, me=None, path=None, put=None):
    path = path or catalog.config_path(state_dir)
    names = ", ".join(engines.ENGINES)
    if not rest:
        return listing(state_dir, state)
    if rest[0] == "source":
        return source(rest[1:], state_dir, me, path)
    if len(rest) != 2 or rest[0] not in ("allow", "deny", "main"):
        print(i18n.t("cli.engines.usage", names=names), file=sys.stderr)
        return 2
    what, engine = rest
    if engine not in engines.ENGINES:
        print(i18n.t("cli.engines.unknown", engine=engine, names=names), file=sys.stderr)
        return 2
    if me:
        print(i18n.t("cli.engines.owner_only"), file=sys.stderr)
        return 1
    refused, main_now, allowed, restart = change(what, engine, state_dir, state, path, put)
    if refused:
        print(i18n.t(refused, label=engines.label(engine)), file=sys.stderr)
        return 1
    print(i18n.t("cli.engines.done", allowed=", ".join(engines.label(e) for e in allowed), main=engines.label(main_now)))
    if restart:
        print(i18n.t("cli.engines.restart"))
    return 0


def source(rest, state_dir, me, path):
    """`hub engines source <engine> pinned|local` — where the engine's program comes from (core/enginesource; the owner's,
    as «Settings → Accounts»): the next launch takes it, running sessions keep theirs."""
    if len(rest) != 2 or rest[0] not in engines.ENGINES or rest[1] not in enginesource.CHOICES:
        print(i18n.t("cli.engines.source_usage", names=", ".join(engines.ENGINES)), file=sys.stderr)
        return 2
    if me:
        print(i18n.t("cli.engines.owner_only"), file=sys.stderr)
        return 1
    engine, value = rest
    with catalog.edit_settings(path) as cfg:
        cfg[enginesource.KEYS[engine]] = value
    got = enginesource.status(engine, state_dir)
    print(i18n.t("cli.engines.source_done", label=engines.label(engine), path=got["path"] or "-",
                 version=got["version"] or "?"))
    if got["reason"]:   # "local" not taken: why, and what runs instead
        print(i18n.t({"env": "cli.doctor.source_env", "old": "cli.doctor.source_old"}.get(got["reason"], "cli.doctor.source_missing"),
                     var=enginesource.ENV[engine], floor=got.get("floor") or "", path=got["path"] or "-"))
    return 0


def change(what, engine, state_dir, state, path=None, put=None):
    """allow | deny | main of one engine — `hub engines` and «Settings → Engines» (the owner's; the caller checks):
    -> (the refusal's catalog key or None, main, allowed, a restart was asked). The main engine is not turned off. A host built
    entirely on Codex takes Claude Code on with a new process: a soft restart is asked (after the turns)."""
    path = path or catalog.config_path(state_dir)
    main_now, allowed = current(catalog.config_or_last(state_dir), state)
    # the running host is built entirely on Codex: it has no claude half (core/daemon.make_host, engines.set says so)
    whole = bool(((state or {}).get("engines") or {}).get("codex_only_host"))
    allowed = list(allowed)
    if what == "deny":
        if engine == main_now:
            return "cli.engines.main_off", main_now, tuple(allowed), False
        allowed = [e for e in allowed if e != engine]
    else:
        allowed += [] if engine in allowed else [engine]
        main_now = engine if what == "main" else main_now
    allowed = [main_now] + [e for e in allowed if e != main_now]
    write(path, main_now, allowed)
    restart = False
    if whole and engines.CLAUDE in allowed and put:   # the host takes Claude Code on with a new process: after the turns
        restart = bool(put("hub.restart_requested", None, {"parts": [], "now": False, "why": i18n.t("cli.engines.restart")}))
    return None, main_now, tuple(allowed), restart
