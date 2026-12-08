"""An engine switch of a live session (spec of two engines §4.3, slice 7): the owner or the hub picks a model of the
other engine — the session goes on in its own conversation on that engine. The switch is marked at once (the timeline's
row); the core's note is made when a process of the new engine comes up (host.done spawn names its engine) and goes
first in the queue: which conversation this is, what it is about, its open task, its last results on the other engine
(the turn still running on it included), the whole record. A sleeping session is not woken by a switch; the session
itself does not change its engine."""
import tests  # noqa: F401 — do not see the machine's settings (~/.config/hub-core), see tests/__init__.py
import unittest

from core import reducer, views

OWN = {"channel": "cli", "owner": True}
CORE = {"channel": "core", "owner": False}


class Switch(unittest.TestCase):
    def setUp(self):
        self.st, self.seq, self.acts = reducer.empty(), 0, []
        self.ev("session.requested", "hub", cwd="/home/x/hub", session_id="s-h", kind="hub", **OWN)
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        self.ev("codex.host", None, on=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", about="tiles for the map", **OWN)
        self.up("claude")
        self.assertNotIn("engines_seen", self.sess())   # no turn yet: no conversation on any engine

    def ev(self, type, entity=None, **data):
        self.seq += 1
        e = {"seq": self.seq, "ts": 100 + self.seq, "type": type, "entity": entity, "data": data}
        self.st, self.acts, why = reducer.reduce(self.st, e)
        self.last = e
        return why

    def sess(self):
        return self.st["sessions"]["maps"]

    def up(self, engine, name="maps"):
        """The daemon raised a process of the engine (host.done spawn names it), and it came up."""
        self.ev("host.done", name, do="spawn", result="spawned", engine=engine)
        self.ev("session.started", name)

    def send(self, text="go on"):
        self.ev("message.received", None, to="maps", text=text, channel="web", owner=True)
        return max((m for m in self.st["messages"].values() if m["session"] == "maps" and m.get("from_owner")),
                   key=lambda m: m["created"])["id"]

    def turn(self, text, started=True):
        mid = self.send()
        if started:
            self.ev("turn.started", "maps", marker=mid)
        self.ev("turn.result", "maps", text=text)
        self.ev("turn.stopped", "maps")

    def note(self):
        return self.st["messages"].get(self.sess().get("engine_note") or "")

    def test_to_codex_and_back(self):
        self.turn("cached the tiles of zoom 3")
        self.turn("fixed the seam at 180 degrees")
        self.assertIsNone(self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN))
        rows = views._items(self.st, self.last)
        self.assertEqual([(n, r["code"]) for n, r in rows], [("maps", "engine")])
        self.assertIn("Codex", rows[0][1]["text"])
        self.assertIsNone(self.note())   # made when a Codex process comes up
        self.up("codex")
        note = self.note()
        self.assertEqual((note["state"], note["session"]), ("typing", "maps"))   # the first thing typed to it
        for part in ("Claude Code -> Codex", "a new conversation on Codex", "tiles for the map",
                     "cached the tiles of zoom 3", "fixed the seam", "hub show maps"):
            self.assertIn(part, note["text"])
        self.assertNotIn("engine_log", self.sess())
        self.ev("turn.started", "maps", marker=note["id"])   # its turn on the note: not one of its results
        self.ev("turn.result", "maps", text="noted, going on")
        self.ev("turn.stopped", "maps")
        self.turn("the cache is on the disk now")
        self.assertEqual(self.sess()["engines_seen"], ["claude", "codex"])
        self.assertEqual([r["text"] for r in self.sess()["engine_log"]], ["the cache is on the disk now"])
        self.ev("session.model_set", "maps", model="default", **OWN)
        self.up("claude")
        back = self.note()
        self.assertIn("your earlier conversation on Claude Code", back["text"])
        self.assertIn("the cache is on the disk now", back["text"])
        self.assertNotIn("zoom 3", back["text"])

    def test_the_note_goes_first_and_a_running_turn_gets_into_it(self):
        mid = self.send("long job")
        self.ev("turn.started", "maps", marker=mid)   # busy on Claude Code
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        waiting = self.send("and then this")   # waits for the turn's end
        self.ev("turn.result", "maps", text="migrated the store, tests green")
        self.ev("turn.stopped", "maps")
        self.up("codex")
        note = self.note()
        self.assertIn("migrated the store", note["text"])
        queued = sorted((m for m in self.st["messages"].values() if m["session"] == "maps" and m["state"] in
                         ("queued", "typing")), key=reducer.queue_key)
        self.assertEqual([m["id"] for m in queued][:2], [note["id"], waiting])

    def test_a_sleeping_session_is_not_woken_by_a_switch(self):
        self.ev("session.ended", "maps", reason="logout")   # closed by a human: asleep
        self.assertIn(self.sess()["state"], ("parked", "asleep"))
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        self.assertIn(self.sess()["state"], ("parked", "asleep"))
        self.assertFalse([a for a in self.acts if a.get("do") == "spawn"])
        self.assertIsNone(self.note())

    def test_back_before_a_process_came_up_tells_nothing(self):
        self.turn("cached the tiles")
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        self.ev("session.model_set", "maps", model="sonnet", **OWN)
        self.assertNotIn("engine_switch", self.sess())
        self.assertEqual(len(self.sess()["engine_log"]), 1)   # its log stays for a real switch later
        self.assertEqual([r["text"] for _, r in views._items(self.st, self.last)], ["goes on on Claude Code — its own "
                                                                                    "conversation there"])
        self.up("claude")
        self.assertIsNone(self.note())

    def test_a_new_conversation_forgets_the_other_engines(self):
        self.turn("cached the tiles")
        self.ev("session.started", "maps", session_id="s-new")   # /clear
        self.assertEqual(self.sess()["engines_seen"], [])
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        self.up("codex")
        self.ev("session.model_set", "maps", model="default", **OWN)
        self.up("claude")
        self.assertIn("a new conversation on Claude Code", self.note()["text"])

    def test_an_engine_a_process_only_came_up_on_is_not_a_conversation(self):
        # up on Claude Code with no turn, moved to Codex and worked there, back: Claude Code starts afresh
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        self.up("codex")
        self.turn("cached the tiles", started=False)
        self.ev("session.model_set", "maps", model="default", **OWN)
        self.up("claude")
        self.assertIn("a new conversation on Claude Code", self.note()["text"])

    def test_a_session_moved_before_its_first_turn_gets_no_note(self):
        # the hub raised an agent and gave it a Codex model a moment later: up on Claude Code with no turn there. The
        # note's "go on with what you were doing" sent the new session reading an empty record for minutes
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", channel="session", owner=False, sender="hub")
        self.assertEqual(self.sess()["engine_switch"], {"from": "claude", "to": "codex"})
        task = self.send("tile the north")
        self.up("codex")
        self.assertIsNone(self.note())
        self.assertNotIn("engine_switch", self.sess())
        typed = [m["id"] for m in self.st["messages"].values() if m["session"] == "maps" and m["state"] == "typing"]
        self.assertEqual(typed, [task])   # the first thing it reads is its task
        self.turn("tiled the north")   # it works there, and a later move tells of it as before
        self.ev("session.model_set", "maps", model="default", **OWN)
        self.up("claude")
        self.assertIn("tiled the north", self.note()["text"])

    def test_a_task_typed_before_the_move_is_not_lost(self):
        # the other order: the hub raised it with its task (typed to Claude Code), then gave it a Codex model. The
        # relaunch waits for that turn to start; the turn is a conversation there, so Codex gets the note with it. A
        # guard (green before the change too): the no-turn check must not take this order for a session with no work
        task = self.send("tile the north")
        self.assertEqual(self.st["messages"][task]["state"], "typing")
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", channel="session", owner=False, sender="hub")
        self.assertNotIn("release", [a.get("do") for a in self.acts])   # the typed line holds the relaunch
        self.ev("turn.started", "maps", marker=task)
        self.ev("turn.result", "maps", text="started on the north tiles")
        self.ev("turn.stopped", "maps")
        self.up("codex")
        note = self.note()
        self.assertIsNotNone(note)
        self.assertIn("started on the north tiles", note["text"])

    def test_a_revived_session_keeps_its_conversations(self):
        self.turn("cached the tiles")
        self.ev("session.ended", "maps", reason="logout")
        self.ev("session.remove_requested", "maps", **OWN)
        self.assertEqual(self.sess()["state"], "removed")
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", revive=True, **OWN)
        self.assertEqual(self.sess()["engines_seen"], ["claude"])

    def test_a_typed_model_command_moves_it_too(self):
        self.ev("message.received", None, to="maps", text="/model codex/gpt-9-astra", channel="web", owner=True)
        self.assertEqual(self.sess()["engine"], "codex")
        rows = views._items(self.st, self.last)
        self.assertEqual([(n, r.get("code")) for n, r in rows][-1:], [("maps", "engine")])   # the row, as the menu's
        self.assertEqual(self.sess()["engine_switch"], {"from": "claude", "to": "codex"})
        # and a process on Codex, as the menu: the running Claude Code would stay where it was
        self.assertEqual([a.get("do") for a in self.acts if a.get("do") in ("release", "spawn")], ["release", "spawn"])
        self.assertEqual(self.sess()["state"], "starting")

    def test_a_model_of_its_own_engine_changes_nothing_of_this(self):
        self.ev("session.model_set", "maps", model="opus", **OWN)
        self.assertNotIn("engine_switch", self.sess())
        self.assertEqual(views._items(self.st, self.last), [])

    def test_the_session_itself_does_not_change_its_engine(self):
        me = {"channel": "session", "owner": False, "sender": "maps"}
        why = self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **me)
        self.assertIn("changed by the owner and the hub", str(why))
        self.assertEqual(self.sess()["engine"], "claude")
        self.assertIsNone(self.ev("session.model_set", "maps", model="opus", **me))   # its own engine's model: as before

    def test_a_system_session_moved_by_a_new_main_engine_gets_the_note(self):
        self.up("claude", "hub")
        self.ev("turn.started", "hub", marker="x")   # it has worked on Claude Code: there is something to go on with
        self.ev("turn.result", "hub", text="sorted the morning cards")
        self.ev("turn.stopped", "hub")
        self.ev("engines.set", None, main="codex", allowed=["codex", "claude"], **CORE)
        hub = self.st["sessions"]["hub"]
        self.assertEqual(hub["engine"], "codex")
        self.assertEqual([n for n, _ in views._items(self.st, self.last)], ["hub"])
        self.up("codex", "hub")
        note = self.st["messages"][self.st["sessions"]["hub"]["engine_note"]]
        self.assertIn("Claude Code -> Codex", note["text"])


class OneEngine(unittest.TestCase):
    def test_a_hub_with_one_engine_keeps_nothing(self):
        st, seq = reducer.empty(), 0
        for type, entity, data in (("session.requested", "maps", {"cwd": "/home/x/maps", "session_id": "s", **OWN}),
                                   ("host.done", "maps", {"do": "spawn", "result": "spawned", "engine": "claude"}),
                                   ("session.started", "maps", {}),
                                   ("turn.result", "maps", {"text": "done"})):
            seq += 1
            st, _, why = reducer.reduce(st, {"seq": seq, "ts": seq, "type": type, "entity": entity, "data": data})
            self.assertIsNone(why)
        self.assertFalse({"engine_log", "engines_seen"} & set(st["sessions"]["maps"]))


if __name__ == "__main__":
    unittest.main()
