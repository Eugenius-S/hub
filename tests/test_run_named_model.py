"""A session raises its executor at once on the model the owner named (owner 08.12: «why can't you raise it right
away… add to the core raising it at once, without a switch»). `hub task run … --model M --effort E --for mN`: mN is
the owner's own message to this session whose words name the model (and the level, when one is typed); the executor's
first launch is already on that model and engine — no launch on the pair's engine, no switch and no note about one
after. Without --for an explicit pair stays the owner's (from his terminal) and the hub's; a message that is not his, not
to this session, or names another model — a refusal. The same --for lets the raiser (or the session itself) switch the
model and engine later: `hub session model <its executor> M --for mN`."""
import tests  # noqa: F401 — keep the machine's settings out
import os
import subprocess
import sys
import tempfile
import unittest

import platforms
from core import executors, journal, modelrule, reducer, spool

OWNER = {"channel": "web", "owner": True}
BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "hub")


def by(name):
    return {"channel": "session", "owner": False, "sender": name}


class Fold(unittest.TestCase):
    """The fold: a hub with Claude and Codex, the mini-hub maps raising executors."""

    def setUp(self):
        self.st, self.seq, self.actions = reducer.empty(), 0, []
        self.ev("codex.host", None, on=True, channel="core", owner=False)
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], channel="core", owner=False)
        self.ev("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        self.ev("session.requested", "maps", cwd="/m", session_id="s-m", role="agent", about="Maps", **OWNER)
        self.ev("session.requested", "geo", cwd="/g", session_id="s-g", role="agent", about="Geo", **OWNER)
        for n in ("hub", "maps", "geo"):
            self.ev("session.started", n)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type,
                                                      "entity": entity, "data": data})
        self.actions += acts
        return why

    def said(self, to, text, **who):
        """A message to session `to` (the owner's by default): its id."""
        self.assertIsNone(self.ev("message.received", None, to=to, text=text, **(who or OWNER)))
        return f"m{self.seq}"

    def run_task(self, name="maps-audit", sender="maps", **pin):
        return self.ev("task.run_requested", name, task="check the phone link for holes", work="risky",
                       **by(sender), **pin)

    def raise_it(self, name="maps-audit", raiser="maps"):
        run = self.st["runs"][name]
        for type, entity, data in executors.events_for(self.st, name, run, cwd=f"/m/.claude/worktrees/{name}",
                                                       worktree=None):
            self.assertIsNone(self.ev(type, entity, **data), (type, data))
        return self.st["sessions"][name]

    def spawns(self, name="maps-audit"):
        return [a for a in self.actions if a["do"] == "spawn" and a.get("session") == name]

    def test_the_owners_named_model_raises_it_there_at_once(self):
        mid = self.said("maps", "raise a session on astra xhigh to check the phone link for holes")
        self.assertIsNone(self.run_task(model="codex/gpt-9-astra", effort="xhigh", typed=["model", "effort"],
                                        **{"for": mid}))
        x = self.raise_it()
        self.assertEqual((x["engine"], x["model"], x["effort"]), ("codex", "codex/gpt-9-astra", "xhigh"))
        (spawn,) = self.spawns()
        self.assertEqual((spawn["engine"], spawn["model"], spawn["effort"]), ("codex", "codex/gpt-9-astra", "xhigh"))
        # nothing switched after the start: no second launch and no note about another engine
        self.assertFalse([m for m in self.st["messages"].values() if m["session"] == "maps-audit"
                          and "engine" in m["text"].lower() and "switch" in m["text"].lower()])

    def test_the_level_not_named_comes_from_the_pair(self):
        mid = self.said("maps", "do this on opus please")
        self.assertIsNone(self.run_task(model="opus", effort="high", typed=["model"], **{"for": mid}))
        self.assertEqual(self.raise_it()["engine"], "claude")

    def test_without_for_an_explicit_pair_is_refused(self):
        why = self.run_task(model="codex/gpt-9-astra", effort="xhigh", typed=["model", "effort"])
        self.assertIn("--for mN", why or "")
        self.assertNotIn("maps-audit", self.st.get("runs") or {})
        # the pair of the kind (no typed mark) is not his to name: as before
        self.assertIsNone(self.run_task(model="opus", effort="high"))

    def test_words_that_do_not_name_it_are_refused(self):
        mid = self.said("maps", "raise a session on sol to check the phone link")
        why = self.run_task(model="codex/gpt-9-astra", typed=["model"], **{"for": mid})
        self.assertIn("codex/gpt-9-astra", why or "")
        mid = self.said("maps", "raise a session on astra to check the phone link")
        why = self.run_task(model="codex/gpt-9-astra", effort="xhigh", typed=["model", "effort"], **{"for": mid})
        self.assertIn("xhigh", why or "")   # the level he did not name
        self.assertNotIn("maps-audit", self.st.get("runs") or {})

    def test_a_message_not_his_or_to_someone_else_is_refused(self):
        theirs = self.said("maps", "raise it on astra", **by("geo"))
        self.assertIsNotNone(self.run_task(model="codex/gpt-9-astra", typed=["model"], **{"for": theirs}))
        elsewhere = self.said("geo", "raise it on astra")
        self.assertIsNotNone(self.run_task(model="codex/gpt-9-astra", typed=["model"], **{"for": elsewhere}))
        self.assertNotIn("maps-audit", self.st.get("runs") or {})

    def test_the_hub_needs_no_word(self):
        self.assertIsNone(self.run_task(sender="hub", model="codex/gpt-9-astra", effort="xhigh",
                                        typed=["model", "effort"]))

    def test_the_raiser_switches_its_executor_on_the_owners_named_word(self):
        self.assertIsNone(self.run_task(model="opus", effort="high"))
        self.raise_it()
        refused = self.ev("session.model_set", "maps-audit", model="codex/gpt-9-astra", level="xhigh", **by("maps"))
        self.assertIn("--for mN", refused or "")
        mid = self.said("maps", "move it to astra xhigh")
        self.assertIsNone(self.ev("session.model_set", "maps-audit", model="codex/gpt-9-astra", level="xhigh",
                                  **by("maps"), **{"for": mid}))
        x = self.st["sessions"]["maps-audit"]
        self.assertEqual((x["engine"], x["model"], x["effort"]), ("codex", "codex/gpt-9-astra", "xhigh"))
        # not someone else's executor, and not on words that name another model
        self.assertIsNotNone(self.ev("session.model_set", "maps-audit", model="opus", **by("geo"),
                                     **{"for": self.said("geo", "opus")}))
        self.assertIsNotNone(self.ev("session.model_set", "maps-audit", model="opus", **by("maps"), **{"for": mid}))
        # back to the settings' model: his message, not the word default
        self.assertIsNone(self.ev("session.model_set", "maps-audit", model="default", **by("maps"),
                                  **{"for": self.said("maps", "put it back as it was")}))
        # a session that is gone: refused as before, --for or not
        self.st["sessions"]["maps-audit"]["state"] = "removed"
        self.assertIsNotNone(self.ev("session.model_set", "maps-audit", model="codex/gpt-9-astra", **by("maps"),
                                     **{"for": mid}))

    def test_the_session_itself_changes_its_engine_on_the_owners_named_word(self):
        refused = self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **by("maps"))
        self.assertIn("--for mN", refused or "")
        mid = self.said("maps", "switch yourself to astra")
        self.assertIsNone(self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **by("maps"),
                                  **{"for": mid}))
        self.assertEqual(self.st["sessions"]["maps"]["engine"], "codex")
        # a model of its own engine it sets itself: a --for that names nothing does not turn that into a refusal
        self.assertIsNone(self.ev("session.model_set", "maps", model="codex/gpt-9-sol", **by("maps"),
                                  **{"for": self.said("maps", "go ahead")}))


