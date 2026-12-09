"""hub-connect's server says why it closed a connection (connect/server.py `refuse`, spec d3121692 §5): a line on stdout
with the port, the reason and the name asked for — never the phone's address — at most REFUSALS_SAID lines a minute,
the rest in one line later; /healthz counts them.

Cases: a phone of a name that is no route of this shard (the entrance's probe «x.s1.…»), of a route not online, with no
PROXY header when one is expected; a phone over its address's ceiling of waiting connections leaves the count of that
address as it was (it was taken down by one on every such refusal before); a hub stream with an unknown ticket; the
line budget."""
import tests  # noqa: F401 — keeps the machine's settings out
import asyncio
import socket
import unittest

from tests.test_connect_service import DOMAIN, NO_SERVER, SERVER_HERE, client_hello, server_module

PHONE = (203, 0, 113, 9)


@unittest.skipUnless(SERVER_HERE, NO_SERVER)
class Refusals(unittest.TestCase):
    def setUp(self):
        self.S = server_module()
        self.t = [1_000_000.0]
        self.srv = self.S.Server(domain=DOMAIN, shard="s1", proxy=True, clock=lambda: self.t[0])
        self.lines = []
        self.srv.out = lambda line, flush=False: self.lines.append(line)

    def header(self):
        return self.S.PROXY_SIG + bytes([0x21, 0x11]) + (12).to_bytes(2, "big") + bytes(PHONE + (10, 0, 0, 1)) \
            + (51000).to_bytes(2, "big") + (443).to_bytes(2, "big")

    def phone(self, data):
        async def run():
            a, b = socket.socketpair()
            b.sendall(data)
            a.setblocking(False)
            await self.srv.on_phone(a)
            gone = a.fileno() == -1
            b.close()
            return gone
        return asyncio.run(run())

    def test_a_name_of_no_route_is_said_with_the_name_and_no_address(self):
        self.assertTrue(self.phone(self.header() + client_hello(f"x.s1.{DOMAIN}")))
        self.assertEqual(self.lines, [f"refused phone bad_name x.s1.{DOMAIN}"])
        self.assertEqual(self.srv.stats()["refused"], {"phone/bad_name": 1})
        self.assertNotIn("203.0.113", " ".join(self.lines))

    def test_a_route_not_online(self):
        self.phone(self.header() + client_hello(f"{'b' * 26}.s1.{DOMAIN}"))
        self.assertEqual(self.lines, ["refused phone offline bbbbbbbb"])

    def test_no_proxy_header(self):
        self.phone(client_hello(f"{'b' * 26}.s1.{DOMAIN}"))
        self.assertEqual(self.lines, ["refused phone no_proxy"])

    def test_the_address_ceiling_keeps_its_count(self):
        addr = ".".join(map(str, PHONE))
        cap = self.srv.limits["pending_addr"]
        self.srv.pending_addr[addr] = cap
        self.phone(self.header() + client_hello(f"{'b' * 26}.s1.{DOMAIN}"))
        self.assertEqual(self.lines, ["refused phone addr_pending"])
        self.assertEqual(self.srv.pending_addr[addr], cap)

    def test_a_hub_stream_with_an_unknown_ticket(self):
        async def run():
            a, b = socket.socketpair()
            b.sendall(b"HC1 " + b"x" * 22 + b"\n")
            a.setblocking(False)
            await self.srv.on_stream(a)
            b.close()
        asyncio.run(run())
        self.assertEqual(self.lines, ["refused stream bad_ticket"])

    def test_the_lines_have_a_budget(self):
        for _ in range(self.S.REFUSALS_SAID + 5):
            self.srv.refuse(socket.socket(), "phone", "busy")
        self.assertEqual(len(self.lines), self.S.REFUSALS_SAID)
        self.srv.say_unsaid()
        self.assertEqual(self.lines[-1], "refused, not shown: phone/busy=5")
        self.srv.say_unsaid()
        self.assertEqual(len(self.lines), self.S.REFUSALS_SAID + 1)
        self.t[0] += 61
        self.srv.refuse(socket.socket(), "phone", "busy")
        self.assertEqual(len(self.lines), self.S.REFUSALS_SAID + 2)


if __name__ == "__main__":
    unittest.main()
