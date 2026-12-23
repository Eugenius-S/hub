"""Request bodies on the relay (relay/server.py body_size, Handler.begin): when a connection is kept and when it closes.
The relay runs in this process on a free port; the requests are signed by the core's own client and sent as raw bytes."""
import tests  # noqa: F401 — keeps the machine's settings out
import json
import platforms
import unittest
from unittest import mock

from tests.test_httpbody import Early, request, talk
from tests.test_hubbus import need_ssh
from tests.test_hubbus_s2 import Ident, server_module
from tests.test_relay_pipe import Relay, v3


class Lengths(unittest.TestCase):
    def test_the_length_by_the_header_lines(self):
        size = server_module().body_size
        n = b"Content-Length: 7\r\n"
        for lines, want in (([], 0), ([b"Host: x\r\n"], 0), ([n], 7), ([b"content-length:7 \r\n", b"X: y\r\n"], 7),
                            ([b"Content-Length: 0\r\n"], 0), ([n, n], None), ([b"Content-Length: 0\r\n", n], None),
                            ([b"Transfer-Encoding: chunked\r\n"], None), ([b"transfer-encoding: x\r\n", n], None),
                            ([b"Content-Length : 7\r\n"], None), ([b"X: a\r\n", b" folded\r\n"], None),
                            ([b"X: a\rb\r\n"], None), ([b"X: a\n", n], None),
                            *(([b"Content-Length: " + bad + b"\r\n"], None) for bad in
                              (b"+7", b"-1", b"1_0", b"0x7", b"7, 7", b"", b"\xb2", b"9" * 40))):
            with self.subTest(lines=lines):
                self.assertEqual(size([*lines, b"\r\n"]), want)
        self.assertIsNone(size([b"Host: x\r\n", b"\n"]))


@need_ssh
class Relayed(Early, unittest.TestCase):
    def setUp(self):
        self.relay = Relay(server_module())
        self.addCleanup(platforms.current.rmtree, self.relay.folder)
        self.addCleanup(self.relay.stop)
        self.port = self.relay.server.server_address[1]
        self.hub = Ident(self.relay, "a")
        self.hub.join(self.relay.invite(), "a")

    def signed(self, method, path, payload=None, version="4", extra=b"", lines=None):
        """A hub's signed request as bytes; `extra` — bytes after its own body, counted in a GET's length; `lines` —
        the framing lines instead of the true Content-Length."""
        body = b"" if payload is None else json.dumps(payload).encode()
        headers = [f"{k}: {v}" for k, v in v3(self.hub, version)._signed(method, path, body)[0].items()]
        if lines is not None:
            return request(method, path, headers + lines, body + extra, length=False)
        return request(method, path, headers, body + extra, length=method == "POST" or bool(extra))

    def inner(self):
        return request("GET", "/healthz", length=False)

    def nothing_came(self):   # one_answer counts the answers: the bytes after the first request got none
        pass

    def test_a_get_with_a_body(self):
        self.refused([(p, 200, "GET", p, {}) for p in ("/healthz", "/v1/hello")])
        for path in ("/v1/inbox?wait=0", "/v1/invites", f"/v1/peer?fp={self.hub.fp}"):
            with self.subTest(path):
                self.one_answer(self.signed("GET", path, extra=self.inner()))

    def test_every_refusal(self):
        self.refused([(f"{m} {p}", None, m, p, {}) for m in ("GET", "POST", "PUT", "HEAD", "OPTIONS", "DELETE")
                      for p in ("/v1/send", "/v1/inbox", "/v1/join", "/no-such", f"/v1/pipe/{self.hub.fp}/{'0' * 32}")])

    def test_a_length_that_is_not_certain(self):
        for method, path in (("GET", "/healthz"), ("GET", "/v1/hello"), ("POST", "/v1/allow"), ("PUT", "/v1/pipe/x/y")):
            self.framings(method, path)

    def test_a_signed_request_whose_length_is_not_certain(self):
        payload = {"from": []}
        n = f"Content-Length: {len(json.dumps(payload))}"
        for name, lines in (("chunked and a length", ["Transfer-Encoding: chunked", n]), ("two lengths", [n, n]),
                            ("another length after", [n, "Content-Length: 0"]), ("a folded line", [n, " x"])):
            with self.subTest(name):
                self.one_answer(self.signed("POST", "/v1/allow", payload, lines=lines, extra=self.inner()), 411)

    def test_a_number_that_is_not_plain_digits_is_a_counted_refusal(self):
        wait, h = "/v1/inbox?wait=", dict(v3(self.hub)._signed("GET", "/v1/inbox", b"")[0])
        pipe = f"/v1/pipe/{self.hub.fp}/{'0' * 32}?at="
        cases = [("GET", "/v1/inbox", {**h, "X-Hub-Time": t}, 401) for t in (chr(0xb2), "9" * 5000, "-1", "")]
        cases += [("GET", wait + n, h, 400) for n in ("%C2%B2", "9" * 5000, "-1", "%D9%A3")]
        cases += [("GET", pipe + n + "&try=1", h, 400) for n in ("%C2%B2", "9" * 5000)]
        cases += [("GET", "/v1/inbox?" + chr(0xe9), h, 401), ("GET", "/v1/inbox", {**h, "X-Hub-Bus-V": chr(0xb2)}, 400)]
        core = self.relay.core
        for method, path, headers, code in cases:
            with self.subTest(path=path[:60], time=headers["X-Hub-Time"][:12]):
                core.loose.clear()
                raw = "".join([f"{method} {path} HTTP/1.1\r\n", *(f"{k}: {v}\r\n" for k, v in headers.items()), "\r\n"])
                codes, closed, got = talk(self.port, raw.encode("latin-1"))
                self.assertEqual((codes, closed), ([code], True), got[:300])
                self.assertEqual([n for _, n in core.loose.values()], [1])

    def test_the_address_limit_stops_them(self):
        raw = b"GET /v1/inbox HTTP/1.1\r\n" + b"".join(
            f"{k}: {v}\r\n".encode("latin-1") for k, v in {**v3(self.hub)._signed("GET", "/v1/inbox", b"")[0],
                                                          "X-Hub-Time": chr(0xb2)}.items()) + b"\r\n"
        now = self.relay.core.now()
        with mock.patch.object(self.relay.core, "now", return_value=now):   # one minute, however slow the machine
            codes = [talk(self.port, raw)[0] for _ in range(32)]
        self.assertEqual(codes, [[401]] * 30 + [[429]] * 2)

    def test_a_body_over_the_limit(self):
        self.one_answer(request("POST", "/v1/send", ["Content-Length: 99999999"], self.inner(), length=False), 413)

    def test_ordinary_requests_of_hubs_keep_the_connection(self):
        for version in ("3", "4"):
            with self.subTest(version):
                raws = [self.inner(), request("GET", "/v1/hello", length=False),
                        request("GET", "/healthz", ["Content-Length: 0"], length=False),
                        self.signed("POST", "/v1/allow", {"from": []}, version),
                        self.signed("GET", "/v1/inbox?wait=1", version=version),   # a long poll, waited out
                        self.signed("GET", "/v1/invites", version=version),
                        self.signed("POST", "/v1/ack", {"items": []}, version), self.inner()]
                self.kept(raws, [200] * len(raws))


if __name__ == "__main__":
    unittest.main()
