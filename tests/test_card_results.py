"""A card to the owner carries what the session's helpers handed it: "do you accept the work?" with the work itself.

The case (a journal of 02.12, texts neutral): a lead session gave a writer a task, the writer finished and sent the lead
its result with the path to the file; the lead told the owner about it and asked in a card "do you accept it?". The path
stayed in the writer's message, the card had none: the owner, who reads the card, had nothing to open and had to go to
the writer's chat. The core puts the files and addresses its helpers handed the session in this turn on the card
(req["results"], core/cardresults.py); the page and Telegram show them under the question as links.

Not on the card: what came in an earlier turn (it belongs to another question), what the question already names, what a
session that does not work for it or the owner wrote, a folder next to the files made in it."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from core import cardresults, reducer, views

OWNER = {"channel": "web", "owner": True}
DONE = "Script v2 is ready: `/Users/x/proj/Script/script-v2.md`, the timeline `/Users/x/proj/Script/script-v2.html`. " \
       "Worked in `/Users/x/proj/Script`, notes in the task."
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

    def test_the_helpers_result_is_on_the_card(self):
        self.hand_in()
        self.assertEqual(self.card(), ["/Users/x/proj/Script/script-v2.md", "/Users/x/proj/Script/script-v2.html"])

    def test_the_page_gets_it_with_the_card(self):
        self.hand_in()
        self.card()
        rd = views.Reader()
        rd.state = self.st
        row = {x["name"]: x for x in rd.snapshot(now=self.seq + 1000)["sessions"]}["lead"]
        (req,) = row["pending"]
        self.assertEqual([r["link"] for r in req["results"]][0], "/Users/x/proj/Script/script-v2.md")
        self.assertEqual(cardresults.block(req["results"]).splitlines()[1:],
                         ["`/Users/x/proj/Script/script-v2.md`", "`/Users/x/proj/Script/script-v2.html`"])

    def test_an_address_counts_too(self):
        self.hand_in("Done, the page is up: https://example.com/preview/v2.")
        self.assertEqual(self.card(), ["https://example.com/preview/v2"])

    def test_a_result_of_an_earlier_turn_is_not(self):
        self.hand_in()
        self.ev("turn.result", "lead", text="the script is in")
        m = self.ev("message.received", None, to="lead", text="and the budget?", **OWNER)
        self.ev("turn.started", "lead", marker=f"m{m}")
        self.assertEqual(self.card(), [])

    def test_what_the_question_names_is_not_repeated(self):
        self.hand_in()
        q = {"questions": [{"question": "Script v2: `/Users/x/proj/Script/script-v2.md`. Accept?",
                            "options": [{"label": "Accept"}, {"label": "Edits"}]}]}
        self.assertEqual(self.card(q), ["/Users/x/proj/Script/script-v2.html"])

    def test_a_session_not_working_for_it_is_not_a_helper(self):
        self.hand_in(sender="other")
        self.assertEqual(self.card(), [])

    def test_the_owners_own_file_is_not_a_result(self):
        m = self.ev("message.received", None, to="lead", text="look at `/Users/x/proj/brief.md`", **OWNER)
        self.ev("turn.started", "lead", marker=f"m{m}")
        self.assertEqual(self.card(), [])

    def test_a_folder_alone_is_kept(self):
        self.hand_in("Moved everything into `/Users/x/proj/Script`.")
        self.assertEqual(self.card(), ["/Users/x/proj/Script"])

    def test_a_folder_with_a_trailing_slash_is_kept(self):
        # the page links `/x/pairs/` as it links `/x/pairs`; the same folder written both ways is one result
        self.hand_in("Snapshots in `/Users/x/out/pairs/`, the same as `/Users/x/out/pairs`.")
        self.assertEqual(self.card(), ["/Users/x/out/pairs/"])

    def test_a_masked_address_next_to_a_file_stays_an_address(self):
        # mask_head turns `?token=…` into `?token=[masked]`, which the address pattern does not match: still an address,
        # not a folder dropped next to the file, and not a path in code in the block
        self.hand_in("The file `/Users/x/proj/out.md`, the preview https://example.com/p/v2?token=0123456789abcdef0123456789abcdef")
        self.card()
        (ask,) = self.st["sessions"]["lead"]["asks"]
        links = [r["link"] for r in ask["results"]]
        self.assertEqual(links[0], "/Users/x/proj/out.md")
        self.assertEqual(len(links), 2)
        self.assertTrue(links[1].startswith("https://example.com/p/v2?token="))
        self.assertNotIn("0123456789abcdef", links[1])
        self.assertEqual(cardresults.block(ask["results"]).splitlines()[1:], ["`/Users/x/proj/out.md`", links[1]])

    def test_a_message_inserted_mid_turn_keeps_the_hand_in(self):
        # the turn began with the hand-in; an inserted message (`--now`, the watchdog) moves turn_marker to itself, the
        # turn's head stays the hand-in (reducer._head)
        self.hand_in()
        m = self.ev("message.received", None, to="lead", text="and hurry", **OWNER)
        self.ev("message.inject", f"m{m}", **OWNER)
        self.ev("turn.started", "lead", marker=f"m{m}")
        self.assertEqual(self.card(), ["/Users/x/proj/Script/script-v2.md", "/Users/x/proj/Script/script-v2.html"])

    def test_a_notice_without_a_marker_keeps_the_hand_in(self):
        # a background helper ended: a prompt with no marker sets turn_marker to None, the turn is the same
        self.hand_in()
        self.ev("turn.started", "lead", marker=None)
        self.assertEqual(self.card(), ["/Users/x/proj/Script/script-v2.md", "/Users/x/proj/Script/script-v2.html"])

    def test_patterns_and_commands_are_not_results(self):
        self.hand_in("Checked `/Users/x/proj/market/**`, `/Users/x/proj/osv-*.json`, `/Users/x/proj/cmp-{a,b}.png`, "
                     "`/Users/x/proj/<name>.md`, ran `/Users/x/proj/bin/tool --check`, `/Users/x/proj/a.sh | tee`; "
                     "the result: `/Users/x/proj/out/report.md`")
        self.assertEqual(self.card(), ["/Users/x/proj/out/report.md"])

    def test_credential_files_are_not_results(self):
        self.hand_in("Set up `/Users/me/.claude.json`, `/Users/me/proj/deploy.key`, `/Users/me/.ssh/id_ed25519`, "
                     "`/Users/me/proj/.env`, `/Users/me/proj/credentials.json`; the page: `/Users/me/proj/site/index.html`")
        self.assertEqual(self.card(), ["/Users/me/proj/site/index.html"])

    def test_a_cluster_internal_address_is_not_a_result(self):
        self.hand_in("Deployed: http://api.default.svc.cluster.local:8080/health and https://example.com/preview/v3")
        self.assertEqual(self.card(), ["https://example.com/preview/v3"])

    def test_a_key_in_an_address_is_masked(self):
        self.hand_in("The preview: https://example.com/p/v2?token=0123456789abcdef0123456789abcdef")
        (link,) = self.card()
        self.assertNotIn("0123456789abcdef", link)
        self.assertTrue(link.startswith("https://example.com/p/v2?token="))

    def test_only_roots_the_page_links_are_paths(self):
        # the page makes a link of an absolute path only under these roots (markdown.js HREF_PATH): one list for both
        import os
        import re
        src = open(os.path.join(os.path.dirname(__file__), "..", "modules", "web", "static", "js", "markdown.js"),
                   encoding="utf-8").read()
        roots = re.search(r"const HREF_PATH = /\^~\?\\/\(\?:([\w|]+)\)", src)[1]
        self.assertEqual(cardresults.ROOTS, tuple(roots.split("|")))
        self.hand_in("Wrote `/srv/app/out.md`, `/mnt/data/out.md`, `/root/out.md`, `C:\\work\\out.md`, "
                     "`/Users/me/proj/out.md`")
        self.assertEqual(self.card(), ["/Users/me/proj/out.md"])

    def test_the_block_heading_is_the_pages(self):
        from core import i18n
        self.assertEqual(cardresults.block([{"link": "/Users/me/a.md"}]).splitlines()[0],
                         "**" + i18n.t("web.cards.results") + "**")

    def test_a_card_with_nothing_handed_in_has_no_block(self):
        self.hand_in("Started, will write when done.")
        self.card()
        (ask,) = self.st["sessions"]["lead"]["asks"]
        self.assertNotIn("results", ask)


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

    def test_the_path_the_report_names_is_one_row(self):
        self.work()
        self.send("writer", **PRICE)
        self.lead_turn(self.report(f"The comparison: `{PRICE['source']}`, prices https://example.com/prices"))
        self.assertEqual([(r["link"], r.get("file")) for r in self.rows()],
                         [(PRICE["path"], True), ("https://example.com/prices", None)])

    def test_files_come_first_five_at_most_and_push_out_no_link_of_the_report(self):
        # a review handed in its report.md and five screenshots: the report stays on the card (a week's fold: it was lost)
        self.work()
        for i in range(6):
            self.send("writer", f"{ATT}/b{i}/part-{i}.png")
        self.lead_turn(self.report("The report `/Users/x/proj/report.md` and https://example.com/prices"))
        self.assertEqual([r["link"] for r in self.rows()], [f"{ATT}/b{i}/part-{i}.png" for i in range(5, 0, -1)]
                         + ["/Users/x/proj/report.md", "https://example.com/prices"])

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
