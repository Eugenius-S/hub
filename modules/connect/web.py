"""hub-connect on the page (spec d3121692 §3.5, §4.4): Settings → General → Phone, and the app's hello through the channel.

The page's gates come first (this machine, the tailnet owner, Cloudflare Access, a paired phone — and the page's
password; X-Hub on POST): these paths have no gate of their own.

- GET /api/app/hello from a paired phone (`connect:<device>`): the contract of the hub's apps (v 1) — the hub's name,
  version, language, the Files address of the channel, the oldest phone app this code works with. No proof: the phone
  pinned the hub's key and showed its own certificate, the channel itself is the proof.
- GET /api/connect: on or off, the server, on line or not (each process), the devices.
- POST /api/connect/pair: turn on if needed, a one-time code (keys.PAIR_FOR; a new one voids the last) and the QR
  link that carries it.
- POST /api/connect/revoke {device}; POST /api/connect/off; POST /api/connect/install (the cryptography library).
"""
import json
import os
import time
import urllib.parse

from modules.connect import keys
from modules.connect.link import PEER

MOBILE_MIN = None    # the oldest phone app this hub's code works with; None — any app with hello v1
PAIR_PATH = "/pair"            # the pairing QR's path on the hub-connect server (connect/server.py PAIR_PATH)
_release = {}                  # state dir -> (until, version)


def from_phone(handler):
    return str(handler.client_address[0]).startswith(PEER)


def app_origins(handler):
    """Where a paired phone's app shows the page that frames "Files": its WebView loads both from the app's own
    proxy on 127.0.0.1 (two ports chosen by the app, spec §3.6), so "Files" answering a phone lets 127.0.0.1 of any port
    frame it. Nobody else gets this: it holds only for a connection that came through the channel."""
    return ["http://127.0.0.1:*"] if from_phone(handler) else []


def release(state_dir):
    """the release this hub runs, kept a minute (hello is asked on every start of the app)"""
    got = _release.get(state_dir)
    if got and got[0] > time.time():
        return got[1]
    from core import version
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        v = version.release(repo, state_dir)
    except Exception:  # noqa: BLE001
        v = None
    _release[state_dir] = (time.time() + 60, v)
    return v


def hello(web):
    s = keys.read(web.state_dir)
    try:
        cfg = web.config()
    except (OSError, ValueError):
        cfg = {}
    lang = web.hub_lang(cfg)
    mine = web.instance_name()
    from core import i18n
    files = f"https://{keys.route(web.state_dir)}-f.{s['shard_host']}" if s.get("shard_host") else None
    return {"v": 1, "hub": mine or "main",
            "name": str(cfg.get("title") or "").strip() or mine or i18n.tr(lang, "web.hub.default_title"),
            "version": release(web.state_dir), "lang": lang, "files": files, "local": False,
            "mobile_min": MOBILE_MIN}


def _role(state_dir, role):
    try:
        with open(os.path.join(state_dir, f"connect-status-{role}.json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return {"online": False}
    return {"online": bool(st.get("online")), "since": st.get("since"), "error": st.get("error")}


def status(web):
    s = keys.read(web.state_dir)
    lib = True
    try:
        keys.lib(web.state_dir)
    except Exception:  # noqa: BLE001 — cryptolib.Unavailable
        lib = False
    server = s.get("server")
    if not server and not s.get("enabled"):
        server, _ = keys.known_server(web.state_dir, s)   # no network: the page asks every ten seconds
    devices = [{"id": d, "name": v.get("name") or "", "model": v.get("model") or "", "os": v.get("os") or "",
                "paired": v.get("paired"), "last": v.get("last")} for d, v in s["devices"].items()]
    devices.sort(key=lambda d: d.get("paired") or 0)
    # available: anything to show — on, a device, a server known; none of them (most hubs) — no "Phone" section
    return {"available": bool(s.get("enabled") or devices or server),
            "enabled": bool(s.get("enabled")), "server": server, "lib": lib, "devices": devices,
            "page": _role(web.state_dir, "page"), "files": _role(web.state_dir, "files")}


def qr_link(state_dir, code, name):
    """https://<the server's host>/pair#v=1&s=…&r=…&k=…&t=…&n=…: the camera hands it only to the app the server's domain
    names (Universal Links, App Links) — a scheme of its own any app on the phone may claim; the code is after "#", so a
    browser that opens it sends it nowhere (the server's /pair is a page of words)."""
    s = keys.read(state_dir)
    u = urllib.parse.urlsplit(s["server"])
    q = urllib.parse.urlencode({"v": 1, "s": s["shard_host"], "r": keys.route(state_dir), "k": keys.pin(state_dir),
                                "t": code, "n": name}, quote_via=urllib.parse.quote)
    return f"{u.scheme}://{u.netloc}{PAIR_PATH}#{q}"


def register_push(web, handler, body):
    """POST /api/push/register from a paired phone: its APNs or FCM token (`platform`) for pushes through the server,
    bound to the device the connection proved — no other device's token can be put here. -> (status, body)"""
    if not web.push.connect_on():
        return 409, json.dumps({"error": web.t("web.srv.push_off"), "code": "push_off"}, ensure_ascii=False)
    dev = str(handler.client_address[0])[len(PEER):]
    ok = web.push.register(body.get("token"), body.get("env") or "production", body.get("mode"), body.get("caps"),
                           via="connect", platform=body.get("platform"), device=dev)
    if not ok:
        return 400, json.dumps({"error": web.t("web.srv.push_no_token"), "code": "bad_token"}, ensure_ascii=False)
    return 200, json.dumps({"ok": True})


def act(web, what, body):
    """-> (status, answer dict)"""
    from modules.connect import cli
    if what == "pair":
        s = keys.read(web.state_dir)
        if not s.get("enabled") or not s.get("shard_host"):   # off, or on with the shard of a server since changed
            code, text = cli.turn_on(web.state_dir)
            if code:
                return 409, {"error": text, "status": status(web)}
        code, until = keys.new_code(web.state_dir)
        from modules.connect.link import hub_name
        return 200, {"link": qr_link(web.state_dir, code, hub_name(web.state_dir)), "until": int(until),
                     "status": status(web)}
    if what == "revoke":
        dev = body.get("device")
        if not isinstance(dev, str) or not keys.revoke(web.state_dir, dev):
            return 404, {"error": web.t("web.connect.no_device")}
        return 200, {"status": status(web)}
    if what == "off":
        cli.turn_off(web.state_dir)
        return 200, {"status": status(web)}
    if what == "install":
        import platforms
        from core import cryptolib
        cmd = cryptolib.install_command(web.state_dir, minimum=cryptolib.BUS_MIN)
        try:
            done = platforms.current.run(cmd, 600, capture_output=True, text=True)
        except (OSError, ValueError) as e:
            return 502, {"error": web.t("web.connect.install_failed", error=type(e).__name__)}
        if done.returncode != 0:
            tail = ((done.stderr or done.stdout or "").strip().splitlines() or [""])[-1][:200]
            return 502, {"error": web.t("web.connect.install_failed", error=tail)}
        return 200, {"status": status(web)}
    return 404, {"error": web.t("web.connect.unknown")}
