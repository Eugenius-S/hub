"""The direct path at home (spec d3212826 §4): a paired phone on the same network reaches the hub with no hub-connect
server in between.

Each process (the page, Files) next to its Link keeps a direct port: a TCP listener on each private IPv4 address of
this machine. A connection on it gets exactly what a stream from the server gets — the Link's own TLS server (TLS 1.3,
the hub's key the phone pins, a device certificate of the hub's authority, the devices of connect.json, a revocation
within two seconds) — and is handed to the process's HTTP server as `connect:<device>`. What differs:

- nothing is announced on the network: the phone learns the addresses and ports from `GET /api/app/hello`, inside its
  pinned TLS (modules/connect/web.py);
- no pairing here: a connection without a device certificate is closed (pairing stays with the server's path);
- only a private source (10/8, 172.16/12, 192.168/16) is accepted, and only on private addresses: a machine with a
  public address opens nothing to the internet; 127/8, 169.254/16 and 100.64/10 (CGNAT, the tailnet) are not a home
  network;
- limits the server keeps on its path: handshakes at once, a handshake's time, connections open.

It listens only while the channel is on, a phone is paired and `direct` is true in connect.json — a pairing sets it
when it is not there yet; a hub whose phones were paired before this release opens nothing until the owner turns it
on (Settings → General → Phone, `hub remote connect direct on`). The port of each process is chosen once at random and
kept (`direct_ports`): a phone's remembered address outlives a restart, and so does a firewall rule. The addresses are
looked at every EVERY seconds, and at once when connect.json changes: a new address gets a listener, a listener of a
gone one closes with its connections.
"""
import ipaddress
import random
import socket
import threading

from modules.connect import keys

EVERY = 30                 # the addresses and the switch are looked at this often
HANDSHAKES = 16            # connections in the TLS handshake at once; more — closed with no answer
HANDSHAKE_FOR = 10         # seconds a handshake may take
OPEN_MOST = 64             # direct connections open in one process
ADDRS_MOST = 4
ACCEPT_WAIT = 1.0          # the accept thread looks this often whether its listener was closed
PORTS = (49152, 65535)
ROLES = {"page": "web", "files": "files"}   # the process's role → its name in `direct_ports` and in hello
_PRIVATE = (ipaddress.IPv4Network((10 << 24, 8)), ipaddress.IPv4Network(((172 << 24) | (16 << 16), 12)),
            ipaddress.IPv4Network(((192 << 24) | (168 << 16), 16)))     # RFC 1918


def private(ip):
    """a private IPv4 address of a home or office network (an IPv4 inside IPv6 counts as itself)"""
    try:
        a = ipaddress.ip_address(str(ip).split("%", 1)[0])
    except ValueError:
        return False
    if a.version == 6:
        a = a.ipv4_mapped
        if a is None:
            return False
    return any(a in n for n in _PRIVATE)


