#!/usr/bin/env python3
"""Seals one push for the phone the stand paired (fakehub.py writes <dir>/paired.json: route, device, push_key), the way
the hub does (spec §3.7), and prints the blob `h` for a test delivery:

    PYTHONPATH=~/.hub-core/pylib seal_push.py <dir> question q12 "Ship it?"   |   … closed q12

The phone then gets it through its debug-only door (adb shell am broadcast … --es h <blob>)."""
import base64
import json
import os
import secrets
import sys
import time

from cryptography.hazmat.primitives import hpke
from cryptography.hazmat.primitives.asymmetric import x25519

SUITE = hpke.Suite(hpke.KEM.X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.CHACHA20_POLY1305)


def main():
    d, kind, key = sys.argv[1], sys.argv[2], sys.argv[3]
    body = sys.argv[4] if len(sys.argv) > 4 else ""
    p = json.load(open(os.path.join(d, "paired.json")))
    pk = x25519.X25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(p["push_key"] + "=="))
    closed = kind == "closed"
    plain = {"rev": 1, "key": key, "kind": kind, "closed": [key] if closed else [], "open": [] if closed else [key],
             "card": None if closed else key, "id": secrets.token_hex(16), "ts": int(time.time()),
             "name": "Stand hub", "title": "maps", "body": "" if closed else body,
             "url": "" if closed else f"#/s/maps/{key}"}
    info = f"hub-connect-v1 push|{p['route']}|{p['device']}".encode()
    blob = SUITE.encrypt(json.dumps(plain, separators=(",", ":")).encode(), pk, info=info)
    print(base64.urlsafe_b64encode(blob).decode().rstrip("="))


if __name__ == "__main__":
    main()
