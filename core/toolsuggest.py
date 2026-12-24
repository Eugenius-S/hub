"""The hub's advice on a session's tools (spec d3716993 §3.3): the core sees in the journal that a session works without
a tool the hub has and offers the owner to connect it — a band over the session's input and a block in the "Tools" panel.

Two rules, no model:
- owner_named — the owner's message to the session names a tool it lacks: a skill name of two parts or more
  ("icons8 design" for icons8-design), or the entry's name next to a word about tools (a skill, a plugin, MCP, connect…;
  the words of every language — i18n/data, `tool_words`). Not inside an address, a mail or a URL.
- skill_file — a step of the session reads a skill file inside the folder of a catalog entry it lacks (Read, Grep,
  Glob, Bash with the entry's `path` and then /skills or SKILL.md): it uses the text of a skill without the plugin, so
  without its MCP. A clone in /tmp or a working copy is not the entry's folder: no advice for reviewing code.

The advice is state of the fold (`sess["suggest"]`, open ones only), not an event: the journal replays it. It is on only
after a core that says so (core.started `tool_suggest`): an earlier journal folds as before. The owner's "Not needed" is
the event `tools.suggest_dismissed` (the page): remembered for the session, or for the lead of an executor, and that tool.

An advice ends when the tool is granted or asked for by the session itself, on "Not needed", when the session sleeps or
goes, when the task it came up in closes, or — with no task — when the session starts another turn after the one it came
up in ended. The session hears of an advice once (a core message: inserted into a running turn, "FYI" to a free one —
it does not wake it); a message not yet delivered when the advice ends is taken back.

Also here, for the panel, the card and the requests: a tool's risk with what comes with it (`with`), the fingerprint of
the conditions the owner was shown, and the hint of `hub task run` about a tool its brief names.

stdlib and core only; reducer is imported lazily (it imports this module)."""
import functools
import glob
import hashlib
import json
import os
import re

from core import langdata, sessionrows
from core.coretext import T

SKILLS_MAX = 200
QUOTE = 120
NEAR = 40   # characters on each side of an entry's name where a word about tools makes it a tool's name
OFFERS_MAX = 3   # advice from one event
OWN_WORDS_MAX = 2000   # characters: a longer message is a pasted text, not his word about a tool
GONE_STATES = ("asleep", "parked", "retired", "removed", "closed", "failed", "absent")
TASK_OVER = ("done", "archived", "replied")
OFF_KINDS = ("hub", "critic", "liaison")   # the hub keeps the catalog itself; a critic and the liaison get no tools
STEP_TOOLS = ("Read", "Grep", "Glob", "Bash", "exec_command", "shell")
EN_TOOL_WORDS = r"skill|plugin|\bmcp\b|connect|attach|enable|install|tool"
# not inside an address: a dot, @, / or a letter right before; a word character, - or ".letter" right after
EDGE_BEFORE = r"(?<![\w@./-])"
EDGE_AFTER = r"(?![\w-]|\.[a-z])"

SUGGESTED = T("core.msg.tool_suggested",
              "The hub offered the owner to connect {tool} to you ({what}): {why}. The skill's files do not replace a "
              "connected plugin: without it there is no MCP of it. If they connect it, the session restarts with the "
              "same conversation. Go on with what you can, or ask for it yourself: hub tools request {tool} \"<why>\".")
WHY_NAMED = T("core.msg.tool_suggested_named", "the owner named {name}")
WHY_FILE = T("core.msg.tool_suggested_file", "you read its skill {name} from the disk")
WHAT_SKILLS = T("core.msg.tool_suggested_skills", "skills {names}")
WHAT_MCP = T("core.msg.tool_suggested_mcp", "an MCP server")
BRIEF_HINT = T("core.tools.brief_hint",
               "the brief names {name} — this is {tool}, and the executor will not have it; give it after its start: "
               "hub tools grant <executor> {tool}{risky}")
BRIEF_RISKY = T("core.tools.brief_risky", " (risky: the owner's card or the lead's, as usual)")
DISMISS_NONE = T("core.tools.suggest_none", "no open advice of {tool} at this session")


def skills_of(path):
    """The names of a plugin's skills: the folders `skills/*/SKILL.md` of its folder (sorted, at most SKILLS_MAX)."""
    if not isinstance(path, str) or not os.path.isdir(path):
        return []
    found = glob.glob(os.path.join(glob.escape(path), "skills", "*", "SKILL.md"))
    return sorted(os.path.basename(os.path.dirname(f)) for f in found)[:SKILLS_MAX]


