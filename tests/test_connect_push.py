"""Pushes through hub-connect (spec d3121692 §3.7, §4.6, §5.3): what the phone opens and what nobody else can.

- the hub seals the push for the phone's own X25519 key (HPKE, the bus's suite, `info` naming the route and the
  device): the phone's key opens it, another device's `info` does not; a long push is fitted into 2048 bytes;
- the push module sends a paired phone's token through the channel without an APNs key of the hub's own, with the
  banner's text inside the sealed block only; unpairing the phone drops its token;
- the server takes a signed push, keeps its limits (a route's, a token's), passes an `unregistered` back, refuses an
  unsigned one and a block that is not base64url; no sender for the platform — 503;
- FCM: a data message with the sealed block only, the access token asked once and kept, an unregistered token said."""
import tests  # noqa: F401 — keeps the machine's settings out
import asyncio
import base64
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
from unittest import mock

from tests.test_connect_service import DOMAIN, NO_SERVER, SERVER_HERE, server_module
from tests.test_push import CFG, T0, snap

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa, x25519
except ImportError:
    rsa = x25519 = None
try:
    from cryptography.hazmat.primitives import hpke  # noqa: F401 — cryptography >= 47, as the bus
except ImportError:
    hpke = None


def b64e(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


@unittest.skipIf(hpke is None, "no cryptography library with HPKE")
class Sealed(unittest.TestCase):
    def setUp(self):
        from modules.connect import keys, push
        self.keys, self.push = keys, push
        self.tmp = tempfile.mkdtemp(prefix="connect-push-")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        os.makedirs(os.path.join(self.tmp, "conf"))
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(self.tmp, "conf", "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        self.route = keys.ensure(self.state, "s1.example.test")
        self.phone = x25519.X25519PrivateKey.generate()
        self.pk = b64e(self.phone.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))

    def open(self, h, device):
        from core import bus
        lib = bus.crypto(self.state)
        info = f"hub-connect-v1 push|{self.route}|{device}".encode()
        return json.loads(lib.suite.decrypt(b64d(h), self.phone, info=info))

    def test_the_phone_opens_it_another_device_does_not(self):
        data = self.push.plain({"v": 1, "rev": 3, "key": "habc", "kind": "ask", "closed": []},
                               {"title": "maps: a format", "body": "CSV or JSON?", "session": "maps", "card": 12},
                               now=T0, name="maps hub")
        h = self.push.seal(self.state, self.pk, data, "d" * 26)
        got = self.open(h, "d" * 26)
        self.assertEqual((got["title"], got["body"], got["url"], got["name"], got["ts"]),
                         ("maps: a format", "CSV or JSON?", "#/s/maps/q12", "maps hub", int(T0)))
        self.assertEqual(got["hub"]["key"], "habc")
        self.assertTrue(got["id"])
        with self.assertRaises(Exception):
            self.open(h, "e" * 26)

    def test_a_long_push_fits(self):
        hub = {"v": 1, "rev": 1, "key": "h1", "kind": "ask", "closed": ["h%015d" % i for i in range(200)],
               "open": ["h%015d" % i for i in range(60)]}
        data = self.push.plain(hub, {"title": "t", "body": "β" * 3000}, now=T0)
        h = self.push.seal(self.state, self.pk, data, "d" * 26)
        self.assertLessEqual(len(h), 2732)
        got = self.open(h, "d" * 26)
        self.assertNotIn("open", got["hub"])


class Plain(unittest.TestCase):
    """§3.7: what goes inside the sealed block, with no cipher needed to check it"""
    HUB = {"v": 1, "rev": 1, "key": "h1", "kind": "ask", "closed": []}

    def setUp(self):
        from modules.connect import push
        self.push = push

    def test_the_id_is_16_random_bytes_in_hex(self):
        ids = {self.push.plain(self.HUB, None, now=T0)["id"] for _ in range(3)}
        self.assertEqual(len(ids), 3)
        for i in ids:
            self.assertRegex(i, r"^[0-9a-f]{32}$")

    def test_the_address_is_one_q_whatever_the_card(self):
        """the core's asks carry the card as "q474", a bare number may come too; the phone drops "#/s/maps/qq474\""""
        for card in ("q474", 474, "474"):
            data = self.push.plain(self.HUB, {"title": "t", "body": "b", "session": "maps-03", "card": card}, now=T0)
            self.assertEqual(data["url"], "#/s/maps-03/q474", card)
        self.assertEqual(self.push.plain(self.HUB, {"title": "t", "body": "b", "session": "maps"}, now=T0)["url"],
                         "#/s/maps")


@unittest.skipIf(x25519 is None, "no cryptography library")
class Module(unittest.TestCase):
    """the push module of the page with a phone paired through the channel and no APNs key of the hub's own"""

    def setUp(self):
        from modules.connect import keys
        from modules.web import push
        self.keys = keys
        self.tmp = tempfile.mkdtemp(prefix="connect-pushmod-")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        os.makedirs(os.path.join(self.tmp, "conf"))
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(self.tmp, "conf", "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        s = keys.read(self.state)
        s.update(enabled=True, server="https://connect.example.test", shard="s1", shard_host="s1.example.test")
        s["devices"]["d" * 26] = {"name": "Pixel", "push_key": "A" * 43}
        keys.write(self.state, s)
        self.snap = snap()
        self.sent = []
        self.apns = []
        self.p = push.Push(self.state, lambda: self.snap, lambda: {}, lambda *a: self.apns.append(a) or (200, ""))
        self.p.connect_sender = lambda st, meta, hub, kind, alert: self.sent.append((meta, hub, kind, alert)) or (200, "")

    def step(self, now):
        self.p.tick(now)
        return self.p.flush(now)

    def test_a_question_goes_through_the_channel(self):
        self.assertTrue(self.p.register("fcm-token:APA91b_x", via="connect", platform="fcm", device="d" * 26))
        self.assertFalse(self.p.register("fcm-token", via="connect", platform="sms", device="d" * 26))
        self.assertFalse(self.p.register("fcm-token", via="connect", platform="fcm", device=""))
        self.step(T0)
        self.snap = snap("r1")
        self.assertEqual(self.step(T0 + 3), 1)
        meta, hub, kind, alert = self.sent[0]
        self.assertEqual((meta["token"], meta["platform"], meta["device"], kind), ("fcm-token:APA91b_x", "fcm", "d" * 26,
                                                                                   "alert"))
        self.assertEqual(alert["title"], "Question r1?")
        self.assertIn("key", hub)
        self.assertEqual(self.apns, [])                  # nothing went the direct way

    def test_a_token_the_server_calls_bad_is_dropped(self):
        """an APNs token the app sent in another form than hex: the server refuses it (400 bad_token) on every push;
        kept, it would spend the route's hourly pushes for nothing"""
        self.p.register("AbC+/=", via="connect", platform="apns", device="d" * 26)
        self.p.connect_sender = lambda st, meta, hub, kind, alert: self.sent.append(meta) or (400, "bad_token")
        self.step(T0)
        self.snap = snap("r1")
        self.step(T0 + 3)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.p.data["tokens"], {})

    def test_a_refusal_of_the_server_is_not_an_apns_one(self):
        from modules.web import push
        logged = []
        self.p.log = lambda *a, **kw: logged.append(" ".join(map(str, a)))
        self.p.register("fcm-token:x", via="connect", platform="fcm", device="d" * 26)
        self.p.connect_sender = lambda st, meta, hub, kind, alert: (403, "blocked")
        push._jwt["kept"] = ("a jwt of the direct path", T0)
        self.addCleanup(push._jwt.pop, "kept", None)
        self.step(T0)
        self.snap = snap("r1")
        self.step(T0 + 3)
        self.assertIn("kept", push._jwt)                 # the direct path's provider token is not thrown away
        self.assertFalse(any("APNs" in line for line in logged), logged)

    def test_unpairing_drops_the_token(self):
        self.p.register("fcm-token:x", via="connect", platform="fcm", device="d" * 26)
        self.keys.revoke(self.state, "d" * 26)
        self.step(T0)
        self.assertEqual(self.p.data["tokens"], {})

    def test_the_direct_path_is_untouched_without_a_key(self):
        self.p.register("ab" * 32)                       # an APNs token of the direct path, no key in hub.json
        self.p.register("fcm-token:x", via="connect", platform="fcm", device="d" * 26)
        self.step(T0)
        self.snap = snap("r1")
        self.step(T0 + 3)
        self.assertEqual([m["token"] for m, *_ in self.sent], ["fcm-token:x"])
        self.assertEqual(self.apns, [])

    def test_with_a_key_both_paths(self):
        self.p.config = lambda: CFG
        self.p.register("ab" * 32)
        self.p.register("fcm-token:x", via="connect", platform="fcm", device="d" * 26)
        self.step(T0)
        self.snap = snap("r1")
        self.step(T0 + 3)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(len(self.apns), 1)


@unittest.skipIf(x25519 is None, "no cryptography library")
@unittest.skipUnless(SERVER_HERE, NO_SERVER)
class Server(unittest.TestCase):
    def setUp(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from modules.connect import link
        self.link = link
        S = server_module()
        self.srv = S.Server(domain=DOMAIN, shard="s1", limits={"pushes_route_hour": 3, "pushes_token_hour": 2})
        self.got = []
        self.answer = (200, None)
        self.srv.senders["fcm"] = lambda e: self.got.append(e) or self.answer
        self.loop = asyncio.new_event_loop()
        ready = threading.Event()

        def run():
            asyncio.set_event_loop(self.loop)
            self.loop.run_until_complete(self.srv.start("127.0.0.1", 0, 0, 0))
            ready.set()
            self.loop.run_forever()
        threading.Thread(target=run, daemon=True).start()
        ready.wait(5)
        self.addCleanup(lambda: self.loop.call_soon_threadsafe(self.loop.stop))
        self.key = Ed25519PrivateKey.generate()
        self.dial = link.DirectDial("127.0.0.1", self.srv.ports[0], self.srv.ports[2], "s1")

    def post(self, env, key=None):
        return self.dial.post(key or self.key, "/s1/v1/push", json.dumps(env).encode())

    def env(self, token="t1", **kw):
        return {"token": token, "platform": "fcm", "env": "production", "kind": "alert", "collapse": "c" * 16,
                "expires": int(time.time()) + 3600, "h": "A" * 100, **kw}

    def test_a_signed_push_goes_and_limits_hold(self):
        self.assertEqual(self.post(self.env()), (200, {"ok": True}))
        self.assertEqual(self.got[0]["h"], "A" * 100)
        self.assertEqual(self.post(self.env())[0], 200)
        self.assertEqual(self.post(self.env()), (429, {"code": "rate"}))          # the token's two an hour
        self.assertEqual(self.post(self.env("t2"))[0], 200)
        self.assertEqual(self.post(self.env("t3")), (429, {"code": "rate"}))      # the route's three an hour

    def test_unregistered_goes_back_to_the_hub(self):
        self.answer = (410, "unregistered")
        self.assertEqual(self.post(self.env()), (410, {"code": "unregistered"}))

    def test_apple_s_reason_goes_back_to_the_hub(self):
        self.srv.senders["apns"] = lambda e: (502, "apns_error", "DeviceTokenNotForTopic")
        self.assertEqual(self.post(self.env(platform="apns")),
                         (502, {"code": "apns_error", "reason": "DeviceTokenNotForTopic"}))

    def test_refusals(self):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.srv.ports[0], timeout=5)
        c.request("POST", "/s1/v1/push", json.dumps(self.env()), {"Content-Type": "application/json"})
        self.assertEqual(c.getresponse().status, 401)                             # unsigned
        c.close()
        self.assertEqual(self.post(self.env(h="not base64url!")), (400, {"code": "bad_request"}))
        self.assertEqual(self.post(self.env(h="A" * 2733)), (400, {"code": "bad_request"}))
        self.assertEqual(self.post(self.env(platform="apns")), (503, {"code": "apns_off"}))
        self.assertEqual(self.got, [])


@unittest.skipIf(x25519 is None, "no cryptography library")
class Fcm(unittest.TestCase):
    def setUp(self):
        import importlib.util
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = importlib.util.spec_from_file_location("connect_fcm", os.path.join(here, "connect", "fcm.py"))
        self.F = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.F)
        k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()).decode()
        self.account = {"project_id": "maps-app", "client_email": "push@maps-app.iam.example.test",
                        "private_key": pem, "token_uri": "https://oauth2.example.test/token"}
        self.calls = []
        self.fail = None

    def opener(self, req, timeout=None):
        self.calls.append((req.full_url, req.data))
        if req.full_url.endswith("/token"):
            body = json.dumps({"access_token": "ya29.x", "expires_in": 3600}).encode()
        elif self.fail:
            raise urllib.error.HTTPError(req.full_url, self.fail[0], "", {},
                                         __import__("io").BytesIO(self.fail[1].encode()))
        else:
            body = b'{"name": "projects/maps-app/messages/1"}'
        r = mock.MagicMock()
        r.__enter__.return_value.read.return_value = body
        return r

    def test_a_data_message_and_one_access_token(self):
        f = self.F.Fcm(self.account, opener=self.opener, clock=lambda: 1000.0)
        e = {"token": "t1", "kind": "alert", "collapse": "c1", "expires": 1600, "h": "SEALED"}
        self.assertEqual(f(e), (200, None))
        self.assertEqual(f(dict(e, kind="clear")), (200, None))
        urls = [u for u, _ in self.calls]
        self.assertEqual(urls.count("https://oauth2.example.test/token"), 1)
        msg = json.loads(self.calls[1][1])["message"]
        self.assertEqual(msg["data"], {"h": "SEALED", "kind": "alert", "v": "1"})
        self.assertEqual(msg["android"], {"priority": "HIGH", "collapse_key": "c1", "ttl": "600s"})
        self.assertNotIn("notification", msg)          # nothing readable to Google
        self.assertEqual(json.loads(self.calls[2][1])["message"]["android"]["ttl"], "0s")

    def test_an_unregistered_token(self):
        f = self.F.Fcm(self.account, opener=self.opener, clock=lambda: 1000.0)
        self.fail = (404, '{"error": {"status": "NOT_FOUND", "details": [{"errorCode": "UNREGISTERED"}]}}')
        self.assertEqual(f({"token": "t1", "kind": "alert", "h": "X", "expires": 0}), (410, "unregistered"))
        self.fail = (429, "{}")
        self.assertEqual(f({"token": "t1", "kind": "alert", "h": "X", "expires": 0}), (429, "rate"))


if __name__ == "__main__":
    unittest.main()
