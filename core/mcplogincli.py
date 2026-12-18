"""The command's side of `hub mcp login <session> <server>` (bin/hub keeps only the calls).

Reconnect first. Claude Code keeps one token per server, not per session: a session still waiting for a sign-in while
another live session has the same server connected only has to reconnect it (mcp_reconnect) to pick the token up — a new
sign-in is not needed, and it is a worse way (a new OAuth attempt in a browser tab, up to 5 minutes). The core does not
always know such a server as waiting (mcpwatch.logged_in clears the waits of every session at that address as soon as
one of them reports it connected), so without this the command took its old pty way, `claude mcp login`, even with a
live token next door. The command reconnects and waits a short while for the session's own word: the server is no
longer among the ones it waits a sign-in for — signed in; it still is (the token does not fit this session), the request
was refused, or the session is gone — the command goes on with the sign-in as before.

The attempt's wait: the core writes the attempt's state, the link lives in a file for the owner only (core/mcplogin)."""

import time

from core.machines import LIVE

ASKS = ("idle", "busy", "dialog")   # the states a reconnect in place is asked of (mcpwatch.ASKS)
WAIT = 45     # s: a reconnect of an OAuth server is one request; a slow server answers within this
LOOK = 1.0    # s: how often the state (a big file) is read while waiting


def _fp(sess, server):
    return ((sess.get("mcp_addr") or {}).get(server) or {}).get("fp") or ""


def waits_here(sess, server):
    """The session itself reports the server waiting for a sign-in (its last status)."""
    return server in ((sess.get("info") or {}).get("mcp_auth") or [])


def _shared(sess):
    """Its MCP sign-ins are Claude Code's, one per server for every session — not a Codex thread's own (mcpwatch._pty_ok)."""
    info = sess.get("info") or {}
    return info.get("mcp_login_pty") is not False and info.get("host") != "codex"


def _up(sess, server):
    """The server is connected in this running session as the core holds it (uses.mcp_status: a host that names the
    connected ones — only those; a server it names but not among them is still connecting)."""
    from core import uses
    return sess.get("state") in ASKS and _shared(sess) and uses.mcp_status(sess).get(server) == "connected"


def _down(sess, server):
    """Not connected by the session's own last word: waits for a sign-in, failed, or disabled."""
    info = sess.get("info") or {}
    return "mcp_auth" not in info or any(server in (info.get(k) or []) for k in ("mcp_auth", "mcp_failed", "mcp_disabled"))


def connected_in(st, name, server):
    """The running sessions (other than name) where the server is connected at the same address as in name, when name
    itself waits for a sign-in to it and can reconnect it in place: [] — nothing to reconnect to. An address unknown on
    either side counts as the same (one server under one name is the usual case; a second one at another address is only
    told apart once both are known)."""
    from core import mcpwatch
    me = st["sessions"].get(name) or {}
    if not waits_here(me, server) or me.get("state") not in ASKS or not _shared(me) or mcpwatch._stuck(me, server):
        return []
    mine = _fp(me, server)
    # another address under the same name is another server: its token is not this one's
    return sorted(n for n, x in st["sessions"].items() if n != name and _up(x, server)
                  and (not mine or _fp(x, server) in ("", mine)))


def reconnect_first(st, name, server, ask, current, say, wait=WAIT, look=LOOK):
    """Reconnect the server in name instead of a new sign-in, when another live session has it connected. ask() — the
    request to the core (mcp.reconnect_requested for name): True when the core took it; current() — the state now;
    say(line) — what the command prints. True — the server is up in name (signed in by the token it already had);
    False — go on with the sign-in (no live token next door, the core refused, or the reconnect did not bring it up)."""
    from core import i18n
    others = connected_in(st, name, server)
    if not others:
        return False
    say(i18n.t("cli.mcp.token_elsewhere", server=server, names=", ".join(others[:5]), name=name))
    if not ask():
        return False
    end, sent = time.time() + wait, False
    while time.time() < end:
        time.sleep(look)
        sess = current()["sessions"].get(name) or {}
        if sess.get("state") not in LIVE:
            break
        if not _down(sess, server):   # an answer "ok" takes it out of the waiting and failed ones (mcpwatch.reconnected)
            say(i18n.t("cli.mcp.signed_in", server=server))
            return True
        # the request's mark (reducer: mcp_reconnect_at, while the answer is due): seen, then gone — answered without it
        due = any(isinstance(r, list) and r[:1] == [server] for r in sess.get("mcp_reconnect_at") or [])
        if sent and not due:
            break
        sent = sent or due
    say(i18n.t("cli.mcp.token_did_not_fit", server=server, name=name))
    return False


def attempt_wait(state_dir, current, attempt, seconds, until, link=False):
    """The attempt's record once `until(record)` is true (or, for link, the link's file appeared: then the second value is
    the link), or None after `seconds`."""
    from core import mcplogin
    end, looked = time.time() + seconds, 0
    while True:
        url = mcplogin.link_of(state_dir, attempt) if link else None
        if url:
            return None, url
        if time.time() - looked >= 2:   # the state is a big file: not on every look
            looked = time.time()
            a = (current().get("mcp_logins") or {}).get(attempt)
            if isinstance(a, dict) and until(a):
                return a, None
        if time.time() >= end:
            return None, None
        time.sleep(0.3)