def with_skills(tools):
    """The catalog (catalog.build) with each plugin's skill names (`skills`), read from its folder."""
    for t in tools.values():
        if t.get("kind") == "plugin" and t.get("path"):
            t["skills"] = skills_of(t["path"])
    return tools


def with_risk(st, info):
    """A catalog entry with the risk and the `runs` of the entries it comes with (`with`): a server without risk that
    brings a plugin running code is risky (catalog._set_of launches them together)."""
    if not info or not info.get("with"):
        return info
    cat = st.get("catalog") or {}
    risk, runs = set(info.get("risk") or []), list(info.get("runs") or [])
    for other in info["with"]:
        o = cat.get(other) or {}
        risk |= set(o.get("risk") or [])
        runs += [r for r in o.get("runs") or [] if r not in runs]
    return {**info, "risk": sorted(risk), **({"runs": runs[:5]} if runs else {})}


def info_of(st, tool):
    """The catalog entry tools.apply decides by: with the risk of what comes with it from a core that says so
    (core.started tools_self), as it was for an earlier core's journal."""
    info = (st.get("catalog") or {}).get(tool)
    return with_risk(st, info) if st.get("tools_self") else info


def holder(st, tool):
    """Who holds a one-for-all tool now (a session that is not gone), or None."""
    for _, other in sessionrows.listed(st):
        if tool in (other.get("tools") or []) and other["state"] not in GONE_STATES:
            return other["name"]
    return None


def fingerprint(st, tool):
    """What the owner was shown when he pressed: the risk, what runs, what comes with it and the holder of a one-for-all
    tool. The snapshot gives it with the catalog entry, the page sends it back with the press, and the core compares it
    at the fold (tools.shown_now)."""
    info = with_risk(st, (st.get("catalog") or {}).get(tool)) or {}
    return shown_fp(info, holder(st, tool) if info.get("exclusive") else None)


def catalog_loaded(st, data):
    """catalog.loaded into the state -> the previous catalog: the catalog (a previous hub's event may carry the env and
    headers of MCP servers; they do not go into the state) and the language of its words of what runs
    (core/daemon.record_catalog) — the page's look at a plugin by link gives its fingerprint in it (core/linkadd); an
    earlier core's event says none: not known."""
    from core import redact
    old, st["catalog"] = st["catalog"], redact.public_catalog(data.get("tools"))
    if isinstance(data.get("lang"), str):
        st["catalog_lang"] = data["lang"]
    else:
        st.pop("catalog_lang", None)
    return old


def shown_fp(info, holder=None):
    """fingerprint of a catalog entry as shown -> 16 hex: also what the page's look at a plugin by link gives before it
    is in the catalog (core/linkadd), so the core's check at the grant compares the same thing."""
    shown = {"risk": sorted(info.get("risk") or []), "runs": list(info.get("runs") or []),
             "with": sorted(info.get("with") or []), "holder": holder}
    return hashlib.sha256(json.dumps(shown, sort_keys=True).encode()).hexdigest()[:16]


# `source`: where the entry comes from — "core", "config" (an MCP server of the settings), a skill set's name or a
# module's: the "Tools" panel groups the catalog by it
PAGE_FIELDS = ("runs", "runs_more", "skills", "base", "exclusive", "only", "with", "source")


def page_catalog(st):
    """The catalog as the snapshot gives it to the page (core/views.py): the description, the risk and what runs with
    what comes with it, the kind, the skills, base / one for all / only, and `fp` — what the owner is shown, sent back
    with his press. No server command, address or environment goes to the page."""
    out = {}
    for k, v in (st.get("catalog") or {}).items():
        w = with_risk(st, v)
        out[k] = {"description": w.get("description", ""), "risk": w.get("risk", []), "kind": w["kind"],
                  "fp": fingerprint(st, k), **{f: w[f] for f in PAGE_FIELDS if w.get(f)}}
    return out


def _tool_words():
    return f"{EN_TOOL_WORDS}|{langdata.alt('words', 'tool_words')}"


@functools.lru_cache(maxsize=4096)   # names repeat on every owner message: a pattern is built once
def _pattern(name):
    from core import tools   # lazily: tools imports a lot
    return re.compile(EDGE_BEFORE + tools.name_pattern(name.lower()) + EDGE_AFTER)


