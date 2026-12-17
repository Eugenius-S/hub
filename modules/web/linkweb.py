"""A plugin of Claude Code or Codex by a GitHub link, from the page (spec d3825777; core/linkadd.py does the work).

- POST /api/tools/link {link, session?, entry?} — what the link holds: the plugins, what each may run (the whole list and
  by kind), the code commit and the rights hash the install is bound to, who has it. Reading only: nothing is connected,
  installed or written.
- POST /api/tools/add {link, entry, at, code, rights, fp?, session?} — the owner's press: the catalog connected (or
  updated) at `at`, the entry installed at `code` with exactly the `rights` shown (otherwise 409 changed, nothing
  written); with a session — the owner's grant (tools.granted, channel web) with `fp`, which the core checks
  (tools.shown_now). Its catalog entry is waited for (the code commit) up to WAIT seconds.
- remove — "Remove" of such a plugin in Settings (POST /api/plugins/remove): the owner's tools.revoked for each session
  that has it (an id left in a session's set would come back with a new install of the same plugin), the uninstall,
  and its catalog if this path connected it for that plugin alone (linkadd.lone).

Both are page POSTs like the others: X-Hub, this machine, the tailnet or the page's password (server do_POST); there is
no hub command for them, a session does not call them."""
import copy
import os
import re
import time

from core import catalog, linkadd, mpinstall
from modules.web import toolsweb

PATHS = ("/api/tools/link", "/api/tools/add")
WAIT = float(os.environ.get("HUB_GRANT_WAIT", "30"))   # as `hub tools grant` waits for an install (bin/hub grant_installs)
COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
HASH = re.compile(r"[0-9a-f]{32}")


def act(web, path, body):
    """(code, answer) of /api/tools/link and /api/tools/add."""
    return _look(web, body) if path == "/api/tools/link" else _add(web, body)


def _state(web, fn=copy.deepcopy):
    """fn(the core's state) as the page server reads it — under its lock, the journal's tail read first; the live state
    never leaves the lock (other requests and the tail change it): a copy by default. None — the reader is busy."""
    got = web.tail.peek(lambda r: fn(r.state), 2, poll=True)
    return None if got is web.tail.BUSY else got


def _session(web, st, body):
    """(the session the plugin is for, None) or (…, a refusal): none named — the look and install of Settings."""
    name = body.get("session")
    if name in (None, ""):
        return None, None
    s = (st.get("sessions") or {}).get(name) if isinstance(name, str) else None
    if not s or s.get("state") == "removed":
        return None, (404, web.t("web.tools.link_no_session", name=str(name)[:80]))
    return name, None


def _look(web, body):
    st = _state(web)
    if st is None:
        return 503, web.t("web.srv.err_reader_busy")
    name, bad = _session(web, st, body)
    if bad:
        return bad
    entry = body.get("entry") if isinstance(body.get("entry"), str) else None
    try:
        return 200, linkadd.peek(web.state_dir, catalog.config_path(web.state_dir), body.get("link"), entry=entry,
                                 st=st, session=name)
    except (RuntimeError, OSError) as e:
        return 400, str(e)[:600]


def _checked(web, st, body):
    """The press's fields -> (session or None, refusal or None): the commits, the rights hash; with a session also the
    fingerprint shown and a core that checks it at the grant (core.started tools_self — an older hubd grants without)."""
    name, bad = _session(web, st, body)
    if bad:
        return name, bad
    at, code, rights, fp = (body.get(k) for k in ("at", "code", "rights", "fp"))
    ok = isinstance(body.get("entry"), str) and bool(body["entry"]) and isinstance(rights, str) \
        and bool(HASH.fullmatch(rights)) and all(isinstance(x, str) and COMMIT.fullmatch(x) for x in (at, code))
    if not ok or (name and not (isinstance(fp, str) and 0 < len(fp) <= toolsweb.FP_MAX)):
        return name, (400, web.t("web.tools.link_bad_request"))
    if name and not st.get("tools_self"):
        return name, (409, web.t("web.tools.link_restart"))
    return name, None


