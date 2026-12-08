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
import re

Engine = collections.namedtuple("Engine", "id label")

CLAUDE, CODEX = "claude", "codex"
ENGINES = {
    CLAUDE: Engine(CLAUDE, "Claude Code"),
    CODEX: Engine(CODEX, "Codex"),
}
# session models (owner decision 2026-10-05: the ability to change the model for anyone): Claude Code itself
# understands a short name as the latest model of the family; a full id `claude-…` is used as is
CLAUDE_MODELS = ("opus", "sonnet", "fable", "haiku")
CODEX_PREFIX = "codex/"   # a Codex model is codex/<its id> (core/codexcli: model/list)
MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")   # a Codex model's id


def enabled(cfg, env=None):
    """(main, allowed) of a hub — the engine of the hub itself and of a new session that names none, and the engines it
    may start (a tuple, the main one first). hub.json "engines": {"default", "allowed"} (hub engines, «Settings →
    Engines»); a section that is not whole (an unknown engine only, the main one not allowed) is not taken — the
    earlier settings decide, as with no section: "host": "codex" wins over HUB_CODEX, as the host is built
    (core/daemon.make_host): a hub entirely on Codex has no claude half."""
    env = os.environ if env is None else env
    own = (cfg if isinstance(cfg, dict) else {}).get("engines")
    if isinstance(own, dict) and isinstance(own.get("allowed"), list):
        allowed = list(dict.fromkeys(e for e in own["allowed"] if isinstance(e, str) and e in ENGINES))
        main = own.get("default")
        if main in allowed:
            return main, (main, *(e for e in allowed if e != main))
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


def model_engine(model, allowed, pairs=False):
    """The engine a session named `model` runs on at a hub with the engines `allowed`, or None — the hub does not take
    the name. codex/<id> — Codex, where the hub has it; a Claude name (a family or claude-…) — Claude where the hub has
    it, and on a hub without Claude — Codex, which runs its own model for it (hosts/codex.CodexHost.pick). pairs: an
    executor pair of a hub entirely on Codex (core/modelrule.model_ok) — a Claude name is refused there (the host would
    run the hub's model silently) and the id must have Codex's form. Empty and "default" name no model: None."""
    model = str(model or "")
    if model.startswith(CODEX_PREFIX):
        if CODEX not in allowed:
            return None
        if pairs and CLAUDE not in allowed and not MODEL_ID.match(model[len(CODEX_PREFIX):]):
            return None
        return CODEX
    if model in CLAUDE_MODELS or model.startswith("claude-"):
        if CLAUDE in allowed:
            return CLAUDE
        return None if pairs else CODEX
    return None


def label(engine):
    """The engine's name for people ("Claude Code", "Codex"); an unknown id — as it is."""
    got = ENGINES.get(engine)
    return got.label if got else str(engine)