def _entry_name(tid):
    return (tid[5:] if tid.startswith("core:") else tid.split("@")[0]).lower()


def _skill_hits(st, low):
    """{tool: (skill, span)} of every catalog entry whose skill of two parts or more the text names."""
    out = {}
    for tid, info in (st.get("catalog") or {}).items():
        for s in info.get("skills") or []:
            m = re.search(r"[-_]", s) and _pattern(s).search(low)
            if m:
                out[tid] = (s, m.span())
                break
    return out


def _by_entry(tid, info, low, near):
    for n in sorted({_entry_name(tid), str(info.get("plugin_name") or "").lower()} - {""}):
        if len(n) < 4:
            continue
        for m in _pattern(n).finditer(low):
            if near.search(low[max(0, m.start() - NEAR):m.end() + NEAR]):
                return n
    return None


def named(st, text, candidates):
    """{tool: the name it was found by} of the candidates the text names (rule owner_named); a skill's name wins over the
    entry's: of two entries with the name `icons8` the one whose skill is named. The words of a named skill do not name
    an entry, even when the skill's own plugin is no candidate (the session has it): "the shop design skill" is not the
    entry `shop` of another catalog."""
    low, near = str(text or "").lower(), re.compile(_tool_words(), re.I)
    hits = _skill_hits(st, low)
    by_skill = {tid: s for tid, (s, _) in hits.items() if tid in candidates}
    if by_skill:
        return by_skill
    for _, (a, b) in hits.values():
        low = low[:a] + " " * (b - a) + low[b:]
    by_entry = {}
    for tid in candidates:
        n = _by_entry(tid, st["catalog"][tid], low, near)
        if n:
            by_entry[tid] = n
    return by_entry


_DRIVE = re.compile(r"[A-Za-z]:/")


def _folded(path):
    """A path with single forward slashes: Windows writes C:\\Users\\x\\plugins\\shop, a step may write either, or
    doubled; a drive path in one case, as Windows does not tell C:\\Users from c:\\users."""
    p = re.sub(r"[\\/]+", "/", str(path))
    return p.lower() if _DRIVE.match(p) else p


def _step_text(data):
    """The input of a step as text, its paths with single forward slashes (in JSON a backslash is written doubled)."""
    return re.sub(r"(?:\\\\|/)+", "/", json.dumps(data.get("input") or {}, ensure_ascii=False))


def _reads_skill(data):
    if data.get("name") not in STEP_TOOLS:
        return False
    text = _step_text(data)
    return "/skills" in text or "SKILL.md" in text


def read_skill(st, data, candidates):
    """(tool, skill) of a step that reads a skill file inside the folder of one of the candidates (rule skill_file)."""
    if not _reads_skill(data):
        return None
    text = _step_text(data)
    home = _folded(os.path.expanduser("~"))
    for tid in candidates:
        path = st["catalog"][tid].get("path")
        if not isinstance(path, str) or not path:
            continue
        path = _folded(path)
        forms = {path, "~" + path[len(home):], "$HOME" + path[len(home):]} if path.startswith(home + "/") else {path}
        drive = bool(_DRIVE.match(path))
        if drive:   # Git Bash writes C:\Users as /c/Users
            forms |= {"/" + p[0] + p[2:] for p in forms if _DRIVE.match(p)}
        for p in forms:
            for m in re.finditer(re.escape(p.rstrip("/")) + r"/skills(?:/([\w.-]+))?", text, re.I if drive else 0):
                if m.group(1) or "SKILL.md" in text:
                    return tid, m.group(1) or "*"
    return None


def _key(st, sess):
    """Whose "Not needed" it is: the lead of an executor (its next executors too), else the session."""
    from core import tools
    up = tools.lead_of(st, sess)
    return (up or sess)["name"]


def _loaded(sess, tid, info):
    """The session's process has it already (its set, `session.kit`): through another entry's `with`, its repo, a
    plugin under another id."""
    kit = sess.get("kit") or {}
    if info.get("kind") == "mcp":
        return any(m.get("name") in (tid, info.get("as")) for m in kit.get("mcp") or [] if isinstance(m, dict))
    path = info.get("path")
    return bool(path) and any(_folded(s.get("path") or "").startswith(_folded(path).rstrip("/") + "/")
                              for s in kit.get("skills") or [] if isinstance(s, dict))


