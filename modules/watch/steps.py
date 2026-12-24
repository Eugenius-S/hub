"""A step that hangs: the watchdog's rule without a model (modules/watch/watch.py calls it on every pass).

A turn's step (turn.tool) with no result in which nothing has moved for STEP_QUIET is an alert to the hub: which
session, which command, for how long. Its processes are looked at from its first minute on, so a step that hangs from
the start is told about when it is some 11 minutes old. Moving means either: the processes the step started use the
processor (a share of it, SHARE: a poll with a sleep in it wakes up for ever and adds up to seconds), or its output file
grows. The rest of the session's life does not count: other steps, helpers' steps and background commands go on beside a
hung step and used to hide it. What could not be measured is not taken for "no movement": without a look at the
processes there is no alert at all, and a watchdog started in the middle of a step watches it for STEP_QUIET first.

Judged are only the tools whose work is on this machine, below the session's process: commands and files. A helper
(Agent, Task) works for hours with its own steps in the journal; a question waits for a person; an MCP tool or a page
from the network works in a server that is not the step's own process, so its movement cannot be seen: about those the
model is still asked when the whole session is silent (watch.SILENT). The watchdog stops nothing: the hub decides.

Background commands (Tasks) are judged the same way, TASK_QUIET long, in a free session too: one that waits for a lock or
polls for what will never come is told in 15 minutes, with the command it stands at. A server started on purpose is idle
as well: a command that listens on a TCP port is left, as is one that could not be measured, to the older rule of 3 hours
(watch.BG_LONG), and helpers in the background to theirs."""
import os

from core import coretext, redact, reducer
from core.coretext import T
from platforms import steptimes

STEP_QUIET = 10 * 60   # nothing moved for this long while it was looked at
LOOK = 60              # s between looks at the processes of one step; a step younger than this is not looked at
BLIND = 5 * LOOK       # no look for longer than this: the watch of the step starts over
TASK_QUIET = 15 * 60   # the same for a background command
SHARE = 0.005          # of one processor over the quiet time: less is no movement. Measured on a live Mac: a poll with a
                       # sleep of 0.3 to 5 s takes 0.02 to 0.2 %, a loop of the shortest processes that do work 1.8 %
LOCAL = ("Bash", "PowerShell", "Read", "Edit", "MultiEdit", "Write", "NotebookEdit", "Glob", "Grep")
OVER = ("turn.result", "turn.stopped", "session.exited", "session.started", "session.renamed")

STEP_WHY = T("core.watch.step", "Step {tool}{command} has been running for {dur}; for the last {quiet} its processes "
             "have hardly used the processor{said}.")
STEP_COMMAND = T("core.watch.step_command", " \"{command}\"")
STEP_NO_OUT = T("core.watch.step_no_out", " and its output has not grown")
STEP_ADVICE = T("core.watch.step_advice", "Find out what it waits for. A wait or a poll on purpose: do nothing. It "
                "hangs: the turn will not go on by itself, interrupt it. The watchdog has stopped nothing.")
TASK_WHY = T("core.watch.bg_still", "; for the last {quiet} it has printed nothing and its processes have hardly used the "
             "processor")
TASK_AT = T("core.watch.bg_at", "; it stands at \"{command}\"")
TASK_ADVICE = T("core.watch.bg_still_advice", "Find out what it waits for. A lock or a queue: see who holds it and "
                "whether that one moves. A wait or a watch on purpose: do nothing. It hangs: tell the session to stop it. "
                "The watchdog has stopped nothing.")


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


def measure(x, cpu, now, awake):
    """Take in one look at the processes of x (a step, a background command) -> since when nothing in it moves.

    x["marks"]: (when, processor seconds used by then), from the earliest one after which x used less than SHARE."""
    if now - x.get("seen", 0) > BLIND:   # the first look, or the first after a gap: what went on before is unknown
        x.update(cpu=cpu, used=0.0, marks=[(now, 0.0)])
    x["seen"] = now
    x["used"] += sum(max(0.0, s - x["cpu"].get(p, 0.0)) for p, s in cpu.items())
    x["cpu"] = cpu
    x["marks"].append((now, x["used"]))
    while len(x["marks"]) > 1:
        when, used = x["marks"][0]
        since = max(when, x["moved"])
        if x["used"] - used < SHARE * awake(since):
            return since
        x["marks"].pop(0)
    return now


