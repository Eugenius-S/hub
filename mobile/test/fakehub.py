#!/usr/bin/env python3
"""A stand of the hub's end of the channel for the phone app's tests (not the hub-connect service): a TLS 1.3 server
with a self-signed P-256 certificate for <route>.<s> and <route>-f.<s>, which hands each request to a page server on
this machine by the name the phone asked for (SNI): the page's port or Files'. The phone pins the printed `k`.

    fakehub.py --listen 127.0.0.1:18943 --web 18911 --files 18912 --route <26 base32> --s s1.example.test --dir DIR
               [--pair-token TOKEN [--name NAME]]

It prints one JSON line {"route", "s", "k", "listen"} and serves until killed. Each request goes with `Host:
127.0.0.1:<port>` and `Connection: close`, as a local browser would come. The service in front (splicing by SNI) and
the hub's own identity of devices are the hub-connect slices; this stand only lets the app's channel be tested."""
import argparse
import base64
import hashlib
import json
import os
import re
import socket
import ssl
import subprocess
import threading


def make_cert(d, route, s):
    key, crt = os.path.join(d, "hub.key"), os.path.join(d, "hub.crt")
    if not os.path.exists(crt):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                        "-keyout", key, "-out", crt, "-days", "3650", "-subj", f"/CN={route}.{s}",
                        "-addext", f"subjectAltName=DNS:{route}.{s},DNS:{route}-f.{s}"],
                       check=True, capture_output=True)
    der = subprocess.run(["openssl", "x509", "-in", crt, "-pubkey", "-noout"], check=True, capture_output=True).stdout
    spki = subprocess.run(["openssl", "pkey", "-pubin", "-outform", "DER"], input=der, check=True,
                          capture_output=True).stdout
    k = base64.urlsafe_b64encode(hashlib.sha256(spki).digest()).decode().rstrip("=")
    return key, crt, k


def read_head(conn):
    buf = b""
    while b"\r\n\r\n" not in buf:
        part = conn.recv(65536)
        if not part:
            return None, b""
        buf += part
        if len(buf) > 65536:
            return None, b""
    head, rest = buf.split(b"\r\n\r\n", 1)
    return head, rest


def pipe(a, b):
    try:
        while True:
            data = a.recv(65536)
            if not data:
                break
            b.sendall(data)
    except OSError:
        pass
    finally:
        try:
            b.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def answer(conn, status, obj):
    body = json.dumps(obj).encode()
    conn.sendall(b"HTTP/1.1 %d X\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n"
                 % (status, len(body)) + body)


def pair(conn, rest, length, pairing):
    """/connect/v1/pair as the hub answers it (§3.3): the one-time token, then the CSR signed by the stand's CA."""
    while len(rest) < length:
        part = conn.recv(65536)
        if not part:
            break
        rest += part
    try:
        req = json.loads(rest[:length])
    except ValueError:
        return answer(conn, 400, {"code": "bad_request"})
    if req.get("token") != pairing["token"] or pairing.get("used"):
        return answer(conn, 403, {"code": "pair_token"})
    pairing["used"] = True
    d = pairing["dir"]
    with open(os.path.join(d, "device.csr"), "w") as f:
        f.write(req["csr"])
    crt = os.path.join(d, "device.crt")
    subprocess.run(["openssl", "x509", "-req", "-in", os.path.join(d, "device.csr"), "-CA", pairing["ca"],
                    "-CAkey", pairing["ca_key"], "-days", "365", "-out", crt, "-set_serial", "1"],
                   check=True, capture_output=True)
    spki = subprocess.run(["openssl", "req", "-in", os.path.join(d, "device.csr"), "-pubkey", "-noout"],
                          check=True, capture_output=True).stdout
    der = subprocess.run(["openssl", "pkey", "-pubin", "-outform", "DER"], input=spki, check=True,
                         capture_output=True).stdout
    device = base64.b32encode(hashlib.sha256(der).digest()).decode().lower()[:26]
    pairing["request"] = {k: v for k, v in req.items() if k != "csr"}
    with open(os.path.join(d, "paired.json"), "w") as f:   # what a test seals pushes with: the phone's push key
        json.dump({**pairing["request"], "device": None}, f)
    paired_device = os.path.join(d, "paired.json")
    with open(paired_device, "w") as f:
        json.dump({**pairing["request"], "device": device, "route": pairing["route"]}, f)
    answer(conn, 200, {"device": device, "cert": open(crt).read(), "hub": pairing["name"],
                       "status": "https://hub-connect.example.test/v1/route/" + pairing["route"]})


