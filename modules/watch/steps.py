"""A step that hangs: the watchdog's rule without a model (modules/watch/watch.py calls it on every pass).

A turn's step (turn.tool) with no result in which nothing has moved for STEP_QUIET is an alert to the hub: which session,
which command, for how long. Its processes are looked at from its first minute on, so a step that hangs from the start is
told about when it is some 11 minutes old. Moving means either: the processes the step started use the processor, or its
output file grows. The rest of the session's life does not count: other steps, helpers' steps and background commands go
on beside a hung step and used to hide it. What could not be measured is not taken for "no movement": without a look at
the processes there is no alert at all, and a watchdog started in the middle of a step watches it for STEP_QUIET first.

Judged are only the tools whose work is on this machine, below the session's process: commands and files. A helper
(Agent, Task) works for hours with its own steps in the journal; a question waits for a person; an MCP tool or a page
from the network works in a server that is not the step's own process, so its movement cannot be seen: about those the
model is still asked when the whole session is silent (watch.SILENT). The watchdog stops nothing: the hub decides."""
import os

from core import redact, reducer
from core.coretext import T
from platforms import steptimes

STEP_QUIET = 10 * 60   # nothing moved for this long while it was looked at
LOOK = 60              # s between looks at the processes of one step; a step younger than this is not looked at
BLIND = 5 * LOOK       # no look for longer than this: the watch of the step starts over
CPU_MOVED = 1.0        # processor seconds the step's processes must add to count as movement: a sleeping poll adds less
LOCAL = ("Bash", "PowerShell", "Read", "Edit", "MultiEdit", "Write", "NotebookEdit", "Glob", "Grep")
OVER = ("turn.result", "turn.stopped", "session.exited", "session.started", "session.renamed")

STEP_WHY = T("core.watch.step", "Step {tool}{command} has been running for {dur}; for the last {quiet} its processes "
             "have hardly used the processor{said}.")
STEP_COMMAND = T("core.watch.step_command", " \"{command}\"")
STEP_NO_OUT = T("core.watch.step_no_out", " and its output has not grown")
STEP_ADVICE = T("core.watch.step_advice", "Find out what it waits for. A wait or a poll on purpose: do nothing. It "
                "hangs: the turn will not go on by itself, interrupt it. The watchdog has stopped nothing.")


def dur(s):
    s = int(s)
    return T("core.watch.dur_hours", "{h} h {m} min").format(h=s // 3600, m=s % 3600 // 60) if s >= 3600 else \
        T("core.watch.dur_minutes", "{m} min").format(m=s // 60)


def waits(sess):
    """The session waits for a person: a card or a permission is open."""
    return sess.get("state") == "dialog" or bool(sess.get("pending"))


def local(data):
    """The step (turn.tool) is the session's own and works on this machine: its movement can be seen."""
    return bool(data.get("id")) and not data.get("parent") and data.get("name") in LOCAL


class Steps:
    def __init__(self, output, cpu=None):
        self.output = output                 # watch.guess_output: (session, id or "*") -> an output file
        self.cpu = cpu or (lambda pid, since: steptimes.of(pid, since))
        self.open = {}                       # session -> {step id: what is known of it}
        self.said = {}                       # session -> when it was last alerted about

    def feed(self, e, known="accepted"):
        """One journal line; known: the core's verdict on it."""
        name, data, kind = e.get("entity"), e.get("data") or {}, e["type"]
        if known == "rejected":
            return
        if kind in OVER:
            self.open.pop(name, None)        # the turn or the process is over: no step of it runs, whatever has no result
        elif kind == "turn.tool" and local(data):
            self.open.setdefault(name, {})[data["id"]] = {
                "tool": data["name"], "since": e["ts"], "moved": e["ts"], "next": e["ts"] + LOOK,
                "input": data.get("input") or {}}
        elif kind == "turn.tool_result":
            self.open.get(name, {}).pop(data.get("id"), None)
        elif kind == "watch.alert" and data.get("step") in self.open.get(name, {}):
            self.open[name][data["step"]]["told"], self.said[name] = True, e["ts"]   # told before this process started

    def judge(self, w, now):
        """One pass of the watcher w: look at the steps whose look is due, alert about one that hangs, once per step."""
        def awake(since):   # a sleep of the machine froze the step too
            return now - since - reducer.paused(w.state, since, now)
        for name, steps in list(self.open.items()):
            sess = w.state["sessions"].get(name) or {}
            if (w.hold.event or {}).get("entity") == name:
                continue   # its newest line is not taken in yet (core/hold.py): it may be the step's result
            if waits(sess):   # the time a person thinks is not the step's
                for step in steps.values():
                    step["moved"] = now
            if waits(sess) or sess.get("state") != "busy":
                continue
            told = max(self.said.get(name, 0), w.told.get(("owner", name), 0))
            for key, step in list(steps.items()):
                if not self.hangs(sess, step, now, awake) or now - told <= reducer.WATCH_COOLDOWN:
                    continue   # within the pause the core would drop it: said later, if the step still hangs
                step["told"], self.said[name], told = True, now, now
                w.emit(name, now, {"kind": "step", "step": key, "reason": self.why(step, awake), "advice": STEP_ADVICE})

    def hangs(self, sess, step, now, awake):
        """Looked at just now, and nothing moved for STEP_QUIET of the time it has been watched."""
        if step.get("told") or now < step["next"]:
            return False
        step["next"] = now + LOOK
        if not self.look(sess, step, now):
            return False
        still = max(step["moved"], step["first"])
        if now < still + STEP_QUIET < step["next"]:   # the deciding look is not put off by a whole LOOK
            step["next"] = still + STEP_QUIET
        return awake(still) >= STEP_QUIET

    def look(self, sess, step, now):
        """See whether the step moved since the last look; False: it could not be seen."""
        cpu = self.cpu(sess["pid"], step["since"]) if sess.get("pid") else None
        if cpu is None:
            return False
        if now - step.get("seen", 0) > BLIND:   # the first look, or the first after a gap: what went on before is unknown
            step.update(first=now, cpu=cpu, grown=0.0)
        step["seen"] = now
        step["grown"] += sum(max(0.0, s - step["cpu"].get(p, 0.0)) for p, s in cpu.items())
        step["cpu"] = cpu
        if step["grown"] >= CPU_MOVED:
            step.update(moved=now, grown=0.0)
        step["out"] = self.printed(sess, step)
        step["moved"] = max(step["moved"], step["out"] or 0)
        return True

    def printed(self, sess, step):
        """When the step last wrote to its output file, or None: Claude Code names the file by a number of its own, so it
        is the newest file of the session's folder that is no background command's."""
        any_file = self.output(sess, "*") if sess.get("session_id") else None
        if not any_file:
            return None
        known = sess.get("background") or {}
        theirs = {f"{i}.output" for i in known} | {os.path.basename(b.get("output") or "") for b in known.values()}
        try:
            with os.scandir(os.path.dirname(any_file)) as d:
                times = [f.stat().st_mtime for f in d if f.name.endswith(".output") and f.name not in theirs]
        except OSError:
            return None
        return max((t for t in times if t >= step["since"]), default=None)

    @staticmethod
    def why(step, awake):
        i = step["input"]
        what = " ".join(str(i.get("command") or i.get("file_path") or i.get("pattern") or "").split())
        return STEP_WHY.format(
            tool=step["tool"], command=STEP_COMMAND.format(command=redact.mask_head(what, 200)) if what else "",
            dur=dur(awake(step["since"])), quiet=dur(awake(max(step["moved"], step["first"]))),
            said=STEP_NO_OUT if step["out"] else "")
