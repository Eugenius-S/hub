"""What a session's own helpers handed it, put on its card to the owner.

A session sends a specialist or its executor off to do the work, the result comes back to the session (a reply to the
task, or a message from the helper), and the session asks the owner "do you accept it?" in a card. The file or the
address of that result stays in the helper's message: the owner, who reads only the card, has nothing to look at.

The core puts it there itself (a session forgets to, a rule in its prompt does not make it remember): when a card is
asked, the files and addresses from what the session's helpers sent it in this turn go with the card
(req["results"]). Taken as written, with no reading of words: an absolute path in `code` (how sessions write a file for
the owner) and a web address; what the question itself names is left out, and so are patterns, commands, files with
keys and addresses inside a cluster: they are not something to open. A key in an address is masked (the block goes to
Telegram). The page and Telegram show them under the question as links.
"""
import re

from core import i18n, redact

MAX = 5        # links on one card: past that the helper's message is a report, not a result to look at
TEXT = 20000   # the beginning of one message is read
LINK = 2000    # one link, masked (redact.mask_head)

CODE = re.compile(r"`([^`\n]{3,400})`")
# an absolute path under a root the page links (markdown.js HREF_PATH, the same list) or in the home; "/api/x" and
# "/compact" are not files, nor are paths the page would leave as text (/srv, /mnt, a Windows drive); a folder may end
# with one slash (`/x/pairs/`), the page links it as well
ROOTS = ("Users", "private", "tmp", "opt", "var", "etc", "home", "data", "Volumes")
PATH = re.compile(r"^(?:~|~?/(?:" + "|".join(ROOTS) + r"))(?:/[^/?#]+)+/?$")
URL = re.compile(r"https?://[^\s<>()\[\]{}`'\"]+[^\s<>()\[\]{}`'\".,;:!?*]")
# a glob, a brace or a placeholder (`market/**`, `osv-*.json`, `cmp-{a,b}`, `<name>.md`, `$HOME/x`): a pattern, not a file
PATTERN = re.compile(r"[*?{}\[\]<>$]")
# a command in code (`/x/bin/tool --check`, `… | tee`, `… && …`, `… > out`): its path is a program, not a result
COMMAND = re.compile(r"\s(?:--?\w|\||&|;)")
# a file with keys or a tool's own settings: not shown to the owner as work, the block goes to Telegram
SECRET = re.compile(r"(?:^|[\\/])(?:\.[^\\/]+|[^\\/]*\.(?:key|pem|p12|pfx|jks|keystore|kdbx|ppk|asc|gpg)|id_(?:rsa|dsa|ecdsa|ed25519)"
                    r"[^\\/]*|[^\\/]*(?:credential|secret|password|token)[^\\/]*)$|[\\/]\.(?:ssh|aws|gnupg|kube|docker)[\\/]", re.I)
# an address inside a cluster or a private zone: it does not open from the owner's phone or browser
INTERNAL = re.compile(r"^https?://[^/?#]*\.(?:svc|cluster\.local|internal)(?::\d+)?(?:[/?#]|$)", re.I)


def _helpers(st, name):
    """Sessions working for name: the ones it gave a task (delegation) and its executors."""
    out = {s for s, x in (st.get("sessions") or {}).items() if x.get("raised_by") == name}
    for d in (st.get("delegations") or {}).values():
        if d.get("for_session") == name or d.get("by") == name:
            out.add(d.get("session"))
    out.discard(name)
    out.discard(None)
    return out


def links(text):
    """The files and addresses in a text, in order, once each."""
    text = str(text or "")[:TEXT]
    got = []
    for m in CODE.finditer(text):
        s = m[1].strip()
        if URL.fullmatch(s) or PATH.match(s) and not COMMAND.search(s):
            got.append(s)
    for m in URL.finditer(CODE.sub(" ", text)):
        got.append(m[0])
    out = []
    for s in got:
        if s not in out and _opens(s):
            out.append(s)
    return out


def _opens(link):
    """Something the owner opens: not a pattern, not a file with keys, not an address only a cluster reaches."""
    if URL.fullmatch(link):
        return "*" not in link and not INTERNAL.match(link) and not SECRET.search(re.split(r"[?#]", link)[0])
    return not PATTERN.search(link) and not SECRET.search(link.rstrip("\\/"))


def _since(st, sess):
    """When the session's current turn began (the delivery of the message that started it): what reached it from then on
    is what it works on now. A chain from the owner's word runs for hours and days, its early results belong to other
    questions; a turn with no message (a background job woke it) has nothing handed in. The turn's head, not
    turn_marker (reducer._head): a message inserted mid-turn (`--now`, the watchdog) moves the marker to itself, and a
    background notice with no marker clears it, while the turn is still the one the hand-in began."""
    m = (st.get("messages") or {}).get(sess.get("turn_head", sess.get("turn_marker")) or "")
    return (m or {}).get("delivered_at")


def of_card(st, name, questions):
    """[{"link", "from"}] for a card of session name with these questions (AskUserQuestion input), the newest first;
    [] when nothing came from its helpers in this run of work."""
    sess = (st.get("sessions") or {}).get(name)
    since = _since(st, sess) if sess else None
    if since is None:
        return []
    helpers = _helpers(st, name)
    asked = " ".join(str(q.get("question", "")) + " " + " ".join(str(o.get("description", "")) + str(o.get("label", ""))
                                                                    for o in q.get("options") or [] if isinstance(o, dict))
                     for q in questions or [] if isinstance(q, dict))
    came = [m for m in (st.get("messages") or {}).values()
            if m.get("session") == name and m.get("state") == "delivered" and (m.get("delivered_at") or 0) >= since
            and (m.get("from") or {}).get("kind") == "session" and (m.get("from") or {}).get("name") in helpers]
    came.sort(key=lambda m: m.get("delivered_at") or 0, reverse=True)
    out, seen = [], set()
    for m in came:
        for link in links(m.get("text")):
            bare = link.replace("\\", "/").rstrip("/")   # a folder with its trailing slash and without is one result
            key = bare.lower()
            if key in seen or bare in asked.replace("\\", "/"):
                continue
            seen.add(key)
            # sessions' messages to each other are not masked, and the block goes to Telegram: a key in an address
            out.append({"link": redact.mask_head(link, LINK), "from": m["from"]["name"]})
    # a folder next to files is where the helper worked ("D:/work", "~/tmp"), the files are what it made
    if any(_made(r["link"]) for r in out):
        out = [r for r in out if _made(r["link"])]
    return out[:MAX]


def _url(link):
    """A web address among the links (the rest are paths, which start with ~ or /). Not URL.fullmatch: a masked key
    (`?token=[masked]`, redact.mask_head) is outside its characters, the address stays one; the page tells them apart
    the same way (cards.js askResults)."""
    return link.startswith(("http://", "https://"))


def _made(link):
    """A file (a name with an extension) or a web address: something to open, not a folder."""
    if _url(link):
        return True
    last = re.split(r"[\\/]", link.rstrip("\\/"))[-1]
    return "." in last.strip(".")


def block(results):
    """The results as text under a card's question: a heading line and a line per link (`path` — the page and Telegram
    make paths in code links; an address stays as it is)."""
    if not results:
        return ""
    lines = [r["link"] if _url(r["link"]) else f"`{r['link']}`" for r in results]
    return "**" + i18n.t("web.cards.results") + "**\n" + "\n".join(lines)
