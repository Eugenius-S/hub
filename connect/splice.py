"""The data path of hub-connect: two TCP sockets joined byte for byte, without frames and without a queue in Python.

A phone's TLS stream comes on one socket, the hub's stream on the other; neither is read or parsed here. Each direction
has its own small kernel pipe: on Linux `os.splice` moves the bytes socket → pipe → socket inside the kernel (they never
enter this process's memory); elsewhere (a developer's Mac, a test stand) the same loop moves them through one fixed
buffer with `recv_into`/`send`. Either way the room is fixed: while a direction's pipe or buffer holds bytes its source
is not read, so a slow reader stops the writer by TCP's own window and this process's memory does not grow.

The loop is asyncio's: a source is read when the event loop says it is readable and there is room, a destination is
written while bytes wait for it. The end of a direction's input (EOF) is passed on as a half-close (`shutdown(SHUT_WR)`)
only once its bytes are all written — the tail is never lost; when both directions ended, both sockets are closed.
An error on either side, or `close()` (a revoked device, a route over its limits, the hub gone), closes both at once.

A Bucket is the shared ceiling of bytes a second (the pod's, spec d3121692 §5.6): with no budget a direction stops
reading and is woken when the bucket refills, so the ceiling holds for streams already open, not only for new ones.
"""
import asyncio
import errno
import fcntl
import os
import socket
import time

CHUNK = 16384            # a direction's pipe (or buffer): 16 KB — spec §5.6, the probe of 07.12: the
#                          cost is the number of events, 0.05 s of CPU per 100 MB at 16 KB on Linux
HAVE_SPLICE = hasattr(os, "splice") and hasattr(fcntl, "F_SETPIPE_SZ")
SPLICE_FLAGS = (getattr(os, "SPLICE_F_NONBLOCK", 0) | getattr(os, "SPLICE_F_MOVE", 0)) if HAVE_SPLICE else 0
GONE = (errno.ECONNRESET, errno.EPIPE, errno.ENOTCONN, errno.ESHUTDOWN, errno.ETIMEDOUT, errno.EBADF)


class Bucket:
    """A token bucket of bytes: `rate` a second, at most `burst` at once; take(n) grants what there is now."""

    def __init__(self, rate, burst=None, clock=time.monotonic):
        self.rate = float(rate)
        self.burst = float(burst if burst is not None else rate)
        self.clock = clock
        self.left = self.burst
        self.at = clock()

    def _fill(self):
        now = self.clock()
        self.left = min(self.burst, self.left + (now - self.at) * self.rate)
        self.at = now

    def take(self, want):
        self._fill()
        got = int(min(want, self.left))
        self.left -= got
        return got

    def wait(self, want=1):
        """seconds until `want` bytes are there (0 — now)"""
        self._fill()
        return 0.0 if self.left >= want else (want - self.left) / self.rate


class _Way:
    """One direction src → dst: a pipe (splice) or a buffer, how many bytes wait in it, whether its input ended."""

    def __init__(self, src, dst, use_splice, chunk):
        self.src, self.dst = src, dst
        self.held = 0               # bytes waiting in the pipe or buffer
        self.eof = False
        self.done = False           # EOF passed on and nothing left
        self.reading = self.writing = False
        self.paused = None          # the timer of a wait for the bucket
        self.moved = 0
        self.room = chunk
        if use_splice:
            self.r, self.w = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
            try:
                fcntl.fcntl(self.w, fcntl.F_SETPIPE_SZ, chunk)
            except OSError:
                pass                # the kernel's per-user pipe limit: work with the room it gave
            try:
                self.room = min(chunk, fcntl.fcntl(self.w, fcntl.F_GETPIPE_SZ))
            except OSError:
                self.room = 4096
            self.buf = None
        else:
            self.r = self.w = None
            self.buf = bytearray(chunk)
            self.view = memoryview(self.buf)
            self.off = 0

    def release(self):
        for fd in (self.r, self.w):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        self.r = self.w = None