def addresses():
    """This machine's private IPv4 addresses, at most ADDRS_MOST, with no network traffic: the address of the main route
    (a UDP socket «connected» to a documentation address — no packet leaves), then what the machine's name resolves to
    (on macOS and Windows usually the Wi-Fi's or the cable's address, also when a VPN holds the main route)."""
    got = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        got.append(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    try:
        got += [info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except (OSError, UnicodeError):
        pass
    out = []
    for a in got:
        if private(a) and a not in out:
            out.append(a)
    return out[:ADDRS_MOST]


def wanted(s):
    """connect.json says: listen (on, a phone paired, the switch on)"""
    return bool(s.get("enabled") and s.get("devices") and s.get("direct") is True)


def _good_port(p):
    return isinstance(p, int) and not isinstance(p, bool) and PORTS[0] <= p <= PORTS[1]


class Direct:
    """The direct port of one process. `link` — its Link (the TLS server, the devices, revocation); `find` — this
    machine's addresses; `source_ok` — whether a peer may come (a test lets its own loopback in)."""

    def __init__(self, link, find=addresses, source_ok=private, every=EVERY):
        self.link, self.find, self.source_ok, self.every = link, find, source_ok, every
        self.state_dir, self.role = link.state_dir, link.role
        self.name = ROLES.get(self.role, self.role)
        self.listeners = {}             # address → listening socket
        self.open = {}                  # address → set of (socket, tls socket) handed on from that listener
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(HANDSHAKES)
        self.port = None
        self.looks = 0                  # looks done by run(): a test waits for the first one

    # --- the port ---------------------------------------------------------------------------------------------------
    def kept_port(self):
        p = (keys.read(self.state_dir).get("direct_ports") or {}).get(self.name)
        return p if _good_port(p) else None

    def keep_port(self, p):
        with keys.editing(self.state_dir) as s:
            ports = s.get("direct_ports") if isinstance(s.get("direct_ports"), dict) else {}
            ports[self.name] = p
            s["direct_ports"] = ports

    def bind(self, addr, port):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):     # Windows: nobody else may take the same address and port
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:                                          # POSIX: a restart is not refused for a closing old socket
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((addr, port))
            srv.listen(32)
        except OSError:
            srv.close()
            raise
        return srv

    def bind_all(self, addrs):
        """listeners on `addrs` on the kept port; a port another program holds — a new random one, kept"""
        port = self.port or self.kept_port()
        for _ in range(20):
            if port is None:
                port = random.randint(*PORTS)
            got = {}
            try:
                for a in addrs:
                    got[a] = self.bind(a, port)
            except OSError:
                for s in got.values():
                    s.close()
                port = None
                continue
            if port != self.kept_port():
                self.keep_port(port)
            self.port = port
            return got
        return {}

    # --- the look every EVERY seconds -------------------------------------------------------------------------------
    def tick(self):
        s = keys.read(self.state_dir)
        want = self.find() if wanted(s) else []
        gone = [a for a in self.listeners if a not in want]
        for a in gone:
            self.close_one(a)
        new = [a for a in want if a not in self.listeners]
        if new:
            if self.listeners:      # the port is already known: only the new addresses
                for a in new:
                    try:
                        self.start_one(a, self.bind(a, self.port))
                    except OSError:
                        pass
            else:
                for a, srv in self.bind_all(new).items():
                    self.start_one(a, srv)
        self.publish()

    def start_one(self, addr, srv):
        with self.lock:
            self.listeners[addr] = srv
            self.open.setdefault(addr, set())
        threading.Thread(target=self.accept, args=(addr, srv), daemon=True, name=f"connect-direct-{self.role}").start()

    def close_one(self, addr):
        """a gone address (or the switch off): its listener and every connection that came through it"""
        from modules.connect.link import cut
        with self.lock:
            srv = self.listeners.pop(addr, None)
            conns = self.open.pop(addr, set())
        if srv is not None:
            # a close alone leaves the socket alive while the accept thread waits in it (connections still queue, the
            # port stays taken): shutdown wakes it on Linux, the accept's timeout everywhere else
            for end in (lambda: srv.shutdown(socket.SHUT_RDWR), srv.close):
                try:
                    end()
                except OSError:
                    pass
        for sock, t in conns:
            cut(sock, t)

    def publish(self):
        """the addresses and the port into this process's status file — hello reads them (modules/connect/web.py)"""
        with self.lock:
            addrs = sorted(self.listeners)
        self.link.set_direct({"addrs": addrs, "port": self.port} if addrs and self.port else None)

    def count(self):
        with self.lock:
            for a in self.open:
                self.open[a] = {c for c in self.open[a] if c[1].fileno() != -1}
            return sum(len(v) for v in self.open.values())

    # --- a connection -----------------------------------------------------------------------------------------------
    def accept(self, addr, srv):
        srv.settimeout(ACCEPT_WAIT)
        while True:
            with self.lock:
                if self.listeners.get(addr) is not srv:
                    return   # the listener closed (close_one, close)
            try:
                c, peer = srv.accept()
            except (socket.timeout, TimeoutError):
                continue
            except OSError:
                return       # the listener closed (close_one, close)
            if not self.source_ok(peer[0]) or self.count() >= OPEN_MOST or not self.slots.acquire(blocking=False):
                try:
                    c.close()
                except OSError:
                    pass
                continue
            threading.Thread(target=self.serve, args=(addr, c), daemon=True, name="connect-direct-conn").start()

    def serve(self, addr, c):
        got = self.link.serve_direct(c, HANDSHAKE_FOR, self.slots.release)
        if got is not None:
            with self.lock:
                if addr in self.open:
                    self.open[addr].add(got)
                    return
            from modules.connect.link import cut
            cut(*got)    # the address went while the handshake ran

    # --- the loop ---------------------------------------------------------------------------------------------------
    def run(self):
        """a look every EVERY seconds, and at once (within a second) when connect.json changed — the switch, a pairing,
        the channel turned off: the page's "At home, directly" shows its effect while the owner looks at it"""
        seen, last = None, None
        while not self.link.stop.is_set():
            stamp = keys.stamp(self.state_dir)
            if last is None or stamp != seen or self.link.clock() - last >= self.every:
                seen, last = stamp, self.link.clock()
                try:
                    self.tick()
                except Exception:  # noqa: BLE001 — a failed look is tried again at the next one
                    pass
                self.looks += 1
            self.link.stop.wait(1)
        self.close()

    def start(self):
        threading.Thread(target=self.run, daemon=True, name=f"connect-direct-{self.role}").start()
        return self

    def close(self):
        for a in list(self.listeners):
            self.close_one(a)
        self.publish()
