"""hub-connect as a remote access provider (core/remote.py): a paired phone by the mark its connection carries.

A connection that came through hub-connect is handed to the page or Files server by modules/connect/link.py with the
address `connect:<device>` — set in this process after the phone's TLS handshake proved its certificate; no request
from the network can make that address. The provider claims such a request and names the device while it is listed
in connect.json; a device revoked a moment ago is nobody (and its open connections are already being closed).
"""
from modules.connect import keys
from modules.connect.link import PEER


def status(state_dir, req=None):
    memo = req["memo"] if req is not None else {}
    if "connect" not in memo:
        s = keys.read(state_dir)
        memo["connect"] = {"ok": bool(s.get("enabled")), "why": None if s.get("enabled") else "off", "hosts": [],
                           "devices": set(s["devices"])}
    return memo["connect"]


def claims(state_dir, req):
    return isinstance(req["peer"], str) and req["peer"].startswith(PEER)


def identify(state_dir, req):
    dev = req["peer"][len(PEER):]
    return f"device:{dev}" if dev in status(state_dir, req)["devices"] else None
