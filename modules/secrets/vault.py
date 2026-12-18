"""The hub's own vault of secrets (spec d2345345): one file `<state>/secrets/vault.json` (0600 in a folder 0700), each
value sealed with AES-256-GCM of the `cryptography` library (core/cryptolib.py) — no cryptographic code of our own.

- In the open: the name, the sites (origins) a value may be put into, whether it may go into commands, a note, whether
  there is a login, when it changed. Sessions see these in `hub secret list`.
- Sealed (`box`): {"login", "password"}; a nonce of 12 random bytes per write; the additional data binds the name, so a
  box moved under another name does not open.
- The key is never in the state folder: the macOS login Keychain, a DPAPI-sealed file on Windows, a file 0600 in the
  settings folder on Linux (platforms.current.secret_key). A copy of the state folder (stands, archives, backups of it
  alone) does not open the values; a settings folder inside the state folder is refused.
- Only the page process writes (under its lock, temp file -> fsync -> replace -> fsync of the folder); the others read.
- A value never leaves this module except as the return of `value()` (and of `passwords()`, for the page process's mask
  of the agents' browser): not in an exception, a log or a fact.
- Who set the value and from where (`by`: a session's name and its file, spec d2441132) is in the open; the last
  HISTORY values before it stay sealed in `history` for the owner to return (`restore`) — `value()` never reads them.
- Fields of its own (spec d3178582): besides the login and the password, which stay in `box` where an earlier core reads
  them, a secret may have `fields` — each its key (the name agents use), label, kind (text, secret, totp) and its own
  sealed box, the additional data binding the secret's name and the field's key. An earlier core copies a record whole
  when it writes it, so its fields survive a rollback. A version in the history is the whole secret: the box and every
  field with its kind and key. `rev` changes with every write: the page's window saves only over the version it showed."""
import base64
import contextlib
import datetime
import json
import os
import re
import tempfile
import threading
import time
import urllib.parse

import platforms

V = 1
FOLDER = "secrets"
FILE = "vault.json"
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")
FIELDS = ("password", "username")
VALUE_MAX = 4096
VALUE_MIN = 4          # the output mask of `hub secret exec` replaces the value: a shorter one would cut ordinary text
NOTE_MAX = 200
SITES_MAX = 20
SOURCE_MAX = 300       # the file a session took a value from, as the tab shows it
HISTORY = 3            # the previous values the owner can return
KEY = re.compile(r"^[^\x00-\x1f\x7f]{1,64}$")   # the .env line or JSON field a value came from (`hub secret add --key`)
WHO = re.compile(r"^(|:terminal|[A-Za-z0-9][A-Za-z0-9._-]{0,39})$")   # "" — the owner on the page
CARD = re.compile(r"secret:[A-Za-z0-9][A-Za-z0-9._-]{0,79}:\d{1,15}")   # a secret card's number (core/secretcard.CARD)
AAD = b"hub-secrets-v1\0"
FIELD_AAD = b"hub-secrets-field-v1\0"
KINDS = ("text", "secret", "totp")   # open (a login, an id), hidden (a password, a key), a one-time sign-in code
FIELD_KEY = re.compile(r"^[a-z][a-z0-9-]{0,23}$")
RESERVED = ("password", "username", "login")   # the login and the password of `box`; "login" — `exec`'s old word for it
FIELDS_MAX = 12        # fields of its own, besides the login and the password
LABEL_MAX = 40
REV = re.compile(r"^[0-9a-f]{8}$")
LOCK = "vault.lock"    # the lock across processes: the page and the core (a secret another hub sent) both write
LOCK_WAIT = 10         # seconds a writer waits for it, then refuses (cli.secrets.busy: try again)
FP = re.compile(r"^hb1-[a-z2-7]{26}$")   # a hub's fingerprint (core/bus.FP)
OP = re.compile(r"^hb1-[a-z2-7]{26}:[0-9a-f]{32}$")   # a bus letter: its sender and its id
_lock = threading.Lock()


class Error(Exception):
    """A refusal with a catalog key (cli.secrets.*) and its parameters — never a value."""

    def __init__(self, key, **params):
        super().__init__(key)
        self.key, self.params = key, params


def folder(state_dir):
    return os.path.join(state_dir, FOLDER)


def path(state_dir):
    return os.path.join(folder(state_dir), FILE)


def config_dir(state_dir):
    """The settings folder of the hub that owns this state folder (core/catalog.config_dir, with the instance anchor)."""
    from core import catalog
    if os.environ.get("HUB_CONFIG_DIR"):
        return os.environ["HUB_CONFIG_DIR"]
    from core import instance
    return instance.config_dir(state_dir) or catalog.config_dir()


def account(state_dir):
    """The Keychain account of this hub: its instance name, "main" for the main hub."""
    from core import instance
    data = instance.load(state_dir)
    return data["name"] if data else "main"


def origin_of(text):
    """An origin from what a person types: `gitlab.example.com` -> `https://gitlab.example.com`; "" if it is not one."""
    text = (text or "").strip()
    if text and "://" not in text:
        text = "https://" + text
    u = urllib.parse.urlparse(text)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
        return ""
    try:
        port = u.port
    except ValueError:
        return ""
    host = u.hostname.lower()
    if ":" in host:   # IPv6: as a browser writes it in an origin
        host = f"[{host}]"
    else:
        try:   # an IDN as the browser's location.origin has it (punycode)
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return ""
    default = {"http": 80, "https": 443}[u.scheme]
    return f"{u.scheme}://{host}" + (f":{port}" if port and port != default else "")


