"""The engines a hub runs its sessions on — Claude Code and Codex — and which of them this hub has (the spec "two
engines in one hub", d3155086). The core asks these functions instead of comparing hub.json "host" or HUB_CODEX itself:
one answer to "which kind of hub is this", whoever asks.

The facts of each engine go into ENGINES only when a check that needs them moves here (a field nobody reads is not
kept). No I/O at import, nothing is started: every function takes the settings or the event it judges.

Which engines a hub has is still the earlier settings (slice 1 of the spec): hub.json "host": "codex" — the whole hub
on Codex; the environment HUB_CODEX=1 — Codex next to Claude; otherwise Claude only. The setting "engines" comes with
the mixed host for every hub (slice 4) and reads into the same answer."""
import collections
import os

Engine = collections.namedtuple("Engine", "id label")

CLAUDE, CODEX = "claude", "codex"
ENGINES = {
    CLAUDE: Engine(CLAUDE, "Claude Code"),
    CODEX: Engine(CODEX, "Codex"),
}


def enabled(cfg, env=None):
    """(main, allowed) of a hub — the engine of the hub itself and of a new session that names none, and the engines it
    may start (a tuple, the main one first). "host": "codex" wins over HUB_CODEX, as the host is built
    (core/daemon.make_host): a hub entirely on Codex has no claude half."""
    env = os.environ if env is None else env
    if (cfg if isinstance(cfg, dict) else {}).get("host") == CODEX:
        return CODEX, (CODEX,)
    if env.get("HUB_CODEX") == "1":
        return CLAUDE, (CLAUDE, CODEX)
    return CLAUDE, (CLAUDE,)


def main(cfg, env=None):
    """The hub's main engine (enabled's first)."""
    return enabled(cfg, env)[0]


def allows(cfg, engine, env=None):
    """Whether the hub may start sessions on this engine."""
    return engine in enabled(cfg, env)[1]


def only(cfg, engine, env=None):
    """Whether this engine is the hub's one and only (a hub entirely on Codex: no claude is needed, installed or
    probed)."""
    return enabled(cfg, env)[1] == (engine,)


def label(engine):
    """The engine's name for people ("Claude Code", "Codex"); an unknown id — as it is."""
    got = ENGINES.get(engine)
    return got.label if got else str(engine)
