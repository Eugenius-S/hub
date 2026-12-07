#!/usr/bin/env python3
"""Writes mobile/test/push-vectors.json: pushes sealed the way the hub seals them for a paired phone (spec §3.7) —
HPKE base mode, DHKEM(X25519, HKDF-SHA256) + HKDF-SHA256 + ChaCha20-Poly1305, `info` = "hub-connect-v1 push|<route>|
<device>", the blob = enc (32 bytes) || ciphertext, base64url without padding. The phone's tests (Kotlin, Swift) open
them; the hub's own test seals with the same function. Needs the `cryptography` package with HPKE (the hub's pylib:
PYTHONPATH=~/.hub-core/pylib)."""
import base64
import json
import os

from cryptography.hazmat.primitives import hpke, serialization
from cryptography.hazmat.primitives.asymmetric import x25519

SUITE = hpke.Suite(hpke.KEM.X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.CHACHA20_POLY1305)
ROUTE = "abcdefghijklmnopqrstuvwxyz"
DEVICE = "hibwab6ifmtt6uhpqacjl7qawl"


def b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def main():
    # a fixed key of the tests: never a real one
    priv = x25519.X25519PrivateKey.from_private_bytes(bytes(range(1, 33)))
    raw = lambda k: k.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    info = f"hub-connect-v1 push|{ROUTE}|{DEVICE}"
    plains = [
        {"rev": 7, "key": "q12", "kind": "question", "closed": [], "open": ["q12"], "card": "q12",
         "id": "0123456789abcdef0123456789abcdef", "ts": 1796000000, "name": "maps hub", "title": "maps",
         "body": "Ship the tile cache to the CDN?", "url": "#/s/maps/q12"},
        {"rev": 8, "key": "q12", "kind": "closed", "closed": ["q12"], "open": [], "card": None,
         "id": "fedcba9876543210fedcba9876543210", "ts": 1796000060, "name": "maps hub", "title": "", "body": "",
         "url": ""},
        {"rev": 9, "key": "q13", "kind": "question", "closed": [], "open": ["q13"], "card": "q13",
         "id": "00112233445566778899aabbccddeeff", "ts": 1796000120, "name": "Κόμβος", "title": "χάρτες",
         "body": "Ναι ή όχι; 🗺️", "url": "#/s/maps/q13"},
    ]
    out = {"_": __doc__.split("\n")[0], "route": ROUTE, "device": DEVICE, "info": info,
           "private": b64(priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                             serialization.NoEncryption())),
           "public": b64(raw(priv.public_key())), "vectors": []}
    for p in plains:
        plain = json.dumps(p, ensure_ascii=False, separators=(",", ":")).encode()
        blob = SUITE.encrypt(plain, priv.public_key(), info=info.encode())
        assert SUITE.decrypt(blob, priv, info=info.encode()) == plain
        out["vectors"].append({"h": b64(blob), "plain": plain.decode()})
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "push-vectors.json")
    with open(path, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(path)


if __name__ == "__main__":
    main()
