"""A card to the owner carries the files sent to the owner for the work it asks about, under "Files".

The case (a journal of 02.12, texts neutral): an executor sent the owner a PDF with `hub send-file` and told its lead
"sent it as a file"; the lead asked "which set to order?" in a card, and the owner searched the chat for the PDF. The core
keeps what a session sends the owner on the task of its turn (and on the session); a card carries the files of the tasks
its helpers reported on in this turn and the files the session itself sent in this turn (req["results"],
core/cardresults.py); the page and Telegram show them under the question.

Not on the card: the addresses and paths a helper's report names (a research hands in the dozens of pages it read: they
are its sources, not what the owner is asked about), what came in an earlier turn, what the question already names, what
a session that does not work for it or the owner sent. A card kept in the state from before (addresses in its results)
shows only its files."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from core import cardresults, i18n, reducer, views

OWNER = {"channel": "web", "owner": True}
DONE = "Script v2 is ready: `/home/x/proj/Script/script-v2.md`, the timeline https://example.com/script/v2. " \
       "Sources: https://example.com/a, https://example.com/b/rules, `/home/x/proj/notes`."
ACCEPT = {"questions": [{"question": "Script v2 is in. Do you accept it?", "multiSelect": False,
                         "options": [{"label": "Accept"}, {"label": "Needs edits"}]}]}


class CardResults(unittest.TestCase):
    def setUp(self):
        self.st, self.seq = reducer.empty(), 0
        for n, kind in (("hub", "hub"), ("lead", "work"), ("writer", "work"), ("other", "work")):
            self.ev("session.requested", n, cwd="/w", session_id=f"s-{n}", kind=kind, **OWNER)
            self.ev("session.started", n)
        m = self.ev("message.received", None, to="lead", text="make the script", **OWNER)
        self.ev("turn.started", "lead", marker=f"m{m}")
        self.ev("delegation.created", None, session="writer", for_session="lead", context="write script v2",
                channel="session", owner=False, sender="lead")
        self.ev("turn.result", "lead", text="gave it to the writer")

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type,
                                                   "entity": entity, "data": data})
        self.assertIsNone(why, f"{type} refused: {why}")
        return self.seq

    def hand_in(self, text=DONE, sender="writer"):
        """A session's message to the lead; the lead's turn on it starts."""
        m = self.ev("message.received", None, to="lead", text=text, channel="session", owner=False, sender=sender)
        self.ev("turn.started", "lead", marker=f"m{m}")
        return m

    def card(self, q=ACCEPT, rid="r1"):
        self.ev("permission.requested", "lead", request_id=rid, tool="AskUserQuestion", interactive=True, input=q)
        (ask,) = [a for a in self.st["sessions"]["lead"].get("asks") or [] if a["request_id"] == rid]
        return [r["link"] for r in ask.get("results") or []]

    def test_the_addresses_and_paths_a_report_names_are_not_on_the_card(self):
        # a research's sources (the pages it read) came out as the card's "Result": no sent file, no block at all
        self.hand_in()
        self.card()
        (ask,) = self.st["sessions"]["lead"]["asks"]
        self.assertNotIn("results", ask)

    def test_the_block_heading_is_files(self):
        self.assertEqual(cardresults.block([{"link": "/home/x/a.pdf", "file": True, "name": "a.pdf"}]).splitlines()[0],
                         "**" + i18n.t("web.cards.files") + "**")

    def test_a_card_kept_from_before_shows_only_its_files(self):
        # an address or a path in an older card's results (the state of an earlier core) is not shown, its file is
        old = [{"link": "https://example.com/a", "from": "writer"}, {"link": "/home/x/proj/notes.md", "from": "writer"}]
        self.assertEqual(cardresults.block(old), "")
        sent = {"link": "/home/x/att/a.pdf", "from": "writer", "file": True, "name": "a.pdf"}
        self.assertEqual(cardresults.block(old + [sent]).splitlines()[1:], ["`/home/x/att/a.pdf`"])
        self.assertEqual(cardresults.shown(old + [sent]), [sent])


ATT = "/Users/x/.hub-core/attachments"
PRICE = {"path": f"{ATT}/a1/price.pdf", "source": "/Users/x/proj/price.pdf"}


class CardFiles(unittest.TestCase):
    """A file the session's helper sent the owner (hub send-file, owner.file) is on the card too.

    The case: an executor sent the owner a PDF with `hub send-file` and told its lead "sent it as a file",
    with no path; the lead asked "which set to order?" in a card, and the owner searched the chat for the PDF. The core
    keeps what a session sends the owner on the task of its turn (and on the session); a card carries the files of the
    tasks its helpers reported on in this turn and the files the session itself sent in this turn."""

    def setUp(self):
        self.st, self.seq = reducer.empty(), 0
        for n, kind in (("hub", "hub"), ("lead", "work"), ("writer", "work"), ("other", "work"), ("spec", "work")):
            self.ev("session.requested", n, cwd="/w", session_id=f"s-{n}", kind=kind, **OWNER)
            self.ev("session.started", n)
        m = self.ev("message.received", None, to="lead", text="compare the prices", **OWNER)
        self.ev("turn.started", "lead", marker=f"m{m}")
        self.task = self.give("writer")
        self.ev("turn.result", "lead", text="gave it to the writer")

    ev = CardResults.ev
    card = CardResults.card

    def give(self, who, lead="lead"):
        """A task of lead's for who: its message id is the task's (delegations: d["message"])."""
        return self.ev("delegation.created", None, session=who, for_session=lead, context="compare the prices",
                       channel="session", owner=False, sender=lead)

    def work(self, who="writer", task=None):
        self.ev("turn.started", who, marker=f"m{task or self.task}")

    def send(self, who, path, source=None, **extra):
        self.ev("owner.file", None, path=path, caption=None, **({"source": source} if source else {}),
                channel="session", owner=False, sender=who, **extra)

    def report(self, text="Sent the comparison as a file.", who="writer"):
        """who ends its turn: the core hands its result to the task's lead as "reply to task" (task=dN)."""
        seq = self.ev("turn.result", who, text=text)
        return f"m{seq}x1"

    def lead_turn(self, mid):
        self.ev("turn.started", "lead", marker=mid)

    def rows(self, q=ACCEPT, rid="r1"):
        self.card(q, rid)
        (ask,) = [a for a in self.st["sessions"]["lead"]["asks"] if a["request_id"] == rid]
        return ask.get("results") or []

    def test_a_file_sent_for_the_task_is_on_the_card(self):
        self.work()
        self.send("writer", **PRICE)
        self.lead_turn(self.report())
        self.assertEqual(self.rows(), [{"link": PRICE["path"], "from": "writer", "file": True, "name": "price.pdf",
                                        "source": PRICE["source"]}])

    def test_a_report_by_hub_send_without_the_task_brings_it_too(self):
        # `hub send lead "sent it as a file"` carries no task number: the helper's latest task for this lead is the one
        self.work()
        self.send("writer", **PRICE)
        m = self.ev("message.received", None, to="lead", text="Sent the comparison as a file.", channel="session",
                    owner=False, sender="writer")
        self.lead_turn(f"m{m}")
        self.assertEqual([r["link"] for r in self.rows()], [PRICE["path"]])

    def test_only_the_sent_file_of_a_report_naming_addresses_and_paths(self):
        # a research names its sources (the pages it read) and the files it worked with: the card carries the sent file
        self.work()
        self.send("writer", **PRICE)
        self.lead_turn(self.report(f"The comparison: `{PRICE['source']}`, prices https://example.com/prices, read "
                                   "https://example.com/rules and https://example.com/b/c, notes `/home/x/proj/notes.md`"))
        self.assertEqual([(r["link"], r.get("file")) for r in self.rows()], [(PRICE["path"], True)])

    def test_the_page_gets_the_files_with_the_card(self):
        self.work()
        self.send("writer", **PRICE)
        self.lead_turn(self.report("Sent it, the source https://example.com/prices"))
        self.rows()
        rd = views.Reader()
        rd.state = self.st
        row = {x["name"]: x for x in rd.snapshot(now=self.seq + 1000)["sessions"]}["lead"]
        (req,) = row["pending"]
        self.assertEqual([r["link"] for r in req["results"]], [PRICE["path"]])
        self.assertEqual(cardresults.block(req["results"]).splitlines(),
                         ["**" + i18n.t("web.cards.files") + "**", f"`{PRICE['source']}`"])

    def test_five_files_at_most(self):
        self.work()
        for i in range(6):
            self.send("writer", f"{ATT}/b{i}/part-{i}.png")
        self.lead_turn(self.report("The report `/home/x/proj/report.md` and https://example.com/prices"))
        self.assertEqual([r["link"] for r in self.rows()], [f"{ATT}/b{i}/part-{i}.png" for i in range(5, 0, -1)])

    def test_a_folder_in_the_report_next_to_a_sent_file_is_left_out(self):
        # the report names the screenshot (now its sent row) and the folder it worked in: as with files in its words
        self.work()
        self.send("writer", **PRICE)
        self.lead_turn(self.report(f"Done: `{PRICE['source']}`, worked in `/Users/x/proj/`."))
        self.assertEqual([r["link"] for r in self.rows()], [PRICE["path"]])

    def test_two_files_of_one_name_are_named_with_their_folder(self):
        self.work()
        self.send("writer", f"{ATT}/m1/clean-390.png", source="/Users/x/shots/before/clean-390.png")
        self.send("writer", f"{ATT}/m2/clean-390.png", source="/Users/x/shots/after/clean-390.png")
        self.lead_turn(self.report())
        self.assertEqual([r["name"] for r in self.rows()], ["after/clean-390.png", "before/clean-390.png"])

    def test_another_leads_task_neither_shows_nor_pushes_it_out(self):
        # a specialist reports d-A to the lead, then sends five files for another lead's task before the lead asks
        mine, theirs = self.give("spec"), self.give("spec", lead="other")
        self.work("spec", mine)
        self.send("spec", f"{ATT}/c1/mine.pdf")
        to_lead = self.report(who="spec")
        self.work("spec", theirs)
        for i in range(5):
            self.send("spec", f"{ATT}/d{i}/theirs-{i}.pdf")
        self.report(who="spec")   # to the other lead
        self.lead_turn(to_lead)
        self.assertEqual([r["link"] for r in self.rows()], [f"{ATT}/c1/mine.pdf"])

    def test_a_schedule_jobs_file_is_not_the_tasks(self):
        self.work()
        self.send("writer", f"{ATT}/e1/daily.pdf", schedule_job="daily")
        self.lead_turn(self.report())
        self.assertEqual(self.rows(), [])

    def test_a_file_of_a_report_in_an_earlier_turn_is_not(self):
        self.work()
        self.send("writer", **PRICE)
        self.lead_turn(self.report())
        self.ev("turn.result", "lead", text="the comparison is in")
        m = self.ev("message.received", None, to="lead", text="and the budget?", **OWNER)
        self.lead_turn(f"m{m}")
        self.assertEqual(self.rows(), [])

    def test_the_sessions_own_files_of_this_turn_are_on_its_card(self):
        # "pictures before the question": the before|after shots it sent are on its "merge?" card; last turn's are not
        self.send("lead", f"{ATT}/f0/old.png")
        self.ev("turn.result", "lead", text="done")
        m = self.ev("message.received", None, to="lead", text="show me", **OWNER)
        self.lead_turn(f"m{m}")
        self.send("lead", f"{ATT}/f1/before.png")
        self.send("lead", f"{ATT}/f2/after.png")
        self.assertEqual([(r["link"], r["from"]) for r in self.rows()],
                         [(f"{ATT}/f2/after.png", "lead"), (f"{ATT}/f1/before.png", "lead")])

    def test_a_file_the_question_names_is_not_repeated(self):
        self.work()
        self.send("writer", **PRICE)
        self.lead_turn(self.report())
        q = {"questions": [{"question": f"Order by `{PRICE['source']}`?", "options": [{"label": "Yes"}, {"label": "No"}]}]}
        self.assertEqual(self.rows(q), [])

    def test_a_name_in_any_script_with_spaces_and_no_extension_is_kept(self):
        # not read from text: a file the core knows is a file whatever its name
        self.work()
        names = ("Πίνακας τιμών.pdf", "Makefile")
        for i, n in enumerate(names):
            self.send("writer", f"{ATT}/g{i}/{n}")
        self.lead_turn(self.report())
        self.assertEqual([r["name"] for r in self.rows()], list(reversed(names)))

    def test_files_with_keys_are_not_shown(self):
        self.work()
        for i, n in enumerate((".env", "deploy.key", "credentials.json", "report.pdf")):
            self.send("writer", f"{ATT}/h{i}/{n}")
        self.lead_turn(self.report())
        self.assertEqual([r["name"] for r in self.rows()], ["report.pdf"])

    def test_the_owners_own_file_is_kept_nowhere(self):
        self.ev("owner.file", None, path=f"{ATT}/i1/mine.pdf", channel="cli", owner=True)
        self.assertNotIn("sent_files", self.st["sessions"]["lead"])
        self.assertFalse(any(d.get("files") for d in self.st["delegations"].values()))

    def test_the_text_block_writes_a_file_as_its_source(self):
        # a reminder in Telegram links a path into "Files", which do not serve the attachments over the tailnet
        self.work()
        self.send("writer", **PRICE)
        self.send("writer", f"{ATT}/a2/plan.md")   # no source: its copy
        self.lead_turn(self.report())
        self.assertEqual(cardresults.block(self.rows()).splitlines()[1:], [f"`{ATT}/a2/plan.md`", f"`{PRICE['source']}`"])

    def test_a_file_sent_between_turns_is_the_open_tasks(self):
        # a background command of the executor sends it after its turn ended, then it tells the lead
        self.work()
        self.ev("turn.result", "writer", text="working on it, the comparison is on its way")
        self.lead_turn(f"m{self.seq}x1")
        self.ev("turn.result", "lead", text="waiting")
        self.send("writer", **PRICE)
        m = self.ev("message.received", None, to="lead", text="Sent the comparison as a file.", channel="session",
                    owner=False, sender="writer")
        self.lead_turn(f"m{m}")
        self.assertEqual([r["link"] for r in self.rows()], [PRICE["path"]])

    def test_a_message_with_no_number_does_not_bring_a_closed_tasks_files(self):
        # a task of last week, done: a word of the same helper today is about something else
        self.work()
        self.send("writer", **PRICE)
        self.lead_turn(self.report())
        self.ev("delegation.done", f"d{self.task}", channel="session", owner=False, sender="lead")
        self.ev("turn.result", "lead", text="closed it")
        m = self.ev("message.received", None, to="lead", text="Which branch should I take?", channel="session",
                    owner=False, sender="writer")
        self.lead_turn(f"m{m}")
        self.assertEqual(self.rows(), [])

    def test_a_task_closed_after_the_message_was_written_still_counts(self):
        # the helper's "sent it as a file" waited for the lead's turn, the owner closed the task from the page meanwhile
        self.work()
        self.send("writer", **PRICE)
        self.ev("turn.result", "writer", text="—")
        m = self.ev("message.received", None, to="lead", text="Sent the comparison as a file.", channel="session",
                    owner=False, sender="writer")
        self.ev("delegation.done", f"d{self.task}", **OWNER)
        self.lead_turn(f"m{m}")
        self.assertEqual([r["link"] for r in self.rows()], [PRICE["path"]])

    def test_an_older_open_task_does_not_stand_in_for_the_newest_closed_one(self):
        self.work()
        self.send("writer", f"{ATT}/k1/old.pdf")   # the first task: handed in, never closed
        self.lead_turn(self.report())
        self.ev("turn.result", "lead", text="ok")
        newer = self.give("writer")
        self.work(task=newer)
        self.lead_turn(self.report("done"))
        self.ev("delegation.done", f"d{newer}", channel="session", owner=False, sender="lead")
        self.ev("turn.result", "lead", text="closed it")
        m = self.ev("message.received", None, to="lead", text="Which branch should I take?", channel="session",
                    owner=False, sender="writer")
        self.lead_turn(f"m{m}")
        self.assertEqual(self.rows(), [])

    def test_a_file_sent_again_is_one_row_the_newest(self):
        self.work()
        self.send("writer", f"{ATT}/j1/sets.pdf", source="/Users/x/proj/sets.pdf")
        self.send("writer", f"{ATT}/j2/sets.pdf", source="/Users/x/proj/sets.pdf")   # fixed and sent again
        self.lead_turn(self.report())
        self.assertEqual([r["link"] for r in self.rows()], [f"{ATT}/j2/sets.pdf"])

    def test_the_kept_files_are_not_in_the_pages_snapshot(self):
        self.work()
        self.send("writer", **PRICE)
        rd = views.Reader()
        rd.state = self.st
        snap = rd.snapshot(now=self.seq + 1000)
        self.assertFalse(any("sent_files" in s for s in snap["sessions"]))
        self.assertFalse(any("files" in d for d in snap["delegations"]))
        self.assertEqual(self.st["sessions"]["writer"]["sent_files"][0]["path"], PRICE["path"])


if __name__ == "__main__":
    unittest.main()