def candidates(st, sess):
    """The catalog entries the hub may advise to this session: not base, allowed to it (`only`), not one it has, has
    loaded, asks for, has an open advice of or the owner dismissed for it."""
    from core import tools
    no = set((st.get("tool_suggest_no") or {}).get(_key(st, sess)) or [])
    taken = {r.get("tool") for r in sess.get("requests") or [] if r.get("state") in ("requested", "needs-owner")}
    taken |= {a["tool"] for a in sess.get("suggest") or []} | set(sess.get("tools") or []) | no
    return [tid for tid, info in (st.get("catalog") or {}).items()
            if not info.get("base") and tid not in taken and tools.allowed_for(info, sess["name"])
            and not _loaded(sess, tid, info)]


def _what(info):
    skills = info.get("skills") or []
    bits = [WHAT_SKILLS.format(names=", ".join(skills[:3]) + ("…" if len(skills) > 3 else ""))] if skills else []
    if info.get("kind") == "mcp":
        bits.append(WHAT_MCP)
    return "; ".join(bits) or str(info.get("description") or "")[:80]


def _offer(st, sess, ev, tid, why, name, actions, quote=None, evidence=None):
    """One open advice and the session's note of it."""
    from core import delegations, forms, reducer
    did, _ = delegations.open_task(st, sess["name"])
    # the turn it came up in: a step's — the running one; the owner's message — the turn that takes it, a later one
    item = {"tool": tid, "why": why, "name": name, "evidence": evidence or ev["seq"], "since": ev["ts"], "after": ev["seq"],
            **({"turn": sess.get("turn_seq") or 0} if why == "skill_file" else {}),
            **({"quote": str(quote)[:QUOTE]} if quote else {}), **({"task": did} if did else {})}
    text = SUGGESTED.format(tool=tid, what=_what(st["catalog"][tid]),
                            why=(WHY_NAMED if why == "owner_named" else WHY_FILE).format(name=name))
    busy = sess["state"] == "busy"
    msg = reducer.new_message(st, f"m{ev['seq']}s{len(sess.get('suggest') or [])}", sess["name"], text, ev["ts"],
                              origin=forms.ORIGIN_CORE, **({} if busy else {"fyi": True}))
    item["note"] = msg["id"]
    sess.setdefault("suggest", []).append(item)
    st["suggest_open"] = st.get("suggest_open", 0) + 1
    if busy and reducer.inject_refused(st, msg) is None:   # into the running turn, as the page's "Send now"
        reducer._inject(st, {"entity": msg["id"], "ts": ev["ts"]}, {"channel": "core"}, actions)


def _close(st, sess, item, ts, state):
    """The advice ends; its note, if still waiting in the queue, is taken back."""
    from core import reducer
    sess["suggest"] = [a for a in sess.get("suggest") or [] if a is not item]
    if not sess["suggest"]:
        sess.pop("suggest")
    st["suggest_open"] = max(0, st.get("suggest_open", 0) - 1)
    if not st["suggest_open"]:
        st.pop("suggest_open")
    msg = st["messages"].get(item.get("note") or "")
    if msg and msg["state"] in ("queued", "aside"):
        reducer._msg_move(msg, "_cancel", ts)
        msg["reason"] = f"advice {state}"


def dismiss(st, ev, data):
    """tools.suggest_dismissed: the owner's "Not needed" on an advice (the page, his terminal)."""
    from core import guards
    from core.tools import Rejected
    why = guards.from_owner_strict(st, data)
    if why:
        raise Rejected(why)
    sess = st["sessions"].get(ev.get("entity") or "") or {}
    tool = data.get("tool")
    item = next((a for a in sess.get("suggest") or [] if a["tool"] == tool), None)
    if not item:
        raise Rejected(DISMISS_NONE.format(tool=tool))
    no = st.setdefault("tool_suggest_no", {}).setdefault(_key(st, sess), [])
    if tool not in no:
        no.append(tool)
    _close(st, sess, item, ev["ts"], "dismissed")


def granted(sess, tool):
    """A grant that closes an open advice: the session hears "Connected" after its restart, as if it had asked (the new
    tool's mark only — its background work still holds the relaunch, tools._grant has decided that already)."""
    for t in sess.get("new_tools") or []:
        if t.get("tool") == tool:
            t["asked"] = True


