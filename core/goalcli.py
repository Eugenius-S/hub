"""`hub goal`: the command line of the goals (core/goals.py), apart from bin/hub. The helpers of the command line (the
journal write, the option parser, the term parser) come in as arguments: they live in bin/hub.

  hub goal [mN] --by 18:30|90m "<what the owner gets>"   the term of the goal the owner's word opened at this session
  hub goal done [mN]                                     closed by hand
  hub goal list [--all] [<session>]                      the open goals (all with --all)
"""
import re
import time

from core import goals

USAGE = 'hub goal [mN] --by 18:30|90m "<what the owner gets>"  ·  hub goal done [mN]  ·  hub goal list [--all]'


def _list(rest, st):
    words = [w for w in rest[1:] if w != "--all"]
    rows = goals.listing(st, words[0] if words else None, closed="--all" in rest)
    print("\n".join(rows) if rows else ("no goals" if goals.on(st) else "no goals: hub.json goals is off"))


def _set(rest, st, anchor, put, value_of, text_words, run_until):
    by, words = value_of(rest, "--by")
    words = [w for w in words if w != anchor]
    due = run_until(by, time.time(), st["owner"].get("tz")) if by else None
    text = " ".join(text_words(words)).strip()
    if not due or not text:
        raise SystemExit(USAGE)
    put("goal.set", None, {"due": due, "text": text, **({"anchor": anchor} if anchor else {})})


def run(rest, st, put, value_of, text_words, run_until):
    """The command's words `rest` against the state `st`: prints a listing, or puts goal.set / goal.done."""
    if rest[:1] == ["list"]:
        return _list(rest, st)
    anchor = next((w for w in rest[1:2] + rest[:1] if re.fullmatch(r"m\d+", w)), None)
    if rest[:1] != ["done"]:
        return _set(rest, st, anchor, put, value_of, text_words, run_until)
    if len(rest) > 1 + bool(anchor):
        raise SystemExit("hub goal done [mN]")
    put("goal.done", None, {"anchor": anchor} if anchor else {})