def serve(conn, ports, names, pairing):
    try:
        port = ports.get(names.get(id(conn)) or "", ports["web"])
        head, rest = read_head(conn)
        if head is None:
            return
        lines = head.split(b"\r\n")
        if pairing:
            length = next((int(l.split(b":", 1)[1]) for l in lines[1:] if l.lower().startswith(b"content-length:")), 0)
            if lines[0].startswith(b"POST /connect/v1/pair "):
                return pair(conn, rest, length, pairing)
            if not conn.getpeercert():   # every other path: the device's certificate (§3.4)
                return answer(conn, 403, {"code": "device_needed"})
            if os.path.exists(os.path.join(pairing["dir"], "revoked")):   # the test unpairs by this mark
                return answer(conn, 403, {"code": "device_revoked"})
        if lines[0].startswith(b"GET /api/app/hello"):   # as the hub's connect provider answers it (§3.5)
            mark = os.path.join(pairing["dir"], "mobile_min") if pairing else ""
            return answer(conn, 200, {"v": 1, "hub": "main", "name": "Stand hub", "version": "0.0.0", "lang": "en",
                                      "files": "https://" + next(n for n in ports if "-f." in n),
                                      "local": False,
                                      "mobile_min": open(mark).read().strip() if mark and os.path.exists(mark) else None})
        kept = []
        for l in lines[1:]:
            low = l.lower()
            if low.startswith((b"host:", b"connection:")):
                continue
            if low.startswith((b"origin:", b"referer:")):   # the hub's names back to the page server's own origins
                for name, p in ports.items():
                    if "." in name:
                        l = re.sub(rb"https://" + re.escape(name.encode()) + rb"(:\d+)?", b"http://127.0.0.1:%d" % p, l)
            kept.append(l)
        head = b"\r\n".join([lines[0], b"Host: 127.0.0.1:%d" % port, b"Connection: close"] + kept)
        # the whole body first (an SSL socket is not read and written from two threads at once), then the answer
        length = 0
        for l in kept:
            if l.lower().startswith(b"content-length:"):
                length = int(l.split(b":", 1)[1].strip() or 0)
        while len(rest) < length:
            part = conn.recv(65536)
            if not part:
                break
            rest += part
        up = socket.create_connection(("127.0.0.1", port))
        up.sendall(head + b"\r\n\r\n" + rest)
        pipe(up, conn)
        up.close()
    except OSError:
        pass
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", default="127.0.0.1:18943")
    ap.add_argument("--web", type=int, required=True)
    ap.add_argument("--files", type=int, required=True)
    ap.add_argument("--route", required=True)
    ap.add_argument("--s", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--pair-token", help="serve /connect/v1/pair with this one-time token, and require the device's "
                                         "certificate on every other path")
    ap.add_argument("--name", default="stand")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    key, crt, k = make_cert(a.dir, a.route, a.s)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(crt, key)
    pairing = None
    if a.pair_token:
        ca, ca_key = os.path.join(a.dir, "ca.crt"), os.path.join(a.dir, "ca.key")
        if not os.path.exists(ca):
            subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                            "-keyout", ca_key, "-out", ca, "-days", "3650", "-subj", "/CN=stand devices"],
                           check=True, capture_output=True)
        pairing = {"token": a.pair_token, "dir": a.dir, "ca": ca, "ca_key": ca_key, "name": a.name, "route": a.route}
        ctx.verify_mode = ssl.CERT_OPTIONAL   # pairing comes without a certificate; the rest is checked per path
        ctx.load_verify_locations(ca)
        ctx.post_handshake_auth = False
    names = {}
    ports = {f"{a.route}.{a.s}": a.web, f"{a.route}-f.{a.s}": a.files, "web": a.web}

    def sni(sock, name, _ctx):
        names[id(sock)] = name

    ctx.sni_callback = sni
    host, port = a.listen.rsplit(":", 1)
    srv = socket.create_server((host, int(port)))
    print(json.dumps({"route": a.route, "s": a.s, "k": k, "listen": a.listen}), flush=True)
    while True:
        raw, _ = srv.accept()
        try:
            conn = ctx.wrap_socket(raw, server_side=True)
        except (ssl.SSLError, OSError) as e:
            print(f"handshake: {e}", flush=True)
            raw.close()
            continue
        threading.Thread(target=serve, args=(conn, ports, names, pairing), daemon=True).start()


if __name__ == "__main__":
    main()
