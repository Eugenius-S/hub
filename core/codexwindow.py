"""Session context windows. Only maximum mode needs a copy of the account's model catalog."""
import functools
import json
import os
import subprocess
import sys
import tempfile
import time

import platforms
from core import engines, i18n

MIN_WINDOW = 50000   # same floor as the hub's compaction controls
PROBE_TIMEOUT = 3  # total seconds for offline CLI calls on the daemon's launch path


def tokens(value):
    """Only whole, positive token counts that round-trip through the page."""
    return type(value) is int and 0 < value < 2**53


def manual(value):
    return tokens(value) and value >= MIN_WINDOW


def choice(cfg):
    own = cfg.get("codex")
    value = own.get("context_window") if isinstance(own, dict) else None
    return value if value == "max" or manual(value) else "default"


def validate(value, cfg, t):
    if not engines.allows(cfg, engines.CODEX):
        return None, t("web.settings.err_not_allowed")
    if value in ("default", "max") or manual(value):
        return value, None
    return None, t("web.settings.codex_window_error", min=MIN_WINDOW)


def fill_row(rows, cfg, listed, state_dir):
    """Enrich the window row with the active account's visible model sizes, without running a CLI probe."""
    from core import codexcli
    row = next((r for r in rows if r["key"] == "codex.context_window"), None)
    if row is None:
        return
    own = cfg.get("codex") if isinstance(cfg.get("codex"), dict) else {}
    model = own.get("model") or next((m["id"] for m in listed or () if m.get("default")), None)
    model = model.removeprefix(engines.CODEX_PREFIX) if isinstance(model, str) else ""
    row.update(model=model if engines.MODEL_ID.fullmatch(model) else None,
               windows=metadata(codexcli.active_home(state_dir)))


def metadata(home):
    """Only window numbers for the page. A snapshot never runs Codex or reads a sign-in."""
    try:
        path = os.path.join(home, "models_cache.json")
        try:
            st = os.stat(path)
        except FileNotFoundError:
            path = os.path.join(home, "hub-window-info.json")
            st = os.stat(path)
        return _numbers(path, st.st_mtime_ns, st.st_ino, st.st_size)
    except (OSError, ValueError, TypeError, AttributeError, RecursionError):
        return {}


@functools.lru_cache(maxsize=8)
def _numbers(path, *stamp):
    with open(path, encoding="utf-8") as f:
        return _visible(json.load(f).get("models"))


def _visible(models):
    keys = ("context_window", "max_context_window", "effective_context_window_percent", "auto_compact_token_limit")
    return {m["slug"]: {k: m[k] for k in keys if tokens(m.get(k))}
            for m in models if isinstance(m, dict) and isinstance(m.get("slug"), str)
            and engines.MODEL_ID.fullmatch(m["slug"]) and not m.get("hidden") and m.get("visibility", "list") == "list"}


def _models(models):
    if not isinstance(models, list) or not models:
        raise ValueError
    for model in models:
        if not isinstance(model, dict) or not isinstance(model.get("slug"), str) or not model["slug"]:
            raise ValueError
        for key in ("context_window", "max_context_window", "auto_compact_token_limit", "effective_context_window_percent"):
            if model.get(key) is not None and not tokens(model[key]):
                raise ValueError
    return models


@functools.lru_cache(maxsize=4)
def _prepare(command, stamp, models_json):
    """Cache only catalogs accepted by this CLI. Keep its own schema in charge, including fields unrelated to size."""
    deadline = time.monotonic() + PROBE_TIMEOUT
    with tempfile.TemporaryDirectory(prefix="hub-window-") as home:
        keep = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"}
        env = {k: v for k, v in os.environ.items() if k.upper() in keep}
        env.update(CODEX_HOME=home, HOME=home, USERPROFILE=home)

        def offline(*args):
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError
            p = subprocess.run([*command, *args], cwd=home, env=env, stdin=subprocess.DEVNULL,
                               capture_output=True, encoding="utf-8", timeout=left)
            p.check_returncode()
            return p.stdout

        if models_json is None:
            models = _models(json.loads(offline("debug", "models", "--bundled"))["models"])
            info = [dict(slug=k, **v) for k, v in _visible(models).items()]
        else:
            models = _models(json.loads(models_json))
            info = None
        maximum = [dict(m, context_window=m["max_context_window"]) if m.get("max_context_window") else m
                   for m in models]
        data = json.dumps({"models": maximum}, ensure_ascii=False, allow_nan=False)
        # features list loads the same model_catalog_json as app-server, without a thread or a model call.
        # Check the candidate before replacing a working copy. A refusal must be retried on the next launch.
        candidate = os.path.join(home, "models.json")
        with open(candidate, "w", encoding="utf-8") as f:
            f.write(data)
        offline("features", "list", "-c", "model_catalog_json=" + json.dumps(candidate))
        return data, info


def _write(path, data):
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == data:
                return
    except (OSError, UnicodeError):
        pass
    tmp = tempfile.NamedTemporaryFile(dir=os.path.dirname(path), mode="w", encoding="utf-8", delete=False)
    try:
        with tmp:
            tmp.write(data)
        platforms.current.replace(tmp.name, path)
    except (OSError, UnicodeError):
        os.unlink(tmp.name)
        raise


def _catalog(command, home):
    if not command:
        raise ValueError
    try:
        with open(os.path.join(home, "models_cache.json"), encoding="utf-8") as f:
            # Refreshes rewrite fetched_at and etag. Only the ordered models and the CLI affect validation.
            models_json = json.dumps(json.load(f)["models"], sort_keys=True, ensure_ascii=False, allow_nan=False)
    except FileNotFoundError:
        models_json = None
    try:
        st = os.stat(command[0])
        stamp = st.st_mtime_ns, st.st_ino, st.st_size
    except OSError:
        stamp = None
    data, info = _prepare(tuple(command), stamp, models_json)
    if info is not None:
        _write(os.path.join(home, "hub-window-info.json"), json.dumps({"models": info}))
    return data


def args(command, home, value):
    """A number in thread config follows a model change. For maximum mode each model needs its own default."""
    if value != "max":
        return []
    try:
        path = os.path.join(home, "hub-window-max.json")
        _write(path, _catalog(command, home))
    except (OSError, ValueError, KeyError, TypeError, RecursionError, subprocess.SubprocessError):
        print(i18n.t("core.codex_window.fallback"), file=sys.stderr, flush=True)
        return []
    return ["-c", "model_catalog_json=" + json.dumps(path)]
