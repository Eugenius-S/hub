"""The journal must not slow the core down as it grows (hub 01.10: 211 MB, hub status 5.3 s, hub show over 2 minutes;
190 MB of that was full state snapshots inside the journal). The old journal goes to the archive whole, as is (owner
decision 2026-10-01: keep the old journal, evals need it); the new one starts with a snapshot and a tail of recent
events so the page timeline does not go empty. The snapshot for commands is a separate file with a position in the
journal: a command reads only the tail."""
import tests  # noqa: F401 — ignore the machine's settings
import filecmp
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

import platforms
from core import journal, reducer, views
from core.tail import Tail
from tests.test_snapshot import NullHost
from core.daemon import Hub

OWNER = {"channel": "web", "owner": True}
# the "rotate-start" fields feed routes add (core/routes.HEAD; spelled out, so the file loads on a core without them)
ROUTES_HEAD = ("starts", "rows", "lo", "full", "alone", "renames", "lang", "parse")


class Rotate(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="rotate-")
        self.path = os.path.join(self.dir, "journal.jsonl")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def hub(self):
        return Hub(self.dir, NullHost(), registry_dir=self.dir)

    def fill(self, hub, n):
        hub.record("session.requested", "a", {"session_id": "s-a", "cwd": "/w", **OWNER})
        hub.record("session.started", "a", {})
        for i in range(n):
            hub.record("message.received", None, {"to": "a", "text": f"task {i}", **OWNER})
            hub.record("turn.started", "a", {"marker": f"m{hub.state['seq']}"})
            hub.record("turn.result", "a", {"text": f"result {i}"})
            hub.record("turn.stopped", "a", {})

    def test_old_journal_goes_to_the_archive_whole_and_the_new_one_is_small(self):
        hub = self.hub()
        self.fill(hub, 60)
        hub.snapshot("stop")
        before = reducer.replay(journal.read(self.path))
        shutil.copy(self.path, self.path + ".orig")
        archived = journal.rotate(self.dir, before, keep=40, per_session=0)
        self.assertTrue(filecmp.cmp(archived, self.path + ".orig", shallow=False))    # archive is byte for byte
        self.assertEqual(os.path.dirname(archived), os.path.join(self.dir, journal.ARCHIVE))
        events = journal.read(self.path)
        self.assertLessEqual(len(events), 40 + 2)
        same = lambda st: {k: v for k, v in st.items() if k != "seq"}  # noqa: E731
        self.assertEqual(same(reducer.replay(events)), same(before))                    # same state
        # timeline: tail events are visible, as before
        r = views.Reader()
        for e in events:
            r.feed(e)
        texts = [it.get("text") for it in r.timelines["a"]]
        self.assertIn("task 59", texts)
        self.assertIn("task 51", texts)
        # the journal then continues from the same number
        again = self.hub()
        self.assertEqual(again.journal.seq, events[-1]["seq"])
        again.record("message.received", None, {"to": "a", "text": "after", **OWNER})
        self.assertEqual(reducer.replay(journal.read(self.path))["seq"], events[-1]["seq"] + 1)

    def test_a_file_a_session_sent_to_the_owner_survives_a_rotation_in_its_timeline(self):
        hub = self.hub()
        self.fill(hub, 2)
        hub.record("owner.file", None, {"path": "/tmp/shot.png", "caption": "shot", "channel": "session", "sender": "a"})
        self.fill_more(hub, 3)
        hub.snapshot("stop")
        archived = journal.rotate(self.dir, reducer.replay(journal.read(self.path)), keep=1, per_session=100)
        self.assertTrue(archived)
        r = views.Reader()
        for e in journal.read(self.path):
            r.feed(e)
        self.assertIn("/tmp/shot.png", [it.get("path") for it in r.timelines["a"]])

    def rotated_timelines(self, hub, per_session):
        hub.snapshot("stop")
        self.assertTrue(journal.rotate(self.dir, reducer.replay(journal.read(self.path)), keep=1, per_session=per_session))
        r = views.Reader()
        for e in journal.read(self.path):
            r.feed(e)
        return r.timelines

    def second(self, hub):
        hub.record("session.requested", "b", {"session_id": "s-b", "cwd": "/w", **OWNER})
        hub.record("session.started", "b", {})

    def test_a_decision_a_session_withdrew_survives_a_rotation_in_its_timeline(self):
        # views puts owner.decided_revoked (no entity) into the feed of data.sender: session_of must name it, or the
        # row fell out of every session's tail at a rotation
        hub = self.hub()
        self.fill(hub, 2)
        hub.record("owner.decided", None, {"text": "cache on disk · simpler", "sender": "a"})
        hub.record("owner.decided_revoked", None, {"seq": self.last("owner.decided"), "sender": "a"})
        revoked = self.last("owner.decided_revoked")
        self.fill_more(hub, 3)
        self.assertIn(revoked, [it["seq"] for it in self.rotated_timelines(hub, 100)["a"]])

    def test_a_sessions_direct_words_to_an_own_hub_survive_a_rotation_in_its_timeline(self):
        from core import busstate
        hub = self.hub()
        hub.state["bus"] = busstate.empty()   # an own hub as a verified contact (as tests/test_feed_direct.py), kept by a snapshot
        hub.state["bus"].update(enabled=True, crypto_ready=True, me={"fp": "hb1-me", "label": "Hub"})
        hub.state["bus"]["contacts"]["home"] = {"fp": "hb1-abcdefghijklmnopqrstuvwxyz", "label": "Home hub",
                                                "status": "known", "verified": True,
                                                "person": {"id": "c0000a0b1", "name": "Pat Lee"}}
        hub.snapshot("bus")   # before the session's share starts: the carry's base state knows the contact
        self.fill(hub, 2)
        hub.record("bus.direct_requested", None, {"contact": "home", "text": "hello there", "via": "local",
                                                  "channel": "session", "owner": False, "sender": "a"})
        sent = self.last("bus.direct_requested")
        self.fill_more(hub, 3)
        # 13 = the session's own event before the words and the 12 after them: the words are not its own event
        # (no entity, data.sender) — the feed routing carries them, as they lie after the share's start
        rows = [it for it in self.rotated_timelines(hub, 13).get("a", []) if it.get("kind") == "bus"]
        self.assertEqual([sent], [it["seq"] for it in rows])

    def test_a_task_set_by_a_session_keeps_its_row_in_the_setters_timeline_after_a_rotation(self):
        # delegation.created: one row to the executor (data.session), one to the setter (data.sender); the executor's
        # later events push the event out of its own share, the setter's share must still carry it
        hub = self.hub()
        self.fill(hub, 1)
        self.second(hub)
        hub.record("delegation.created", None, {"session": "a", "text": "do it", "sender": "b"})
        made = self.last("delegation.created")
        self.fill_more(hub, 4)
        timelines = self.rotated_timelines(hub, 3)
        self.assertIn(made, [it["seq"] for it in timelines.get("b", []) if it.get("kind") == "sys"])

    def test_every_session_keeps_the_same_timeline_rows_through_a_rotation(self):
        # a replay of one journal before and after a rotation that keeps each live session's share: every row of every
        # session's feed is still there, rows a session made without an entity too
        hub = self.hub()
        self.fill(hub, 2)
        self.second(hub)
        hub.record("owner.file", None, {"path": "/tmp/shot.png", "caption": "shot", "channel": "session", "sender": "a"})
        hub.record("owner.decided", None, {"text": "cache on disk · simpler", "sender": "b"})
        hub.record("owner.decided_revoked", None, {"seq": self.last("owner.decided"), "sender": "b"})
        hub.record("delegation.created", None, {"session": "a", "text": "do it", "sender": "b"})
        self.fill_more(hub, 3)
        hub.snapshot("stop")
        r = views.Reader()
        for e in journal.read(self.path):
            r.feed(e)
        rows = lambda t: {k: [it["seq"] for it in v] for k, v in t.items() if k in ("a", "b")}  # noqa: E731
        before = rows(r.timelines)
        after = rows(self.rotated_timelines(hub, 100))
        self.assertEqual(before, after)   # old code: a 8 rows -> 7 (the file), b 4 -> 2 (the withdrawn decision, the task)

    def last(self, kind):
        return max(e["seq"] for e in journal.read(self.path) if e["type"] == kind)

    def fill_more(self, hub, n):
        for i in range(n):
            hub.record("message.received", None, {"to": "a", "text": f"more {i}", **OWNER})
            hub.record("turn.started", "a", {"marker": f"n{hub.state['seq']}"})
            hub.record("turn.result", "a", {"text": f"again {i}"})
            hub.record("turn.stopped", "a", {})

    def test_rotation_that_did_not_replace_the_journal_can_be_repeated(self):
        # PR #18 review: the archive is a hard link, then the journal is replaced; the replacement failed (Windows:
        # a reader has the journal open), so an archive with the same name exists and every next start crashed in
        # os.link with FileExistsError
        hub = self.hub()
        self.fill(hub, 20)
        hub.snapshot("stop")
        state = reducer.replay(journal.read(self.path))
        events = journal.read(self.path)
        os.makedirs(os.path.join(self.dir, journal.ARCHIVE), exist_ok=True)
        stale = os.path.join(self.dir, journal.ARCHIVE, f"journal-{events[0]['seq']}-{events[-1]['seq']}.jsonl")
        shutil.copy(self.path, stale)
        archived = journal.rotate(self.dir, state, keep=10, per_session=0)
        self.assertTrue(filecmp.cmp(archived, stale, shallow=False))
        self.assertLess(len(journal.read(self.path)), len(events))

    def test_a_crash_before_a_rotation_on_start_is_still_a_crash(self):
        # the "rotate" snapshot ends the new journal: the start took it for the snapshot of a clean shutdown
        hub = self.hub()
        self.fill(hub, 3)
        hub.record("message.received", None, {"to": "a", "text": "long work", **OWNER})
        hub.record("turn.started", "a", {"marker": f"m{hub.state['seq']}"})
        clean = tempfile.mkdtemp(prefix="rotate-clean-")   # inside the run's temp folder: removed with the run
        shutil.copytree(self.dir, clean, dirs_exist_ok=True)
        for state, stop in ((self.dir, False), (clean, True)):   # the same hub after a clean shutdown: no crash
            if stop:
                Hub(state, NullHost(), registry_dir=state).snapshot("stop")
            Hub(state, NullHost(), registry_dir=state, rotate_bytes=1).start()
            self.assertEqual(len(os.listdir(os.path.join(state, journal.ARCHIVE))), 1)
            events = journal.read(os.path.join(state, "journal.jsonl"))
            (lost,) = [e for e in events if e["type"] == "session.exited" and e["entity"] == "a"]
            self.assertEqual(lost["data"].get("crash"), None if stop else True, state)
            # the "rotate" snapshot is already this start's state: no second whole copy of it ("start") after a crash
            self.assertEqual([e["data"]["why"] for e in events if e["type"] == "core.snapshot"], ["rotate-start", "rotate"])

    def test_hubd_rotates_a_big_journal_on_start(self):
        hub = self.hub()
        self.fill(hub, 30)
        hub.snapshot("stop")
        st = hub.state
        old = os.path.getsize(self.path)
        keep, journal.KEEP, per, journal.PER_SESSION = journal.KEEP, 20, journal.PER_SESSION, 5
        try:
            again = Hub(self.dir, NullHost(), registry_dir=self.dir, rotate_bytes=old // 2)
        finally:
            journal.KEEP, journal.PER_SESSION = keep, per
        self.assertEqual(len(os.listdir(os.path.join(self.dir, journal.ARCHIVE))), 1)
        self.assertLess(os.path.getsize(self.path), old)
        self.assertEqual(again.state["sessions"], st["sessions"])
        self.assertEqual(again.state["messages"], st["messages"])

    def test_down_since_after_a_rotation_on_start_is_when_the_old_hubd_stopped(self):
        # the "rotate" snapshot is stamped with the time of the start: core.started named the start as the stop
        hub = self.hub()
        self.fill(hub, 3)
        hub.snapshot("stop")
        stopped = journal.read(self.path)[-1]["ts"]
        beat = stopped - 600
        open(os.path.join(self.dir, "hubd.alive"), "a").close()
        os.utime(os.path.join(self.dir, "hubd.alive"), (beat, beat))
        later = time.time() + 3600
        with mock.patch.object(journal.time, "time", lambda: later):
            again = Hub(self.dir, NullHost(), registry_dir=self.dir, rotate_bytes=1)
        self.assertEqual(len(os.listdir(os.path.join(self.dir, journal.ARCHIVE))), 1)
        again.start()
        (started,) = [e for e in journal.read(self.path) if e["type"] == "core.started"]
        self.assertEqual(started["data"]["down_since"], stopped)

    def test_an_unread_last_line_before_a_rotation_on_start_is_not_taken_from_the_new_journal(self):
        # the last line of the old journal could not be read (an OSError: a reader holds it): the "rotate" snapshot of the
        # new journal is not a stand-in for it — it reads as a clean stop at the time of this start
        hub = self.hub()
        self.fill(hub, 3)
        beat = journal.read(self.path)[-1]["ts"] - 600
        open(os.path.join(self.dir, "hubd.alive"), "a").close()
        os.utime(os.path.join(self.dir, "hubd.alive"), (beat, beat))
        real = Hub.last_head
        later = time.time() + 3600
        with mock.patch.object(Hub, "last_head", lambda self, path=None: b"" if path else real(self)), \
                mock.patch.object(journal.time, "time", lambda: later):
            again = Hub(self.dir, NullHost(), registry_dir=self.dir, rotate_bytes=1)
        self.assertEqual(len(os.listdir(os.path.join(self.dir, journal.ARCHIVE))), 1)
        again.start()
        (started,) = [e for e in journal.read(self.path) if e["type"] == "core.started"]
        self.assertEqual(started["data"]["down_since"], beat)   # the pulse, not the rotation

    def test_a_crash_with_a_rotation_at_start_that_moved_nothing_still_writes_the_start_snapshot(self):
        # journal.rotate moves nothing when it reads no whole event: no "rotate" snapshot, the old journal stays — the
        # start after a crash reads its last line and writes its own snapshot
        hub = self.hub()
        self.fill(hub, 3)
        with mock.patch.object(journal, "rotate", return_value=None):
            again = Hub(self.dir, NullHost(), registry_dir=self.dir, rotate_bytes=1)
        again.start()
        self.assertEqual([e["data"]["why"] for e in journal.read(self.path) if e["type"] == "core.snapshot"], ["start"])
        (lost,) = [e for e in journal.read(self.path) if e["type"] == "session.exited" and e["entity"] == "a"]
        self.assertTrue(lost["data"].get("crash"))

    def test_a_running_hubd_rotates_without_a_restart(self):
        # the journal was already slow at 61 MB, but rotation ran only at hubd start and from 64 MB
        self.assertLessEqual(journal.ROTATE_BYTES, 50 << 20)   # 10.10: journal readers take ~3 s to parse 64 MB
        hub = self.hub()
        self.fill(hub, 30)
        for i in range(400):   # as in real life: the journal grows by session steps, not by state
            hub.record("turn.tool", "a", {"id": f"t{i}", "name": "Bash", "input": {"command": "x" * 300}})
        st, old = hub.state, os.path.getsize(self.path)
        reader = Tail(self.path)
        reader.poll()
        keep, journal.KEEP, per, journal.PER_SESSION = journal.KEEP, 20, journal.PER_SESSION, 5
        try:
            hub.rotate_bytes = old // 2
            hub.rotate_if_big()
        finally:
            journal.KEEP, journal.PER_SESSION = keep, per
        self.assertEqual(len(os.listdir(os.path.join(self.dir, journal.ARCHIVE))), 1)
        self.assertLess(os.path.getsize(self.path), old)
        self.assertEqual((hub.state["sessions"], hub.state["messages"]), (st["sessions"], st["messages"]))
        hub.record("message.received", None, {"to": "a", "text": "after rotation", **OWNER})
        self.assertIn("after rotation", [m["text"] for m in reducer.replay(journal.read(self.path))["messages"].values()])
        self.assertTrue(reader.poll())                             # a page that read the old journal reads the new one
        hub.rotate_if_big()                                        # small one: left alone
        self.assertEqual(len(os.listdir(os.path.join(self.dir, journal.ARCHIVE))), 1)

    def test_a_state_file_held_by_a_reader_does_not_stop_the_rotation(self):
        # Windows: rotation failed on os.unlink(state.json) with "file in use by another process": `hub` reads it
        hub = self.hub()
        self.fill(hub, 30)
        hub.save_state()
        st, real = hub.state, os.unlink

        def held(path, *a, **kw):
            if os.path.basename(path) == journal.STATE_FILE:
                raise PermissionError(32, "file is busy with another process", path)
            return real(path, *a, **kw)
        journal.os.unlink = held
        try:
            hub.rotate_bytes = 1
            hub.rotate_if_big()
        finally:
            journal.os.unlink = real
        self.assertEqual(len(os.listdir(os.path.join(self.dir, journal.ARCHIVE))), 1)
        self.assertEqual((hub.state["sessions"], hub.state["messages"]), (st["sessions"], st["messages"]))
        hub.record("message.received", None, {"to": "a", "text": "after rotation", **OWNER})
        self.assertEqual(journal.load_state(self.dir), reducer.replay(journal.read(self.path)))

    def test_the_rotation_size_comes_from_the_settings(self):
        # the 50 MB journal limit had no setting; it is now in Settings → General → Advanced
        # (journal.rotate_mb in hub.json); the core picks it up on the fly, without a restart
        hub = self.hub()
        self.assertEqual(hub.limit(), journal.ROTATE_BYTES)
        hub.config = {**hub.config, "journal": {"rotate_mb": 12}}
        self.assertEqual(hub.limit(), 12 << 20)
        self.assertTrue(hub.too_big(13 << 20))
        self.assertFalse(hub.too_big(11 << 20))
        hub.config = {**hub.config, "journal": {"rotate_mb": "many"}}   # broken by hand: the default limit applies
        self.assertEqual(hub.limit(), journal.ROTATE_BYTES)

    def test_commands_read_the_state_file_and_only_the_tail(self):
        hub = self.hub()
        self.fill(hub, 20)
        hub.save_state()
        self.fill(hub, 3)                                         # more events after the state file
        full = reducer.replay(journal.read(self.path))
        self.assertEqual(journal.load_state(self.dir), full)
        # a state file from another journal (after a rotation) is not trusted: read the journal
        with open(os.path.join(self.dir, journal.STATE_FILE), "r+") as f:
            text = f.read().replace('"offset": ', '"offset": 1')
            f.seek(0)
            f.write(text)
        self.assertEqual(journal.load_state(self.dir), full)

    def test_readers_notice_a_new_journal(self):
        hub = self.hub()
        self.fill(hub, 20)
        tail = Tail(self.path)
        tail.poll()
        journal.rotate(self.dir, hub.state, keep=10, per_session=0)
        hub = self.hub()
        hub.record("message.received", None, {"to": "a", "text": "new", **OWNER})
        tail.poll()
        self.assertEqual(tail.reader.state["messages"], hub.state["messages"])
        texts = [it.get("text") for it in tail.reader.timelines["a"]]
        self.assertEqual(len(texts), len(set(texts)))       # the carried part is not read twice
        self.assertEqual(texts[-1], "new")

    def test_a_reader_goes_on_after_a_rotation_instead_of_reading_the_carry_again(self):
        # 22.10: after a rotation the page re-read the new journal from the start, and the carried tail landed on a
        # snapshot taken before a week-old tail, which lacks a session born later: its file went into the hub
        # timeline. The archive is the same file (hard link): the reader finishes it from its own position and
        # goes on after the carry
        hub = self.hub()
        hub.record("session.requested", "quiet", {"session_id": "s-q", "cwd": "/w", **OWNER})
        hub.record("session.started", "quiet", {})
        hub.record("message.received", None, {"to": "quiet", "text": "old order", **OWNER})
        self.fill(hub, 5)                                    # "a" was born after the quiet one: its request is not carried
        for i in range(8):
            hub.record("session.said", "a", {"text": f"earlier {i}"})
        tail = Tail(self.path)
        tail.poll()
        epoch = tail.reader.epoch
        hub.record("message.received", None, {"to": "a", "text": "before rotation, not read yet", **OWNER})
        hub.record("owner.file", None, {"path": "/w/shot.png", "caption": None, "channel": "session", "owner": False,
                                        "sender": "a"})
        self.rotate_on_the_fly(hub, keep=3, per_session=2)
        self.assertNotIn("a", journal.read(self.path)[0]["data"]["state"]["sessions"])   # precondition of the case
        hub = self.hub()
        hub.record("message.received", None, {"to": "a", "text": "after rotation", **OWNER})
        tail.poll()
        self.assertEqual(tail.reader.epoch, epoch)          # same timelines: the page need not redraw everything
        line = tail.reader.timelines["a"]
        texts = [it.get("text") for it in line if it.get("text")]
        self.assertEqual(texts.count("earlier 0"), 1)
        self.assertIn("before rotation, not read yet", texts)
        self.assertEqual(texts[-1], "after rotation")
        self.assertEqual([it["path"] for it in line if it["kind"] == "file"], ["/w/shot.png"])
        self.assertEqual(len({it["k"] for it in line}), len(line))
        self.assertEqual(tail.reader.state["sessions"].keys(), hub.state["sessions"].keys())
        self.assertEqual(tail.reader.state["seq"], hub.state["seq"])

    def test_a_reader_of_another_file_reads_the_new_journal_from_the_start(self):
        # the archive is not the file that was read (two rotations between reads, a copy instead of a link): as
        # before, read from the start
        hub = self.hub()
        self.fill(hub, 5)
        tail = Tail(self.path)
        tail.poll()
        epoch = tail.reader.epoch
        journal.rotate(self.dir, hub.state, keep=3, per_session=0)
        hub = self.hub()
        self.fill(hub, 1)
        journal.rotate(self.dir, hub.state, keep=3, per_session=0)
        hub = self.hub()
        hub.record("message.received", None, {"to": "a", "text": "new", **OWNER})
        tail.poll()
        self.assertNotEqual(tail.reader.epoch, epoch)
        self.assertEqual(tail.reader.state["messages"], hub.state["messages"])

    def test_an_empty_carry_is_the_rotate_snapshot_itself(self):
        # review 22.10: a rotation without a carry leaves a journal of one "rotate" snapshot; the carried part is all of it
        hub = self.hub()
        self.fill(hub, 3)
        journal.rotate(self.dir, hub.state, keep=0, per_session=0)
        self.assertEqual(journal.carried_bytes(self.path), os.path.getsize(self.path))

    def test_a_reader_going_on_drops_the_feeds_of_removed_sessions(self):
        # review 22.10: the page no longer restarts timelines on every rotation, so removed ones do not pile up
        hub = self.hub()
        hub.record("session.requested", "gone", {"session_id": "s-g", "cwd": "/w", **OWNER})
        hub.record("session.started", "gone", {})
        hub.record("message.received", None, {"to": "gone", "text": "old order", **OWNER})
        self.fill(hub, 3)
        tail = Tail(self.path)
        tail.poll()
        self.assertIn("gone", tail.reader.timelines)
        hub.record("session.ended", "gone", {"reason": "prompt_input_exit"})
        hub.record("session.remove_requested", "gone", OWNER)
        journal.rotate(self.dir, hub.state, keep=3, per_session=2)
        epoch = tail.reader.epoch
        self.hub().record("message.received", None, {"to": "a", "text": "new", **OWNER})
        tail.poll()
        self.assertEqual(tail.reader.epoch, epoch)
        self.assertNotIn("gone", tail.reader.timelines)
        self.assertIn("a", tail.reader.timelines)

    def test_an_archive_whose_end_does_not_match_its_name_is_not_gone_on(self):
        # review 22.10: the end of the archive is checked against its name and the "rotate" snapshot, also when the
        # unread tail is empty
        hub = self.hub()
        self.fill(hub, 5)
        tail = Tail(self.path)
        tail.poll()
        epoch = tail.reader.epoch
        archived = journal.rotate(self.dir, hub.state, keep=3, per_session=0)
        with open(archived, "a", encoding="utf-8") as f:   # appended to the archive after the rotation: wrong end
            f.write(json.dumps({"seq": 10 ** 6, "ts": 1, "type": "x", "entity": None, "data": {}}) + "\n")
        hub = self.hub()
        hub.record("message.received", None, {"to": "a", "text": "new", **OWNER})
        tail.poll()
        self.assertNotEqual(tail.reader.epoch, epoch)
        self.assertEqual(tail.reader.state["messages"], hub.state["messages"])

    def rotate_on_the_fly(self, hub, keep, per_session):
        """As a running hubd rotates (rotate_if_big): the archive ends with an ordinary event, not a snapshot (31.10)."""
        saved = journal.KEEP, journal.PER_SESSION, hub.rotate_bytes
        journal.KEEP, journal.PER_SESSION, hub.rotate_bytes, hub.carried = keep, per_session, 1, 0
        try:
            hub.rotate_if_big()
        finally:
            journal.KEEP, journal.PER_SESSION, hub.rotate_bytes = saved
        (archived,) = journal.archives(self.dir)
        self.assertNotEqual(journal.read(archived)[-1]["type"], "core.snapshot")   # precondition of the case

    def rotate_mid_read(self, read, gone=False):
        """A reader reads the journal, more is appended, a rotation with a carry happens, then new events follow.
        read() is its read. gone is one more session, removed before the rotation."""
        hub = self.hub()
        if gone:
            hub.record("session.requested", "gone", {"session_id": "s-g", "cwd": "/w", **OWNER})
            hub.record("session.started", "gone", {})
            hub.record("session.said", "gone", {"text": "was"})
        self.fill(hub, 4)
        for i in range(6):
            hub.record("session.said", "a", {"text": f"earlier {i}"})
        read()
        hub.record("session.said", "a", {"text": "before rotation, not read yet"})
        if gone:
            hub.record("session.ended", "gone", {"reason": "prompt_input_exit"})
            hub.record("session.remove_requested", "gone", OWNER)
        self.rotate_on_the_fly(hub, keep=10, per_session=4)
        hub = self.hub()
        hub.record("session.said", "a", {"text": "after rotation"})
        read()
        return hub

    def test_the_watch_goes_on_after_a_rotation_instead_of_feeding_the_carry_again(self):
        # 22.10: after a rotation the watcher fed itself the carried tail again, so the session step window and the
        # step counter doubled (it uses them to spot "going in circles" and to decide on the "working on" line)
        import time
        from modules.watch import watch
        w = watch.Watcher(self.dir, {}, ask=None, needs=None, urgent=None, recap=lambda text: "")

        def read():
            w.refresh(time.time())
            w.started = True
        hub = self.rotate_mid_read(read)
        seqs = [e["seq"] for e in w.steps["a"]]
        self.assertEqual(len(seqs), len(set(seqs)))
        self.assertEqual(w.steps["a"][-1]["data"]["text"], "after rotation")
        self.assertIn("before rotation, not read yet", [e["data"].get("text") for e in w.steps["a"]])
        self.assertEqual(w.counted["a"], 4 + 6 + 1 + 1)   # turn.started x4, the older ones x6, before and after the rotation
        self.assertEqual(w.state["sessions"], hub.state["sessions"])
        self.assertTrue(w.started)

    def test_the_telegram_bot_goes_on_after_a_rotation_instead_of_reading_the_carry_again(self):
        from modules.telegram import bot as tg
        b = tg.Bot(self.dir, tg.Api("1:x", base="http://127.0.0.1:9"))
        got = []

        def read():
            got.append([e["seq"] for e, _ in b.verdicts(b.read_journal())])
        hub = self.rotate_mid_read(read, gone=True)
        first, after = got
        self.assertTrue(after and min(after) > max(first))   # the carried part is not read a second time
        self.assertIn("a", b.reader.timelines)
        self.assertNotIn("gone", b.reader.timelines)          # the reader lives on: timelines of removed sessions do not pile up
        self.assertEqual(b.reader.state["sessions"], hub.state["sessions"])
        self.assertEqual(b.reader.state["seq"], hub.state["seq"])

    def test_show_reads_from_a_recent_snapshot(self):
        hub = self.hub()
        self.fill(hub, 30)
        hub.snapshot("periodic")
        self.fill(hub, 2)
        events = journal.read(self.path)
        part = views.recent(events, keep=5)
        self.assertEqual(part[0]["type"], "core.snapshot")
        self.assertLess(len(part), 15)
        self.assertEqual(views.recent(events, keep=10 ** 6), events)

    def test_old_delivered_messages_leave_the_state(self):
        # the state is copied on every event: 1336 delivered messages in two days were 1 MB of 1.3
        hub = self.hub()
        self.fill(hub, 5)
        first = min(hub.state["messages"], key=lambda m: hub.state["messages"][m]["created"])
        hub.record("delegation.created", None, {"session": "a", "for": first, "context": "x", **OWNER})
        old_ids = set(hub.state["messages"])
        hub.clock = lambda: 10 ** 10
        hub.prune()
        kept = set(hub.state["messages"])
        task = next(d for d in hub.state["delegations"].values())
        self.assertIn(task["message"], kept)            # a task in progress keeps its messages
        self.assertIn(first, kept)
        self.assertLess(len(kept & old_ids), len(old_ids))
        self.assertTrue(all(hub.state["messages"][m]["state"] not in ("delivered", "failed") or m in (first, task["message"])
                            for m in kept))
        seq = hub.state["seq"]
        hub.prune()                                      # nothing to remove: no event
        self.assertEqual(hub.state["seq"], seq)
        self.assertEqual(reducer.replay(journal.read(self.path))["messages"], hub.state["messages"])

    def test_copy_is_deep(self):
        st = {"a": [{"b": 1}], "c": {"d": [1, 2]}}
        cp = reducer.copy_state(st)
        cp["a"][0]["b"] = 2
        cp["c"]["d"].append(3)
        self.assertEqual(st, {"a": [{"b": 1}], "c": {"d": [1, 2]}})

    def test_readers_fold_in_place_to_the_same_state(self):
        # the outcome of an event is known from the next line: accepted, no copy; rejected, skipped; same result
        hub = self.hub()
        self.fill(hub, 10)
        hub.record("turn.stopped", "nobody")                       # will be rejected
        hub.record("delegation.created", None, {"session": "zz", **OWNER})   # will be rejected
        self.fill(hub, 3)
        events = journal.read(self.path)
        slow = reducer.empty()
        for e in events:
            slow, _, _ = reducer.reduce(slow, e)
        self.assertEqual(reducer.fold(reducer.empty(), events), slow)
        a, b = views.Reader(), views.Reader()
        for e in events:
            a.feed(e)
        b.feed_all(events)
        same = lambda r: ({k: v for k, v in r.snapshot(now=1).items() if k != "epoch"}, r.timelines)  # noqa: E731
        self.assertEqual(same(a), same(b))  # epoch is per reader (page: timelines restart)
        self.assertIn("core.rejected", [e["type"] for e in events])

    def test_a_quiet_session_keeps_its_history(self):
        # a session showed no messages because it had been quiet for longer than the last 3000 events
        hub = self.hub()
        hub.record("session.requested", "quiet", {"session_id": "s-q", "cwd": "/w", **OWNER})
        hub.record("session.started", "quiet", {})
        hub.record("message.received", None, {"to": "quiet", "text": "old order", **OWNER})
        self.fill(hub, 30)                                   # then only "a" talks for a long time
        journal.rotate(self.dir, hub.state, keep=10)
        r = views.Reader()
        r.feed_all(journal.read(self.path))
        self.assertIn("old order", [it.get("text") for it in r.timelines.get("quiet", [])])

    def talk(self, hub, name, n, word="task"):
        for i in range(n):
            hub.record("message.received", None, {"to": name, "text": f"{word} {i}", **OWNER})
            hub.record("turn.started", name, {"marker": f"m{hub.state['seq']}"})
            hub.record("turn.result", name, {"text": f"{word} result {i}"})
            hub.record("turn.stopped", name, {})

    def quiet_first(self, hub):
        """A session quiet since long ago: its carried events keep the carry's base (the state before them) that old."""
        hub.record("session.requested", "quiet", {"session_id": "s-q", "cwd": "/w", **OWNER})
        hub.record("session.started", "quiet", {})
        hub.record("message.received", None, {"to": "quiet", "text": "old order", **OWNER})

    def carry_of(self, hub, keep=10, per_session=20, all_but=None):
        """"b" holds the common tail, then the rotation: the new journal and the feeds a page restarted on it reads.
        all_but — the common tail is all the journal but its first all_but events."""
        hub.record("session.requested", "b", {"session_id": "s-b", "cwd": "/w", **OWNER})
        hub.record("session.started", "b", {})
        self.talk(hub, "b", 10, "b task")
        if all_but is not None:
            keep = len(journal.read(self.path)) - all_but
        journal.rotate(self.dir, hub.state, keep=keep, per_session=per_session)
        carried = journal.read(self.path)
        r = views.Reader()
        r.feed_all(carried)
        return carried, r

    def asked(self, r, name):
        return [it.get("text") for it in r.timelines.get(name, []) if it.get("kind") == "in"]

    def test_a_session_born_after_the_carry_base_keeps_its_rows(self):
        # 17.12: a page restarted after a rotation lost messages, questions and answers inside the feeds. A session
        # quiet for weeks keeps its last events, so the carry's base state is that old; a session born later, whose
        # birth is not carried, was unknown to it — the feed reader refused its carried events ("no session a")
        hub = self.hub()
        self.quiet_first(hub)
        self.fill(hub, 30)                                   # "a" is born after the base, talks a lot and goes to sleep
        hub.record("session.ended", "a", {"reason": "prompt_input_exit"})
        self.assertEqual(hub.state["sessions"]["a"]["state"], "asleep")
        carried, r = self.carry_of(hub, per_session=21)
        self.assertEqual((carried[1]["type"], carried[1]["entity"]), ("session.requested", "quiet"))   # the base: before it
        self.assertNotIn("session.requested", [e["type"] for e in carried if e.get("entity") == "a"])
        self.assertNotIn("a", carried[0]["data"]["state"]["sessions"])   # the base stays the real state
        self.assertEqual(carried[0]["data"]["live"]["a"]["state"], "idle")   # its turns fold as when it worked
        self.assertNotIn("quiet", carried[0]["data"]["live"])
        self.assertEqual(self.asked(r, "a"), [f"task {i}" for i in range(25, 30)])   # the 20 events carried for it
        self.assertIn("old order", [it.get("text") for it in r.timelines.get("quiet", [])])
        self.assertEqual(r.state["sessions"]["a"]["state"], "asleep")   # from the "rotate" snapshot on, the core's state
        self.assertEqual(reducer.replay(carried)["sessions"].keys(), hub.state["sessions"].keys())

    def test_a_session_renamed_after_the_carry_base_keeps_its_rows_under_the_new_name(self):
        # in the base under its former name: a carried rename moves it, so it is not added under the new name (the
        # rename would be refused, "the name is taken"); a rename not carried leaves the base's record aside
        for rename_carried in (False, True):
            with self.subTest(rename_carried=rename_carried):
                self.tearDown()
                self.setUp()
                hub = self.hub()
                hub.record("session.requested", "x", {"session_id": "s-x", "cwd": "/w", **OWNER})
                hub.record("session.started", "x", {})
                self.quiet_first(hub)
                hub.record("session.renamed", "x", {"to": "y", **OWNER})
                self.assertEqual(sorted(hub.state["sessions"]), ["quiet", "y"])
                self.talk(hub, "y", 30)
                # the whole journal but the birth of "x" carried, or the tail of "b" alone
                carried, r = self.carry_of(hub, all_but=2 if rename_carried else None)
                self.assertEqual(sorted(carried[0]["data"]["state"]["sessions"]), ["x"])
                self.assertEqual("y" in (carried[0]["data"].get("live") or {}), not rename_carried)
                self.assertEqual(self.asked(r, "y")[-5:], [f"task {i}" for i in range(25, 30)])
                self.assertNotIn("x", r.timelines)

    def test_a_session_born_after_the_base_and_renamed_in_the_carry_keeps_its_rows(self):
        # neither its birth nor its former name is in the reader's state: it comes under the name the carry first knows
        hub = self.hub()
        self.quiet_first(hub)
        hub.record("session.requested", "x", {"session_id": "s-x", "cwd": "/w", **OWNER})
        hub.record("session.started", "x", {})
        hub.record("session.renamed", "x", {"to": "y", **OWNER})
        before = journal.read(self.path)
        before = before[:[e["type"] for e in before].index("session.renamed")]
        self.talk(hub, "y", 30)
        carried, r = self.carry_of(hub, all_but=len(before))   # from the rename on
        self.assertIn("session.renamed", [e["type"] for e in carried if e.get("entity") == "x"])
        self.assertNotIn("session.requested", [e["type"] for e in carried if e.get("entity") == "x"])
        self.assertEqual(sorted(carried[0]["data"]["live"]), ["x"])
        self.assertEqual(self.asked(r, "y")[-5:], [f"task {i}" for i in range(25, 30)])
        self.assertNotIn("x", r.timelines)

    def test_a_carried_rename_folds_though_the_session_holds_a_question_at_the_rotation(self):
        # what holds a session at the rotation (a card, background) is not its state when its carried events begin:
        # an idle record with a question refuses the rename ("the session has a question")
        hub = self.hub()
        self.quiet_first(hub)
        hub.record("session.requested", "x", {"session_id": "s-x", "cwd": "/w", **OWNER})
        hub.record("session.started", "x", {})
        hub.record("session.renamed", "x", {"to": "y", **OWNER})
        before = journal.read(self.path)
        before = before[:[e["type"] for e in before].index("session.renamed")]
        self.talk(hub, "y", 30)
        hub.record("message.received", None, {"to": "y", "text": "last", **OWNER})
        hub.record("turn.started", "y", {"marker": f"m{hub.state['seq']}"})
        hub.record("permission.requested", "y", {"request_id": "r1", "tool": "Bash", "input": {"command": "ls"}})
        self.assertTrue(hub.state["sessions"]["y"]["pending"])
        carried, r = self.carry_of(hub, all_but=len(before))
        self.assertEqual(carried[0]["data"]["live"]["x"]["pending"], [])
        self.assertIn("last", self.asked(r, "y"))
        self.assertNotIn("x", r.timelines)

    def test_a_name_born_again_after_a_carried_rename_does_not_stand_for_the_renamed_session(self):
        hub = self.hub()
        self.quiet_first(hub)
        hub.record("session.requested", "x", {"session_id": "s-x", "cwd": "/w", **OWNER})
        hub.record("session.started", "x", {})
        hub.record("session.renamed", "x", {"to": "y", **OWNER})
        before = journal.read(self.path)
        before = before[:[e["type"] for e in before].index("session.renamed")]
        hub.record("session.requested", "x", {"session_id": "s-x2", "cwd": "/w", **OWNER})   # another session, the old name
        hub.record("session.started", "x", {})
        self.talk(hub, "x", 30, "new x")   # its share of the carry no longer reaches the first one's birth
        self.talk(hub, "y", 30)
        carried, r = self.carry_of(hub, all_but=len(before))
        self.assertEqual([e["data"]["session_id"] for e in carried if e["type"] == "session.requested"
                          and e.get("entity") == "x"], ["s-x2"])
        self.assertIn("x", carried[0]["data"]["live"])
        self.assertEqual(carried[0]["data"]["live"]["x"]["session_id"], "s-x")
        self.assertEqual(self.asked(r, "y")[-5:], [f"task {i}" for i in range(25, 30)])
        self.assertEqual(r.state["sessions"]["x"]["session_id"], "s-x2")

    def test_a_refused_birth_in_the_carry_does_not_stand_for_the_session(self):
        hub = self.hub()
        self.quiet_first(hub)
        self.fill(hub, 30)
        hub.record("session.requested", "a", {"session_id": "s-other", "cwd": "/w", **OWNER})   # the name is taken
        self.assertEqual(hub.state["sessions"]["a"]["session_id"], "s-a")
        carried, r = self.carry_of(hub, per_session=21)
        self.assertIn("session.requested", [e["type"] for e in carried if e.get("entity") == "a"])
        self.assertIn("a", carried[0]["data"]["live"])
        self.assertEqual(self.asked(r, "a"), [f"task {i}" for i in range(26, 30)])   # with the refusal, 21 events

    def test_a_session_whose_name_a_removed_one_held_in_the_base_keeps_its_rows(self):
        hub = self.hub()
        hub.record("session.requested", "a", {"session_id": "s-old", "cwd": "/w", **OWNER})
        hub.record("session.started", "a", {})
        hub.record("session.ended", "a", {"reason": "prompt_input_exit"})
        hub.record("session.remove_requested", "a", OWNER)
        self.quiet_first(hub)
        self.fill(hub, 30)                                   # a new "a", born after the base
        carried, r = self.carry_of(hub)
        self.assertEqual(carried[0]["data"]["state"]["sessions"]["a"]["state"], "removed")
        self.assertEqual(carried[0]["data"]["live"]["a"]["session_id"], "s-a")
        self.assertEqual(self.asked(r, "a"), [f"task {i}" for i in range(25, 30)])

    def revive(self, hub, removed=True):
        hub.record("session.ended", "a", {"reason": "prompt_input_exit"})
        if removed:
            hub.record("session.remove_requested", "a", OWNER)
        hub.record("session.requested", "a", {"session_id": "s-a", "cwd": "/w", "revive": True, **OWNER})
        hub.record("session.started", "a", {})

    def test_a_session_revived_in_the_carry_keeps_the_rows_of_its_first_life(self):
        # 17.12: an executor born after the base, removed and revived under its name inside its carried share - its
        # request again was carried and counted as its birth, so it was not added to the reader's state: the rows of
        # its first life (its turns, the removal itself) were refused, "no such session". The same for a revive
        # without a removal (from asleep), two revives, and a new conversation after the revive (/clear)
        cases = {"removed": lambda hub: self.revive(hub), "asleep": lambda hub: self.revive(hub, removed=False),
                 "twice": lambda hub: (self.revive(hub), self.talk(hub, "a", 2, "between"), self.revive(hub)),
                 "cleared": lambda hub: (self.revive(hub), hub.record("session.started", "a", {"session_id": "s-a2"}))}
        for case, then in cases.items():
            with self.subTest(case=case):
                self.tearDown()
                self.setUp()
                hub = self.hub()
                self.quiet_first(hub)
                self.fill(hub, 30)                           # "a" is born after the base
                then(hub)
                self.talk(hub, "a", 3, "again")
                self.assertEqual(hub.state["sessions"]["a"]["state"], "idle")
                carried, r = self.carry_of(hub, per_session=40)
                self.assertNotIn("a", carried[0]["data"]["state"]["sessions"])
                whole = views.Reader()
                archive = os.path.join(self.dir, journal.ARCHIVE)
                whole.feed_all(journal.read(os.path.join(archive, os.listdir(archive)[0])))
                low = min(it["seq"] for it in r.timelines["a"])
                self.assertIn("task 29", self.asked(r, "a"))   # the first life
                self.assertEqual([(it["seq"], it.get("kind"), it.get("text")) for it in r.timelines["a"]],
                                 [(it["seq"], it.get("kind"), it.get("text")) for it in whole.timelines["a"]
                                  if it["seq"] >= low])
                self.assertEqual(self.asked(r, "a")[-3:], [f"again {i}" for i in range(3)])
                self.assertEqual(r.state["sessions"]["a"], hub.state["sessions"]["a"])
                self.assertEqual(carried[0]["data"]["live"]["a"]["session_id"], "s-a")   # the conversation it was revived with

    def test_which_request_in_the_carry_is_a_second_life(self):
        # review: the session_id of the conversation it was revived with, under the name the carry first knows it by;
        # a wake keeps its own; a request without "revive" while the name is removed is a new session's birth
        def ev(seq, type, entity, **data):
            return {"seq": seq, "ts": seq, "type": type, "entity": entity, "data": data}
        now = {"sessions": {"b": {"name": "b", "state": "idle", "pending": [], "session_id": "s-now"}}}
        turn = lambda seq, name: ev(seq, "turn.started", name, marker=f"m{seq}")   # noqa: E731
        cases = {   # carried, base, the live record's (name, session_id) or None - not added
            "renamed then revived": ([turn(1, "a"), ev(2, "session.renamed", "a", to="b"),
                                      ev(3, "session.remove_requested", "b"),
                                      ev(4, "session.requested", "b", revive=True, session_id="s-1")], {}, ("a", "s-1")),
            "woken": ([turn(1, "b"), ev(2, "session.requested", "b", session_id="s-other")], {}, ("b", "s-now")),
            "no id, then revived": ([turn(1, "b"), ev(2, "session.remove_requested", "b"),
                                     ev(3, "session.requested", "b"), turn(4, "b"), ev(5, "session.remove_requested", "b"),
                                     ev(6, "session.requested", "b", revive=True, session_id="s-1")], {}, None),
            "removed in the base, born anew": ([ev(1, "session.ended", "b"), ev(2, "session.requested", "b", session_id="s-now")],
                                               {"b": {"name": "b", "state": "removed"}}, None),
            "removed in the base, revived": ([ev(1, "session.ended", "b"),
                                              ev(2, "session.requested", "b", revive=True, session_id="s-1")],
                                             {"b": {"name": "b", "state": "removed"}}, ("b", "s-1")),
        }
        for case, (carried, base, want) in cases.items():
            with self.subTest(case=case):
                live = journal.carry_live({"sessions": base}, now, carried).get("live") or {}
                self.assertEqual([(n, r["session_id"]) for n, r in live.items()], [want] if want else [])

    def test_a_session_added_to_the_carry_holds_no_question_of_the_rotation(self):
        # a card open at the rotation is not the session's when its carried events begin: removed idle, the first
        # life would be refused ("an open question to the owner")
        state = {"sessions": {"a": {"name": "a", "state": "idle", "pending": [], "asks": [{"id": "q9"}],
                                    "background": [{"id": "b"}], "session_id": "s-a"}}}
        live = journal.carry_live({"sessions": {}}, state, [])["live"]["a"]
        self.assertNotIn("asks", live)
        self.assertNotIn("background", live)

    def test_a_birth_carried_after_its_own_request_is_still_a_birth(self):
        # a guard: an executor's request (task.run_requested) names it before its birth - not a first life, it is not
        # added (a rule that counted every event of the name added 23 executors on a real rotation)
        hub = self.hub()
        self.quiet_first(hub)
        hub.record("task.run_requested", "e", {"task": "a job", **OWNER})
        hub.record("session.requested", "e", {"session_id": "s-e", "cwd": "/w", **OWNER})
        hub.record("session.started", "e", {})
        self.talk(hub, "e", 3)
        carried, r = self.carry_of(hub, per_session=40)
        self.assertIn("session.requested", [e["type"] for e in carried if e.get("entity") == "e"])
        self.assertNotIn("e", carried[0]["data"].get("live") or {})
        self.assertEqual(self.asked(r, "e"), [f"task {i}" for i in range(3)])

    def test_the_sessions_added_to_the_carry_do_not_pile_up_in_later_bases(self):
        # the next rotation's base is folded from this journal's: the added sessions are not in it, a session removed
        # since is not added again
        hub = self.hub()
        self.quiet_first(hub)
        self.fill(hub, 30)
        carried, _ = self.carry_of(hub)
        self.assertIn("a", carried[0]["data"]["live"])
        hub = self.hub()
        hub.record("session.ended", "a", {"reason": "prompt_input_exit"})
        hub.record("session.remove_requested", "a", OWNER)
        self.assertEqual(hub.state["sessions"]["a"]["state"], "removed")
        self.talk(hub, "b", 10, "later")
        journal.rotate(self.dir, hub.state, keep=10, per_session=20)
        again = journal.read(self.path)[0]["data"]
        self.assertNotIn("a", again["state"]["sessions"])
        self.assertNotIn("a", again.get("live") or {})

    def agent_steps(self, hub, n):
        """A session waits for a helper agent: its steps go to the journal but not to the session timeline."""
        for i in range(n):
            hub.record("turn.tool", "busy", {"id": f"x{i}", "name": "Bash", "input": {}, "parent": "agent1"})
            hub.record("turn.tool_result", "busy", {"id": f"x{i}", "text": "ok"})
            hub.record("session.said", "busy", {"text": f"step {i}", "parent": "agent1"})

    def busy_history(self, hub):
        hub.record("session.requested", "busy", {"session_id": "s-b", "cwd": "/w", **OWNER})
        hub.record("session.started", "busy", {})
        hub.record("message.received", None, {"to": "busy", "text": "old order", **OWNER})
        hub.record("turn.started", "busy", {"marker": "m-busy"})
        hub.record("turn.tool", "busy", {"id": "t1", "name": "Bash", "input": {"command": "ls"}})
        hub.record("turn.tool_result", "busy", {"id": "t1", "text": "done"})
        hub.record("session.said", "busy", {"text": "own answer"})

    def test_agent_steps_do_not_push_the_sessions_own_lines_out_of_the_carry(self):
        # a session's timeline history vanished. While it waited for an agent, its last 200 events were
        # the agent's steps (they do not go to the session timeline), so after a rotation the timeline was empty
        hub = self.hub()
        self.busy_history(hub)
        self.agent_steps(hub, 150)
        journal.rotate(self.dir, hub.state, keep=10, per_session=100)
        r = views.Reader()
        r.feed_all(journal.read(self.path))
        texts = [it.get("text") or it.get("name") for it in r.timelines.get("busy", [])]
        self.assertIn("old order", texts)
        self.assertIn("own answer", texts)
        self.assertFalse(any(str(t).startswith("step ") for t in texts))

    def test_an_empty_live_feed_of_an_old_session_still_offers_the_archive(self):
        # the session timeline is empty in the live journal but had entries before: the page must show "Show earlier"
        hub = self.hub()
        self.busy_history(hub)
        self.fill(hub, 30)
        journal.rotate(self.dir, hub.state, keep=10, per_session=0)
        hub = self.hub()
        hub.record("session.requested", "fresh", {"session_id": "s-f", "cwd": "/w", **OWNER})
        r = views.Reader()
        r.feed_all(journal.read(self.path))
        self.assertNotIn("busy", r.timelines)
        self.assertTrue(r.timeline("busy")["older"])
        self.assertFalse(r.timeline("fresh")["older"])   # born in this journal: nothing earlier

    def test_a_removed_session_history_is_not_carried(self):
        # 10.10: 112 of 140 sessions in the state were removed, yet the rotation carried PER_SESSION events for each:
        # a 16 MB tail out of 21 MB
        hub = self.hub()
        hub.record("session.requested", "gone", {"session_id": "s-g", "cwd": "/w", **OWNER})
        hub.record("session.started", "gone", {})
        hub.record("message.received", None, {"to": "gone", "text": "old order", **OWNER})
        hub.record("session.ended", "gone", {"reason": "prompt_input_exit"})
        hub.record("session.remove_requested", "gone", OWNER)
        self.assertEqual(hub.state["sessions"]["gone"]["state"], "removed")
        self.fill(hub, 30)
        journal.rotate(self.dir, hub.state, keep=10)
        r = views.Reader()
        r.feed_all(journal.read(self.path))
        self.assertNotIn("old order", [it.get("text") for it in r.timelines.get("gone", [])])
        self.assertEqual(reducer.replay(journal.read(self.path))["sessions"].keys(), hub.state["sessions"].keys())

    def test_a_rotation_that_cannot_shrink_the_journal_does_not_repeat(self):
        # 10.10: right after a rotation the new journal was 21.4 MB with a 20 MiB limit; every next event rotated it
        # again, and in 13 hours ~5000 identical copies, 120 GB, landed in the archive
        hub = self.hub()
        self.fill(hub, 30)
        for i in range(200):
            hub.record("turn.tool", "a", {"id": f"t{i}", "name": "Bash", "input": {"command": "x" * 300}})
        limit = os.path.getsize(self.path) // 2           # the whole journal is the tail: after rotation it is over the limit
        archive = os.path.join(self.dir, journal.ARCHIVE)
        hub.rotate_bytes = limit
        hub.rotate_if_big()
        self.assertEqual(len(os.listdir(archive)), 1)
        self.assertGreater(os.path.getsize(self.path), limit)
        hub.record("message.received", None, {"to": "a", "text": "more", **OWNER})
        hub.rotate_if_big()
        self.assertEqual(len(os.listdir(archive)), 1)     # on the fly: no repeat
        again = Hub(self.dir, NullHost(), registry_dir=self.dir, rotate_bytes=limit)
        self.assertEqual(len(os.listdir(archive)), 1)     # nor at start
        for i in range(200):                              # the journal grew by over half the limit: allowed again
            again.record("turn.tool", "a", {"id": f"u{i}", "name": "Bash", "input": {"command": "y" * 300}})
        again.rotate_if_big()
        self.assertEqual(len(os.listdir(archive)), 2)

    def test_a_big_state_does_not_fill_the_archive_with_snapshots(self):
        # 31.10: the state was 23 MB (thousands of removed sessions) and a snapshot went in every 2000 events (~3 MB): an
        # archive was 82 MB, of it 73 MB three snapshots and 3 MB new events — the periodic snapshot itself pushed the
        # journal over the threshold (carry + "rotate" snapshot 30 MB, + half the limit), and the rotation wrote one more
        # snapshot into the old journal before leaving: 37 rotations a day, 3 GB of archive
        from core import daemon
        hub = self.hub()
        for i in range(60):   # a state far heavier than a run of events between snapshots
            hub.record("session.requested", f"s{i}", {"session_id": f"id-{i}", "cwd": "/w/" + "x" * 2000, **OWNER})
        self.fill(hub, 2)
        every, daemon.SNAPSHOT_EVERY = daemon.SNAPSHOT_EVERY, 20
        keep, journal.KEEP = journal.KEEP, 10
        try:
            hub.rotate_bytes = 4 * os.path.getsize(journal.os.path.join(self.dir, journal.STATE_FILE))
            hub.carried = 0
            for i in range(3000):   # as in real life: session steps between the ticks
                hub.record("turn.tool", "a", {"id": f"t{i}", "name": "Bash", "input": {"command": "x" * 300}})
                hub.rotate_if_big()
        finally:
            daemon.SNAPSHOT_EVERY, journal.KEEP = every, keep
        archives = journal.archives(self.dir)
        self.assertGreater(len(archives), 1)
        own = []
        for path in archives:
            events = journal.read(path)
            at = next((i for i, e in enumerate(events) if (e.get("data") or {}).get("why") == "rotate"), -1)
            full = [e["data"]["why"] for e in events if e["type"] == "core.snapshot" and e["data"]["why"] != "rotate-start"]
            self.assertLessEqual(len(full), 1, (path, full))   # one full snapshot per archive
            own += [e["seq"] for e in events[at + 1:]]
        live = journal.read(self.path)
        at = next(i for i, e in enumerate(live) if (e.get("data") or {}).get("why") == "rotate")
        own += [e["seq"] for e in live[at + 1:] if e["type"] != "core.snapshot"]
        self.assertEqual(len(own), len(set(own)))   # every event once past the carries
        self.assertEqual(reducer.replay(live)["sessions"].keys(), hub.state["sessions"].keys())

    def test_a_small_state_is_still_snapshotted_every_snapshot_every_events(self):
        # the fold of a restart after a crash starts no further back than SNAPSHOT_EVERY events while snapshots are cheap
        from core import daemon
        hub = self.hub()
        self.fill(hub, 2)
        every, daemon.SNAPSHOT_EVERY = daemon.SNAPSHOT_EVERY, 20
        try:
            for i in range(50):
                hub.record("turn.tool", "a", {"id": f"t{i}", "name": "Bash", "input": {"command": "x" * 300}})
        finally:
            daemon.SNAPSHOT_EVERY = every
        whys = [e["data"]["why"] for e in journal.read(self.path) if e["type"] == "core.snapshot"]
        self.assertEqual(whys, ["periodic", "periodic"])

    def test_a_rotation_that_cannot_shrink_the_journal_is_logged_on_start_too(self):
        import contextlib
        import io
        hub = self.hub()
        self.fill(hub, 30)
        limit = os.path.getsize(self.path) // 2           # the whole journal is the tail: after rotation it is over the limit
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            Hub(self.dir, NullHost(), registry_dir=self.dir, rotate_bytes=limit)
        self.assertEqual(len(os.listdir(os.path.join(self.dir, journal.ARCHIVE))), 1)
        self.assertIn("above the threshold", out.getvalue())

    def test_tail_replay_does_not_leave_a_phantom_in_another_session_queue(self):
        # 09.10: the hub page showed "Queued · 15" with "no session backend", though that session was alive and busy.
        # After a rotation the journal tail lands on an old base (a snapshot before the first carried event) that does
        # not have this session yet: a scheduled check in the timeline fold became a "no such session" message to the
        # hub, with the same number as the real one in the session queue; after a real snapshot the hub row looked
        # "queued" and was never cleared
        import time
        hub = self.hub()
        hub.record("session.requested", "hub", {"session_id": "s-h", "cwd": "/h", "kind": "hub", **OWNER})
        hub.record("session.started", "hub", {})
        hub.record("session.requested", "quiet", {"session_id": "s-q", "cwd": "/w", **OWNER})
        hub.record("session.started", "quiet", {})
        hub.record("message.received", None, {"to": "quiet", "text": "old order", **OWNER})
        self.fill(hub, 30)                                   # "a" appeared after the timeline base and talked a lot
        hub.record("turn.started", "a", {"marker": None})    # busy: the check goes to its queue
        at = round(time.time()) + 30
        hub.record("schedule.set", "a-wait-ab12-1", {"session": "a", "at": at, "prompt": "[waiting for reply] x",
                                                     "channel": "session", "owner": False, "sender": "a"})
        hub.record("schedule.due", "a-wait-ab12-1", {"slot": at})
        (mid,) = [k for k, m in hub.state["messages"].items() if m.get("schedule")]
        self.assertEqual(hub.state["messages"][mid]["session"], "a")
        journal.rotate(self.dir, hub.state, keep=3, per_session=3)
        r = views.Reader()
        r.feed_all(journal.read(self.path))
        self.assertEqual([it["id"] for it in r.timelines.get("hub", []) if it.get("id") == mid], [])
        self.assertEqual(r.state["messages"][mid]["state"], "queued")

    def test_an_old_rotation_is_backfilled_from_its_archive(self):
        hub = self.hub()
        hub.record("session.requested", "quiet", {"session_id": "s-q", "cwd": "/w", **OWNER})
        hub.record("session.started", "quiet", {})
        hub.record("message.received", None, {"to": "quiet", "text": "old order", **OWNER})
        self.fill(hub, 30)
        journal.rotate(self.dir, hub.state, keep=10, per_session=0)
        with open(self.path) as f:                           # like the 01.10 rotation: no session history and no marker
            lines = f.readlines()
        first = json.loads(lines[0])
        del first["data"]["per_session"]
        with open(self.path, "w") as f:
            f.writelines([json.dumps(first, ensure_ascii=False) + "\n"] + lines[1:])
        self.assertTrue(journal.needs_backfill(self.dir))
        tail = Tail(self.path)
        tail.poll()
        self.assertNotIn("old order", [it.get("text") for it in tail.reader.timelines.get("quiet", [])])
        again = self.hub()                                   # hubd takes it from the archive at start
        self.assertFalse(journal.needs_backfill(self.dir))
        tail.poll()   # the carry also came from an older archive the page never read: do not continue, start over
        self.assertIn("old order", [it.get("text") for it in tail.reader.timelines.get("quiet", [])])
        r = views.Reader()
        r.feed_all(journal.read(self.path))
        self.assertIn("old order", [it.get("text") for it in r.timelines.get("quiet", [])])
        self.assertEqual(again.state["sessions"].keys(), hub.state["sessions"].keys())
        self.assertEqual(len(os.listdir(os.path.join(self.dir, journal.ARCHIVE))), 2)   # both journals are in the archive


def own_events(e):
    """The events a session's share counted before rows routed to a feed were carried too: the message to it, the
    task to it, its own events."""
    d = e.get("data") or {}
    if e["type"] == "message.received":
        return d.get("to")
    if e["type"] == "delegation.created":
        return d.get("session")
    return e.get("entity")


class Routed(unittest.TestCase):
    """A rotation carries every row a live feed shows after its start, whoever's event made it (the feed routing of
    views.Reader), and a session's share still counts only its own events."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="rotate-")
        self.path = os.path.join(self.dir, "journal.jsonl")
        self.addCleanup(platforms.current.rmtree, self.dir)

    def rotated(self, events, state, per_session):
        with open(self.path, "w", encoding="utf-8") as f:
            f.writelines(json.dumps(e) + "\n" for e in events)
        before = views.Reader()
        before.feed_all(events)
        self.assertTrue(journal.rotate(self.dir, state, keep=1, per_session=per_session))
        after = views.Reader()
        after.feed_all(journal.read(self.path))
        rows = lambda r, name: [it["seq"] for it in r.timelines.get(name, [])]  # noqa: E731
        return {name: (rows(before, name), rows(after, name)) for name in state["sessions"]}

    def test_every_live_feed_keeps_its_rows_after_its_start_through_a_rotation(self):
        # review: a mini-hub executor's file shows in the mini-hub's feed, a decision the owner withdrew from the
        # terminal in the feed of the session that made it, "task for X" in the setter's feed — none was the event's
        # own session (session_of), so the rotation dropped the row or the feed's start was cut after it
        from tests import test_minihub_bus as bus
        h = bus.Base("raised")
        h.setUp()
        h.raised()                                                         # docs set notes a task; notes raised notes-ci
        task = next(e["seq"] for e in h.events if e["type"] == "delegation.created")   # docs -> notes
        h.ev("turn.started", "api-x", marker=None)
        h.ev("turn.result", "api-x", text="kept")
        h.ev("owner.decided", None, text="cache on disk", **bus.by("api-x"))
        decided = h.seq
        h.ev("turn.result", "notes", text="on it")
        h.ev("owner.file", None, path="/tmp/shot.png", caption="x", **bus.by("notes-ci"))
        sent = h.seq
        h.ev("owner.decided_revoked", None, seq=decided, channel="cli", owner=True)   # from the terminal: no sender
        revoked = h.seq
        h.ev("turn.stopped", "api-x")
        h.ev("message.received", None, to="docs", text="go on", **bus.OWNER)
        for i in range(4):                                                 # the executor's own share moves past the file
            h.ev("turn.tool", "notes-ci", id=f"t{i}", name="Bash", input={"command": "ls"})
        h.ev("turn.stopped", "notes")
        h.ev("turn.started", "hub", marker=None)   # the hub's share is recent too: the pre-tail state knows every session
        h.ev("turn.stopped", "hub")
        feeds = self.rotated(h.events, h.st, per_session=2)
        for name, (before, after) in feeds.items():
            self.assertTrue(after or not before, name)
            self.assertEqual(after, [s for s in before if s >= after[0]] if after else [], name)
        self.assertIn(sent, feeds["notes"][1])
        self.assertIn(revoked, feeds["api-x"][1])
        self.assertIn(task, feeds["docs"][1])

    def test_a_sessions_share_counts_only_its_own_events(self):
        # review: rows routed to a feed (files, decisions, tasks) counted in the share of 200 too — a week of files
        # pushed 91 of the session's own rows out of the live feed into the history; they are carried on top of it
        hub = Hub(self.dir, NullHost(), registry_dir=self.dir)
        hub.record("session.requested", "a", {"session_id": "s-a", "cwd": "/w", **OWNER})
        hub.record("session.started", "a", {})
        for i in range(6):
            hub.record("message.received", None, {"to": "a", "text": f"errand {i}", **OWNER})
            hub.record("owner.file", None, {"path": f"/tmp/{i}.png", "caption": "x", "channel": "session",
                                            "owner": False, "sender": "a"})
        hub.snapshot("stop")
        journal.rotate(self.dir, reducer.replay(journal.read(self.path)), keep=1, per_session=4)
        carried = journal.read(self.path)[1:-1]
        self.assertEqual(len([e for e in carried if own_events(e) == "a"]), 4)
        # the files after its last own event left behind (lo): the one just before its share is no hole in the feed
        self.assertEqual(len([e for e in carried if e["type"] == "owner.file"]), 5)


class Routes(unittest.TestCase):
    """hubd knows, as it folds, where each row goes (review of the rotation's routing): a row routed into another
    session's feed survives restarts and rotations, its feed keeps a continuous history, and the row reads the same on
    the shortened journal."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="rotate-")
        self.path = os.path.join(self.dir, "journal.jsonl")
        self.addCleanup(platforms.current.rmtree, self.dir)

    def hub(self):
        return Hub(self.dir, NullHost(), registry_dir=self.dir)

    def cold(self):
        r = views.Reader()
        r.feed_all(journal.read(self.path))
        return r

    def notes(self, r, name="hub"):
        return [it["text"] for it in r.timelines.get(name, []) if it.get("kind") == "notify"]

    def quiet_hub(self):
        hub = self.hub()
        hub.record("session.requested", "hub", {"session_id": "s-h", "cwd": "/h", "kind": "hub", **OWNER})
        hub.record("session.started", "hub", {})
        hub.record("owner.notify", None, {"title": "maps", "text": "tiles ready", "channel": "plugin", "owner": False,
                                          "sender": "core"})   # a row in the quiet hub's feed, not its own event
        hub.record("message.received", None, {"to": "hub", "text": "thanks", **OWNER})
        return hub

    def busy(self, hub, n):
        hub.record("session.requested", "a", {"session_id": "s-a", "cwd": "/w", **OWNER})
        hub.record("session.started", "a", {})
        for i in range(n):
            hub.record("turn.started", "a", {"marker": None})
            hub.record("turn.stopped", "a", {})

    @mock.patch.object(journal, "PER_SESSION", 5)
    @mock.patch.object(journal, "KEEP", 3)
    def test_a_routed_row_of_a_quiet_feed_survives_restarts_and_two_rotations(self):
        for saved in (True, False):
            with self.subTest(state_file=saved):
                self.setUp()
                hub = self.quiet_hub()
                self.busy(hub, 20)
                hub.save_state()
                if not saved:
                    os.unlink(os.path.join(self.dir, journal.STATE_FILE))
                for _ in range(2):   # restart, rotation (state.json is gone after it), restart again
                    hub = self.hub()
                    hub.rotate(hub.state)
                    self.busy(hub, 5)
                self.assertEqual(self.notes(self.cold()), ["tiles ready"])

    @mock.patch.object(journal, "PER_SESSION", 5)
    @mock.patch.object(journal, "KEEP", 3)
    def test_a_routed_row_survives_the_rotation_hubd_makes_at_start(self):
        hub = self.quiet_hub()
        self.busy(hub, 20)
        hub.save_state()
        with mock.patch.object(Hub, "too_big", lambda self, size: True):
            self.hub()                            # over the threshold already: rotated at start, before the usual load
        with mock.patch.object(Hub, "too_big", lambda self, size: True):
            self.hub()                            # and once more
        self.assertEqual(self.notes(self.cold()), ["tiles ready"])

    def test_a_feeds_rows_before_its_first_own_event_are_kept_and_not_repeated(self):
        # review: notify #2 into the hub's feed, the hub's own words #3, another session from #4, the common tail from
        # #4 — before the rotation the hub's feed was [2, 3], after it [3]: its start came from its first own event
        hub = self.quiet_hub()
        self.busy(hub, 3)
        before = self.cold()
        self.assertTrue(journal.rotate(self.dir, hub.state, keep=3, per_session=5))
        after = self.cold()
        rows = lambda r: [it["seq"] for it in r.timelines.get("hub", [])]  # noqa: E731
        self.assertEqual(rows(after), rows(before))
        self.assertEqual(self.notes(after), ["tiles ready"])

    def hub_with_a_note_between_its_own_words(self):
        """The hub's own words #a, a note into its feed, its own words #b, #c, #d — the share of 2 is #c, #d: #b is the
        hub's own row that is not carried, between the note and the share."""
        hub = self.hub()
        hub.record("session.requested", "hub", {"session_id": "s-h", "cwd": "/h", "kind": "hub", **OWNER})
        hub.record("session.started", "hub", {})
        hub.record("message.received", None, {"to": "hub", "text": "a", **OWNER})
        hub.record("owner.notify", None, {"title": "maps", "text": "tiles ready", "channel": "plugin", "owner": False,
                                          "sender": "core"})
        for text in "bcd":
            hub.record("message.received", None, {"to": "hub", "text": text, **OWNER})
        return hub

    def assert_no_hole(self, before, after, name="hub"):
        """What the feed shows after the rotation is all it showed before from its first row on: the page's "older"
        loads only rows older than the first shown one (history.older, seq < before), so a row missing inside is lost."""
        rows = lambda r: [it["seq"] for it in r.timelines.get(name, [])]  # noqa: E731
        self.assertTrue(rows(after))
        self.assertEqual(rows(after), [s for s in rows(before) if s >= rows(after)[0]])

    @mock.patch.object(journal, "PER_SESSION", 2)
    @mock.patch.object(journal, "KEEP", 1)
    def test_a_kept_row_below_the_share_does_not_leave_a_hole_through_two_rotations(self):
        # review v4, blocker 1: a kept foreign row below the share's start, the feed's own row #b between them not
        # carried — the cold feed showed the note, #c, #d and #b was lost: older loads only rows below the note
        hub = self.hub_with_a_note_between_its_own_words()
        self.busy(hub, 4)
        before = self.cold()
        for _ in range(2):
            hub = self.hub()
            hub.rotate(hub.state)
            self.assert_no_hole(before, self.cold())

    @mock.patch.object(journal, "PER_SESSION", 2)
    @mock.patch.object(journal, "KEEP", 50)
    def test_a_feed_inside_the_common_tail_keeps_its_own_rows_below_the_share(self):
        # review v4, blocker 1: the share's start lies inside the common tail — the own rows between the tail's start
        # and the share are carried and shown, as on main, together with the kept note
        hub = self.hub_with_a_note_between_its_own_words()
        self.busy(hub, 4)
        before = self.cold()
        self.assertTrue(journal.rotate(self.dir, hub.state, keep=journal.KEEP, per_session=journal.PER_SESSION))
        after = self.cold()
        self.assert_no_hole(before, after)
        self.assertEqual([it["seq"] for it in after.timelines["hub"]], [it["seq"] for it in before.timelines["hub"]])

    def as_an_old_core(self):
        """The journal as the core before feed routes reads it: the rotation's snapshot without anything feed routes
        add (a rollback after the rotation) — that core starts a feed at its first carried own event."""
        path = os.path.join(self.dir, "old.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for e in journal.read(self.path):
                if e["type"] == "core.snapshot" and (e.get("data") or {}).get("why") == "rotate-start":
                    e = {**e, "data": {k: v for k, v in e["data"].items() if k not in ROUTES_HEAD}}
                f.write(json.dumps(e) + "\n")
        r = views.Reader()
        r.feed_all(journal.read(path))
        return r

    def busy_b(self, hub):
        hub.record("session.requested", "b", {"session_id": "s-b", "cwd": "/b", **OWNER})
        hub.record("session.started", "b", {})
        for text in "123":
            hub.record("message.received", None, {"to": "b", "text": text, **OWNER})

    @mock.patch.object(journal, "PER_SESSION", 2)
    @mock.patch.object(journal, "KEEP", 1)
    def test_a_rolled_back_core_reads_the_rotation_without_a_hole(self):
        # review v4, blocker 2: a task for "a" is a's own event and a row in the setter's feed. Carried only for that row,
        # it lowered a's feed on the old core to the task, over a's own words #x, #y that were not carried
        hub = self.hub()
        for name, sid in (("hub", "s-h"), ("a", "s-a")):
            hub.record("session.requested", name, {"session_id": sid, "cwd": "/" + name, **OWNER})
            hub.record("session.started", name, {})
        hub.record("message.received", None, {"to": "hub", "text": "map it", **OWNER})
        first = max(hub.state["messages"], key=lambda m: hub.state["messages"][m]["created"])
        hub.record("delegation.created", None, {"session": "a", "for": first, "context": "map", **OWNER})
        for text in "xyzw":   # a's share of 2 is #z, #w
            hub.record("message.received", None, {"to": "a", "text": text, **OWNER})
        self.busy_b(hub)   # the common tail holds none of a's rows: a's feed starts at its share
        before = self.cold()
        whose = {e["seq"]: journal.session_of(e) for e in journal.read(self.path)}
        self.assertTrue(journal.rotate(self.dir, hub.state, keep=journal.KEEP, per_session=journal.PER_SESSION))
        new, old = self.cold(), self.as_an_old_core()
        for name in ("hub", "a"):
            with self.subTest(core="new", feed=name):
                self.assert_no_hole(before, new, name)
            with self.subTest(core="old", feed=name):
                # the old core reads as main does: a foreign row of an event not carried may be missing there, as on
                # main; the feed's own rows from its first shown one on are all there
                shown = [it["seq"] for it in old.timelines.get(name, [])]
                own = [it["seq"] for it in before.timelines.get(name, []) if whose.get(it["seq"]) == name]
                self.assertTrue(shown)
                self.assertEqual([s for s in shown if whose.get(s) == name], [s for s in own if s >= shown[0]])


if __name__ == "__main__":
    unittest.main()
