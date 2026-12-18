"""The owner's requirements of a piece of work (hub.json owner_reqs, core/reqs.py). Shapes as in the journal of 14–18.12
(texts neutral): the owner's words reach a direction directly or through the hub — with `--for mN`, or retold by the hub in
its own task or message without it — the direction sets tasks to a specialist, the specialist to an executor; a
requirement they gave in the morning was missing from the brief of the task set after a compaction and from the result
handed in. The core keeps the list itself, one per chain (the owner's message the work began with)."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from core import reducer, reqs

OWNER = {"channel": "web", "owner": True}
HUB = {"channel": "session", "owner": False, "sender": "hub"}


def by(name):
    return {"channel": "session", "owner": False, "sender": name}


class OwnerReqs(unittest.TestCase):
    ON = True

    def setUp(self):
        self.st, self.seq, self.actions = reducer.empty(), 0, []
        if self.ON:
            self.ev("owner.settings", None, timezone="UTC", owner_reqs=True)
        for n, kind in (("hub", "hub"), ("lead", "work"), ("spec", "work"), ("other", "work")):
            self.ev("session.requested", n, cwd="/w", session_id=f"s-{n}", kind=kind, **OWNER)
            self.ev("session.started", n)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type,
                                                      "entity": entity, "data": data})
        self.actions += acts
        return why

    def say(self, text, to="lead"):
        self.assertIsNone(self.ev("message.received", None, to=to, text=text, **OWNER))
        return f"m{self.seq}"

    def turn(self, name, marker=None, also=None):
        self.ev("turn.started", name, **({"marker": marker} if marker else {}), **({"also": also} if also else {}),
                prompt_head="x")

    def done(self, name, text="done, handing in"):
        self.ev("turn.result", name, text=text)

    def relay(self, text, to="lead"):
        """The owner writes to the hub, the hub passes their words on (--for)."""
        mid = self.say(text, to="hub")
        self.assertIsNone(self.ev("message.received", None, to=to, text="the owner says", **{"for": mid}, **HUB))
        return mid

    def ids(self, key):
        return [it["id"] for it in reqs.items(self.st, key)]

    def typed(self, name):
        return [a["text"] for a in self.actions if a.get("do") == "type" and a.get("session") == name]

    def task(self, name="spec", sender="lead", text="cut the clip", **extra):
        self.assertIsNone(self.ev("delegation.created", None, session=name, context=text, **by(sender), **extra))
        return f"d{self.seq}"

    def brief(self, did):
        return self.st["messages"][self.st["delegations"][did]["message"]]["text"]

    def test_words_to_a_session_and_through_the_hub_become_items_verbatim(self):
        a = self.say("keep the fonts editable, no outlines")
        self.turn("lead", a)
        did = self.task()   # the chain of a
        self.turn("spec", self.st["delegations"][did]["message"])
        b = self.relay("render on the α server, not the cloud one", to="spec")
        self.assertEqual(self.ids(a), [a, b])
        self.assertEqual(reqs.items(self.st, a)[1]["text"], "render on the α server, not the cloud one")
        self.assertEqual(reqs.items(self.st, a)[1]["ts"], 1000 + int(b[1:]))

    def test_an_acknowledgement_is_no_item_but_is_counted(self):
        a = self.say("subtitles in every clip")
        self.turn("lead", a)
        self.task()
        for text in ("ok", "yes, go", "👍"):
            self.say(text, to="spec")
        n = self.say("1, 2 and 3", to="spec")   # digits: a choice, not a bare yes
        self.assertEqual(self.ids(a), [a, n])
        self.assertEqual(self.st["reqs"]["acks"][a]["n"], 3)

    def test_the_hub_is_never_shown_the_list(self):
        h = self.say("what is going on today?", to="hub")
        self.turn("hub", h)
        self.say("and the α report", to="hub")
        self.assertFalse(any(reqs.HEAD.split("(")[0] in t or reqs.NEW_HEAD.split("(")[0] in t
                             for t in self.typed("hub")))

    def test_a_task_of_the_chain_carries_the_list_in_its_brief(self):
        a = self.say("subtitles in every clip")
        self.turn("lead", a)
        did = self.task()
        text = self.brief(did)
        self.assertIn(reqs.HEAD.format(holder=a), text)
        self.assertIn(f"{a} ·", text)
        self.assertIn("subtitles in every clip", text)
        self.assertEqual(reqs.of_task(self.st, did), a)
        # down the chain: the specialist's task to another session carries the same list
        self.turn("spec", self.st["delegations"][did]["message"])
        self.assertIn("subtitles in every clip", self.brief(self.task(name="other", sender="spec", text="render it")))

    def test_the_hub_passing_work_on_without_for_carries_the_owners_words(self):
        """The hub retells the owner's words in its own task or message (no --for): those words (the turn's head and
        what was inserted into it) are items of the chain they go into, as with --for (18.12: four of five lost
        requirements were said to the hub)."""
        h1 = self.say("the video: no subtitles, music from the α pack", to="hub")
        self.turn("hub", h1)
        h2 = self.say("and keep it under 30 seconds", to="hub")
        self.turn("hub", also=[h2])   # inserted between its steps
        did = self.task(name="lead", sender="hub", text="make the video")
        text = self.brief(did)
        for words in ("no subtitles, music from the α pack", "keep it under 30 seconds"):
            self.assertIn(words, text)
        self.assertEqual(self.ids(reqs.of_task(self.st, did)), [h1, h2])
        # a message without --for in the same turn: the words come with it to its addressee
        self.actions = []
        self.assertIsNone(self.ev("message.received", None, to="spec", text="see the video brief", **HUB))
        (typed,) = self.typed("spec")
        self.assertIn("no subtitles, music from the α pack", typed)
        # the lead's own task down the chain carries them too
        self.turn("lead", self.st["delegations"][did]["message"])
        self.assertIn("keep it under 30 seconds", self.brief(self.task(name="other", sender="lead", text="cut it")))

    def test_a_hub_turn_not_on_the_owners_words_passes_none(self):
        self.assertIsNone(self.ev("message.received", None, to="hub", text="a question from the lead", **by("lead")))
        self.turn("hub", f"m{self.seq}")
        self.actions = []
        did = self.task(name="spec", sender="hub", text="answer the lead")
        self.assertNotIn(reqs.HEAD.split("(")[0], self.brief(did))
        self.assertIsNone(self.ev("message.received", None, to="other", text="fyi", **HUB))
        self.assertNotIn(reqs.HEAD.split("(")[0], self.typed("other")[-1])
        self.assertEqual(reqs._lists(self.st), {})

    def test_chains_of_one_session_do_not_mix(self):
        a = self.say("banner: blue background")
        self.turn("lead", a)
        d1 = self.task(text="banner")
        self.done("lead")
        b = self.say("logo: keep the old one")
        self.turn("lead", b)
        d2 = self.task(name="other", text="logo")
        self.assertIn("blue background", self.brief(d1))
        self.assertIn("keep the old one", self.brief(d2))
        self.assertNotIn("blue background", self.brief(d2))

    def test_a_task_with_the_owners_words_makes_them_the_chain(self):
        mid = self.say("make the banner", to="hub")
        self.turn("hub", mid)
        self.assertIsNone(self.ev("delegation.created", None, session="spec", **{"for": mid}, **HUB))
        did = f"d{self.seq}"
        self.assertEqual(self.ids(reqs.of_task(self.st, did)), [mid])
        self.turn("spec", self.st["delegations"][did]["message"])
        self.assertEqual(self.brief(did).count("make the banner"), 1)   # their words are the task, not repeated
        later = self.relay("the logo stays top left", to="spec")
        self.assertEqual(self.ids(mid), [mid, later])

    def chained(self):
        """The hub gives the lead the owner's task (--for h), the lead sets the specialist a task of that chain."""
        h = self.say("subtitles in every clip", to="hub")
        self.turn("hub", h)
        self.assertIsNone(self.ev("delegation.created", None, session="lead", **{"for": h}, **HUB))
        top = f"d{self.seq}"
        self.done("hub")
        self.turn("lead", self.st["delegations"][top]["message"])
        did = self.task()
        self.done("lead")
        self.turn("spec", self.st["delegations"][did]["message"])
        return h

    def test_a_word_added_later_reaches_the_busy_executor_between_steps_once(self):
        h = self.chained()
        self.actions = []
        c = self.say("and the hair as in clip 1")   # to the lead, whose open task is of chain h
        self.assertEqual(self.ids(h), [h, c])
        (text,) = self.typed("spec")
        self.assertIn(reqs.NEW_HEAD.format(holder=h), text)
        self.assertIn("the hair as in clip 1", text)
        self.assertNotIn("subtitles in every clip", text)   # only what it has not seen
        self.done("spec", "clips are ready, handing in")
        self.actions = []
        self.assertIsNone(self.ev("message.received", None, to="spec", text="one more thing", **by("lead")))
        self.assertFalse(any("the hair as in clip 1" in t for t in self.typed("spec")), "shown once")

    def test_an_idle_executor_gets_the_new_word_with_its_next_message(self):
        self.chained()
        self.done("spec", "started the render, waiting")
        self.actions = []
        self.say("and the hair as in clip 1")
        self.assertEqual(self.typed("spec"), [], "an idle one is not woken for it")
        self.assertIsNone(self.ev("message.received", None, to="spec", text="how is it going?", **by("lead")))
        (text,) = self.typed("spec")
        self.assertIn("the hair as in clip 1", text)
        self.assertNotIn("subtitles in every clip", text)

    def test_old_items_go_and_the_shown_list_is_capped(self):
        r = self.st.setdefault("reqs", {"lists": {}, "seen": {}, "acks": {}})
        r["lists"]["m1"] = [{"id": f"m{i}", "ts": 1000, "text": f"old {i}"} for i in range(1, 4)]
        reqs.record(self.st, "lead", "m99", "fresh word", 1001 + reqs.KEEP_DAYS * 86400, key="m1")
        self.assertEqual([it["text"] for it in reqs.items(self.st, "m1")], ["fresh word"])
        r["lists"]["m1"] = [{"id": f"m{i}", "ts": 1000, "text": f"req {i}"} for i in range(1, 21)]
        out = reqs.block(self.st, "m1")
        self.assertIn(reqs.EARLIER.format(n=20 - reqs.MAX_SHOWN, holder="m1"), out)
        self.assertNotIn("req 1»", out)
        self.assertIn("req 20", out)