class Named(unittest.TestCase):
    """What counts as the owner naming a model and a level: a distinct word of the id, not its engine's generic name."""

    def test_names(self):
        n = modelrule.unnamed
        self.assertEqual(n("on astra xhigh", "codex/gpt-9-astra", "xhigh"), [])
        self.assertEqual(n("Astra, XHigh!", "codex/gpt-9-astra", "xhigh"), [])
        self.assertEqual(n("on opus max", "claude-opus-5-5", "max"), [])
        self.assertEqual(n("on gpt", "codex/gpt-9-astra"), ["model"])       # generic: names no model
        self.assertEqual(n("on codex", "codex/gpt-9-astra"), ["model"])
        self.assertEqual(n("high", None, "xhigh"), ["effort"])              # high is not xhigh
        self.assertEqual(n("xhigh", None, "high"), ["effort"])
        self.assertEqual(n("on gpt-9 please", "codex/gpt-9"), [])           # only generic words: the id as written
        self.assertEqual(n("on gpt-9.5 please", "codex/gpt-9"), ["model"])
        # a level word in an id is no name of it; a word that only starts like the name is not it; another version
        self.assertEqual(n("raise it on opus max", "codex/gpt-9.1-codex-max", "max"), ["model", "effort"])
        self.assertEqual(n("take a minute and raise it on astra", "codex/gpt-9-mini"), ["model"])
        self.assertEqual(n("on opus 4.1", "claude-opus-5-5"), ["model"])
        self.assertEqual(n("on opus 5", "claude-opus-5-5"), [])
        self.assertEqual(n("on gpt-9 astra", "codex/gpt-9-astra"), [])
        # an everyday level word counts next to the model or after a word about the level, not anywhere
        self.assertEqual(n("this is high priority, opus please", "opus", "high"), ["effort"])
        self.assertEqual(n("raise it on opus, high-effort", "opus", "high"), [])
        self.assertEqual(n("use the effort high for it", None, "high"), [])
        self.assertEqual(n("maxwell's notes, on opus", "opus", "max"), ["effort"])
        self.assertEqual(n("astra, and use xhigh", "codex/gpt-9-astra", "xhigh"), [])
        self.assertEqual(n("launch 2 opus executors", "claude-opus-5-5"), [])       # a count is no version
        self.assertEqual(n("raise it on gpt-9 high", "codex/gpt-9", "high"), [])
        self.assertEqual(n("keep it solo, raise on astra", "codex/gpt-9-sol"), ["model"])
        self.assertEqual(n("use high effort for it", None, "high"), [])
        # the owner's language: a model's name in its letters, declined (built from code points: no such letters in code)
        cyr = lambda *cp: "".join(map(chr, cp))   # noqa: E731
        self.assertEqual(n(cyr(0x43e, 0x43f, 0x443, 0x441, 0x435), "opus"), [])                      # opuse
        self.assertEqual(n(cyr(0x430, 0x441, 0x442, 0x440, 0x435), "codex/gpt-9-astra"), [])         # astre
        self.assertEqual(n("opus " + cyr(0x43c, 0x430, 0x43a, 0x441), "opus", "max"), [])          # maks


