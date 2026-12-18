"""The files library (core/library.py): which files of which chats it gathers from the feed rows, its
archive sides (made once, made again when the parse is, never published over a scrub), the live journal's rows the
page's reader drops later, and no repeats across sources."""
import tests  # noqa: F401 — do not see the machine's settings
import json
import os
import tempfile
import unittest
from unittest import mock

import platforms
from core import history, journal, library, scrub, views
from core.daemon import Hub
from core.tail import Tail
from tests.test_snapshot import NullHost

OWNER = {"channel": "web", "owner": True}


def events(raw):
    return [{"seq": i, "ts": r.get("t", i), "src": "test", "type": r["type"], "entity": r.get("entity"),
             "data": r.get("data", {})} for i, r in enumerate(raw, 1)]


START = [
    {"type": "session.requested", "entity": "maps", "data": {"session_id": "s", "cwd": "/home/x/maps"}},
    {"type": "session.started", "entity": "maps", "data": {"session_id": "s"}},
]


def feed(raw):
    r = views.Reader()
    for ev in events(START + raw):
        r.feed(ev)
    return r


class Paths(unittest.TestCase):
    def test_a_path_is_taken_whole(self):
        # views.file_pattern only answers "is there a path in the line": it stops at the first dot
        cases = {
            "see ~/.hub-core/specs/d1/spec.md.": "~/.hub-core/specs/d1/spec.md",
            "/project/.claude/worktrees/foo/file.png": "/project/.claude/worktrees/foo/file.png",
            "(/tmp/report.v2.pdf)": "/tmp/report.v2.pdf",
            "`/project/a.test.ts`": "/project/a.test.ts",
        }
        for text, want in cases.items():
            self.assertEqual(library.paths(text), [want], text)

    def test_a_windows_path(self):
        self.assertEqual(library.paths("Saved to C:\\work\\cmp.xlsx and D:/out/a.png."),
                         ["C:\\work\\cmp.xlsx", "D:/out/a.png"])

    def test_several_paths_each_once(self):
        text = "Before /home/x/a.png and after /home/x/b.png; again /home/x/a.png"
        self.assertEqual(library.paths(text), ["/home/x/a.png", "/home/x/b.png"])

    def test_a_relative_path_or_an_address_is_not_one(self):
        self.assertEqual(library.paths("docs/plan.md and https://example.com/x.html"), [])

    def test_a_folder_is_not_cut_to_a_file(self):
        # a real answer: "the dossier is in ~/.hub-core/sandbox/qa2" gave "~/.hub"
        self.assertEqual(library.paths("the dossier is in ~/.hub-core/sandbox/qa2 now"), [])

    def test_other_paths_leave_the_caption(self):
        text = "Whole review: /home/x/a.md, the backend data: /home/x/repo"
        self.assertEqual(library.caption_of(text, "/home/x/a.md"), "Whole review: the backend data")

    def test_the_caption_is_the_sentence_without_the_path(self):
        text = "Done.\nThe comparison before and after: /home/x/cmp.png. Next I compress."
        self.assertEqual(library.caption_of(text, "/home/x/cmp.png"), "The comparison before and after")

    def test_a_path_inside_the_words_is_its_name(self):
        # a real answer: "the sample is in `<path>`, the draft is in `<path>`" read "the sample is in, the draft is in"
        text = "The event sample is in `/home/x/r7/ev.jsonl`, the draft is in `/home/x/r7/draft_v2.md`."
        self.assertEqual(library.caption_of(text, "/home/x/r7/ev.jsonl"), "The event sample is in ev.jsonl, the draft is in draft_v2.md")
        self.assertEqual(library.caption_of(text, "/home/x/r7/draft_v2.md"), "The event sample is in ev.jsonl, the draft is in draft_v2.md")
        self.assertEqual(library.caption_of("Saved the logs to /home/x/run/, the chart: /home/x/c.png", "/home/x/c.png"),
                         "Saved the logs to run, the chart")

    def test_a_path_alone_takes_the_line_before(self):
        text = "## Tile load times\n\n`/home/x/load.csv`"
        self.assertEqual(library.caption_of(text, "/home/x/load.csv"), "Tile load times")

    def test_the_owners_words_without_labels(self):
        self.assertEqual(library.first_line("[Image #1] Why did the button move?\nmore"), "Why did the button move?")

    def test_a_long_caption_is_cut(self):
        got = library.caption_of("x" * 300 + " /home/x/a.md", "/home/x/a.md")
        self.assertLessEqual(len(got), library.CAPTION)

    def test_kinds(self):
        self.assertEqual(library.kind_of("a.PNG"), "image")
        self.assertEqual(library.kind_of("notes.md"), "doc")
        self.assertEqual(library.kind_of("x.py"), "code")
        self.assertEqual(library.kind_of("t.csv"), "table")
        self.assertEqual(library.kind_of("v.mov"), "media")
        self.assertEqual(library.kind_of("blob", "image/jpeg"), "image")
        self.assertEqual(library.kind_of("a.zip"), "other")

    def test_secrets_and_instructions_are_never_gathered(self):
        for p in ("/home/x/.env", "/home/x/.env.local", "/home/x/keys.ejson", "/home/x/id.pem", "/home/x/AGENTS.md",
                  "/home/x/CLAUDE.md"):
            self.assertTrue(library.skipped(p), p)
        self.assertFalse(library.skipped("/home/x/environment.md"))


