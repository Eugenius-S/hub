"""The mask of secret values: one list of the forms a value takes in text, for every place that shows a session what a
program printed with a secret in it.

- `hub secret exec` (modules/secrets/cli.py) masks the command's output with `Mask`, a byte stream.
- The agents' browser (`hub-browser mcp`, modules/browser/run.py): after `hub secret fill` the value lives in the page —
  a script that reads the field, the body of the sign-in request — and chrome-devtools-mcp would hand it to the session in
  a tool's answer. Every message of that MCP server goes through `Client.line` before the session reads it. The session's
  process never holds the values: it sends the texts of the answer to the page process (`POST /api/secrets/mask`), and
  `Vaulted` there, the process that opens the vault anyway, replaces them. An answer the mask did not check is not shown:
  the session gets a refusal instead.

Like the mask of `exec`, it is against showing a value by accident (a field read back, a request body), not against a page
script that means to hide it (base64, reversed): that is the boundary of the same OS user (spec d2345345 §5). A login is
no secret (the card shows it), only passwords are masked."""
import base64
import html
import json
import locale
import os
import re
import threading

from modules.secrets import vault

MARK = "[secret:{}]"
# the characters application/x-www-form-urlencoded (a form's body), RFC 3986 quoting and encodeURIComponent leave as they are
URL_KEEP = ("-._*", "-._~", "-._~!*'()")
TEXT_MIN = vault.VALUE_MIN   # no form is shorter than a value: a shorter string is not sent to the page
TIMEOUT = 20   # s: under the proxy's OWN_TAB_WAIT — a slow mask must not make a working MCP server look hung
PATH = "/api/secrets/mask"


def _url(raw, keep, plus, lower):
    out = []
    for b in raw:
        c = chr(b)
        if c.isascii() and (c.isalnum() or c in keep):
            out.append(c)
        elif c == " " and plus:
            out.append("+")
        else:
            out.append(("%%%02x" if lower else "%%%02X") % b)
    return "".join(out)


def text_forms(value):
    """The forms of a value in text: as is, JSON-escaped (with and without \\uXXXX, with "\\/"), HTML-escaped, and
    url-encoded as a form body or a link has it — UTF-8 and the windows-1252 of a page without a charset, "+" or "%20"
    for a space, either case of the hex digits."""
    out = {value, json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1],
           json.dumps(value)[1:-1].replace("/", "\\/"), html.escape(value), html.escape(value, quote=False)}
    for enc in ("utf-8", "cp1252"):
        try:
            raw = value.encode(enc)
        except UnicodeError:
            continue
        out.update(_url(raw, keep, plus, lower) for keep in URL_KEEP for plus in (True, False) for lower in (False, True))
    return {f for f in out if f}


def forms(value):
    """The byte forms the mask of `hub secret exec` looks for: the text forms in UTF-8, and the value in the console's code
    page (Windows)."""
    out = {f.encode("utf-8") for f in text_forms(value)}
    import platforms
    for enc in {platforms.current.console_encoding(), locale.getpreferredencoding(False)}:
        try:
            out.add(value.encode(enc))
        except (LookupError, UnicodeError):
            pass
    return out


