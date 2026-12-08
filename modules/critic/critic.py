"""The critic moved into the core (core/critic.py): it is a session of the hub now, raised by the core on the model of
«Settings → Accounts → Critic» (spec d3173829). This path keeps the names a running core's hosts/streamjson and page
server of the previous release read until their restart: the rule (NOTE), the switch (enabled) and the earlier settings
of the Modules card (settings)."""
from core.critic import enabled, note  # noqa: F401 — the names the previous release imports from here

DEFAULTS = {"engine": "codex", "model": "gpt-6-astra", "effort": "high", "claude_model": "sonnet"}


def settings(cfg):
    """The earlier settings as the previous release's Modules card read them (modules/web/modinfo)."""
    c = (cfg or {}).get("critic") or {}
    return {**DEFAULTS, **{k: v for k, v in c.items() if k in DEFAULTS and v not in (None, "")}}


def __getattr__(name):   # NOTE reads the help: only when asked, as core/critic does
    if name == "NOTE":
        return note()
    raise AttributeError(name)
