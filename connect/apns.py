"""Apple Push Notification service for hub-connect's pushes to iPhones (spec d3121692 §3.7, §5.1).

The key from "Keys" in the Apple Developer account (.p8) signs a provider token (ES256 JWT: `kid` — the key's id, `iss`
— the team id, `iat`); APNs refuses a token older than an hour and one that changes more often than once in 20
minutes, so it is kept for 50 and renewed after an "expired" answer only when it is at least 20 minutes old. Settings:
HUB_CONNECT_APNS — the JSON {"key": "<the .p8's PEM text>", "key_id", "team_id"[, "topic"]} — or HUB_CONNECT_APNS_FILE,
a file with it; the topic is the app's bundle id (com.icons8.hub.mobile by default).

An alert is a banner that says "New in the hub" in the phone's language (`loc-key` hub.push.new) with
`mutable-content`: the app's notification extension opens the sealed block `h` and puts the real text in; nothing
readable goes to Apple. A clear is a background push for the app itself. `collapse` replaces an earlier banner of the
same reason; `expires` is how long Apple keeps an alert while the phone is offline (a clear is not kept). Apple asks
for HTTP/2 and for one connection kept open rather than a new one a push: H2 keeps one a host and opens a new one when
Apple has closed it.
"""
import base64
import json
import os
import re
import socket
import ssl
import threading
import time

TOPIC = "com.icons8.hub.mobile"
HOSTS = {"production": "api.push.apple.com", "sandbox": "api.sandbox.push.apple.com"}
TIMEOUT = 10
JWT_KEEP = 50 * 60         # renewed after this; APNs refuses a token older than 60 minutes
JWT_MIN = 20 * 60          # and one renewed more often than this (TooManyProviderTokenUpdates)
TOKEN = re.compile(r"[0-9A-Fa-f]{16,512}")   # a device token goes into the request's path: hex only
GONE = ("BadDeviceToken", "Unregistered", "ExpiredToken")