# --- the file --------------------------------------------------------------------------------------------------------

def load(state_dir):
    """The file as it is: {"v", "items"}; an empty vault when there is none. A file that is not a vault is Error."""
    try:
        with open(path(state_dir), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {"v": V, "items": {}}
    except (OSError, ValueError):
        raise Error("cli.secrets.vault_broken") from None
    if not isinstance(data, dict) or not isinstance(data.get("items"), dict):
        raise Error("cli.secrets.vault_broken")
    return data


def _cut(text, most):
    """A long path as the tab shows it: its start and its end (the file's name) around "…"."""
    if len(text) <= most:
        return text
    tail = most // 2
    return text[:most - tail - 1] + "…" + text[-tail:]


def _by(by):
    """Who set a value and when: {"who"} ("" — the owner on the page, ":terminal", a session's name), "ts", and "source"
    (a file, "stdin") with its "key", or "restored" (the owner returned this version). Anything else — the owner."""
    if not (isinstance(by, dict) and isinstance(by.get("who"), str) and WHO.match(by["who"])):
        return {"who": ""}
    out = {"who": by["who"]}
    if isinstance(by.get("source"), str) and by["source"]:
        out["source"] = _cut(by["source"], SOURCE_MAX)
    if isinstance(by.get("key"), str) and KEY.match(by["key"]):
        out["key"] = by["key"]
    if isinstance(by.get("ts"), str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", by["ts"]):
        out["ts"] = by["ts"]
    if isinstance(by.get("restored"), str) and re.fullmatch(r"[0-9a-f]{8}", by["restored"]):
        out["restored"] = by["restored"]
    if isinstance(by.get("card"), str) and CARD.fullmatch(by["card"]):   # the owner's value from a secret card
        out["card"] = by["card"]
    return out


def _label(text):
    return isinstance(text, str) and 0 < len(text) <= LABEL_MAX and not any(ord(c) < 32 or ord(c) == 127 for c in text)


def _fields(it):
    """The fields of its own of a record (or of a version): [{key, label, kind, box}] — box "" when it holds no value."""
    out, seen = [], set()
    for f in it.get("fields") or [] if isinstance(it, dict) else []:
        if not (isinstance(f, dict) and isinstance(f.get("key"), str) and FIELD_KEY.match(f["key"])
                and f["key"] not in RESERVED and f["key"] not in seen and f.get("kind") in KINDS):
            continue
        seen.add(f["key"])
        out.append({"key": f["key"], "label": f["label"] if _label(f.get("label")) else f["key"], "kind": f["kind"],
                    "box": f["box"] if isinstance(f.get("box"), str) else "",
                    **({"by": _by(f["by"])} if isinstance(f.get("by"), dict) else {})})
    return out[:FIELDS_MAX]


def _labels(it):
    got = it.get("labels") if isinstance(it.get("labels"), dict) else {}
    return {k: got[k] for k in ("password", "username") if _label(got.get(k))}


def _sealed(it):
    """Whether a record or a version holds a sealed value: its box or a field's."""
    return isinstance(it.get("box"), str) and bool(it["box"]) or any(f["box"] for f in _fields(it))


def _history(it):
    return [h for h in it.get("history") or [] if isinstance(h, dict) and _sealed(h)
            and isinstance(h.get("id"), str) and re.fullmatch(r"[0-9a-f]{8}", h["id"])][:HISTORY]


def _version(it):
    """The current values of a record as an entry of its history (sealed, as they are): the box and every field."""
    by = _by(it.get("by"))
    return {"id": os.urandom(4).hex(), "box": it.get("box") if isinstance(it.get("box"), str) else "",
            "login": it.get("login") is True, "fields": _fields(it),
            "changed": by.get("ts") or (it.get("changed") if isinstance(it.get("changed"), str) else ""), "by": by}


def _meta(name, it):
    if not (isinstance(name, str) and NAME.match(name) and isinstance(it, dict)):
        return None
    sites = [s for s in it.get("sites") or [] if isinstance(s, str) and origin_of(s) == s][:SITES_MAX]
    note = it.get("note") if isinstance(it.get("note"), str) else ""
    value = isinstance(it.get("box"), str) and bool(it["box"])
    labels = _labels(it)
    # the login and the password first, as fields too: the window draws one list, `hub secret list` names them
    fields = ([{"key": "username", "label": labels.get("username", ""), "kind": "text", "value": True, "main": True}]
              if value and it.get("login") is True else [])
    fields += [{"key": "password", "label": labels.get("password", ""), "kind": "secret", "value": True, "main": True}] \
        if value else []
    fields += [{"key": f["key"], "label": f["label"], "kind": f["kind"], "value": bool(f["box"]),
                **({"by": f["by"]} if f.get("by") else {})} for f in _fields(it)]   # who set this field's value
    return {"name": name, "sites": sites, "commands": it.get("commands") is True, "note": note[:NOTE_MAX],
            "login": it.get("login") is True, "changed": it.get("changed") if isinstance(it.get("changed"), str) else "",
            "value": value, "fields": fields, "labels": labels, **_origin(it),
            "rev": it["rev"] if isinstance(it.get("rev"), str) and REV.match(it["rev"]) else "", "by": _by(it.get("by")),
            "prev": [{"id": h["id"], "changed": h["changed"] if isinstance(h.get("changed"), str) else "",
                      "by": _by(h.get("by"))} for h in _history(it)]}


def keys_of(meta):
    """The keys of a secret's fields with a value, as a refusal names them: "username, password, otp"."""
    return ", ".join(f["key"] for f in (meta or {}).get("fields") or [] if f.get("value")) or "—"


def field_of(meta, field):
    """The field of a secret's meta by its key ("login" — the username), or None."""
    field = "username" if field == "login" else field
    return next((f for f in (meta or {}).get("fields") or [] if f["key"] == field), None)


def items(state_dir):
    """{name: what may be shown} — without the boxes."""
    out = {}
    for name, it in load(state_dir)["items"].items():
        m = _meta(name, it)
        if m:
            out[name] = m
    return out


@contextlib.contextmanager
def _locked(state_dir):
    """One writer at a time: the threads of this process, then the processes (the page process and the core's daemon,
    which puts in a secret another hub sent — spec d3879759 §3.4)."""
    if not _lock.acquire(timeout=LOCK_WAIT):
        raise Error("cli.secrets.busy")
    try:
        platforms.current.makedirs_private(folder(state_dir))
        try:   # the core's daemon waits on it in its own loop: a writer stuck (a key store's prompt) does not stop it
            held = platforms.current.exclusive(os.path.join(folder(state_dir), LOCK), timeout=LOCK_WAIT)
            held.__enter__()
        except TimeoutError:
            raise Error("cli.secrets.busy") from None
        try:
            yield
        finally:
            held.__exit__(None, None, None)
    finally:
        _lock.release()


def _write(state_dir, data):
    d = folder(state_dir)
    platforms.current.makedirs_private(d)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=FILE + ".", suffix=".tmp")   # 0600 at once
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.flush()
            platforms.current.sync(f.fileno())
        platforms.current.replace(tmp, path(state_dir))
        platforms.current.sync_dir(d)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --- the key -----------------------------------------------------------------------------------------------------------

def _inside(child, parent):
    child, parent = os.path.realpath(child), os.path.realpath(parent)
    return os.path.normcase(child) == os.path.normcase(parent) or \
        os.path.normcase(child).startswith(os.path.normcase(parent.rstrip(os.sep) + os.sep))


def key(state_dir, create=False):
    """The vault key (32 bytes) or None. Error: the key would lie inside the state folder, or the OS store refused."""
    conf = config_dir(state_dir)
    keyfile = platforms.current.secret_key_file(conf)
    if keyfile and _inside(keyfile, state_dir):
        raise Error("cli.secrets.key_inside", folder=conf)
    try:
        return platforms.current.secret_key(account(state_dir), conf, create)
    except (OSError, ValueError) as e:
        raise Error("cli.secrets.key_store", error=type(e).__name__) from None


def lib(state_dir):
    from core import cryptolib
    try:
        return cryptolib.aesgcm(state_dir)
    except cryptolib.Unavailable:
        raise Error("cli.secrets.no_lib") from None


def status(state_dir):
    """"ok", "no_lib", "lost" (values are there, the key is not), "key_inside", "broken" (the file or the key store)."""
    try:
        lib(state_dir)
        sealed = None
        for n, it in load(state_dir)["items"].items():
            if not isinstance(it, dict):
                continue
            if isinstance(it.get("box"), str) and it["box"]:
                sealed = lambda k, n=n, b=it["box"]: _open(state_dir, k, n, b)   # noqa: E731
                break
            f = next((f for f in _fields(it) if f["box"]), None)
            if f:   # a secret of fields alone: its first sealed field tells whether the key opens the vault
                sealed = lambda k, n=n, f=f: _open_field(state_dir, k, n, f)   # noqa: E731
                break
        k = key(state_dir)
    except Error as e:
        return {"cli.secrets.no_lib": "no_lib", "cli.secrets.key_inside": "key_inside"}.get(e.key, "broken")
    if sealed and k is None:
        return "lost"
    if sealed:   # a key that is there but not the vault's (a copied folder, a replaced key file) is lost all the same
        try:
            sealed(k)
        except Error:
            return "lost"
    return "ok"


def _seal(state_dir, k, name, box):
    aes = lib(state_dir)
    nonce = os.urandom(12)
    raw = json.dumps(box, ensure_ascii=False).encode("utf-8")
    return base64.b64encode(nonce + aes.AESGCM(k).encrypt(nonce, raw, AAD + name.encode())).decode("ascii")


def _open(state_dir, k, name, sealed):
    aes = lib(state_dir)
    try:
        raw = base64.b64decode(sealed.encode("ascii"), validate=True)
        box = json.loads(aes.AESGCM(k).decrypt(raw[:12], raw[12:], AAD + name.encode()).decode("utf-8"))
    except (ValueError, aes.InvalidTag):
        raise Error("cli.secrets.lost") from None
    if not isinstance(box, dict):
        raise Error("cli.secrets.lost")
    return {"login": box.get("login") if isinstance(box.get("login"), str) else "",
            "password": box.get("password") if isinstance(box.get("password"), str) else ""}


def _field_aad(name, field_key):
    return FIELD_AAD + name.encode() + b"\0" + field_key.encode()


def _seal_field(state_dir, k, name, field_key, payload):
    aes = lib(state_dir)
    nonce = os.urandom(12)
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return base64.b64encode(nonce + aes.AESGCM(k).encrypt(nonce, raw, _field_aad(name, field_key))).decode("ascii")


def _open_field(state_dir, k, name, f):
    """A field's payload: {"value"} (text, secret) or the TOTP seed (totp.parse without the check)."""
    aes = lib(state_dir)
    try:
        raw = base64.b64decode(f["box"].encode("ascii"), validate=True)
        got = json.loads(aes.AESGCM(k).decrypt(raw[:12], raw[12:], _field_aad(name, f["key"])).decode("utf-8"))
    except (ValueError, aes.InvalidTag):
        raise Error("cli.secrets.lost") from None
    if not isinstance(got, dict) or not isinstance(got.get("value" if f["kind"] != "totp" else "key"), str):
        raise Error("cli.secrets.lost")
    return got


def _payload(kind, text):
    """What a field's box holds for a value typed or read from a file; Error when the value does not fit its kind."""
    if kind == "totp":
        from modules.secrets import totp
        try:
            return totp.parse(text)
        except totp.Bad:
            raise Error("cli.secrets.bad_totp") from None
    if kind == "text":   # an open field: one line of 1..VALUE_MAX, said as a field's value, not as a login
        if not isinstance(text, str) or not 1 <= len(text) <= VALUE_MAX or any(ord(c) < 32 or ord(c) == 127 for c in text):
            raise Error("cli.secrets.bad_field_value", max=VALUE_MAX)
        return {"value": text}
    check_value(text, "password")
    return {"value": text}


def _same(a, b):
    return (a.get("value") if "value" in a else a.get("key"), a.get("digits"), a.get("period"), a.get("algorithm")) == \
        (b.get("value") if "value" in b else b.get("key"), b.get("digits"), b.get("period"), b.get("algorithm"))


def value(state_dir, name, field, now=None, fresh=0, sleep=None):
    """The one field of one secret: the only place a value comes out (a "code" field — its current code). fresh — a
    code with fewer seconds left waits for the next one (the site may not take a code of the step that just ended).
    Error: no such secret or field, the key is lost."""
    it = load(state_dir)["items"].get(name)
    m = _meta(name, it) if it is not None else None
    field = "username" if field == "login" else field
    if not m:
        raise Error("cli.secrets.not_listed")
    if field not in ("password", "username"):
        f = next((f for f in _fields(it) if f["key"] == field), None)
        if f is None or not f["box"]:
            raise Error("cli.secrets.no_field", name=name, field=field, fields=keys_of(m))
        k = key(state_dir)
        if k is None:
            raise Error("cli.secrets.lost")
        got = _open_field(state_dir, k, name, f)
        if f["kind"] != "totp":
            return got["value"]
        from modules.secrets import totp
        code, left = totp.code(got, now)
        if left < fresh:
            (sleep or time.sleep)(left)
            code, left = totp.code(got, (now + left) if now is not None else None)
        return code
    if not m["value"]:
        if m["fields"]:   # a secret of fields alone: it says which it has
            raise Error("cli.secrets.no_field", name=name, field=field, fields=keys_of(m))
        raise Error("cli.secrets.not_listed")
    if field == "username" and not m["login"]:
        raise Error("cli.secrets.no_login", name=name)
    k = key(state_dir)
    if k is None:
        raise Error("cli.secrets.lost")
    got = _open(state_dir, k, name, it["box"])["login" if field == "username" else "password"]
    if not got:
        raise Error("cli.secrets.not_listed")
    return got


def code_left(state_dir, name, field, now=None):
    """Seconds the current code of a "code" field is still good (the answer of `fill` says it); None for another field."""
    it = load(state_dir)["items"].get(name)
    f = next((f for f in _fields(it if isinstance(it, dict) else {}) if f["key"] == field and f["kind"] == "totp"), None)
    k = key(state_dir) if f and f["box"] else None
    if not k:
        return None
    from modules.secrets import totp
    return int(totp.code(_open_field(state_dir, k, name, f), now)[1])


def passwords(state_dir):
    """[(name, password, login)] of every secret with a value and of the previous values it keeps (the agents' Chrome
    may still hold one filled before a change), the key read once: for the page process's mask of what the agents'
    browser shows (modules/secrets/mask.py). Hidden fields of its own come as (name, value, ""), a code field's key in
    each form it may show up as (totp.forms) — of the version they were hidden in: a field made open later is still
    masked in its earlier values. Open fields and codes are not. A box that does not open (a lost key) is left out: its
    value cannot be filled either. Error: the key store refused."""
    boxes, fields = [], []
    for n, it in load(state_dir)["items"].items():
        if not _meta(n, it):
            continue
        for v in [it] + _history(it):
            if isinstance(v.get("box"), str) and v["box"]:
                boxes.append((n, v["box"]))
            fields += [(n, f) for f in _fields(v) if f["box"] and f["kind"] != "text"]
    if not boxes and not fields:
        return []
    k = key(state_dir)
    out = []
    for name, box in boxes if k is not None else ():
        try:
            got = _open(state_dir, k, name, box)
        except Error:
            continue
        if got["password"]:
            out.append((name, got["password"], got["login"]))
    for name, f in fields if k is not None else ():
        try:
            got = _open_field(state_dir, k, name, f)
        except Error:
            continue
        if f["kind"] == "secret":
            out.append((name, got["value"], ""))
        else:
            from modules.secrets import totp
            out += [(name, form, "") for form in sorted(totp.forms(got)) if len(form) >= VALUE_MIN]
    return out


def check_value(text, what="password"):
    """A value as the page sends it: one line, VALUE_MIN..VALUE_MAX characters, no control characters."""
    if not isinstance(text, str) or not (VALUE_MIN if what == "password" else 1) <= len(text) <= VALUE_MAX \
            or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise Error("cli.secrets.bad_value" if what == "password" else "cli.secrets.bad_login",
                    min=VALUE_MIN, max=VALUE_MAX)
    return text


def _check_changes(fields, remove, renamed, labels):
    """The shape of the field changes of `save` (before the lock): Error on anything malformed."""
    if fields is not None:
        if not isinstance(fields, list) or len(fields) > FIELDS_MAX:
            raise Error("cli.secrets.bad_field", field="")
        seen = set()
        for f in fields:
            if not (isinstance(f, dict) and isinstance(f.get("key"), str) and FIELD_KEY.match(f["key"])
                    and f["key"] not in RESERVED and f["key"] not in seen):
                raise Error("cli.secrets.bad_field", field=str(f.get("key") if isinstance(f, dict) else "")[:40])
            seen.add(f["key"])
            if "label" in f and not _label(f["label"]):
                raise Error("cli.secrets.bad_label", max=LABEL_MAX)
            if "kind" in f and f["kind"] not in KINDS:
                raise Error("cli.secrets.bad_kind", kinds=", ".join(KINDS))
            if "value" in f and not isinstance(f["value"], str):
                raise Error("cli.secrets.bad_value", min=VALUE_MIN, max=VALUE_MAX)
    if remove is not None and not (isinstance(remove, list) and all(isinstance(k, str) for k in remove)):
        raise Error("cli.secrets.bad_field", field="")
    if renamed is not None:
        if not isinstance(renamed, dict) or not all(isinstance(a, str) and isinstance(b, str) and FIELD_KEY.match(b)
                                                    and b not in RESERVED for a, b in renamed.items()):
            raise Error("cli.secrets.bad_field", field="")
    if labels is not None:
        if not isinstance(labels, dict) or any(k not in ("password", "username") or not (v == "" or _label(v))
                                               for k, v in labels.items()):
            raise Error("cli.secrets.bad_label", max=LABEL_MAX)


def save(state_dir, name, password=None, login=None, sites=None, commands=None, note=None, now=None, by=None,
         owners_parts=False, replaced=None, fields=None, remove=None, renamed=None, labels=None, rev=None):
    """Add or change a secret; None = leave as it is (a new one needs a password or a field with a value). login ""
    removes the login. by — who changes it (_by; None — the owner on the page). A changed value or login puts the
    previous one into the history. owners_parts — the sites and "into commands" of an existing secret are the owner's:
    a request to change them is refused (a session's `hub secret add`, spec d2441132 §2.4); so are the kind and label of
    an existing field, a renamed or removed field (spec d3178582 §2.5). replaced — a dict filled with who set the value
    this one replaced and when ({"who", "changed"}), read under the same lock.

    Fields of its own (spec d3178582): fields — [{key, label?, kind?, value?}] to add or change (what is not named stays),
    remove — keys to drop, renamed — {old key: new key}, labels — {"password"|"username": label, "" — the default}.
    rev — the version the owner's window showed: a secret written since is refused (cli.secrets.changed_meanwhile), so a
    field a session added in the meantime is not lost. Returns the names of the changed parts (for the fact
    `secret.saved`: "value", "login", "field:<key>", "fields", "sites", …), never the values."""
    if not (isinstance(name, str) and NAME.match(name)):
        raise Error("cli.secrets.bad_name")
    if password is not None:
        check_value(password)
    if login not in (None, ""):
        check_value(login, "login")
    _check_changes(fields, remove, renamed, labels)
    fields, remove, renamed = fields or [], remove or [], renamed or {}
    if sites is not None:
        if not isinstance(sites, list) or len(sites) > SITES_MAX:
            raise Error("cli.secrets.bad_site", site="")
        clean = []
        for s in sites:
            o = origin_of(s) if isinstance(s, str) else ""
            if not o:
                raise Error("cli.secrets.bad_site", site=str(s)[:80])
            if o not in clean:
                clean.append(o)
        sites = clean
    if note is not None and (not isinstance(note, str) or len(note) > NOTE_MAX):
        raise Error("cli.secrets.bad_note", max=NOTE_MAX)
    with _locked(state_dir):
        data = load(state_dir)
        old = data["items"].get(name)
        old = old if isinstance(old, dict) else None
        if old is None and password is None and not any("value" in f for f in fields):
            raise Error("cli.secrets.bad_value", min=VALUE_MIN, max=VALUE_MAX)
        if old is not None and rev is not None and rev != (_meta(name, old) or {}).get("rev", ""):
            raise Error("cli.secrets.changed_meanwhile", name=name)
        _owners_parts(name, old, owners_parts, sites, commands)
        current = {f["key"]: f for f in _fields(old or {})}
        if owners_parts and old is not None:
            if remove or renamed or labels:
                raise Error("cli.secrets.field_owner_parts", name=name, field=next(iter(remove or renamed or labels)))
            for f in fields:
                e = current.get(f["key"])
                if e and (f.get("kind", e["kind"]) != e["kind"] or f.get("label", e["label"]) != e["label"]):
                    raise Error("cli.secrets.field_owner_parts", name=name, field=f["key"])
        changed = []
        # the owner's own save (by None): a secret another hub sent is his from now on — its mark `from` goes
        it = {k: v for k, v in (old or {"sites": [], "commands": False, "note": ""}).items() if k != "from" or by}
        k = None
        needs_key = password is not None or login is not None or renamed or any("value" in f or "kind" in f for f in fields)
        if needs_key:
            sealed = any(isinstance(it2, dict) and _sealed(it2) for it2 in data["items"].values())
            # a lost key with values still sealed: a new key would hide them for good — "Start over" first
            k = key(state_dir, create=not sealed)
            if k is None or sealed and status(state_dir) == "lost":
                raise Error("cli.secrets.lost")
        if password is not None or login is not None:
            if old and old.get("box"):
                box = _open(state_dir, k, name, old["box"])
            elif password is None:   # no value yet (a lost key started over): a login alone would seal an empty one
                # a secret of fields alone has no password to keep a login with: an open field holds it instead
                raise Error("cli.secrets.login_needs_password" if _fields(it) or fields else "cli.secrets.bad_value",
                            min=VALUE_MIN, max=VALUE_MAX)
            else:
                box = {"login": "", "password": ""}
            if password is not None and password != box["password"]:
                box["password"] = password
                changed.append("value")
            if login is not None and login != box["login"]:
                box["login"] = login
                changed.append("login")
            it["box"] = _seal(state_dir, k, name, box)
            it["login"] = bool(box["login"])
        stamp = _stamp(now)
        structure, overwrote = _change_fields(state_dir, k, name, it, current, fields, remove, renamed, changed,
                                              {**_by(by), "ts": stamp})
        if labels:
            now_labels = _labels(it)
            new_labels = {**now_labels, **{key_: v for key_, v in labels.items() if v}}
            for key_, v in labels.items():
                if not v:
                    new_labels.pop(key_, None)
            if new_labels != now_labels:
                it["labels"] = new_labels
                structure = True
        if structure:
            changed.append("fields")
        for part, new in (("sites", sites), ("commands", commands if commands is None else commands is True),
                          ("note", note)):
            if new is not None and it.get(part) != new:
                it[part] = new
                changed.append(part)
        if old is None:
            changed = ["new"] + changed
        boxed = "value" in changed or "login" in changed
        # a version is the whole secret, kept when something is lost by the change: a value replaced, a field removed,
        # renamed or given another kind. A field added replaces nothing: it takes no place of the three
        versioned = boxed or bool(overwrote)
        if versioned and old and _sealed(old):
            it["history"] = ([_version(old)] + _history(old))[:HISTORY]
            if replaced is not None and boxed:
                replaced.update(who=it["history"][0]["by"]["who"], changed=it["history"][0]["changed"])
            elif replaced is not None and overwrote.get("by"):   # a field's value: whose that one was
                replaced.update(who=overwrote["by"].get("who", ""), changed=overwrote["by"].get("ts", ""))
        if boxed:   # who set the login and the password: a field, a note or a switch changed later does not make it theirs
            it["by"] = {**_by(by), "ts": stamp}
        if changed:
            it["changed"] = stamp
            it["rev"] = os.urandom(4).hex()
            data["items"][name] = it
            data["v"] = V
            _write(state_dir, data)
        return changed


def _owners_parts(name, old, owners_parts, sites, commands):
    """What a session may not change in an existing secret (owners_parts — its `hub secret add`): its sites and "into
    commands" (spec d2441132 §2.4), nor anything of a secret another hub sent while it is not the owner's — the other
    hub chose its sites and switch for its own value, not for one of this hub (spec d3879759 §3.4)."""
    if not (owners_parts and old is not None):
        return
    if sites is not None or commands is not None:
        raise Error("cli.secrets.add_owner_parts", name=name)
    if _origin(old):
        raise Error("cli.secrets.add_from_hub", name=name, hub=old["from"].get("hub") or "")


def _origin(it):
    """The mark of a secret another hub sent (spec d3879759 §3.4), as the tab and `hub secret list` show it: {"from":
    {hub, session, ts, name}} — {} for any other secret; name — what that hub called it. The fingerprint and the letter (op) stay in the file."""
    got = it.get("from") if isinstance(it, dict) else None
    if not (isinstance(got, dict) and isinstance(got.get("op"), str) and OP.match(got["op"])):
        return {}
    return {"from": {k: got[k] for k in ("hub", "session", "ts", "name") if isinstance(got.get(k), str) and got[k]}}


def whole(state_dir, name):
    """A secret whole, for the core to seal it to another hub (spec d3879759 §3.3): {rev, sites, commands, login,
    password, fields: [{key, label, kind, value | seed}]} — the version and the values of one read of the file, so the
    owner gives exactly the version his card named. None — no such secret. The values leave this module only here, as
    from value(): into the sealed box of a letter, never a fact or a log."""
    with _locked(state_dir):
        data = load(state_dir)
    it = data["items"].get(name)
    meta = _meta(name, it)
    if meta is None:
        return None
    k = key(state_dir)
    if k is None:
        raise Error("cli.secrets.lost")
    box = _open(state_dir, k, name, it["box"]) if meta["value"] else {"login": "", "password": ""}
    fields = []
    for f in _fields(it):
        if not f["box"]:
            continue
        got = _open_field(state_dir, k, name, f)
        fields.append({"key": f["key"], "label": f["label"], "kind": f["kind"],
                       **({"seed": {x: got[x] for x in ("key", "digits", "period", "algorithm")}} if f["kind"] == "totp"
                          else {"value": got["value"]})})
    return {"rev": meta["rev"], "sites": meta["sites"], "commands": meta["commands"],
            "login": box["login"] or None if meta["value"] else None,
            "password": box["password"] if meta["value"] else None, "fields": fields}


def _free(name, items):
    """The name a secret another hub sent gets here: its own when free, else <name>-2, -3… (the name cut to fit)."""
    if name not in items:
        return name
    n = 2
    while True:
        tail = f"-{n}"
        got = name[:40 - len(tail)] + tail
        if got not in items:
            return got
        n += 1


def taken_name(contact, name):
    """The name a secret another hub sent gets here: this hub's contact of that hub, a dash, the name it gave — cut to
    the vault's 40 characters. A hub never lands on a name this hub's sessions expect (`github`), only on its own."""
    return f"{contact or 'hub'}-{name}"[:40]


def take(state_dir, secret, origin, now=None):
    """A secret another hub sent over the bus (spec d3879759 §3.4, §14): always a new record — no secret of this hub is
    changed by it — under <contact>-<its name> (taken_name) when free, else with -2, -3…; its sites and "into commands"
    as it came; its mark `from` {hub, fp, session, op, name} — op, the letter (sender:id): the same letter again
    (repeated after a failure) finds its record, no second one; name, what that hub called it. -> (name, new). Error (a
    key, never a value) when it does not fit this vault."""
    if not (isinstance(origin, dict) and _matches(OP, origin.get("op")) and _matches(FP, origin.get("fp"))):
        raise Error("cli.secrets.bad_value", min=VALUE_MIN, max=VALUE_MAX)
    asked, password, login = _taken_box(secret)
    origin, name = {**origin, "name": asked}, taken_name(origin.get("hub"), asked)
    clean = _taken_sites(secret.get("sites"))
    fields = secret.get("fields") or []
    _check_changes([{k: v for k, v in f.items() if k != "seed"} for f in fields if isinstance(f, dict)]
                   if isinstance(fields, list) else None, None, None, None)
    payloads = [(f["key"], f.get("label") or f["key"], f.get("kind", "secret"),
                 _payload(f.get("kind", "secret"), _wire_value(f))) for f in fields]
    if password is None and not payloads:
        raise Error("cli.secrets.bad_value", min=VALUE_MIN, max=VALUE_MAX)
    return _put_taken(state_dir, name, password, login, clean, secret.get("commands") is True, payloads, origin, now)


def _from(origin, stamp):
    """The mark `from` of a secret another hub sent: the hub (its name in this hub's book), its fingerprint, the
    session that wrote the letter, the letter (op), when it came."""
    return {**{x: origin[x][:80] for x in ("hub", "fp", "session", "op", "name") if isinstance(origin.get(x), str)},
            "ts": stamp}


def _matches(pattern, text):
    return isinstance(text, str) and bool(pattern.match(text))


def _taken_box(secret):
    """The name, the password and the login of a secret another hub sent, checked by this vault's rules."""
    name = secret.get("name") if isinstance(secret, dict) else None
    if not (isinstance(name, str) and NAME.match(name)):
        raise Error("cli.secrets.bad_name")
    password, login = secret.get("password"), secret.get("login")
    if password is not None:
        check_value(password)
    if login is not None:
        if password is None:
            raise Error("cli.secrets.login_needs_password")
        check_value(login, "login")
    return name, password, login


def _taken_sites(sites):
    clean = []
    for s in sites or []:
        o = origin_of(s) if isinstance(s, str) else ""
        if not o or len(clean) >= SITES_MAX:
            raise Error("cli.secrets.bad_site", site=str(s)[:80])
        clean += [o] if o not in clean else []
    return clean


def _put_taken(state_dir, name, password, login, sites, commands, payloads, origin, now):
    """take() under the lock: its record found by the letter (op), or a new one under a free name."""
    with _locked(state_dir):
        data = load(state_dir)
        found = next((n for n, it in data["items"].items() if (_origin(it) and it["from"]["op"] == origin["op"])), None)
        if found:
            return found, False
        name = _free(name, data["items"])
        sealed = any(isinstance(it, dict) and _sealed(it) for it in data["items"].values())
        k = key(state_dir, create=not sealed)
        if k is None or sealed and status(state_dir) == "lost":
            raise Error("cli.secrets.lost")
        stamp = _stamp(now)
        by = {"who": "", "ts": stamp}
        it = {"sites": sites, "commands": commands, "note": "", "changed": stamp,
              "rev": os.urandom(4).hex(), "by": by,
              "from": _from(origin, stamp)}
        if password is not None:
            it["box"], it["login"] = _seal(state_dir, k, name, {"login": login or "", "password": password}), bool(login)
        if payloads:
            it["fields"] = [{"key": key_, "label": label, "kind": kind, "box": _seal_field(state_dir, k, name, key_, p),
                             "by": by} for key_, label, kind, p in payloads]
        data["items"][name] = it
        data["v"] = V
        _write(state_dir, data)
        return name, True


def _wire_value(f):
    """The text a field of a letter puts into its box: its value, or — a code of TOTP — its seed as a link of the
    standard form (no account, no issuer: only what makes the code), which totp.parse checks as any typed key."""
    seed = f.get("seed") if f.get("kind") == "totp" else None
    if not isinstance(seed, dict):
        return f.get("value")
    return (f"otpauth://totp/hub?secret={urllib.parse.quote(str(seed.get('key')))}&digits={seed.get('digits')}"
            f"&period={seed.get('period')}&algorithm={urllib.parse.quote(str(seed.get('algorithm')))}")


def _change_fields(state_dir, k, name, it, current, fields, remove, renamed, changed, by):
    """Apply the field changes of `save` to the record `it` (under the lock): remove, rename (sealed again under the new
    key), add or change; a value set gets `by` (who and when) on its field. Appends "field:<key>" for a changed value to
    `changed`. -> (structure: the set of fields or a kind or label changed; overwrote: {} when nothing was lost, else
    {"by": whose field value was replaced, if one was} — a removal, a rename, another kind or a value replaced)."""
    if not (fields or remove or renamed):
        return False, {}
    order = [dict(f) for f in current.values()]
    structure, overwrote = False, {}
    listed = lambda: ", ".join(f["key"] for f in order) or "—"   # noqa: E731
    for key_ in remove:   # removed first: another field may take its name in the same save
        if not any(f["key"] == key_ for f in order):
            raise Error("cli.secrets.no_field", name=name, field=key_, fields=listed())
        order = [f for f in order if f["key"] != key_]
        structure, overwrote = True, overwrote or {"removed": key_}
    moves = {a: b for a, b in renamed.items() if a != b}
    for a in moves:
        if not any(f["key"] == a for f in order):
            raise Error("cli.secrets.no_field", name=name, field=a, fields=listed())
    final = [moves.get(f["key"], f["key"]) for f in order]   # all at once: a swap or a chain of names is one rename
    for b in moves.values():
        if final.count(b) > 1:
            raise Error("cli.secrets.field_exists", name=name, field=b)
    for e in order:
        b = moves.get(e["key"])
        if b is None:
            continue
        if e["box"]:   # the box is bound to the field's key: sealed again under the new one
            e["box"] = _seal_field(state_dir, k, name, b, _open_field(state_dir, k, name, e))
        e["key"], structure, overwrote = b, True, overwrote or {"renamed": b}
    for f in fields:
        e = next((x for x in order if x["key"] == f["key"]), None)
        if e is None:
            if "value" not in f:
                raise Error("cli.secrets.bad_value", min=VALUE_MIN, max=VALUE_MAX)
            if len(order) >= FIELDS_MAX:
                raise Error("cli.secrets.too_many_fields", max=FIELDS_MAX)
            kind = f.get("kind", "secret")
            e = {"key": f["key"], "label": f.get("label") or f["key"], "kind": kind,
                 "box": _seal_field(state_dir, k, name, f["key"], _payload(kind, f["value"])), "by": by}
            order.append(e)
            changed.append("field:" + f["key"])
            structure = True
            continue
        kind = f.get("kind", e["kind"])
        if "label" in f and f["label"] != e["label"]:
            e["label"], structure = f["label"], True
        was = _open_field(state_dir, k, name, e) if e["box"] and (kind != e["kind"] or "value" in f) else None
        if "value" in f:
            new = _payload(kind, f["value"])
        elif kind != e["kind"]:
            # another kind keeps the value only where it fits it: a key of codes is no password, nor the other way
            if was is None or "totp" in (kind, e["kind"]):
                raise Error("cli.secrets.kind_needs_value", name=name, field=e["key"])
            new = _payload(kind, was["value"])
        else:
            continue
        if kind != e["kind"]:
            e["kind"], structure, overwrote = kind, True, overwrote or {"kind": e["key"]}
        if was is None or not _same(was, new):
            if was is not None:   # a value there before: it goes into the history with whose it was
                overwrote = {"by": _by(e.get("by"))} if not overwrote.get("by") else overwrote
            e["box"], e["by"] = _seal_field(state_dir, k, name, e["key"], new), by
            changed.append("field:" + e["key"])
    it["fields"] = order
    return structure, overwrote


def _stamp(now=None):
    return (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


def restore(state_dir, name, version, now=None):
    """The owner returns a previous value (its history id): it becomes the current one, the current one goes first into
    the history — a return can be returned. False if there is no such secret or version. No key needed: the boxes move
    sealed as they are."""
    with _locked(state_dir):
        data = load(state_dir)
        it = data["items"].get(name)
        if not isinstance(it, dict):
            return False
        hist = _history(it)
        chosen = next((h for h in hist if h["id"] == version), None)
        if chosen is None:
            return False
        hist.remove(chosen)
        if _sealed(it):
            hist.insert(0, _version(it))
        # the version keeps who set it and from where; "restored" says the owner returned it (the card's line goes)
        it.update(login=chosen.get("login") is True, history=hist[:HISTORY], changed=_stamp(now),
                  by={**_by(chosen.get("by")), "ts": _stamp(now), "restored": version}, rev=os.urandom(4).hex())
        if chosen.get("box"):
            it["box"] = chosen["box"]
        else:   # a version of fields alone
            it.pop("box", None)
        if "fields" in chosen:   # the whole secret as it was; a version an earlier core wrote has no fields: they stay
            it["fields"] = _fields(chosen)
        _write(state_dir, data)
        return True


def remove(state_dir, name):
    """Remove a secret; False if there was none."""
    with _locked(state_dir):
        data = load(state_dir)
        if name not in data["items"]:
            return False
        del data["items"][name]
        _write(state_dir, data)
        return True


def start_over(state_dir, now=None):
    """The key is lost: the file goes aside as vault.lost-<date>.json, the names, sites and switches stay without values."""
    with _locked(state_dir):
        data = load(state_dir)
        stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y%m%d-%H%M%S")
        aside = os.path.join(folder(state_dir), f"vault.lost-{stamp}.json")
        platforms.current.replace(path(state_dir), aside)
        kept = {n: {**{k: v for k, v in it.items() if k not in ("box", "login", "history", "by", "fields")},
                    **({"fields": [{k: v for k, v in f.items() if k not in ("box", "by")} for f in _fields(it)]}
                       if _fields(it) else {})}
                for n, it in data["items"].items() if isinstance(it, dict)}
        _write(state_dir, {"v": V, "items": kept})
        return aside