class FromFeeds(unittest.TestCase):
    def apps(self, r, name="maps"):
        return [a for a in library.of_feeds(r.timelines) if a["session"] == name]

    def test_a_sent_file_is_its_source_shown_by_its_copy(self):
        r = feed([{"type": "owner.file", "data": {"path": "/s/attachments/ab/r.pdf", "source": "/home/x/r.pdf",
                                                    "caption": "Prices for the week", "channel": "session",
                                                    "sender": "maps"}}])
        (a,) = self.apps(r)
        self.assertEqual((a["how"], a["key"], a["path"], a["copy"]), ("sent", "/home/x/r.pdf", "/s/attachments/ab/r.pdf",
                                                                      "/s/attachments/ab/r.pdf"))
        self.assertEqual(a["caption"], "Prices for the week")

    def test_an_attachment_carries_the_owners_words(self):
        r = feed([{"type": "message.received", "data": {"to": "maps", "text": "Why did it move? [Image #1]",
                   "attachments": [{"path": "/s/attachments/cd/shot.png", "name": "shot.png", "mime": "image/png",
                                    "size": 10}], **OWNER}}])
        (a,) = self.apps(r)
        self.assertEqual((a["how"], a["key"], a["caption"], a["mime"]), ("attached", "/s/attachments/cd/shot.png",
                                                                         "Why did it move?", "image/png"))

    def test_a_named_path_in_the_answer(self):
        r = feed([{"type": "session.said", "entity": "maps", "data": {"text": "Before and after: /home/x/cmp.v2.png"}}])
        (a,) = self.apps(r)
        self.assertEqual((a["how"], a["key"], a["caption"]), ("linked", "/home/x/cmp.v2.png", "Before and after"))

    def test_a_write_counts_only_when_done(self):
        r = feed([
            {"type": "turn.tool", "entity": "maps", "data": {"id": "t1", "name": "Write", "input": {"file_path": "/home/x/a.csv"}}},
            {"type": "turn.tool_result", "entity": "maps", "data": {"id": "t1", "text": "ok"}},
            {"type": "turn.tool", "entity": "maps", "data": {"id": "t2", "name": "Write", "input": {"file_path": "/home/x/b.csv"}}},
            {"type": "turn.tool_result", "entity": "maps", "data": {"id": "t2", "text": "denied", "error": True}},
            {"type": "turn.tool", "entity": "maps", "data": {"id": "t3", "name": "Edit", "input": {"file_path": "/home/x/c.py"}}},
            {"type": "turn.tool_result", "entity": "maps", "data": {"id": "t3", "text": "ok"}},
        ])
        self.assertEqual([(a["how"], a["key"]) for a in self.apps(r)], [("written", "/home/x/a.csv")])

    def test_an_executors_reply_names_who_wrote_it(self):
        row = {"seq": 5, "ts": 5, "kind": "reply", "from": "maps-fix", "text": "Fixed: /home/x/fix.md"}
        (a,) = library.appearances("maps", row)
        self.assertEqual((a["session"], a["by"], a["key"]), ("maps", "maps-fix", "/home/x/fix.md"))

    def test_a_group_members_attachment_is_theirs(self):
        row = {"seq": 6, "ts": 6, "kind": "in", "text": "look", "member": {"name": "Theo"},
               "attachments": [{"path": "/s/attachments/ef/a.jpg", "name": "a.jpg"}]}
        (a,) = library.appearances("maps", row)
        self.assertEqual((a["how"], a["by"]), ("member", "Theo"))

    def test_a_secret_named_in_words_is_left_out(self):
        r = feed([{"type": "session.said", "entity": "maps", "data": {"text": "Keys in /home/x/.env and notes /home/x/n.md"}}])
        self.assertEqual([a["key"] for a in self.apps(r)], ["/home/x/n.md"])