def b64e(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


class Apns:
    def __init__(self, cfg, transport=None, clock=time.time):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self.key_id, self.team_id = cfg["key_id"], cfg["team_id"]
        self.topic = cfg.get("topic") or TOPIC
        try:
            self.key = serialization.load_pem_private_key(cfg["key"].encode(), None)
        except (ValueError, TypeError) as e:
            raise ValueError(f"the APNs key is not a .p8 private key: {type(e).__name__}") from None
        if not isinstance(self.key, ec.EllipticCurvePrivateKey):
            raise ValueError("the APNs key is not an EC (P-256) key")
        self.transport = transport if transport is not None else H2()
        self.clock = clock
        self.lock = threading.Lock()
        self.jwt, self.since = None, 0.0

    @classmethod
    def from_env(cls, env=os.environ):
        raw = env.get("HUB_CONNECT_APNS")
        if not raw and env.get("HUB_CONNECT_APNS_FILE"):
            with open(env["HUB_CONNECT_APNS_FILE"], encoding="utf-8") as f:
                raw = f.read()
        if not raw:
            return None
        cfg = json.loads(raw)
        for k in ("key", "key_id", "team_id"):
            if not cfg.get(k):
                raise ValueError(f"the APNs settings have no {k}")
        return cls(cfg)

    def provider_token(self, expired=False):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        with self.lock:
            now = self.clock()
            age = now - self.since
            if self.jwt and age < JWT_KEEP and not (expired and age >= JWT_MIN):
                return self.jwt
            head = b64e(json.dumps({"alg": "ES256", "kid": self.key_id}, separators=(",", ":")).encode())
            claims = b64e(json.dumps({"iss": self.team_id, "iat": int(now)}, separators=(",", ":")).encode())
            r, s = decode_dss_signature(self.key.sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
            self.jwt = f"{head}.{claims}.{b64e(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
            self.since = now
            return self.jwt

    def request(self, e):
        """(host, path, headers, body) of the envelope `e`"""
        alert = e["kind"] == "alert"
        head = [("apns-topic", self.topic), ("apns-push-type", "alert" if alert else "background"),
                ("apns-priority", "10" if alert else "5"),
                ("apns-expiration", str(max(0, int(e.get("expires") or 0)) if alert else 0))]
        if e.get("collapse"):
            head.append(("apns-collapse-id", e["collapse"]))
        aps = {"alert": {"loc-key": "hub.push.new"}, "mutable-content": 1} if alert else {"content-available": 1}
        body = json.dumps({"aps": aps, "h": e["h"]}, separators=(",", ":")).encode()
        return HOSTS["sandbox" if e.get("env") == "sandbox" else "production"], f"/3/device/{e['token']}", head, body

    def __call__(self, e):
        """-> (status for the hub, code[, Apple's reason]): 200 and None — taken; 410 "unregistered" — the token is no
        longer valid; 429 "rate"; 502 "apns_error" with the reason — anything else on Apple's side; 502 "network" — the
        connection failed; 400 "bad_token" — not a device token."""
        if not TOKEN.fullmatch(e["token"]):
            return 400, "bad_token"
        host, path, head, body = self.request(e)
        try:
            status, _, data = self.transport(host, path, [("authorization", f"bearer {self.provider_token()}"), *head],
                                             body)
        except (OSError, ValueError, RuntimeError):
            return 502, "network"
        except ImportError:         # no h2 library: the image always has it (connect/requirements.txt)
            return 503, "apns_off"
        if status == 200:
            return 200, None
        try:
            reason = str(json.loads(data).get("reason") or status)
        except (ValueError, AttributeError):
            reason = str(status)
        if status == 410 or reason in GONE:
            return 410, "unregistered"
        if status == 429:
            return 429, "rate"
        if reason == "ExpiredProviderToken":
            self.provider_token(expired=True)       # the next push carries a new one (when APNs would take it)
        return 502, "apns_error", reason[:64]


class H2:
    """HTTP/2 to APNs, one connection a host kept between pushes; pushes from several threads take turns on it.
    `address` ({host: (address, port)}) and `context` are for tests."""

    def __init__(self, context=None, address=None, timeout=TIMEOUT):
        self.context = context or ssl.create_default_context()
        self.context.set_alpn_protocols(["h2"])
        self.address, self.timeout = address or {}, timeout
        self.conns = {}
        self.lock = threading.Lock()

    def open(self, host):
        import h2.config
        import h2.connection
        raw = socket.create_connection(self.address.get(host, (host, 443)), timeout=self.timeout)
        try:
            sock = self.context.wrap_socket(raw, server_hostname=host)
        except BaseException:
            raw.close()
            raise
        if sock.selected_alpn_protocol() != "h2":
            sock.close()
            raise OSError(f"{host} did not agree to HTTP/2")
        conn = h2.connection.H2Connection(config=h2.config.H2Configuration(client_side=True, header_encoding="utf-8"))
        conn.initiate_connection()
        sock.sendall(conn.data_to_send())
        return sock, conn

    def drop(self, host):
        sock, _ = self.conns.pop(host, (None, None))
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def close(self):
        with self.lock:
            for host in list(self.conns):
                self.drop(host)

    def __call__(self, host, path, headers, body):
        """-> (status, headers, body) of one POST; a kept connection Apple has closed is opened again once"""
        import h2.exceptions
        with self.lock:
            for fresh in (False, True):
                if fresh or host not in self.conns:
                    self.drop(host)
                    self.conns[host] = self.open(host)
                    fresh = True
                try:
                    return self.post(*self.conns[host], host, path, headers, body)
                except Gone:
                    self.drop(host)
                    if fresh:
                        raise OSError(f"{host} closed the connection") from None
                except (OSError, h2.exceptions.H2Error):
                    self.drop(host)
                    raise OSError(f"{host}: the connection failed") from None

    def post(self, sock, conn, host, path, headers, body):
        import h2.events
        import h2.exceptions
        self.idle_news(sock, conn)
        try:
            sid = conn.get_next_available_stream_id()
            conn.send_headers(sid, [(":method", "POST"), (":scheme", "https"), (":authority", host), (":path", path),
                                    ("content-length", str(len(body))), *headers])
            conn.send_data(sid, body, end_stream=True)
            sock.sendall(conn.data_to_send())
        except (h2.exceptions.ProtocolError, OSError):
            raise Gone() from None          # a connection Apple let go (GOAWAY, or closed while idle): nothing was sent
        status, head, data = 0, {}, b""
        deadline = time.monotonic() + self.timeout
        while True:
            if time.monotonic() > deadline:
                raise OSError("no answer from APNs")
            chunk = sock.recv(65536)
            if not chunk:
                if status:
                    return status, head, data
                raise Gone()                # closed under the push: sent again on a new one (`collapse` keeps it one)
            for ev in conn.receive_data(chunk):
                if isinstance(ev, h2.events.ResponseReceived) and ev.stream_id == sid:
                    head = dict(ev.headers)
                    status = int(head.get(":status") or 0)
                elif isinstance(ev, h2.events.DataReceived):
                    conn.acknowledge_received_data(ev.flow_controlled_length, ev.stream_id)
                    if ev.stream_id == sid:
                        data += ev.data
                elif isinstance(ev, h2.events.StreamEnded) and ev.stream_id == sid:
                    sock.sendall(conn.data_to_send())
                    return status, head, data
                elif isinstance(ev, h2.events.StreamReset) and ev.stream_id == sid:
                    raise OSError(f"APNs reset the stream ({ev.error_code})")
                elif isinstance(ev, h2.events.ConnectionTerminated) and (ev.last_stream_id or 0) < sid:
                    raise OSError("APNs closed the connection before taking the push")
            sock.sendall(conn.data_to_send())

    def idle_news(self, sock, conn):
        """what came on a kept connection while it was idle (a PING, a GOAWAY, its end) — read without waiting;
        raises Gone when Apple has let it go"""
        import h2.events
        sock.setblocking(False)
        try:
            while True:
                try:
                    chunk = sock.recv(65536)
                except (ssl.SSLWantReadError, BlockingIOError):
                    break
                if not chunk:
                    raise Gone()
                if any(isinstance(ev, h2.events.ConnectionTerminated) for ev in conn.receive_data(chunk)):
                    raise Gone()
        except OSError:
            raise Gone() from None
        finally:
            sock.settimeout(self.timeout)
        sock.sendall(conn.data_to_send())   # PING answers


class Gone(Exception):
    """the kept connection was closed before this push went out"""
