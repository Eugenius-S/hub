"""What a session's own helpers handed it, put on its card to the owner.

A session sends a specialist or its executor off to do the work, the result comes back to the session (a reply to the
task, or a message from the helper), and the session asks the owner "do you accept it?" in a card. The file or the
address of that result stays in the helper's message: the owner, who reads only the card, has nothing to look at.

The core puts it there itself (a session forgets to, a rule in its prompt does not make it remember): when a card is
asked, the files and addresses from what the session's helpers sent it in this turn go with the card
(req["results"]). Taken as written, with no reading of words: an absolute path in `code` (how sessions write a file for
the owner) and a web address; what the question itself names is left out. The page and Telegram show them under the
question as links.
"""
import re

from core import i18n

MAX = 5        # links on one card: past that the helper's message is a report, not a result to look at
TEXT = 20000   # the beginning of one message is read

CODE = re.compile(r"`([^`\n]{3,400})`")
# an absolute path: a drive (C:\, D:/), a home (~/), or a root the page links (markdown.js HREF_PATH); "/api/x" and
# "/compact" are not files
PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|~[\\/]|/(?:Users|private|tmp|opt|var|etc|home|data|Volumes|mnt|srv|root)/)\S")
URL = re.compile(r"https?://[^\s<>()\[\]{}`'\"]+[^\s<>()\[\]{}`'\".,;:!?*]")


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
        if PATH.match(s) or URL.fullmatch(s):
            got.append(s)
    for m in URL.finditer(CODE.sub(" ", text)):
        got.append(m[0])
    out = []
    for s in got:
        if s not in out:
            out.append(s)
    return out


def _since(st, sess):
    """When the session's current turn began (the delivery of the message that started it): what reached it from then on
    is what it works on now. A chain from the owner's word runs for hours and days, its early results belong to other
    questions; a turn with no message (a background job woke it) has nothing handed in."""
    m = (st.get("messages") or {}).get(sess.get("turn_marker") or "")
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
            key = link.replace("\\", "/").rstrip("/").lower()
            if key in seen or link in asked or link.replace("\\", "/") in asked.replace("\\", "/"):
                continue
            seen.add(key)
            out.append({"link": link, "from": m["from"]["name"]})
    # a folder next to files is where the helper worked ("D:/work", "~/tmp"), the files are what it made
    if any(_made(r["link"]) for r in out):
        out = [r for r in out if _made(r["link"])]
    return out[:MAX]


def _made(link):
    """A file (a name with an extension) or a web address: something to open, not a folder."""
    if URL.fullmatch(link):
        return True
    last = re.split(r"[\\/]", link.rstrip("\\/"))[-1]
    return "." in last.strip(".")


def block(results):
    """The results as text under a card's question: a heading line and a line per link (`path` — the page and Telegram
    make paths in code links; an address stays as it is)."""
    if not results:
        return ""
    lines = [f"`{r['link']}`" if not URL.fullmatch(r["link"]) else r["link"] for r in results]
    return "**" + i18n.t("core.cardresults.head") + "**\n" + "\n".join(lines)
