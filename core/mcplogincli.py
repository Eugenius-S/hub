"""The command's side of `hub mcp login <session> <server>` (bin/hub keeps only the calls).

Reconnect first. Claude Code keeps one token per server, not per session: a session still waiting for a sign-in while
another live session has the same server connected only has to reconnect it (mcp_reconnect) to pick the token up — a new
sign-in is not needed, and it is a worse way (a new OAuth attempt in a browser tab, up to 5 minutes). The core does not
always know such a server as waiting (mcpwatch.logged_in clears the waits of every session at that address as soon as
one of them reports it connected), so without this the command took its old pty way, `claude mcp login`, even with a
live token next door. The command reconnects and waits a short while for the session's own answer to it (the host's
fact session.mcp_reconnected, in the journal after the request — it is written however the hub is set, unlike the
core's hold marks): ok — signed in; not ok or unsupported (the token does not fit this session, no reconnect in place),
the request refused, the session gone, or no answer within WAIT — the command goes on with the sign-in as before.

The attempt's wait: the core writes the attempt's state, the link lives in a file for the owner only (core/mcplogin)."""

import json
import os
import time

from core.machines import LIVE

ASKS = ("idle", "busy", "dialog")   # the states a reconnect in place is asked of (mcpwatch.ASKS)
WAIT = 45     # s: a reconnect of an OAuth server is one request; a slow server answers within this
LOOK = 1.0    # s: how often the journal's new end and the state (a big file) are read while waiting
TAIL = 4 << 20   # bytes: what one look reads at most of the journal's new end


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


def asker(put, rejected, reasons, name, server, say):
    """ask() for reconnect_first from the command's put: the request's seq, or None — refused (its reason is printed and
    taken out of the command's refusals: the sign-in that follows decides how the command ends) or not recorded in time
    (hubd busy: the sign-in goes on, not a wait on a request that may come later)."""
    def ask():
        seq = put("mcp.reconnect_requested", name, {"server": server}, say=False)
        if seq in rejected:
            from core import coretext, i18n
            rejected.remove(seq)
            say(i18n.t("cli.put.rejected", what=f"mcp.reconnect_requested {name}", why=coretext.human(reasons.get(seq))))
            return None
        return seq
    return ask


def answer(path, at, name, server, after):
    """The session's answer to a reconnect of server (session.mcp_reconnected: its data) recorded after the fact seq
    after, looking in the journal from at ((inode, offset) of journal.mark); (answer or None, where to look next). An
    answer to an earlier request of the same server (seq before) is not this one's. Another inode — the journal rotated:
    no answer is found (the wait runs out and the sign-in goes on)."""
    ino, off = at
    try:
        with open(path, "rb") as f:
            if os.fstat(f.fileno()).st_ino != ino:
                return None, at
            f.seek(off)
            chunk = f.read(TAIL)
    except OSError:
        return None, at
    end = chunk.rfind(b"\n") + 1
    for line in chunk[:end].splitlines():
        if b"mcp_reconnected" not in line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        data = ev.get("data") if isinstance(ev, dict) else None
        if ev.get("type") == "session.mcp_reconnected" and ev.get("entity") == name and isinstance(data, dict) \
                and data.get("server") == server and isinstance(ev.get("seq"), int) and ev["seq"] > after:
            return data, (ino, off + end)
    return None, (ino, off + end)


def reconnect_first(st, state_dir, name, server, ask, current, say, wait=WAIT, look=LOOK):
    """Reconnect the server in name instead of a new sign-in, when another live session has it connected. ask() — the
    request to the core (mcp.reconnect_requested for name): its seq, None when not taken (asker); current() — the state
    now; say(line) — what the command prints. True — the server is up in name (the session answered ok: signed in by the
    token it already had); False — go on with the sign-in (no live token next door, the request not taken, the answer
    not ok or unsupported, the session gone, or no answer within wait)."""
    from core import i18n, journal
    others = connected_in(st, name, server)
    if not others:
        return False
    say(i18n.t("cli.mcp.token_elsewhere", server=server, names=", ".join(others[:5]), name=name))
    path = os.path.join(state_dir, "journal.jsonl")
    at = journal.mark(path)   # before the request: its answer is after it
    seq = ask()
    if seq is None:
        return False
    end = time.time() + wait
    while time.time() < end:
        time.sleep(look)
        got, at = answer(path, at, name, server, seq)
        if got is not None:
            if got.get("ok") is True:
                say(i18n.t("cli.mcp.signed_in", server=server))
                return True
            break
        if (current()["sessions"].get(name) or {}).get("state") not in LIVE:
            break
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