class Surfaces(unittest.TestCase):
    """The list where a session reads it: the context after a compaction (both hosts: the SessionStart hook and
    `hub_hook.py --compacted` for Codex), `hub task show dN` and `hub task reqs`."""
    WORD = "keep the fonts editable, no outlines"

    def setUp(self):
        import os
        import tempfile
        import platforms
        from core import journal
        self.tmp = tempfile.mkdtemp(prefix="reqs-")
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        j = journal.Journal(os.path.join(self.state, "journal.jsonl"))
        j.append("owner.settings", None, {"timezone": "UTC", "owner_reqs": True})
        for n, kind in (("hub", "hub"), ("lead", "work"), ("lead-r", "work")):
            j.append("session.requested", n, {"cwd": "/w", "session_id": f"s-{n}", "kind": kind, **OWNER})
            j.append("session.started", n, {})
        ev = j.append("message.received", None, {"to": "lead", "text": self.WORD, **OWNER})
        self.mid = f"m{ev['seq']}"
        j.append("turn.started", "lead", {"marker": self.mid, "prompt_head": "x"})
        ev = j.append("delegation.created", None, {"session": "lead-r", "for_session": "lead", "context": "cut the clip",
                                                   **by("lead")})
        self.did = f"d{ev['seq']}"

    def run_(self, *args, me="lead-r"):
        import os
        import subprocess
        import sys
        env = {**{k: v for k, v in os.environ.items() if not k.startswith("HUB_")}, "HUB_STATE_DIR": self.state,
               "HUB_CLI_WAIT": "0", "HUB_SESSION": me, "PYTHONIOENCODING": "utf-8"}
        r = subprocess.run([sys.executable, *args], env=env, capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        return r.stdout.decode("utf-8")

    def test_after_a_compaction_on_both_hosts(self):
        from hooks import hub_hook
        text = hub_hook.compacted_context("lead-r", self.state)
        self.assertTrue(text.startswith(reqs.HEAD.format(holder=self.mid)), text)
        self.assertIn(self.WORD, text)
        self.assertIn("cut the clip", text)                               # the task record still follows
        self.assertIn(self.WORD, self.run_(hub_hook.__file__, "--compacted"))
        self.assertIsNone(hub_hook.compacted_context("hub", self.state))

    def test_task_show_and_task_reqs(self):
        import os
        hub = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "hub")
        self.assertIn(self.WORD, self.run_(hub, "task", "show", self.did))
        self.assertIn(self.WORD, self.run_(hub, "task", "reqs"))
        self.assertIn(self.WORD, self.run_(hub, "task", "reqs", self.mid, me="hub"))
        self.assertIn(self.WORD, self.run_(hub, "task", "reqs", "lead", me="hub"))
        self.assertIn("owner_reqs: on", self.run_(hub, "task", "reqs", "hub", me="hub"))


class Off(OwnerReqs):
    ON = False

    def test_words_to_a_session_and_through_the_hub_become_items_verbatim(self):
        a = self.say("keep the fonts editable")
        self.turn("lead", a)
        self.relay("render on the α server")
        h = self.say("no subtitles", to="hub")
        self.turn("hub", h)
        did = self.task(name="spec", sender="hub")
        self.assertNotIn("reqs", self.st)
        self.assertNotIn(reqs.HEAD.split("(")[0], self.brief(did))

    for _n in [n for n in dir(OwnerReqs) if n.startswith("test_") and n != "test_words_to_a_session_and_through_the_hub_become_items_verbatim"]:
        locals()[_n] = None
    del _n


if __name__ == "__main__":
    unittest.main()
