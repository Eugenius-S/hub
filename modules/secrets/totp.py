"""One-time sign-in codes of a secret's "code" field (spec d3178582 §2.2): TOTP, RFC 6238 — the code an authenticator
app shows, made from the key a site gives as a QR code. HMAC and the hashes are the standard library's: no cryptography
of our own.

The key comes as the owner or a session pastes it: base32 (spaces and "=" allowed, either case) or a whole
`otpauth://totp/…` link. It is kept in a normal form inside the field's sealed box: the key in capitals without padding,
the digits (6 or 8), the period (30 or 60 s) and the hash (SHA1, SHA256, SHA512) — plus the text as it came, for the mask
of the agents' browser. HOTP (a counter) is not taken: each code would write the vault."""
import base64
import hashlib
import hmac
import re
import struct
import time
import urllib.parse

DIGITS = (6, 8)
PERIODS = (30, 60)
ALGORITHMS = {"SHA1": hashlib.sha1, "SHA256": hashlib.sha256, "SHA512": hashlib.sha512}
KEY_MIN = 16           # base32 letters: 80 bits, the least RFC 4226 allows is 128 — shorter keys are typos, not keys
KEY_MAX = 256
BASE32 = re.compile(r"^[A-Z2-7]+$")


class Bad(ValueError):
    """Not a TOTP key: the reason is a word for the catalog (cli.secrets.totp_<word>), never the text."""


def _key(text):
    key = re.sub(r"[\s=-]", "", text or "").upper()
    if not BASE32.match(key or "-"):
        raise Bad("key")
    if not KEY_MIN <= len(key) <= KEY_MAX:
        raise Bad("length")
    try:
        base64.b32decode(key + "=" * (-len(key) % 8))
    except ValueError:
        raise Bad("key") from None
    return key


def parse(text):
    """{"key", "digits", "period", "algorithm", "entered"} from a pasted key or otpauth link. Bad when it is neither."""
    if not isinstance(text, str):
        raise Bad("key")
    entered = text.strip()
    if entered.lower().startswith("otpauth://"):
        u = urllib.parse.urlparse(entered)
        if u.netloc.lower() != "totp":
            raise Bad("not_totp")
        q = {k.lower(): v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            digits, period = int(q.get("digits") or 6), int(q.get("period") or 30)
        except ValueError:
            raise Bad("params") from None
        algorithm = (q.get("algorithm") or "SHA1").upper()
        if digits not in DIGITS or period not in PERIODS or algorithm not in ALGORITHMS:
            raise Bad("params")
        return {"key": _key(q.get("secret")), "digits": digits, "period": period, "algorithm": algorithm,
                "entered": entered}
    return {"key": _key(entered), "digits": 6, "period": 30, "algorithm": "SHA1", "entered": entered}


def code(seed, now=None):
    """(the code, seconds it is still good) at `now` (time.time() by default)."""
    now = time.time() if now is None else now
    period = seed["period"]
    step = int(now // period)
    key = base64.b32decode(seed["key"] + "=" * (-len(seed["key"]) % 8))
    mac = hmac.new(key, struct.pack(">Q", step), ALGORITHMS[seed["algorithm"]]).digest()
    at = mac[-1] & 0x0F
    number = struct.unpack(">I", mac[at:at + 4])[0] & 0x7FFFFFFF
    return str(number % 10 ** seed["digits"]).zfill(seed["digits"]), period - (now % period)


def forms(seed):
    """The texts a key may show up as in a page or an output: the mask of the agents' browser hides each."""
    return {f for f in (seed["key"], seed["key"].lower(), seed.get("entered") or "") if f}
