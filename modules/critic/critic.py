"""The critic moved into the core (core/critic.py): it is a session of the hub now, raised by the core on the model of
«Settings → Accounts → Critic» (spec d3173829). This path keeps the names a running core's hosts/streamjson and page server read
until their restart: the rule (NOTE) and the switch (enabled)."""
from core.critic import NOTE, enabled, note  # noqa: F401 — the names the previous release imports from here
