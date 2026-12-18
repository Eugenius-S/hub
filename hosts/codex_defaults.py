"""Resolve the existing Codex session defaults at launch, including a resume on a long-lived host."""
from core import catalog, engines


def pick(host, model, effort):
    """Each session override wins separately. The command handler still fits the level to the model."""
    cfg = catalog.config_or_last(host.state_dir)
    own = cfg.get("codex")
    if isinstance(own, dict):
        default, level = own.get("model"), own.get("effort")
    elif host._codex is not None and "host" not in cfg and "engines" not in cfg:
        # Standalone callers can supply their own binary and defaults without configuring a hub.
        default, level = host.default_model, host.default_effort
    else:
        default, level = None, None
    if isinstance(model, str) and model.startswith(engines.CODEX_PREFIX):
        return model.removeprefix(engines.CODEX_PREFIX), effort or level
    if host.all_sessions:
        return default, effort or level
    return None, effort
