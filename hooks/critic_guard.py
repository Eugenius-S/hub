#!/usr/bin/env python3
"""PreToolUse hook of a critic session only (core/critic.py, spec d3173829 §5; its own settings file,
hosts/common.write_hook_settings with critic=True): a critic reads, it changes nothing — Read, Grep and Glob go, every
other tool is refused with the reason. Its command line gives it only those tools already (--tools, dontAsk); this hook
is the second layer, so a tool Claude Code adds later, or a flag a module puts on the line, does not open a write.
On Codex the same list stands in the core's hook (hooks/deny_hint.py -> codex_reason) next to the read-only sandbox."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.critic import TOOLS as OPEN   # noqa: E402 — the same list the command line gives (hosts/streamjson)
WHY = ("You are a critic: you read and change nothing — only Read, Grep and Glob are open to you; the shell, edits, "
       "the network, hub commands and questions are closed. Put what you would check into your answer as «how to check».")
# Codex's own reading needs its shell (the read-only sandbox holds the writes and the network); what is refused there is
# what changes something or reaches the owner: an edit, a question, a hub command
CODEX_CLOSED = ("apply_patch", "request_user_input", "request_user_input_async")


def reason(tool, tool_input):
    return None if tool in OPEN else WHY


CODEX_WHY = ("You are a critic: you read and change nothing — your shell reads in a read-only sandbox; edits, hub "
             "commands and questions are closed. Put what you would check into your answer as «how to check».")


WRAPPERS = ("env", "exec", "command", "nohup", "xargs", "time", "nice", "timeout", "builtin", "stdbuf", "sudo", "doas",
            "setsid", "ionice", "chrt", "taskset", "unbuffer", "script", "cmd", "cmd.exe", "powershell", "pwsh")
# an interpreter given the hub program as its script (its first word that is not a flag): python3 …/bin/hub, eval hub,
# source …/hub; `bash -lc 'rg hub core'` and `python3 x.py hub` read — the shells' -c lines are looked into (SHELL_C)
INTERPRETERS = re.compile(r"(?:py(?:thonw?)?[\d.]*|perl|ruby|node|eval|source|\.|sh|bash|zsh|dash|ksh)(?:\.exe)?$")
HUB = ("hub", "hub.cmd", "hub.exe")
SHELL_C = re.compile(r"""(?:^|[\s/])(?:sh|bash|zsh|dash|ksh)\s+(?:-\w+\s+)*-\w*c\w*\s+(['"])(.*?)\1""", re.S)


def runs_hub(command, depth=0):
    """Whether a shell line runs the `hub` program in any of its parts (after ;, &, |, a group or a substitution): its
    program word, or — after a wrapper (env, exec, nohup, xargs, timeout, sudo…, by any path) — any word, whatever flags
    and values stand between; `sh -c '…'`, `bash -lc '…'` are looked into. `rg hub core` does not run it."""
    if not isinstance(command, str) or depth > 3:
        return False
    if any(runs_hub(m.group(2), depth + 1) for m in SHELL_C.finditer(command)):
        return True
    for part in re.split(r"[;&|\n(){}`]|\$\(", command):
        words = [os.path.basename(w.strip("'\"")) for w in part.split()]
        while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
            words.pop(0)   # an assignment before the program
        if not words:
            continue
        if words[0] in HUB or words[0] in WRAPPERS and any(w in HUB for w in words[1:]):
            return True
        script = next((w for w in words[1:] if not w.startswith("-")), None)
        if INTERPRETERS.match(words[0]) and script in HUB:
            return True
    return False


def codex_reason(tool, tool_input):
    """A Codex critic: its shell reads in the read-only sandbox; an edit, a question and a `hub …` command are refused
    here (the sandbox would refuse the spool write too — this says why)."""
    if tool in CODEX_CLOSED:
        return CODEX_WHY
    if tool == "Bash" and runs_hub((tool_input or {}).get("command")):
        return CODEX_WHY
    return None


def main():
    try:
        hook = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        why = reason(hook.get("tool_name"), hook.get("tool_input") or {})
    except (ValueError, AttributeError):
        why = WHY
    if why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": why}}))


if __name__ == "__main__":
    main()