class Splice:
    """Join two connected sockets until both directions end or close() is called.

    `bucket` — a shared Bucket (or None); `count(n)` — called with every n bytes moved (a route's volume);
    `use_splice` — None: os.splice where the system has it. `done` is a future resolved with (a→b, b→a) bytes."""

    def __init__(self, a, b, *, loop=None, bucket=None, count=None, chunk=CHUNK, use_splice=None):
        self.loop = loop or asyncio.get_running_loop()
        self.a, self.b = a, b
        self.bucket = bucket
        self.count = count
        self.use_splice = HAVE_SPLICE if use_splice is None else (use_splice and HAVE_SPLICE)
        for s in (a, b):
            s.setblocking(False)
        self.ways = (_Way(a, b, self.use_splice, chunk), _Way(b, a, self.use_splice, chunk))
        self.done = self.loop.create_future()
        self.closed = False

    def start(self):
        for w in self.ways:
            self._arm(w)
        return self

    # --- registration -------------------------------------------------------------------------------------------
    def _arm(self, w):
        if self.closed:
            return
        # a pipe takes more while it has room; the buffer is refilled only once it was written out whole
        room = w.held < w.room if self.use_splice else w.held == 0
        want_read = not w.eof and room and w.paused is None
        want_write = w.held > 0
        if want_read != w.reading:
            if want_read:
                self.loop.add_reader(w.src.fileno(), self._read, w)
            else:
                self.loop.remove_reader(w.src.fileno())
            w.reading = want_read
        if want_write != w.writing:
            if want_write:
                self.loop.add_writer(w.dst.fileno(), self._write, w)
            else:
                self.loop.remove_writer(w.dst.fileno())
            w.writing = want_write
        if w.eof and not w.held and not w.done:
            w.done = True
            try:
                w.dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            if all(x.done for x in self.ways):
                self.close()

    # --- moving bytes -------------------------------------------------------------------------------------------
    def _read(self, w):
        want = w.room - w.held
        if self.bucket is not None:
            got = self.bucket.take(want)
            if not got:
                self._pause(w)
                return
            want = got
        try:
            if self.use_splice:
                n = os.splice(w.src.fileno(), w.w, want, flags=SPLICE_FLAGS)
            else:
                w.off = 0
                n = w.src.recv_into(w.view[:want])
        except (BlockingIOError, InterruptedError):
            n = None
        except OSError as e:
            if e.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                n = None
            else:
                self.close()
                return
        if self.bucket is not None:
            unused = want - (n or 0)
            if unused > 0:
                self.bucket.left = min(self.bucket.burst, self.bucket.left + unused)
        if n == 0:
            w.eof = True
        elif n:
            w.held += n
        self._arm(w)

    def _pause(self, w):
        w.paused = self.loop.call_later(max(0.005, self.bucket.wait(min(w.room, 4096))), self._resume, w)
        self._arm(w)

    def _resume(self, w):
        w.paused = None
        self._arm(w)

    def _write(self, w):
        try:
            if self.use_splice:
                n = os.splice(w.r, w.dst.fileno(), w.held, flags=SPLICE_FLAGS)
            else:
                n = w.dst.send(w.view[w.off:w.off + w.held])
        except (BlockingIOError, InterruptedError):
            return
        except OSError as e:
            if e.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return
            self.close()
            return
        w.held -= n
        w.moved += n
        if not self.use_splice:
            w.off += n
        if self.count is not None and n:
            self.count(n)
        self._arm(w)

    # --- the end ------------------------------------------------------------------------------------------------
    def close(self):
        if self.closed:
            return
        self.closed = True
        for w in self.ways:
            if w.paused is not None:
                w.paused.cancel()
            for fd, on, drop in ((w.src, w.reading, self.loop.remove_reader), (w.dst, w.writing, self.loop.remove_writer)):
                if on:
                    try:
                        drop(fd.fileno())
                    except (ValueError, OSError):
                        pass
            w.reading = w.writing = False
            w.release()
        for s in (self.a, self.b):
            try:
                s.close()
            except OSError:
                pass
        if not self.done.done():
            self.done.set_result((self.ways[0].moved, self.ways[1].moved))