class Steps:
    def __init__(self, output, cpu=None):
        self.output = output                 # watch.guess_output: (session, id or "*") -> an output file
        self.cpu = cpu or (lambda pid, since: steptimes.of(pid, since))
        self.open = {}                       # session -> {step id: what is known of it}
        self.said = {}                       # session -> when it was last alerted about
        self.tasks = Tasks(output)

    def feed(self, e, known="accepted"):
        """One journal line; known: the core's verdict on it."""
        name, data, kind = e.get("entity"), e.get("data") or {}, e["type"]
        if known == "rejected":
            return
        self.tasks.feed(e)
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
        self.tasks.judge(w, now, awake)

    def hangs(self, sess, step, now, awake):
        """Looked at just now, and nothing moved for STEP_QUIET of the time it has been watched."""
        if step.get("told") or now < step["next"]:
            return False
        step["next"] = now + LOOK
        cpu = self.cpu(sess["pid"], step["since"]) if sess.get("pid") else None
        if cpu is None:
            return False
        step["out"] = self.printed(sess, step)
        step["moved"] = max(step["moved"], step["out"] or 0)
        still = step["still"] = measure(step, cpu, now, awake)
        if now < still + STEP_QUIET < step["next"]:   # the deciding look is not put off by a whole LOOK
            step["next"] = still + STEP_QUIET
        return awake(still) >= STEP_QUIET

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
            dur=dur(awake(step["since"])), quiet=dur(awake(step["still"])),
            said=STEP_NO_OUT if step["out"] else "")


class Tasks:
    """Background commands of all sessions: one look a minute at all of them together."""

    def __init__(self, output):
        self.output = output                 # watch.guess_output
        self.cpu, self.listens, self.stands_at = steptimes.tasks, steptimes.listens, steptimes.stands_at
        self.next = 0
        self.known = {}                      # (session, id) -> what is known of the command
        self.told = {}                       # (session, id) -> when the hub was told, before this process started too
        self.left = set()                    # (session, id) of those left to the rule of 3 hours

    def feed(self, e):
        data = e.get("data") or {}
        if e["type"] == "watch.alert" and data.get("task"):
            self.told[(e.get("entity"), data["task"])] = e["ts"]

    def judge(self, w, now, awake):
        """Tell the hub about a command that stands, once per command."""
        for (name, id), ts in self.told.items():
            w.told.setdefault(("bg", name, id), ts)   # the rule of 3 hours does not repeat it
        if now < self.next:
            return
        self.next = now + LOOK
        asks = self.running(w)
        self.known = {key: self.known.get(key) or {"moved": ask[1]} for key, ask in asks.items()}
        for key, cpu in (self.cpu(asks) if asks else {}).items():
            if cpu is None:
                continue
            x, (_, since, output) = self.known[key], asks[key]
            if "marks" not in x and now - since <= BLIND:   # seen from its start on: all its processes used is known
                x.update(seen=now, cpu={}, used=0.0, marks=[(since, 0.0)])
            x["moved"] = max(x["moved"], modified(output))
            still = measure(x, cpu, now, awake)
            if awake(still) >= TASK_QUIET and self.may(w, key, now) and self.idle(key, cpu):
                self.tell(w, key, now, awake, still, cpu)

    def running(self, w):
        """{(session, id): (its process, when the command started, the output file)} of the commands to look at."""
        return {(name, b["id"]): (sess["pid"], b["since"], b.get("output") or self.output(sess, b["id"]))
                for name, sess in w.state["sessions"].items()
                if sess.get("pid") and sess.get("state") in ("idle", "busy", "dialog")
                for b in (sess.get("background") or {}).values()
                if b.get("kind") == "bash" and b.get("since") and ("bg", name, b["id"]) not in w.told
                and (name, b["id"]) not in self.left}

    def may(self, w, key, now):
        """Within the pause the core would drop the alert: said later, if the command still stands. And the session's
        newest line may be the end of the command (core/hold.py)."""
        name = key[0]
        last = max([(w.state.get("watch") or {}).get(f"{name}:background", 0), w.told.get(("owner", name), 0),
                    *(ts for (who, _), ts in self.told.items() if who == name)])
        return now - last > reducer.WATCH_COOLDOWN and (w.hold.event or {}).get("entity") != name

    def idle(self, key, cpu):
        """Not a server; asked once: what listens, or could not be asked, is left to the rule of 3 hours."""
        if self.listens(set(cpu)) is not False:
            self.left.add(key)
        return key not in self.left

    def tell(self, w, key, now, awake, still, cpu):
        from modules.watch import watch   # it imports this module
        name, id = key
        self.told[key] = w.told[("bg", name, id)] = now
        task = w.state["sessions"][name]["background"][id]
        at = " ".join(self.stands_at(set(cpu)).split())
        said = TASK_WHY.format(quiet=dur(awake(still)))
        if at:
            said = coretext.join(said, TASK_AT.format(command=redact.mask_head(at, 200)))
        w.emit(name, now, {"kind": "background", "task": id, "advice": TASK_ADVICE, "reason": watch.BG_WHY.format(
            dur=dur(awake(task["since"])), what=watch.BG_COMMAND_WORD, title=task.get("title") or id, said=said)})


def modified(path):
    try:
        return os.path.getmtime(path) if path else 0
    except OSError:
        return 0
