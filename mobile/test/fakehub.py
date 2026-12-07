#!/usr/bin/env python3
"""A stand of the hub's end of the channel for the phone app's tests (not the hub-connect service): a TLS 1.3 server
with a self-signed P-256 certificate for <route>.<s> and <route>-f.<s>, which hands each request to a page server on
this machine by the name the phone asked for (SNI): the page's port or Files'. The phone pins the printed `k`.

    fakehub.py --listen 127.0.0.1:18943 --web 18911 --files 18912 --route <26 base32> --s s1.example.test --dir DIR
               [--require-client CA.pem]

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


def serve(conn, ports, names):
    try:
        port = ports.get(names.get(id(conn)) or "", ports["web"])
        head, rest = read_head(conn)
        if head is None:
            return
        lines = head.split(b"\r\n")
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
    ap.add_argument("--require-client")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    key, crt, k = make_cert(a.dir, a.route, a.s)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(crt, key)
    if a.require_client:
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(a.require_client)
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
        threading.Thread(target=serve, args=(conn, ports, names), daemon=True).start()


if __name__ == "__main__":
    main()
