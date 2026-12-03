"""The base of an agent (GET /api/profile, `base`): what it was taught from the start, for a page plugin that shows it.

A specialist agent comes from a package that the specialists plugin installs: it keeps its record of every installed
agent in <state>/specialists/state.json (`installed` {agent: {package, version, session_id, ...}}) and the package itself
in <state>/specialists/packages/<package>/ (CLAUDE.md, plugins/<plugin>/skills/<skill>/SKILL.md, evals/). The core has no
code of its own for packages, so the base only reads those files; an agent with no record has no package. Everything here
reads: nothing is written, and what goes out is names, a version, descriptions, lines of the profile and numbers (no path,
no field of the plugin's record).

  {"package": {"name", "version"} | None,
   "skills": [{"name", "description"}],    # the package's skills, then the ones the host loaded for the agent (its set)
   "principles": [str],                    # the package's CLAUDE.md without the agent's own block, an item as profcap counts
   "evals": [{"name", "cases": int | None}]}

stdlib and the core's own readers only."""
import glob
import json
import os
import re

from core import mine, profcap

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
LOCAL = re.compile(r"<!--\s*specialists:local\s*-->.*?<!--\s*/specialists:local\s*-->", re.S)   # the agent's own lines
CASE = re.compile(r"^\s*(?:#{1,6}\s*)?\d+[.)]\s", re.M)   # "12. text", "## 3. title": a numbered case
DESC_MAX = 300      # characters of a skill's description
PRINCIPLES_MAX = 300  # items of the package's profile
PRINCIPLE_MAX = 2000  # characters of one item
SKILLS_MAX = 300
EVALS_MAX = 20
READ_MAX = 2 << 20  # bytes of one file


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read(READ_MAX).decode("utf-8", errors="replace")
    except OSError:
        return None


def _inside(pkg, path):
    """`path` if it really lies in the package folder (a link that leads out of it is not followed: a package comes from a
    repository, and the answer must not be a way to read some other file), else None."""
    if not pkg or not path:
        return None
    try:
        root, real = os.path.normcase(os.path.realpath(pkg)), os.path.normcase(os.path.realpath(path))
        return path if os.path.commonpath([root, real]) == root else None
    except ValueError:   # another drive on Windows
        return None


def _json(path):
    try:
        got = json.loads(_read(path) or "")
    except (ValueError, RecursionError):   # a deeply nested file is not a record
        return {}
    return got if isinstance(got, dict) else {}


def kit_skills(sess):
    """The skills the host loaded for a session (`sess["kit"]`, core/kit.py), copied: [(name, path of its SKILL.md)] —
    taken under the reader's lock, read after it. A built-in skill has no file: it is not a part of the base."""
    out = []
    for one in ((sess or {}).get("kit") or {}).get("skills") or []:
        if isinstance(one, dict) and isinstance(one.get("name"), str) and isinstance(one.get("path"), str):
            out.append((one["name"], one["path"]))
    return out


def _record(state_dir, name, profile):
    """The agent's record in the specialists plugin's state.json: by the profile it carries (the folder of its CLAUDE.md,
    the record's `session_id`), else by the agent's name; None when there is none or its package is not a plain name."""
    installed = _json(os.path.join(state_dir, "specialists", "state.json")).get("installed")
    if not isinstance(installed, dict):
        return None
    own = [r for r in installed.values() if isinstance(r, dict) and profile and r.get("session_id") == profile]
    rec = (own or [installed.get(name)])[0]
    if not isinstance(rec, dict) or not isinstance(rec.get("package"), str) or not NAME.match(rec["package"]) \
            or rec["package"] in (".", ".."):
        return None
    return rec


def _description(skill_md):
    try:
        text = mine._skill_description(os.path.dirname(skill_md)) if os.path.basename(skill_md) == "SKILL.md" else ""
    except ValueError:   # a path with a NUL byte
        text = ""
    return " ".join(text.split())[:DESC_MAX]


def _package_skills(pkg):
    """[(plugin:skill, SKILL.md)] of the package, named as the host names a plugin's skill."""
    out = []
    for path in sorted(glob.glob(os.path.join(glob.escape(pkg), "plugins", "*", "skills", "*", "SKILL.md"))):
        if not _inside(pkg, path):
            continue
        skill = os.path.dirname(path)
        out.append((os.path.basename(os.path.dirname(os.path.dirname(skill))) + ":" + os.path.basename(skill), path))
    return out


def _evals(pkg):
    out = []
    folder = os.path.join(pkg, "evals")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for fname in names:
        stem, ext = os.path.splitext(fname)
        path = os.path.join(folder, fname)
        if ext.lower() not in (".md", ".json", ".jsonl") or not os.path.isfile(path) or not _inside(pkg, path):
            continue
        text = _read(path) or ""
        if ext.lower() == ".md":
            n = len(CASE.findall(text))
        elif ext.lower() == ".jsonl":
            n = sum(1 for line in text.splitlines() if line.strip())
        else:
            try:
                got = json.loads(text)
            except (ValueError, RecursionError):
                got = None
            got = got.get("cases") if isinstance(got, dict) else got
            n = len(got) if isinstance(got, list) else 0
        out.append({"name": stem, "cases": n or None})
        if len(out) >= EVALS_MAX:
            break
    return out


def base(state_dir, name, profile, kit):
    """The base of the agent `name` (its profile folder `profile`, the skills its host loaded `kit_skills`)."""
    rec = _record(state_dir, name, profile)
    pkg = os.path.join(state_dir, "specialists", "packages", rec["package"]) if rec else None
    pkg = pkg if pkg and os.path.isdir(pkg) else None
    skills, seen = [], set()
    for skill, path in (_package_skills(pkg) if pkg else []) + list(kit):
        if skill not in seen and len(skills) < SKILLS_MAX:
            seen.add(skill)
            skills.append({"name": skill[:200], "description": _description(path)})
    own = os.path.join(pkg, "CLAUDE.md") if pkg else ""
    text = _read(own) if _inside(pkg, own) else None
    manifest = os.path.join(pkg, "hub-plugin.json") if pkg else ""
    version = rec and next((str(v) for v in (rec.get("version"), _json(manifest).get("version") if _inside(pkg, manifest) else None)
                            if isinstance(v, (str, int, float)) and not isinstance(v, bool) and v != ""), "")
    return {"package": {"name": rec["package"], "version": version[:40]} if rec else None,
            "skills": skills,
            "principles": [it["src"][:PRINCIPLE_MAX] for it in profcap.listing_of(LOCAL.sub("", text))[:PRINCIPLES_MAX]]
            if text else [],
            "evals": _evals(pkg) if pkg else []}