class Mask:
    """Replaces every form of every value in a byte stream with `[secret:<name>]`, also across the boundary of two
    pieces: the raw tail no form can still complete stays until the next piece."""

    def __init__(self, values):
        self.forms = sorted(((f, MARK.format(n).encode()) for n, v in values for f in forms(v) if f),
                            key=lambda x: -len(x[0]))
        self.keep = max((len(f) for f, _ in self.forms), default=1) - 1
        self.firsts = {f[0] for f, _ in self.forms}
        self.buf = b""

    def _replace(self, out, final):
        while True:
            hits = [(self.buf.find(f), -len(f), f, m) for f, m in self.forms if f in self.buf]
            if not hits:
                return
            pos, _, f, m = min(hits)
            # a longer form may begin here or before and end in the next piece: wait for it rather than cut it in two
            if not final and any(self.buf[p] in self.firsts and any(len(g) > len(self.buf) - p
                                                                    and g.startswith(self.buf[p:]) for g, _ in self.forms)
                                 for p in range(max(0, len(self.buf) - self.keep), pos + 1)):
                return
            out += self.buf[:pos] + m
            self.buf = self.buf[pos + len(f):]

    def feed(self, data):
        self.buf += data
        out = bytearray()
        self._replace(out, False)
        # hold back only a tail that can still begin a form (a prompt waiting for input goes out now); only the places
        # holding a form's first byte are tried, so a long value costs no more than its first bytes in the tail
        start = max(0, len(self.buf) - self.keep)
        cut = next((i for i in range(start, len(self.buf)) if self.buf[i] in self.firsts
                    and any(f.startswith(self.buf[i:]) for f, _ in self.forms)), len(self.buf))
        out += self.buf[:cut]
        self.buf = self.buf[cut:]
        return bytes(out)

    def close(self):
        out = bytearray()
        self._replace(out, True)
        out += self.buf
        self.buf = b""
        return bytes(out)


class Text:
    """str -> str: every form of every value replaced with `[secret:<name>]`, the longest form first."""

    def __init__(self, values):
        self.names = {}
        for name, v in values:
            for f in text_forms(v):
                self.names.setdefault(f, name)
        self.rx = re.compile("|".join(re.escape(f) for f in sorted(self.names, key=len, reverse=True))) \
            if self.names else None

    def __call__(self, text):
        return self.rx.sub(lambda m: MARK.format(self.names[m.group(0)]), text) if self.rx else text


def _signature(path):
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return None
    return st.st_mtime_ns, st.st_size, st.st_ino


# --- the page process -------------------------------------------------------------------------------------------------

def basic(login, password):
    """The value as HTTP Basic sign-in carries it: `Authorization: Basic base64(login:password)`."""
    return base64.b64encode(f"{login}:{password}".encode("utf-8")).decode("ascii")


class Vaulted:
    """The page process's mask over the vault's passwords, made again when the vault's file changes (a value added,
    changed, removed): the vault is opened once per change, not once per answer (on macOS each opening asks the
    Keychain; the lock keeps it to one opening at a time). A value stays in the mask for the life of the process, also
    once its secret is changed or removed: the agents' Chrome may still hold it in a field or a request."""

    def __init__(self, state_dir):
        self.state_dir, self.sig, self.text, self.lock = state_dir, False, None, threading.Lock()
        self.values = set()

    def current(self):
        sig = _signature(vault.path(self.state_dir))
        if sig == self.sig and self.text is not None:
            return self.text
        # another answer is opening the vault (a Keychain prompt may hold it): the mask as it was — a value added in
        # the meantime is hardly in the page yet, `hub secret fill` waits for the same key store
        if not self.lock.acquire(blocking=self.text is None):
            return self.text
        try:
            sig = _signature(vault.path(self.state_dir))
            if sig != self.sig or self.text is None:
                for name, password, login in vault.passwords(self.state_dir) if sig else ():
                    self.values.add((name, password))
                    if login:
                        self.values.add((name, basic(login, password)))
                self.text = Text(sorted(self.values))
                self.sig = sig
            return self.text
        finally:
            self.lock.release()

    def answer(self, body):
        """POST /api/secrets/mask {"texts": [str]} -> (code, {"texts": [str]}): the same texts with the values masked.
        502 — the vault did not open: the caller shows nothing."""
        texts = body.get("texts") if isinstance(body, dict) else None
        if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
            return 400, {"error": "texts: a list of strings"}
        try:
            text = self.current()
        except vault.Error as e:
            return 502, {"error": e.key, "key": e.key, **({"params": e.params} if e.params else {})}
        return 200, {"texts": [text(t) for t in texts]}


# --- the session's side: hub-browser mcp ------------------------------------------------------------------------------

class Unmasked(Exception):
    """The answer could not be checked: it is not shown."""