def _add(web, body):
    st = _state(web)
    if st is None:
        return 503, web.t("web.srv.err_reader_busy")
    name, bad = _checked(web, st, body)
    if bad:
        return bad
    try:
        tool, lines = linkadd.install(web.state_dir, catalog.config_path(web.state_dir), body.get("link"), body["entry"],
                                      body["at"], body["code"], body["rights"],
                                      events=lambda kind, data: web.put(kind, None, data),
                                      restart=lambda parts: web.put("hub.restart_requested", None, {"parts": parts}))
    except mpinstall.Changed as e:
        return 409, {"error": str(e)[:600], "changed": True}
    except (RuntimeError, OSError) as e:
        return 400, str(e)[:600]
    web._ver_at = 0   # plugin files changed — the page version is recomputed right away
    said = lines[0] if lines else ""
    if not name:
        return 200, {"ok": True, "tool": tool, "granted": False, "text": said}
    return _give(web, name, tool, body["code"], body["fp"], said)


def _give(web, name, tool, code, fp, said):
    """The owner's grant of the plugin just installed, once the core's catalog has it at this code; the core checks the
    fingerprint shown (tools.shown_now) — another one: installed, not given."""
    if not _arrived(web, tool, code):
        return 202, {"ok": True, "tool": tool, "granted": False, "text": web.t("web.tools.link_later", tool=tool)}
    if _state(web, lambda st: tool in (((st.get("sessions") or {}).get(name) or {}).get("tools") or [])):
        return 200, {"ok": True, "tool": tool, "granted": True, "text": said}
    snap = web.tail.snapshot or {}
    _, out = toolsweb.give_or_take(web, "/api/tools/grant", name, tool, snap.get("catalog") or {}, {"fp": fp})
    if isinstance(out, dict) and out.get("ok"):
        return 200, {"ok": True, "tool": tool, "granted": True, "text": out.get("text") or said}
    return 409, {"error": out if isinstance(out, str) else web.t("web.tools.link_not_granted", tool=tool),
                 "tool": tool, "granted": False, "installed": True}


def _arrived(web, tool, code):
    """The installed entry is in the core's catalog at this code (an update has the id already: its folder names the
    commit), within WAIT seconds; hubd reads hub.json again as soon as it changes."""
    end = time.monotonic() + WAIT
    while True:
        path = _state(web, lambda st: str(((st.get("catalog") or {}).get(tool) or {}).get("path") or ""))
        if path and code in path and tool in ((web.tail.snapshot or {}).get("catalog") or {}):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.3)


def remove(web, cfg_path, key, events=None, restart=None):
    """"Remove" of an installed catalog entry from Settings -> lines: a plugin of Claude Code or Codex is first taken from
    every session that has it (remove_holders), then uninstalled; its catalog, if the link path connected it for this
    plugin alone, goes too (linkadd.lone)."""
    from core import marketplaces
    cfg = catalog.read_settings(cfg_path)
    sets = cfg.get("sets") if isinstance(cfg.get("sets"), list) else []
    rec = next((s for s in sets if isinstance(s, dict) and s.get("plugin") is True and s.get("name")
                and marketplaces.set_key(s) == key), None)
    st = _state(web) if rec else {}
    if st is None:   # who has it is not known now: nothing is removed, or the sessions would keep it
        raise RuntimeError(web.t("web.srv.err_reader_busy"))
    taken = linkadd.take_from_all(st, cfg_path, key, web.put_decided) if rec else []
    lines = mpinstall.uninstall(web.state_dir, cfg_path, key, events=events, restart=restart) + taken
    if rec and isinstance(rec.get("market"), str):
        lines += linkadd.lone(web.state_dir, cfg_path, rec["market"], events=events, restart=restart)
    return lines
