"""hub-connect's pushes to iPhones (spec d3121692 §3.7, §5.1): connect/apns.py.

- an alert goes as `alert` with the `loc-key` hub.push.new, `mutable-content` and the sealed block `h`, a clear as a
  background push; the headers name the app's topic, the push type, the priority, the expiry and the collapse id; the
  host follows the envelope's `env`;
- the provider token is an ES256 JWT that the key's public half verifies; it is kept for 50 minutes, never renewed
  within 20 (APNs refuses tokens that change more often) and renewed after an expired-token answer;
- APNs answers become the service's codes: a gone token — `unregistered`, 429 — `rate`, anything else — `apns_error`
  with Apple's reason; a token that is not hex never reaches Apple;
- the settings: HUB_CONNECT_APNS (JSON) or HUB_CONNECT_APNS_FILE; none — no sender, the server answers 503 apns_off;
- over real HTTP/2 (when the h2 library is there): one connection for many pushes, a new one after the old is closed."""
import tests  # noqa: F401 — keeps the machine's settings out
import base64
import importlib.util
import json
import os
import socket
import ssl
import tempfile
import threading
import unittest
from unittest import mock

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
except ImportError:
    ec = None
try:
    import h2.config
    import h2.connection
    import h2.events
except ImportError:
    h2 = None

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T0 = 1_800_000_000.0
TOKEN = "a1" * 32