def page_port(state_dir):
    """This hub's page port as `hub` counts it (bin/hub web_port): HUB_WEB_PORT, the instance's anchor, the OS service,
    8787."""
    from core import instance
    import platforms
    if os.environ.get("HUB_WEB_PORT", "").isdigit():
        return int(os.environ["HUB_WEB_PORT"])
    try:
        unit = platforms.current.service_unit(state_dir)
    except (OSError, ValueError):
        unit = None
    return instance.anchored("web", state_dir) or (unit or {}).get("port") or instance.port("web", state_dir)


def _skip(d):
    """The keys of an MCP content item that hold binary data (a screenshot's base64): not text, not checked."""
    kind = d.get("type")
    return {"data"} if kind in ("image", "audio") else {"blob"} if "blob" in d and "uri" in d else set()


def _strings(node, found):
    if isinstance(node, str):
        if len(node) >= TEXT_MIN:
            found.append(node)
    elif isinstance(node, list):
        for v in node:
            _strings(v, found)
    elif isinstance(node, dict):
        skip = _skip(node)
        for k, v in node.items():
            _strings(k, found)
            if k not in skip:
                _strings(v, found)


def _put(node, it):
    if isinstance(node, str):
        return next(it) if len(node) >= TEXT_MIN else node
    if isinstance(node, list):
        return [_put(v, it) for v in node]
    if isinstance(node, dict):
        skip = _skip(node)
        out = {}
        for k, v in node.items():
            k2 = _put(k, it)
            out[k2] = v if k in skip else _put(v, it)
        return out
    return node


class Client:
    """In `hub-browser mcp`: every line chrome-devtools-mcp sends the session goes through `line`. A hub that never kept
    a secret (no vault file — most hubs) asks nothing; otherwise the texts of the message go to the page process and
    come back masked (a value removed from the vault may still be in the page: the page masks it too). Unmasked: the
    page did not answer — the line is not shown."""

    def __init__(self, state_dir, send=None):
        self.state_dir = state_dir
        self._send = send
        self.sig, self.any = False, True

    def holds(self):
        """Whether the vault keeps a value, current or previous (names only, no value is read). A page that does not
        answer then hides nothing it could know of: the line goes as it is."""
        sig = _signature(vault.path(self.state_dir))
        if sig != self.sig:
            try:
                self.any = any(m["value"] or m["prev"] or any(f["value"] and f["kind"] != "text" for f in m["fields"])
                               for m in vault.items(self.state_dir).values()) if sig else False
            except vault.Error:   # a file that does not read: it may hold one
                self.any = True
            self.sig = sig
        return self.any

    def send(self, body):
        if self._send is None:
            from modules.secrets import cli
            self._send = cli.post(page_port(self.state_dir), TIMEOUT)
        return self._send(body, path=PATH, timeout=TIMEOUT)

    def needed(self):
        return os.path.lexists(vault.path(self.state_dir))

    def line(self, raw):
        """bytes -> bytes: the line with the values masked (the same bytes when nothing changed). Unmasked."""
        if not self.needed():
            return raw
        try:
            msg, whole = json.loads(raw), False
        except ValueError:   # not JSON-RPC: the line as one text
            msg, whole = raw.decode("utf-8", "replace"), True
        found = []
        _strings(msg, found)
        if not found:
            return raw
        code, out = self.send({"texts": found})
        got = out.get("texts") if isinstance(out, dict) else None
        if code != 200 or not isinstance(got, list) or len(got) != len(found) or \
                not all(isinstance(t, str) for t in got):
            if not self.holds():   # a vault with no value left: nothing to hide from the page being down
                return raw
            if code == 404:   # an update came, the page process still runs the code before it
                raise Unmasked("the hub's page runs an earlier version: hub restart web")
            why = (out.get("key") or out.get("error")) if isinstance(out, dict) else None
            raise Unmasked(f"{code}" + (f" {why}" if why else ""))
        if got == found:
            return raw
        new = _put(msg, iter(got))
        if whole:
            return new.encode("utf-8")
        return (json.dumps(new, ensure_ascii=False) + "\n").encode("utf-8")