class Journal(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="library-")
        self.hub = Hub(self.dir, NullHost(), registry_dir=self.dir)
        self.hub.record("session.requested", "maps", {"session_id": "s", "cwd": "/home/x/maps", **OWNER})
        self.hub.record("session.started", "maps", {})

    def tearDown(self):
        platforms.current.rmtree(self.dir)

    def send(self, i):
        self.hub.record("owner.file", None, {"path": f"/home/x/f{i}.png", "caption": f"file {i}", "channel": "session",
                                             "sender": "maps", "owner": False})

    def say(self, n, start=0):
        for i in range(start, start + n):
            self.hub.record("message.received", None, {"to": "maps", "text": f"errand {i}", **OWNER})

    def archive(self):
        journal.rotate(self.dir, self.hub.state, keep=5, per_session=5)
        self.hub = Hub(self.dir, NullHost(), registry_dir=self.dir)
        (path,) = journal.archives(self.dir)
        history.History(self.dir).build_all()
        return path

    def keys(self, apps):
        return sorted(a["key"] for a in apps)

    def lib(self):
        """A library already asked (the page's reader hands it rows from then on)."""
        lib = library.Library(self.dir)
        lib.wanted = True
        return lib

    def test_rows_before_the_first_question_are_not_kept(self):
        """Its read of the whole live journal, made at the first question, has them; nothing piles up meanwhile."""
        lib = library.Library(self.dir)
        lib.rows([("maps", {"seq": 3, "ts": 3, "kind": "out", "text": "a /home/x/a.md"})])
        self.assertEqual(lib.hooked, [])

    def test_a_write_running_at_the_first_question_counts_when_it_ends(self):
        """The live read made at the first question saw it running; no new row comes when it ends."""
        lib = library.Library(self.dir)
        row = {"seq": 4, "ts": 4, "kind": "tool", "id": "t1", "name": "Write", "status": "running",
               "input": {"file_path": "/home/x/big.csv"}}
        lib.rows([("maps", row)])
        lib.wanted = True
        row["status"] = "done"
        self.assertEqual(self.keys(lib.all()), ["/home/x/big.csv"])

    def test_rows_handed_over_again_are_kept_once(self):
        lib = self.lib()
        row = ("maps", {"seq": 3, "ts": 3, "kind": "out", "text": "a /home/x/a.md"})
        lib.rows([row])
        lib.rows([row])   # the reader read the journal from its start again (a language change)
        self.assertEqual(len(lib.hooked), 1)

    def test_an_archive_side_is_its_parses_files(self):
        self.send(1)
        self.say(20)
        path = self.archive()
        self.assertIsNone(library.read_side(path))
        self.assertTrue(library.build_side(path))
        self.assertEqual(self.keys(library.read_side(path)), ["/home/x/f1.png"])

    def test_a_parse_made_again_makes_the_side_stale(self):
        self.send(1)
        path = self.archive()
        library.build_side(path)
        with open(path + history.CACHE, encoding="utf-8") as f:
            parse = json.load(f)
        history._write(path, parse)   # scrub or a new history version replaces the parse
        self.assertIsNone(library.read_side(path))

    def test_a_scrub_between_reading_and_writing_publishes_nothing(self):
        self.send(1)
        path = self.archive()
        real = library.stamp
        calls = []

        def moving(p):
            calls.append(p)
            got = real(p)
            return got if len(calls) == 1 else got and [*got[:2], got[2] + 1, *got[3:]]
        with mock.patch.object(library, "stamp", moving):
            self.assertFalse(library.build_side(path))
        self.assertFalse(os.path.exists(path + library.SIDE))

    def test_a_side_of_an_earlier_version_shows_its_files_until_it_is_made_again(self):
        """A new appearance version (a caption read anew) makes every side again in the background; meanwhile the old
        side's files stay on screen and the archive counts as read — hundreds of archives are not minutes of nothing."""
        self.send(1)
        path = self.archive()
        library.build_side(path)
        with open(path + library.SIDE, encoding="utf-8") as f:
            side = json.load(f)
        side["v"] = library.VERSION - 1
        side["apps"][0]["caption"] = "said before"
        with open(path + library.SIDE, "w", encoding="utf-8") as f:
            json.dump(side, f)
        lib, started = self.lib(), []
        with mock.patch.object(library.Library, "_start", lambda me: started.append(1)):
            lib.refresh()
        self.assertEqual([a["caption"] for a in lib.all()], ["said before"])
        self.assertEqual(lib.progress()[:2], (0, 1))   # the page keeps asking: the captions are not the new ones yet
        self.assertTrue(started)   # and the background is asked to make it again
        with mock.patch.object(library, "read_side", side_effect=AssertionError("read again")):
            lib.refresh()   # the old side as it was: not parsed again at every request
        self.assertEqual([a["caption"] for a in lib.all()], ["said before"])
        with mock.patch.object(library.Library, "_run", lambda me, code: library.main(*eval(code[len("library.main"):]))):
            lib._make_sides()
        self.assertEqual([a["caption"] for a in lib.all()], ["file 1"])
        lib.refresh()
        self.assertEqual([a["caption"] for a in lib.all()], ["file 1"])
        self.assertEqual(lib.progress()[:2], (1, 1))

    def test_the_sides_are_made_from_the_newest_archive_back(self):
        """The tiles are shown newest first, and the page asks again while the library gathers. Sides made oldest first,
        each one coming in put its files into the top of the list and pushed the rest down: the top of the page was
        another set of tiles at every look for a minute (hub: 85 archives). Newest first, a side coming in adds
        to the end of the list and the top stays where it is."""
        for i in (1, 2, 3):
            self.send(i)
            self.say(20, start=i * 20)
            journal.rotate(self.dir, self.hub.state, keep=5, per_session=5)
            self.hub = Hub(self.dir, NullHost(), registry_dir=self.dir)
        history.History(self.dir).build_all()
        lib, made = self.lib(), []

        def run(me, code):   # every parse is made above: a call for one would be another case than this
            self.assertTrue(code.startswith("library.main"), code)
            folder, name = eval(code[len("library.main"):])
            made.append(name)
            library.main(folder, name)
        with mock.patch.object(library.Library, "_run", run):
            lib._make_sides()
        self.assertEqual(made, lib.archives()[::-1])   # archives() — oldest first, by the last event's number
        self.assertEqual(len(made), 3)
        self.assertEqual(self.keys(lib.all()), ["/home/x/f1.png", "/home/x/f2.png", "/home/x/f3.png"])

    def test_tiles_wait_only_for_the_first_live_read(self):
        """The page holds the tiles back while the live part is on its way. Once its read failed, the tiles from the
        archives are shown — and its retry, RETRY later, must not take them back to grey boxes for as long as the
        background is busy with the sides before it tries again."""
        lib = self.lib()
        self.assertTrue(lib.live_pending())
        lib.failed["live"] = 1.0   # failed long ago: past RETRY
        self.assertFalse(lib.live_pending())
        lib.live = []
        self.assertFalse(lib.live_pending())

    def test_scrub_drops_the_side_with_the_parse(self):
        self.assertIn(library.SIDE, scrub.PARSES)

    def test_the_live_journal_parse(self):
        self.send(1)
        library.build_live(self.dir, "t1")
        self.assertEqual(self.keys(library.read_live(self.dir, "t1")), ["/home/x/f1.png"])

    def test_an_earlier_page_process_read_is_not_taken(self):
        """After a restart the page's reader hands over only new rows: a read made before misses what came between."""
        self.send(1)
        library.build_live(self.dir, "earlier")
        self.assertIsNone(library.read_live(self.dir, "now"))

    def test_the_live_read_keeps_every_row(self):
        """A file 401 rows back in a chat: the page dropped it, the library's read of the live journal keeps it."""
        self.send(1)
        with mock.patch.object(views, "TIMELINE_LIMIT", 10):
            self.say(15)
            library.build_live(self.dir, "t1")
        self.assertEqual(self.keys(library.read_live(self.dir, "t1")), ["/home/x/f1.png"])

    def test_a_row_the_page_drops_was_handed_over(self):
        """The page keeps the last rows of a chat: a file 401 rows back is gone from its feed, not from the library."""
        lib = self.lib()
        t = Tail(os.path.join(self.dir, "journal.jsonl"), page=False)
        t.rows = lib.rows
        t.poll()
        with mock.patch.object(views, "TIMELINE_LIMIT", 10):
            t.reader = views.Reader()
            t.offset = 0
            t.poll()
            self.send(1)
            t.poll()
            self.say(15)
            t.poll()
        self.assertNotIn("/home/x/f1.png", [it.get("path") for it in t.reader.timelines["maps"]])
        self.assertEqual(self.keys(lib.all()), ["/home/x/f1.png"])

    def test_no_repeats_across_sources(self):
        """The same event in an archive side, the live parse and the reader's rows (a rotation carry) — once."""
        self.send(1)
        lib = self.lib()
        t = Tail(os.path.join(self.dir, "journal.jsonl"), page=False)
        t.poll()
        t.rows = lib.rows
        self.send(2)
        t.poll()
        library.build_live(self.dir, lib.token)
        lib.live = library.read_live(self.dir, lib.token)
        self.assertEqual(self.keys(lib.all()), ["/home/x/f1.png", "/home/x/f2.png"])

    def test_a_renamed_session_has_its_files_under_the_new_name(self):
        lib = self.lib()
        lib.rows([("maps", {"seq": 3, "ts": 3, "kind": "out", "text": "Plan: /home/x/plan.md"})])
        lib.sides["a"] = (None, [{"session": "tiles", "seq": 3, "ts": 3, "how": "linked", "key": "/home/x/plan.md",
                                  "path": "/home/x/plan.md", "caption": "Plan"}])
        got = lib.all(name_of=lambda n: "tiles" if n == "maps" else n)
        self.assertEqual([(a["session"], a["key"]) for a in got], [("tiles", "/home/x/plan.md")])

    def test_a_write_counts_when_it_ends_later(self):
        lib = self.lib()
        row = {"seq": 4, "ts": 4, "kind": "tool", "id": "t1", "name": "Write", "status": "running",
               "input": {"file_path": "/home/x/out.csv"}}
        lib.rows([("maps", row)])
        self.assertEqual(lib.all(), [])
        row["status"] = "done"   # the reader updates the row in place when the result comes
        self.assertEqual(self.keys(lib.all()), ["/home/x/out.csv"])

    def test_a_scrub_drops_what_was_held(self):
        self.send(1)
        lib = self.lib()
        lib.rows([("maps", {"seq": 3, "ts": 3, "kind": "out", "text": "Token in /home/x/conf.md"})])
        self.assertEqual(library.SCRUBBED, scrub.DONE)
        with mock.patch.object(lib, "_start"):
            scrub._save_done(self.dir, {"x": 1})   # what every scrub rewrites
            lib.refresh()
        self.assertEqual(lib.all(), [])

    def test_a_scrub_removes_the_live_read_from_disk(self):
        self.send(1)
        library.build_live(self.dir, "t1")
        scrub.rotate_live(self.dir, lambda: False)
        self.assertFalse(os.path.exists(os.path.join(self.dir, library.LIVE)))

    def test_reader_rows_go_once_their_archive_side_is_read(self):
        lib = self.lib()
        lib.rows([("maps", {"seq": 3, "ts": 3, "kind": "out", "text": "a /home/x/a.md"}),
                  ("maps", {"seq": 9, "ts": 9, "kind": "out", "text": "b /home/x/b.md"})])
        lib.sides["journal-1-5.jsonl"] = (None, [])
        with lib.lock:
            lib._archived()
        self.assertEqual([a["seq"] for a in lib.hooked], [9])

    def test_a_write_ending_in_place_changes_the_generation(self):
        lib = self.lib()
        row = {"seq": 4, "ts": 4, "kind": "tool", "id": "t1", "name": "Write", "status": "running",
               "input": {"file_path": "/home/x/out.csv"}}
        lib.rows([("maps", row)])
        gen = lib.gen
        row["status"] = "done"
        lib.all()
        self.assertGreater(lib.gen, gen)

    def test_nothing_is_read_before_the_first_question(self):
        lib = library.Library(self.dir)
        with mock.patch.object(lib, "_start") as start:
            lib.refresh()
        start.assert_not_called()
        self.assertEqual(lib.progress(), (0, 0, False))


if __name__ == "__main__":
    unittest.main()