def follow(st, ev, actions, out=None):
    """After an event is folded (reducer._apply, which returns what this returns — its own result): the advice it starts
    or ends."""
    if st.get("tool_suggest") or st.get("suggest_open"):
        kind, data = ev.get("type") or "", ev.get("data") or {}
        owner_msg = kind == "message.received" and bool(data.get("owner"))
        name = (st["messages"].get(f"m{ev['seq']}") or {}).get("session") if owner_msg else ev.get("entity")
        sess = st["sessions"].get(name or "")
        if sess and sess.get("suggest"):
            _settle(st, sess, ev, kind)
        if sess and _advises(st, sess):
            _look(st, sess, ev, kind, data, owner_msg, actions)
    return out


def _his_words(data):
    """The owner's own words to the session: not a plugin's action sent in his name (`action`), not a long pasted text (a
    week of the journal: a plugin's 15 000-character digests of a profile named three tools in passing)."""
    return not data.get("action") and len(str(data.get("text") or "")) <= OWN_WORDS_MAX


def _advises(st, sess):
    return bool(st.get("tool_suggest")) and sess.get("kind") not in OFF_KINDS and sess["state"] not in GONE_STATES


def _look(st, sess, ev, kind, data, owner_msg, actions):
    """The two rules on one event: the owner's message names a tool, a step reads a skill of one."""
    if owner_msg and _his_words(data):
        found = named(st, data.get("text"), candidates(st, sess))
        for tid, n in list(found.items())[:OFFERS_MAX]:
            _offer(st, sess, ev, tid, "owner_named", n, actions, quote=data.get("text"), evidence=f"m{ev['seq']}")
    elif kind == "turn.tool" and not data.get("parent") and _reads_skill(data):   # the cheap test first: every step
        hit = read_skill(st, data, [t for t in candidates(st, sess) if not t.startswith("core:")])
        if hit:
            _offer(st, sess, ev, hit[0], "skill_file", hit[1], actions)


def _ends(st, sess, item, kind):
    """Why this event ends the advice (its state word), or None."""
    tool = item["tool"]
    if tool in sess.get("tools", []):
        return "granted" if kind == "tools.granted" else "requested"
    if any(r.get("tool") == tool and r.get("state") in ("requested", "needs-owner") for r in sess.get("requests") or []):
        return "requested"
    if sess["state"] in GONE_STATES:
        return "gone"
    if item.get("task"):
        return "gone" if (st["delegations"].get(item["task"]) or {}).get("state", "done") in TASK_OVER else None
    if kind == "turn.started" and item.get("ended"):
        return "gone"
    return None


def _settle(st, sess, ev, kind):
    """The advice of this session that the event ends."""
    for item in list(sess.get("suggest") or []):
        state = _ends(st, sess, item, kind)
        if state == "granted":
            granted(sess, item["tool"])
        if state:
            _close(st, sess, item, ev["ts"], state)
        elif kind == "turn.result" and not item.get("task") and _its_turn(st, sess, item):
            item["ended"] = True


def _its_turn(st, sess, item):
    """The turn that ends is the one the advice came up in: a step's — the running one; the owner's message — the turn
    that took it (inserted into the running one, or the next), not one that ran while it waited in the queue."""
    if "turn" in item:
        return (sess.get("turn_seq") or 0) >= item["turn"]
    msg = st["messages"].get(str(item.get("evidence"))) or {}
    return msg.get("state") not in ("queued", "aside", "typing")


def say_brief(st, me, text, given, sent=True):
    """`hub task run`: print the hint of brief_hint under the command's own output (nothing when it was refused)."""
    lines = brief_hint(st, st["sessions"].get(me or ""), text, given or []) if sent else []
    if lines:
        print("\n".join(lines))


def brief_hint(st, lead, text, given):
    """The lines `hub task run` prints when its brief names a tool its executor will not have (rule owner_named on the
    brief): neither the lead's nor in --tools. Only a hint — the launch is as asked."""
    if not st.get("tool_suggest"):
        return []
    lead = lead or {"name": "", "tools": [], "requests": [], "kit": {}}
    given = {str(g).lower() for g in given or []}   # --tools may give a short name the core resolves: design, Design
    gave = lambda t: t.lower() in given or _entry_name(t) in given \
        or str(st["catalog"][t].get("plugin_name") or "").lower() in given  # noqa: E731
    out = []
    for tid, n in named(st, text, [t for t in candidates(st, lead) if not gave(t)]).items():
        risky = bool((with_risk(st, st["catalog"][tid]) or {}).get("risk"))
        out.append(BRIEF_HINT.format(name=n, tool=tid, risky=BRIEF_RISKY if risky else ""))
    return out
