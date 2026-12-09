"""hub-connect's data path (connect/splice.py, spec d3121692 §5.6): two TCP sockets joined without frames.

Both ways of moving bytes — the kernel's splice through a pipe (Linux) and one fixed buffer (elsewhere) — are run on
the same cases: many megabytes both ways at once arrive whole (sha256); the end of input is passed on as a half-close
only after the tail; a reader that stopped reading stops the writer instead of growing a queue; close() and a reset on
one side close both; the shared bucket of bytes a second holds a stream that is already open; a pipe the kernel would
not enlarge still works."""
import tests  # noqa: F401 — keeps the machine's settings out
import asyncio
import hashlib
import importlib.util
import os
import socket
import threading
import time
import unittest
from unittest import mock

from tests.test_connect_service import NO_SERVER, SERVER_HERE

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def splice_module():
    spec = importlib.util.spec_from_file_location("connect_splice", os.path.join(HERE, "connect", "splice.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


S = splice_module() if SERVER_HERE else None   # the server's code: fcntl (Linux, macOS)
MODES = (True, False) if S and S.HAVE_SPLICE else (False,)


def tcp_pair():
    """(the outer end, the end the splice holds) of one loopback TCP connection"""
    lst = socket.create_server(("127.0.0.1", 0))
    out = socket.create_connection(lst.getsockname())
    inner, _ = lst.accept()
    lst.close()
    return out, inner


def send_all(sock, total, seed):
    block = hashlib.sha256(seed).digest() * 2048
    h = hashlib.sha256()
    left = total
    while left:
        b = block[:min(len(block), left)]
        sock.sendall(b)
        h.update(b)
        left -= len(b)
    sock.shutdown(socket.SHUT_WR)
    return h.hexdigest()


def read_all(sock):
    h = hashlib.sha256()
    n = 0
    buf = bytearray(1 << 16)
    while True:
        k = sock.recv_into(buf)
        if not k:
            return n, h.hexdigest()
        h.update(memoryview(buf)[:k])
        n += k


class Joined:
    """A splice between two loopback connections, its outer ends for the test (phone side `p`, hub side `h`)."""

    def __init__(self, test, use_splice, **kw):
        self.p, pin = tcp_pair()
        self.h, hin = tcp_pair()
        self.loop = asyncio.new_event_loop()
        test.addCleanup(self.stop)
        ready = threading.Event()

        def run():
            asyncio.set_event_loop(self.loop)
            self.sp = S.Splice(pin, hin, loop=self.loop, use_splice=use_splice, **kw).start()
            ready.set()
            self.loop.run_forever()

        self.th = threading.Thread(target=run, daemon=True)
        self.th.start()
        ready.wait(5)

    def call(self, fn):
        done = threading.Event()
        self.loop.call_soon_threadsafe(lambda: (fn(), done.set()))
        done.wait(5)

    def result(self, timeout=30):
        return asyncio.run_coroutine_threadsafe(asyncio.wait_for(asyncio.shield(self.sp.done), timeout),
                                                self.loop).result(timeout + 1)

    def stop(self):
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
        self.th.join(5)
        for s in (self.p, self.h):
            s.close()


@unittest.skipUnless(SERVER_HERE, NO_SERVER)
class TestSplice(unittest.TestCase):
    def test_both_ways_whole(self):
        total = 48 * 2 ** 20 + 123
        for mode in MODES:
            with self.subTest(splice=mode):
                j = Joined(self, mode)
                got = {}
                th = [threading.Thread(target=lambda: got.__setitem__("p_sent", send_all(j.p, total, b"p"))),
                      threading.Thread(target=lambda: got.__setitem__("h_sent", send_all(j.h, total, b"h"))),
                      threading.Thread(target=lambda: got.__setitem__("h_got", read_all(j.h))),
                      threading.Thread(target=lambda: got.__setitem__("p_got", read_all(j.p)))]
                [t.start() for t in th]
                [t.join(60) for t in th]
                self.assertEqual(got["h_got"], (total, got["p_sent"]))
                self.assertEqual(got["p_got"], (total, got["h_sent"]))
                self.assertEqual(j.result(), (total, total))
                self.assertTrue(j.sp.closed)

    def test_half_close_after_the_tail(self):
        for mode in MODES:
            with self.subTest(splice=mode):
                j = Joined(self, mode)
                j.p.sendall(b"x" * 100000)
                j.p.shutdown(socket.SHUT_WR)
                self.assertEqual(read_all(j.h)[0], 100000)      # EOF came after every byte of the tail
                j.h.sendall(b"answer after the phone's end")    # the other way still works
                j.h.shutdown(socket.SHUT_WR)
                self.assertEqual(j.p.recv(100), b"answer after the phone's end")
                self.assertEqual(j.result(), (100000, 28))

    def test_a_stopped_reader_stops_the_writer(self):
        for mode in MODES:
            with self.subTest(splice=mode):
                j = Joined(self, mode)
                j.p.setblocking(False)
                sent = 0
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    try:
                        sent += j.p.send(b"y" * 65536)
                    except BlockingIOError:
                        time.sleep(0.05)
                held = []
                j.call(lambda: held.extend(w.held for w in j.sp.ways))
                # the bytes stopped in the kernel's socket buffers and one pipe or buffer, not in a growing queue
                self.assertLessEqual(max(held), S.CHUNK)
                self.assertLess(sent, 64 * 2 ** 20)
                j.call(j.sp.close)

    def test_close_and_reset_close_both(self):
        for mode in MODES:
            with self.subTest(splice=mode, how="close"):
                j = Joined(self, mode)
                j.call(j.sp.close)
                self.assertEqual(j.h.recv(10), b"")
                self.assertEqual(j.p.recv(10), b"")
            with self.subTest(splice=mode, how="reset"):
                j = Joined(self, mode)
                j.h.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")
                j.h.close()                                     # an abortive close: RST
                j.p.sendall(b"z" * 300000)
                j.result(10)
                self.assertTrue(j.sp.closed)

    def test_bucket_holds_an_open_stream(self):
        for mode in MODES:
            with self.subTest(splice=mode):
                bucket = S.Bucket(2 * 2 ** 20, 256 * 1024)
                j = Joined(self, mode, bucket=bucket)
                t0 = time.monotonic()
                th = threading.Thread(target=lambda: send_all(j.p, 4 * 2 ** 20, b"b"))
                th.start()
                n, _ = read_all(j.h)
                took = time.monotonic() - t0
                th.join(10)
                self.assertEqual(n, 4 * 2 ** 20)
                self.assertGreater(took, 1.4)                  # 4 MB at 2 MB/s with a 256 KB burst

    def test_counts_every_byte(self):
        seen = []
        for mode in MODES:
            with self.subTest(splice=mode):
                seen.clear()
                j = Joined(self, mode, count=seen.append)
                send_all(j.p, 1000000, b"c")
                read_all(j.h)
                j.h.shutdown(socket.SHUT_WR)
                j.result()
                self.assertEqual(sum(seen), 1000000)

    @unittest.skipUnless(S and S.HAVE_SPLICE, "no os.splice here")
    def test_a_pipe_the_kernel_would_not_enlarge(self):
        real = S.fcntl.fcntl

        def refuse(fd, op, *a):
            if op == S.fcntl.F_SETPIPE_SZ:
                raise PermissionError(1, "pipe-user-pages-soft")
            return real(fd, op, *a)

        with mock.patch.object(S.fcntl, "fcntl", refuse):
            j = Joined(self, True)
        send_all(j.p, 3 * 2 ** 20, b"q")
        self.assertEqual(read_all(j.h)[0], 3 * 2 ** 20)


if __name__ == "__main__":
    unittest.main()