def load():
    spec = importlib.util.spec_from_file_location("connect_apns", os.path.join(HERE, "connect", "apns.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def p8():
    k = ec.generate_private_key(ec.SECP256R1())
    return k, k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()).decode()


@unittest.skipIf(ec is None, "no cryptography library")
class Apns(unittest.TestCase):
    def setUp(self):
        self.A = load()
        self.key, self.pem = p8()
        self.now = T0
        self.calls = []
        self.answers = []
        self.apns = self.A.Apns({"key": self.pem, "key_id": "ABC123DEFG", "team_id": "TEAM123456"},
                                transport=self.transport, clock=lambda: self.now)

    def transport(self, host, path, headers, body):
        self.calls.append((host, path, dict(headers), json.loads(body)))
        if self.answers:
            a = self.answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
        return 200, {"apns-id": "x"}, b""

    def env(self, **kw):
        return {"token": TOKEN, "platform": "apns", "env": "production", "kind": "alert", "collapse": "c" * 16,
                "expires": int(T0) + 86400, "h": "A" * 100, **kw}

    def claims(self, jwt):
        head, body, sig = jwt.split(".")
        raw = b64d(sig)
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        self.key.public_key().verify(der, f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))   # raises if forged
        return json.loads(b64d(head)), json.loads(b64d(body))

    def jwt(self, i=-1):
        auth = self.calls[i][2]["authorization"]
        self.assertTrue(auth.startswith("bearer "))
        return auth[len("bearer "):]

    def test_an_alert(self):
        self.assertEqual(self.apns(self.env()), (200, None))
        host, path, head, body = self.calls[0]
        self.assertEqual((host, path), ("api.push.apple.com", f"/3/device/{TOKEN}"))
        self.assertEqual({k: v for k, v in head.items() if k != "authorization"},
                         {"apns-topic": "com.icons8.hub.mobile", "apns-push-type": "alert", "apns-priority": "10",
                          "apns-expiration": str(int(T0) + 86400), "apns-collapse-id": "c" * 16})
        self.assertEqual(body, {"aps": {"alert": {"loc-key": "hub.push.new"}, "mutable-content": 1}, "h": "A" * 100})

    def test_a_clear_is_a_background_push_and_sandbox_goes_to_sandbox(self):
        self.apns(self.env(kind="clear", env="sandbox", collapse=None, expires=0))
        host, _, head, body = self.calls[0]
        self.assertEqual(host, "api.sandbox.push.apple.com")
        self.assertEqual((head["apns-push-type"], head["apns-priority"], head["apns-expiration"]), ("background", "5", "0"))
        self.assertNotIn("apns-collapse-id", head)
        self.assertEqual(body, {"aps": {"content-available": 1}, "h": "A" * 100})

    def test_the_provider_token(self):
        self.apns(self.env())
        head, claims = self.claims(self.jwt())
        self.assertEqual(head, {"alg": "ES256", "kid": "ABC123DEFG"})
        self.assertEqual(claims, {"iss": "TEAM123456", "iat": int(T0)})
        first = self.jwt()
        self.now = T0 + 49 * 60
        self.apns(self.env())
        self.assertEqual(self.jwt(), first)                       # kept for 50 minutes
        self.now = T0 + 50 * 60
        self.apns(self.env())
        self.assertNotEqual(self.jwt(), first)                    # then a new one
        self.assertEqual(self.claims(self.jwt())[1]["iat"], int(T0 + 50 * 60))

    def test_an_expired_token_is_renewed_but_not_within_20_minutes(self):
        self.apns(self.env())
        first = self.jwt()
        self.now = T0 + 10 * 60
        self.answers = [(403, {}, b'{"reason":"ExpiredProviderToken"}')]
        self.assertEqual(self.apns(self.env()), (502, "apns_error", "ExpiredProviderToken"))
        self.apns(self.env())
        self.assertEqual(self.jwt(), first)                       # 10 minutes old: APNs would refuse a new one
        self.now = T0 + 25 * 60
        self.answers = [(403, {}, b'{"reason":"ExpiredProviderToken"}')]
        self.apns(self.env())
        self.apns(self.env())
        self.assertNotEqual(self.jwt(), first)

    def test_answers(self):
        for answer, want in [
            ((410, {}, b'{"reason":"Unregistered","timestamp":1800000000000}'), (410, "unregistered")),
            ((400, {}, b'{"reason":"BadDeviceToken"}'), (410, "unregistered")),
            ((429, {}, b'{"reason":"TooManyRequests"}'), (429, "rate")),
            ((400, {}, b'{"reason":"DeviceTokenNotForTopic"}'), (502, "apns_error", "DeviceTokenNotForTopic")),
            ((500, {}, b"not json"), (502, "apns_error", "500")),
            (OSError("reset"), (502, "network")),
        ]:
            self.answers = [answer]
            self.assertEqual(self.apns(self.env()), want, answer)

    def test_a_token_that_is_not_hex_never_reaches_apple(self):
        for token in ("../../3/device/x", "a1" * 32 + "?x", "zz" * 32, "a1"):
            self.assertEqual(self.apns(self.env(token=token)), (400, "bad_token"), token)
        self.assertEqual(self.calls, [])

    def test_settings(self):
        self.assertIsNone(self.A.Apns.from_env({}))
        cfg = {"key": self.pem, "key_id": "ABC123DEFG", "team_id": "TEAM123456"}
        a = self.A.Apns.from_env({"HUB_CONNECT_APNS": json.dumps(cfg)})
        self.assertEqual((a.key_id, a.team_id, a.topic), ("ABC123DEFG", "TEAM123456", "com.icons8.hub.mobile"))
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({**cfg, "topic": "com.example.maps"}, f)
        self.addCleanup(os.unlink, f.name)
        self.assertEqual(self.A.Apns.from_env({"HUB_CONNECT_APNS_FILE": f.name}).topic, "com.example.maps")
        for k in ("key", "key_id", "team_id"):
            with self.assertRaises(ValueError):
                self.A.Apns.from_env({"HUB_CONNECT_APNS": json.dumps({**cfg, k: ""})})
        with self.assertRaises(ValueError):
            self.A.Apns.from_env({"HUB_CONNECT_APNS": json.dumps({**cfg, "key": "not a key"})})

    def test_the_server_takes_the_sender_from_its_settings(self):
        from tests.test_connect_service import NO_SERVER, SERVER_HERE, server_module
        if not SERVER_HERE:
            self.skipTest(NO_SERVER)
        S = server_module()
        cfg = {"key": self.pem, "key_id": "ABC123DEFG", "team_id": "TEAM123456"}
        with mock.patch.dict(os.environ, {"HUB_CONNECT_DOMAIN": "connect.example.test",
                                          "HUB_CONNECT_APNS": json.dumps(cfg)}):
            srv = S.from_env()
        self.assertEqual(srv.senders["apns"].key_id, "ABC123DEFG")
        with mock.patch.dict(os.environ, {"HUB_CONNECT_DOMAIN": "connect.example.test"}):
            os.environ.pop("HUB_CONNECT_APNS", None)
            os.environ.pop("HUB_CONNECT_APNS_FILE", None)
            self.assertNotIn("apns", S.from_env().senders)