class Cli(unittest.TestCase):
    """bin/hub: what the command puts — the typed flags marked, --for passed; the help names --for mN."""

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="run-named-")
        self.addCleanup(platforms.current.rmtree, self.state)
        j = journal.Journal(os.path.join(self.state, "journal.jsonl"))
        for n in ("maps", "maps-audit"):
            j.append("session.requested", n, {"cwd": "/w", "session_id": f"s-{n}", "channel": "cli", "owner": True})

    def hub(self, *args, me="maps"):
        env = {**os.environ, "HUB_STATE_DIR": self.state, "HUB_CLI_WAIT": "0", "HUB_SESSION": me}
        r = subprocess.run([sys.executable, BIN, *args], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        taken = spool.take(os.path.join(self.state, "spool"))
        for path, _ in taken:   # as hubd: a taken fact leaves the spool
            os.remove(path)
        return r, [ev for _, ev in taken]

    def test_typed_flags_are_marked(self):
        _, (ev,) = self.hub("task", "run", "maps-x", "audit", "--repo", self.state, "--work", "risky", "--model",
                            "opus", "--effort", "max", "--for", "m7")
        self.assertEqual((ev["data"]["model"], ev["data"]["effort"], ev["data"]["for"], sorted(ev["data"]["typed"])),
                         ("opus", "max", "m7", ["effort", "model"]))
        _, (ev,) = self.hub("task", "run", "maps-y", "audit", "--repo", self.state, "--work", "risky")
        self.assertNotIn("typed", ev["data"])   # the kind's pair is not typed

    def test_session_model_passes_for(self):
        _, (ev,) = self.hub("session", "model", "maps-audit", "opus", "--effort", "high", "--for", "m7")
        self.assertEqual((ev["entity"], ev["data"]["model"], ev["data"]["level"], ev["data"]["for"]),
                         ("maps-audit", "opus", "high", "m7"))

    def test_the_help_names_for(self):
        r, _ = self.hub("task", "run", "--help")
        self.assertIn("--for mN", r.stdout)
        self.assertNotIn("owner from the terminal", r.stdout)


if __name__ == "__main__":
    unittest.main()
