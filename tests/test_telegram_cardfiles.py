"""A file on a question card (core/cardresults.py) goes to Telegram as a document just above the question.

An executor sent the owner a PDF (`hub send-file`) and told its lead "sent it as a file"; the lead asked the owner which
set to take in a card. In Telegram the PDF was somewhere up the chat, or not there at all (a chain begun on the page).
The bot sends the card's files right before its question: a link would not do, "Files" over the tailnet do not serve
the attachments folder. A file that is gone stays a path in the card's text."""
import tests  # noqa: F401 — do not see the machine's settings
import os
import unittest

from tests import test_telegram as base

S = {"channel": "session", "owner": False}
ASK = {"questions": [{"question": "Which set to order?", "options": [{"label": "Small"}, {"label": "Large"}]}]}


class CardFiles(unittest.TestCase):
    # a fake Bot API and journal — as in tests/test_telegram.py (without its tests: they run there)
    setUp, tearDown = base.TelegramTest.setUp, base.TelegramTest.tearDown

    def file(self, name, body=b"%PDF-1.4\n"):
        path = os.path.join(self.state, "attachments", name.split(".")[0], name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(body)
        return path

    def card_after(self, *paths):
        """maps gives maps-pdf a task; maps-pdf sends the owner `paths` and hands the task in; maps asks the card."""
        for n in ("maps", "maps-pdf"):
            self.j.append("session.requested", n, {"cwd": f"/{n}", "session_id": n})
            self.j.append("session.started", n, {"session_id": n})
        m = self.j.append("message.received", None, {"to": "maps", "text": "pick a set", "channel": "telegram", "owner": True})
        self.j.append("turn.started", "maps", {"marker": f"m{m['seq']}"})
        d = self.j.append("delegation.created", None, {"session": "maps-pdf", "for_session": "maps", "context": "compare",
                                                      **S, "sender": "maps"})
        self.j.append("turn.result", "maps", {"text": "gave it on"})
        self.j.append("turn.started", "maps-pdf", {"marker": f"m{d['seq']}"})
        for p in paths:
            self.j.append("owner.file", None, {"path": p, "caption": None, **S, "sender": "maps-pdf"}, src="session")
        r = self.j.append("turn.result", "maps-pdf", {"text": "Sent the comparison as a file."})
        self.j.append("turn.started", "maps", {"marker": f"m{r['seq']}x1"})
        self.bot.tick()
        start = len(self.fake.calls)
        self.j.append("permission.requested", "maps", {"request_id": "r1", "tool": "AskUserQuestion", "interactive": True,
                                                       "input": ASK})
        self.bot.tick()
        return self.fake.calls[start:]

    def test_the_file_comes_as_a_document_right_before_the_question(self):
        pdf = self.file("sets.pdf")
        calls = self.card_after(pdf)
        kinds = [(m, b) for m, b in calls if m in ("sendDocument", "sendMessage")]
        docs = [i for i, (m, b) in enumerate(kinds) if m == "sendDocument" and "📎 maps-pdf: sets.pdf".encode() in b["raw"]]
        ask = [i for i, (m, b) in enumerate(kinds) if m == "sendMessage" and "Which set to order?" in b.get("text", "")]
        self.assertEqual(len(docs), 1, kinds)
        self.assertTrue(ask and ask[0] > docs[0], kinds)
        # sent as a document, not repeated as a path in the question's text
        self.assertNotIn("sets.pdf", next(b for m, b in kinds if m == "sendMessage" and "Which set" in b.get("text", ""))["text"])

    def test_a_file_that_is_gone_stays_its_path_in_the_text(self):
        pdf = self.file("gone.pdf")
        os.unlink(pdf)   # deleted after it was sent
        calls = self.card_after(pdf)
        self.assertFalse([b for m, b in calls if m == "sendDocument"])
        text = next(b["text"] for m, b in calls if m == "sendMessage" and "Which set" in b.get("text", ""))
        self.assertIn("gone.pdf", text)


if __name__ == "__main__":
    unittest.main()
