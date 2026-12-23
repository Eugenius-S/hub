"""The direct path at home (modules/connect/direct.py, spec d3212826 §4): a paired phone on the hub's network reaches
the page's HTTP server on the direct port with the same TLS, the same pin and the same device certificate as through
hub-connect; no pairing there, only private sources, a revocation closes what is open; the port listens only while the
channel is on, a phone is paired and the switch is on.

The stand is test_connect_link's (the server, the hub's link, a fake phone on 127.0.0.1); the direct port listens on
the loopback, which the stand lets in in place of a home network (the real rule refuses 127/8 — tested apart)."""
import tests  # noqa: F401 — keeps the machine's settings out
import ipaddress
import json
import os
import socket
import ssl
import time
import unittest
from unittest import mock

from tests import test_connect_link as T

LOOP = "127.0.0.1"


def addr(a, b, c, d):
    """an address built from its numbers: private ranges are not written as text in the tests"""
    return str(ipaddress.IPv4Address((a << 24) | (b << 16) | (c << 8) | d))


class SeenPath(T.Seen):
    def do_GET(self):
        if self.path == "/path":
            body = json.dumps({"peer": self.client_address[0], "direct": self.client_address[1]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        return super().do_GET()


@unittest.skipIf(T.x509 is None, "no cryptography library")
class TestDirect(unittest.TestCase):
    setUp_link = T.TestLink.setUp
    _spki = T.TestLink._spki
    tls = T.TestLink.tls
    request = T.TestLink.request
    csr = T.TestLink.csr
    paired = T.TestLink.paired

    def setUp(self):
        self.setUp_link()
        from modules.connect import direct
        self.direct = direct
        self.page.RequestHandlerClass = SeenPath

        def dispatch(t, dev, direct=False):
            self.page.process_request(t, (self.link.PEER + dev, 1 if direct else 0))
        self.lk.dispatch = dispatch

    def port_of(self, every=3600, find=lambda: [LOOP], ok=lambda ip: ip == LOOP):
        d = self.direct.Direct(self.lk, find=find, source_ok=ok, every=every)
        self.addCleanup(d.close)
        return d

    def refused(self, port, host=LOOP):
        """the port takes no connection within the accept thread's look (it sees its listener closed)"""
        until = time.monotonic() + self.direct.ACCEPT_WAIT + 2
        while time.monotonic() < until:
            try:
                socket.create_connection((host, port), timeout=2).close()
            except OSError:
                return True
            time.sleep(0.1)
        return False

    def dtls(self, cert=None, port=None, host=LOOP):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE        # the trust is the pin below
        if cert:
            ctx.load_cert_chain(cert, self.kp)
        raw = socket.create_connection((host, port), timeout=10)
        t = ctx.wrap_socket(raw)               # an address, no name: no SNI, as the phone's direct path
        self.assertEqual(T.hashlib.sha256(self._spki(t.getpeercert(binary_form=True))).digest(), self.pin)
        return t

    def test_pairing_turns_it_on_but_not_over_an_owners_off(self):
        self.assertNotIn("direct", self.keys.read(self.state))
        self.paired()
        self.assertIs(self.keys.read(self.state)["direct"], True)
        with self.keys.editing(self.state) as s:
            s["direct"] = False
        code, _ = self.keys.new_code(self.state)
        self.dev_key = T.ec.generate_private_key(T.ec.SECP256R1())
        with open(self.kp, "wb") as f:
            f.write(self.dev_key.private_bytes(T.serialization.Encoding.PEM, T.serialization.PrivateFormat.PKCS8,
                                               T.serialization.NoEncryption()))
        self.assertEqual(self.keys.pair(self.state, {"token": code, "csr": self.csr()})[0], 200)
        self.assertIs(self.keys.read(self.state)["direct"], False)

    def test_a_mac_does_not_turn_it_on_and_alone_keeps_no_port_open(self):
        """the desktop app reaches the hub through the server: a Mac's pairing sets no `direct`, and after a phone was
        paired and unpaired (the switch stays on) the port closes though the Mac is still there"""
        def pair(os_name):
            code, _ = self.keys.new_code(self.state)
            self.dev_key = T.ec.generate_private_key(T.ec.SECP256R1())
            status, got = self.keys.pair(self.state, {"token": code, "csr": self.csr(), "name": "x", "model": "Mac", "os": os_name})
            self.assertEqual(status, 200, got)
            return got["device"]
        d = self.port_of()
        pair("macOS 27.2.1")
        self.assertNotIn("direct", self.keys.read(self.state))
        d.tick()
        self.assertEqual(d.listeners, {})
        phone = pair("iOS 27.2")
        self.assertIs(self.keys.read(self.state)["direct"], True)
        d.tick()
        self.assertEqual(list(d.listeners), [LOOP])
        self.keys.revoke(self.state, phone)
        d.tick()
        self.assertEqual(d.listeners, {})
        from modules.connect import web
        self.assertEqual(web.direct_status(self.state)["state"], "no_phone")

    def test_a_known_device_directly(self):
        ans, cp = self.paired()
        d = self.port_of()
        d.tick()
        self.assertEqual(list(d.listeners), [LOOP])
        status, got = self.request(self.dtls(cp, d.port), "GET", "/path")
        self.assertEqual((status, got), (200, {"peer": "connect:" + ans["device"], "direct": 1}))
        status, got = self.request(self.dtls(cp, d.port), "GET", "/api/app/hello")
        self.assertEqual(got["who"], {"local": False, "provider": "connect", "who": "device:" + ans["device"]})
        # through the server the same device is marked 0
        self.assertEqual(self.request(self.tls(cp), "GET", "/path")[1]["direct"], 0)

    def test_the_devices_path_while_open(self):
        ans, cp = self.paired()
        d = self.port_of()
        d.tick()
        t = self.dtls(cp, d.port)
        t.sendall(f"GET /slow HTTP/1.1\r\nHost: {self.route}.s1.{T.DOMAIN}\r\n\r\n".encode())
        self.assertTrue(t.recv(4096))
        self.assertEqual(self.lk.paths(), {ans["device"]: "direct"})
        t.close()

    def test_no_pairing_without_a_certificate(self):
        self.paired()
        d = self.port_of()
        d.tick()
        code, _ = self.keys.new_code(self.state)
        self.assertEqual(self.request(self.dtls(None, d.port), "POST", "/connect/v1/pair",
                                      {"v": 1, "token": code, "csr": self.csr()})[0], 0)
        self.assertEqual(self.request(self.dtls(None, d.port), "GET", "/"), (0, None))
        self.assertIn("pair", self.keys.read(self.state))       # the code is not spent

    def test_revocation_closes_a_direct_connection_and_refuses_the_next(self):
        ans, cp = self.paired()
        d = self.port_of()
        d.tick()
        t = self.dtls(cp, d.port)
        t.sendall(f"GET /slow HTTP/1.1\r\nHost: {self.route}.s1.{T.DOMAIN}\r\n\r\n".encode())
        self.assertTrue(t.recv(4096))
        self.assertTrue(self.keys.revoke(self.state, ans["device"]))
        t.settimeout(30)
        how = "eof"
        try:
            while t.recv(65536):
                pass
        except TimeoutError:
            how = "timeout"
        except (ssl.SSLError, OSError):
            how = "closed"
        self.assertNotEqual(how, "timeout")
        self.assertEqual(self.request(self.dtls(cp, d.port), "GET", "/"), (403, {"code": "device_revoked"}))

    def test_a_source_not_let_in_is_closed_before_tls(self):
        ans, cp = self.paired()
        d = self.port_of(ok=lambda ip: False)
        d.tick()
        with self.assertRaises((ssl.SSLError, OSError)):
            self.dtls(cp, d.port)

    def test_handshakes_at_once_are_limited(self):
        self.paired()
        d = self.port_of()
        d.tick()
        held = [socket.create_connection((LOOP, d.port), timeout=5) for _ in range(self.direct.HANDSHAKES)]
        self.addCleanup(lambda: [s.close() for s in held])
        until = time.monotonic() + 5     # every slot taken by a connection that says nothing
        while time.monotonic() < until and d.slots._value:
            time.sleep(0.02)
        self.assertEqual(d.slots._value, 0)
        extra = socket.create_connection((LOOP, d.port), timeout=5)
        extra.settimeout(3)
        try:
            self.assertEqual(extra.recv(1), b"")    # closed with no answer, not left waiting
        except ConnectionResetError:
            pass
        extra.close()

    def test_no_listener_unless_on_paired_and_switched_on(self):
        d = self.port_of()
        d.tick()
        self.assertEqual(d.listeners, {})                   # no device
        ans, cp = self.paired()
        with self.keys.editing(self.state) as s:
            s.pop("direct")                                 # a hub whose phone was paired before this release
        d.tick()
        self.assertEqual(d.listeners, {})
        from modules.connect import cli
        cli.set_direct(self.state, True)
        d.tick()
        self.assertEqual(list(d.listeners), [LOOP])
        t = self.dtls(cp, d.port)
        t.sendall(f"GET /slow HTTP/1.1\r\nHost: {self.route}.s1.{T.DOMAIN}\r\n\r\n".encode())
        self.assertTrue(t.recv(4096))
        cli.set_direct(self.state, False)
        d.tick()
        self.assertEqual(d.listeners, {})
        t.settimeout(10)
        with self.assertRaises((ssl.SSLError, OSError)):      # the open connection is closed with the port
            while t.recv(65536):
                pass
            raise ConnectionError("eof")
        self.assertTrue(self.refused(d.port))
        with self.keys.editing(self.state) as s:
            s["direct"] = True
            s["enabled"] = False                              # the channel off: nothing listens either
        d.tick()
        self.assertEqual(d.listeners, {})

    def test_an_address_that_cannot_be_bound_does_not_keep_the_others_from_listening(self):
        self.paired()
        gone = "203.0.113.5"            # resolved by the machine's name, not on any of its interfaces
        d = self.port_of(find=lambda: [gone, LOOP])
        d.tick()
        self.assertEqual(list(d.listeners), [LOOP])
        port = d.port
        d.tick()
        self.assertEqual((list(d.listeners), d.port), ([LOOP], port))

    def test_a_kept_port_held_for_a_moment_is_not_given_up(self):
        from modules.connect import web
        self.paired()
        busy, kept = self.hold_port()
        d = self.port_of()
        now = [100.0]
        d.mono = lambda: now[0]
        for _ in range(10):                       # many looks in a few seconds (connect.json written): not a reason
            d.tick()
        for step in (30, 30, 29):
            now[0] += step                        # an old process still leaving it for most of BUSY_FOR: wait, do not move
            d.tick()
            self.assertEqual((d.listeners, self.keys.read(self.state)["direct_ports"]), ({}, {"web": kept}))
        busy.close()
        d.tick()
        self.assertEqual((list(d.listeners), d.port), ([LOOP], kept))
        self.assertEqual(web.direct(self.state)["web"], kept)

    def hold_port(self):
        """another program's listener on a port of the direct range, kept as this process's port -> (socket, port)"""
        import random
        for _ in range(50):
            busy = socket.socket()
            try:
                busy.bind((LOOP, random.randint(*self.direct.PORTS)))
            except OSError:
                busy.close()
                continue
            busy.listen(1)
            self.addCleanup(busy.close)
            kept = busy.getsockname()[1]
            with self.keys.editing(self.state) as s:
                s["direct_ports"] = {"web": kept}
            return busy, kept
        self.fail("no free port to hold")

    def test_a_kept_port_held_for_good_is_replaced_after_busy_for(self):
        self.paired()
        busy, kept = self.hold_port()
        d = self.port_of()
        now = [100.0]
        d.mono = lambda: now[0]
        d.tick()
        now[0] += self.direct.BUSY_FOR - 1
        d.tick()
        self.assertEqual(d.listeners, {})
        now[0] += 2
        d.tick()
        self.assertEqual(list(d.listeners), [LOOP])
        self.assertNotEqual(d.port, kept)
        self.assertEqual(self.keys.read(self.state)["direct_ports"], {"web": d.port})

    def test_a_failed_read_of_the_settings_closes_nothing(self):
        ans, cp = self.paired()
        d = self.port_of()
        d.tick()
        t = self.dtls(cp, d.port)
        t.sendall(f"GET /slow HTTP/1.1\r\nHost: {self.route}.s1.{T.DOMAIN}\r\n\r\n".encode())
        self.assertTrue(t.recv(4096))
        real = open

        def emfile(file, *a, **kw):
            if str(file).endswith(self.keys.SETTINGS):
                raise OSError(24, "Too many open files")
            return real(file, *a, **kw)
        with mock.patch("builtins.open", emfile):
            d.tick()
        self.assertEqual(list(d.listeners), [LOOP])
        self.assertTrue(t.recv(4096))                 # the open connection goes on
        t.close()

    def test_the_switch_takes_effect_within_seconds_not_at_the_next_look(self):
        from modules.connect import cli
        self.paired()
        cli.set_direct(self.state, False)
        d = self.port_of(every=3600).start()       # the periodic look is an hour away: only connect.json's change wakes it
        until = time.monotonic() + 5
        while time.monotonic() < until and not d.looks:
            time.sleep(0.05)
        self.assertEqual((d.looks, d.listeners), (1, {}))
        cli.set_direct(self.state, True)
        until = time.monotonic() + 5
        while time.monotonic() < until and not d.listeners:
            time.sleep(0.1)
        self.assertEqual(list(d.listeners), [LOOP])
        cli.set_direct(self.state, False)
        until = time.monotonic() + 5
        while time.monotonic() < until and d.listeners:
            time.sleep(0.1)
        self.assertEqual(d.listeners, {})

    def test_a_gone_address_closes_its_listener_and_connections(self):
        other = "127.0.0.2"
        probe = socket.socket()
        try:
            probe.bind((other, 0))
        except OSError:
            self.skipTest("a second loopback address is not there (macOS)")
        finally:
            probe.close()
        ans, cp = self.paired()
        now = [LOOP]
        d = self.port_of(find=lambda: list(now), ok=lambda ip: ip.startswith("127."))
        d.tick()
        t = self.dtls(cp, d.port)
        t.sendall(f"GET /slow HTTP/1.1\r\nHost: {self.route}.s1.{T.DOMAIN}\r\n\r\n".encode())
        self.assertTrue(t.recv(4096))
        now[:] = [other]
        d.tick()
        self.assertEqual(list(d.listeners), [other])
        self.assertTrue(self.refused(d.port))
        t.settimeout(10)
        with self.assertRaises((ssl.SSLError, OSError)):
            while t.recv(65536):
                pass
            raise ConnectionError("eof")
        self.assertEqual(self.request(self.dtls(cp, d.port, host=other), "GET", "/path")[1]["direct"], 1)

    def test_the_port_is_kept_across_a_restart(self):
        self.paired()
        d = self.port_of()
        d.tick()
        port = d.port
        self.assertEqual(self.keys.read(self.state)["direct_ports"], {"web": port})
        d.close()
        self.assertTrue(self.refused(port))
        again = self.port_of()
        again.tick()
        self.assertEqual(again.port, port)                  # a restart keeps it: the phone's remembered address holds

    def test_hello_names_the_direct_port_only_while_it_listens(self):
        from modules.connect import web
        ans, cp = self.paired()
        self.assertIsNone(web.direct(self.state))
        d = self.port_of()
        d.tick()
        self.assertEqual(web.direct(self.state), {"addrs": [LOOP], "web": d.port})
        files = {"role": "files", "ts": int(time.time()), "direct": {"addrs": [LOOP], "port": d.port + 1}}
        with open(os.path.join(self.state, "connect-status-files.json"), "w") as f:
            json.dump(files, f)
        self.assertEqual(web.direct(self.state), {"addrs": [LOOP], "web": d.port, "files": d.port + 1})
        self.assertIsNone(web.direct(self.state, now=time.time() + web.DIRECT_FRESH + 60))   # a process gone quiet
        d.close()
        self.assertIsNone(web.direct(self.state))

    def test_the_status_names_each_devices_path_and_this_device(self):
        import types
        from modules.connect import web
        ans, cp = self.paired()
        d = self.port_of()
        d.tick()
        t = self.dtls(cp, d.port)
        t.sendall(f"GET /slow HTTP/1.1\r\nHost: {self.route}.s1.{T.DOMAIN}\r\n\r\n".encode())
        self.assertTrue(t.recv(4096))
        page = types.SimpleNamespace(state_dir=self.state, connect_link=self.lk)
        phone = types.SimpleNamespace(client_address=(self.link.PEER + ans["device"], 1))
        st = web.status(page, phone)
        self.assertEqual([(x["path"], x["me"]) for x in st["devices"]], [("direct", True)])
        import platforms
        # the page's firewall advice differs by the OS; on Windows and macOS it names the program that listens
        self.assertEqual(st["direct"], {"on": True, "state": "listening", "addrs": [LOOP], "ports": [d.port],
                                        "os": platforms.current.APP_OS, "program": web._program()})
        browser = types.SimpleNamespace(client_address=("127.0.0.1", 50000))
        self.assertEqual([x["me"] for x in web.status(page, browser)["devices"]], [False])
        t.close()


class TestRules(unittest.TestCase):
    def test_private_addresses_only(self):
        from modules.connect import direct
        for a in (addr(10, 1, 2, 3), addr(172, 16, 0, 1), addr(172, 31, 255, 1), addr(192, 168, 1, 20),
                  "::ffff:" + addr(192, 168, 1, 20)):
            self.assertTrue(direct.private(a), a)
        for a in ("127.0.0.1", addr(169, 254, 3, 4), addr(100, 64, 1, 1), addr(172, 32, 0, 1), "203.0.113.5",
                  "::1", "fe80::1%en0", "not an address", ""):
            self.assertFalse(direct.private(a), a)

    def test_the_machines_addresses(self):
        from modules.connect import direct
        home = addr(192, 168, 1, 20)
        found = ["127.0.1.1", addr(100, 64, 1, 1), addr(169, 254, 3, 4), addr(10, 0, 0, 5), addr(172, 17, 0, 1),
                 "203.0.113.5", home, addr(10, 9, 9, 9), addr(10, 8, 8, 8)]

        class Udp:
            def __init__(self, *a):
                pass

            def connect(self, where):
                pass

            def getsockname(self):
                return (home, 50000)

            def close(self):
                pass
        with mock.patch.object(direct.socket, "socket", Udp), \
                mock.patch.object(direct.socket, "getaddrinfo",
                                  return_value=[(2, 1, 6, "", (a, 0)) for a in found]):
            got = direct.addresses()
        self.assertEqual(got, [home, addr(10, 0, 0, 5), addr(172, 17, 0, 1), addr(10, 9, 9, 9)])

    def test_the_firewall_advice_names_the_file_that_listens(self):
        # a firewall rule binds to the file itself: a link resolved, a venv's launcher passed for the base interpreter,
        # a macOS framework build's Python.app (its bin/python3 only executes that app)
        import sys
        import tempfile
        from modules.connect import web
        from tests import winsafe
        with tempfile.TemporaryDirectory() as tmp:
            framework = os.path.join(tmp, "Python.framework", "Versions", "current")
            with mock.patch.object(sys, "_framework", "Python", create=True), \
                    mock.patch.object(sys, "base_prefix", framework):
                self.assertEqual(web._program(), os.path.join(framework, "Resources", "Python.app"))
            real = os.path.join(tmp, "python-real")
            open(real, "w").close()
            link = os.path.join(tmp, "python3")
            winsafe.symlink(self, real, link)
            with mock.patch.object(sys, "_framework", "", create=True), \
                    mock.patch.object(sys, "_base_executable", link, create=True), \
                    mock.patch.object(sys, "executable", os.path.join(tmp, "venv", "python3")):
                self.assertEqual(web._program(), os.path.realpath(real))

    def test_wanted(self):
        from modules.connect import direct
        self.assertTrue(direct.wanted({"enabled": True, "devices": {"d": {}}, "direct": True}))
        for s in ({"enabled": True, "devices": {"d": {}}}, {"enabled": True, "devices": {"d": {}}, "direct": False},
                  {"enabled": True, "devices": {}, "direct": True},
                  {"enabled": True, "devices": {"m": {"os": "macOS 27.2"}}, "direct": True}, {"enabled": False, "devices": {"d": {}}, "direct": True},
                  {"enabled": True, "devices": {"d": {}}, "direct": "yes"}):
            self.assertFalse(direct.wanted(s), s)


if __name__ == "__main__":
    unittest.main()
