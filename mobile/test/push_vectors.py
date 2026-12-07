#!/usr/bin/env python3
"""Writes mobile/test/push-vectors.json: pushes sealed the way the hub seals them for a paired phone (spec §3.7) —
HPKE base mode, DHKEM(X25519, HKDF-SHA256) + HKDF-SHA256 + ChaCha20-Poly1305, `info` = "hub-connect-v1 push|<route>|
<device>", the blob = enc (32 bytes) || ciphertext, base64url without padding. The plain JSON is the hub's form:
{v, id, ts, name, hub: {v, hub, rev, key, kind, closed, open?, card?, n?, sender?}, title, body, url}; a "clear" push
has no title, body or url. The phone's tests (Kotlin, Swift) open them; the hub's own test seals with the same
function. Needs the `cryptography` package with HPKE (the hub's pylib: PYTHONPATH=~/.hub-core/pylib)."""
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


def plain(id_, ts, name, hub, title=None, body=None, url=None):
    p = {"v": 1, "id": id_, "ts": ts, "name": name, "hub": hub}
    if body is not None:
        p.update(title=title, body=body, url=url)
    return p


def main():
    # a fixed key of the tests: never a real one
    priv = x25519.X25519PrivateKey.from_private_bytes(bytes(range(1, 33)))
    raw = lambda k: k.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    info = f"hub-connect-v1 push|{ROUTE}|{DEVICE}"
    hub = {"v": 1, "hub": "main", "rev": 7}
    plains = [
        ("alert", plain("0123456789abcdef0123456789abcdef", 1796000000, "maps hub",
                        {**hub, "key": "k12", "kind": "question", "closed": [], "open": ["k12"], "n": 0},
                        "maps", "Ship the tile cache to the CDN?", "#/s/maps/q12")),
        ("clear", plain("fedcba9876543210fedcba9876543210", 1796000060, "maps hub",
                        {**hub, "rev": 8, "closed": ["k12"], "open": []})),
        ("alert", plain("00112233445566778899aabbccddeeff", 1796000120, "Κόμβος",
                        {**hub, "rev": 9, "key": "k13", "kind": "question", "closed": ["k12"], "open": ["k13"], "n": 0},
                        "χάρτες", "Ναι ή όχι; 🗺️", "#/s/maps/q13")),
    ]
    out = {"_": __doc__.split("\n")[0], "route": ROUTE, "device": DEVICE, "info": info,
           "private": b64(priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                             serialization.NoEncryption())),
           "public": b64(raw(priv.public_key())), "vectors": []}
    for kind, p in plains:
        text = json.dumps(p, ensure_ascii=False, separators=(",", ":")).encode()
        blob = SUITE.encrypt(text, priv.public_key(), info=info.encode())
        assert SUITE.decrypt(blob, priv, info=info.encode()) == text
        out["vectors"].append({"kind": kind, "h": b64(blob), "plain": text.decode()})
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "push-vectors.json")
    with open(path, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(path)


if __name__ == "__main__":
    main()