def cert(name):
    """a self-signed certificate for `name` and a client context that trusts only it"""
    import datetime
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    k = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(k.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(hours=1))
         .not_valid_after(now + datetime.timedelta(days=1))
         .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
         .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
         .sign(k, hashes.SHA256()))
    d = tempfile.mkdtemp(prefix="connect-apns-")
    crt, key = os.path.join(d, "c.pem"), os.path.join(d, "k.pem")
    with open(crt, "wb") as f:
        f.write(c.public_bytes(serialization.Encoding.PEM))
    with open(key, "wb") as f:
        f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()))
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(crt, key)
    server.set_alpn_protocols(["h2"])
    client = ssl.create_default_context(cafile=crt)
    return server, client


class FakeApple:
    """an HTTP/2 server on 127.0.0.1 that answers every request with `answer` and counts its connections; `drop`
    closes the current connection with a GOAWAY after its next answer"""

    def __init__(self, ctx):
        self.ctx, self.seen, self.conns = ctx, [], 0
        self.answer = (200, b"")
        self.drop = False
        self.ls = socket.create_server(("127.0.0.1", 0))
        self.port = self.ls.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                raw, _ = self.ls.accept()
            except OSError:
                return
            self.conns += 1
            threading.Thread(target=self.serve, args=(raw,), daemon=True).start()

    def serve(self, raw):
        try:
            s = self.ctx.wrap_socket(raw, server_side=True)
        except (OSError, ssl.SSLError):
            return
        c = h2.connection.H2Connection(config=h2.config.H2Configuration(client_side=False, header_encoding="utf-8"))
        c.initiate_connection()
        s.sendall(c.data_to_send())
        heads, bodies = {}, {}
        while True:
            try:
                data = s.recv(65536)
            except OSError:
                return
            if not data:
                return
            for ev in c.receive_data(data):
                if isinstance(ev, h2.events.RequestReceived):
                    heads[ev.stream_id], bodies[ev.stream_id] = dict(ev.headers), b""
                elif isinstance(ev, h2.events.DataReceived):
                    bodies[ev.stream_id] += ev.data
                    c.acknowledge_received_data(ev.flow_controlled_length, ev.stream_id)
                elif isinstance(ev, h2.events.StreamEnded):
                    self.seen.append((heads[ev.stream_id], bodies[ev.stream_id]))
                    status, body = self.answer
                    c.send_headers(ev.stream_id, [(":status", str(status)), ("apns-id", "x")], end_stream=not body)
                    if body:
                        c.send_data(ev.stream_id, body, end_stream=True)
                    if self.drop:
                        self.drop = False
                        c.close_connection()
                        s.sendall(c.data_to_send())
                        s.close()
                        return
            s.sendall(c.data_to_send())


@unittest.skipIf(ec is None or h2 is None, "no cryptography or h2 library")
class Http2(unittest.TestCase):
    def setUp(self):
        self.A = load()
        server, client = cert("api.sandbox.push.apple.com")
        self.apple = FakeApple(server)
        self.addCleanup(self.apple.ls.close)
        _, pem = p8()
        transport = self.A.H2(context=client, address={"api.sandbox.push.apple.com": ("127.0.0.1", self.apple.port)})
        self.addCleanup(transport.close)
        self.apns = self.A.Apns({"key": pem, "key_id": "ABC123DEFG", "team_id": "TEAM123456"}, transport=transport)

    def env(self, **kw):
        return {"token": TOKEN, "platform": "apns", "env": "sandbox", "kind": "alert", "collapse": None,
                "expires": int(T0), "h": "A" * 100, **kw}

    def test_pushes_share_one_connection_and_a_closed_one_is_opened_again(self):
        self.assertEqual(self.apns(self.env()), (200, None))
        self.assertEqual(self.apns(self.env()), (200, None))
        self.assertEqual(self.apple.conns, 1)
        head, body = self.apple.seen[0]
        self.assertEqual((head[":method"], head[":path"], head[":authority"], head["apns-topic"]),
                         ("POST", f"/3/device/{TOKEN}", "api.sandbox.push.apple.com", "com.icons8.hub.mobile"))
        self.assertEqual(json.loads(body)["h"], "A" * 100)
        self.apple.drop = True
        self.apple.answer = (410, b'{"reason":"Unregistered"}')
        self.assertEqual(self.apns(self.env()), (410, "unregistered"))
        self.apple.answer = (200, b"")
        self.assertEqual(self.apns(self.env()), (200, None))     # Apple closed it: a new connection, no failure
        self.assertEqual(self.apple.conns, 2)


if __name__ == "__main__":
    unittest.main()
