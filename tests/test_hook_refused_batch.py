"""A session hook refused the prompt that carried a batch (core/queuebatch.py): it objected to one of the letters, so the
batch comes again one message a turn (core/hookblock.py). Only the one refused again fails, the rest arrive."""
import tests  # noqa: F401 — keeps the machine's settings out
import unittest

from core import queuebatch
from tests import test_queue_catchup as catchup

NO = {"text": "UserPromptSubmit operation blocked by hook: [/x/hook.py]: a secret", "turns": 0, "is_error": False}


class Base(unittest.TestCase):
    ev, letter, typed, state = (catchup.Catchup.ev, catchup.Catchup.letter, catchup.Catchup.typed,
                                catchup.Catchup.state)
    STARTED = {queuebatch.AGAIN: 1, queuebatch.MARK: 1}   # as core/daemon.py says it

    def setUp(self):
        catchup.Catchup.setUp(self)
        self.ev("core.started", None, pid=1, **self.STARTED)

    def batch(self, name="maps"):
        """Three letters that wait out a long turn and are typed as one input. Their ids."""
        self.ev("turn.started", name, marker=None, prompt_head="long work")
        sent = [self.letter(f"letter {i}", sender=("geo", "tiles")[i % 2], to=name) for i in range(3)]
        self.used = len(self.acts)
        self.ev("turn.result", name, text="done")
        self.ev("turn.stopped", name)
        return sent

    def refuse(self, name="maps"):
        self.ev("turn.result", name, **NO)
        self.ev("turn.stopped", name)

    def each_alone(self, sent, name="maps"):
        """The session reads the queue to the end, its hook refusing the second letter; what each of them came to."""
        for mid in sent:
            (head,) = self.typed(name)[-1:]
            self.assertEqual((head["message"], self.st["messages"][mid].get("batch")), (mid, None))
            for other in sent:
                self.assertEqual(f"[hub:{other}" in head["text"], other == mid)
            self.used = len(self.acts)
            self.ev("turn.started", name, marker=mid, prompt_head="x")
            if mid == sent[1]:
                self.refuse(name)
            else:
                self.ev("turn.result", name, text="—")
                self.ev("turn.stopped", name)
        return [self.state(m) for m in sent]


class Refused(Base):
    def test_it_costs_the_letter_it_refused_only(self):
        sent = self.batch()
        self.ev("turn.started", "maps", marker=sent[0], also=sent[1:], prompt_head="x")
        self.refuse()
        self.assertEqual(self.each_alone(sent), ["delivered", "failed", "delivered"])
        bad = self.st["messages"][sent[1]]
        self.assertEqual((bad["reason"], bad["hook"]), ("blocked by hook", "a secret"))
        self.assertEqual([self.st["messages"][m].get("reason") for m in (sent[0], sent[2])], [None, None])

    def test_refused_before_the_turn_was_reported(self):
        sent = self.batch()   # the core's own hook runs beside the refusing one and may be late: still "typing"
        self.refuse()
        self.assertEqual(self.each_alone(sent), ["delivered", "failed", "delivered"])

    def test_the_hubs_batch_too(self):
        sent = self.batch("hub")
        self.ev("turn.started", "hub", marker=sent[0], also=sent[1:], prompt_head="x")
        self.refuse("hub")
        self.assertEqual(self.each_alone(sent, "hub"), ["delivered", "failed", "delivered"])

    def test_a_single_letter_refused_is_not_tried_again(self):
        mid = self.letter("letter a secret")
        self.ev("turn.started", "maps", marker=mid, prompt_head="x")
        self.used = len(self.acts)
        self.refuse()
        self.assertEqual((self.state(mid), self.typed()), ("failed", []))


class EarlierCore(Base):
    """A journal of an earlier core folds as it did: the whole batch failed, nothing was typed again."""
    STARTED = {queuebatch.MARK: 1}

    def test_the_batch_fails_whole(self):
        sent = self.batch("hub")
        self.ev("turn.started", "hub", marker=sent[0], also=sent[1:], prompt_head="x")
        self.used = len(self.acts)
        self.refuse("hub")
        self.assertEqual([self.state(m) for m in sent], ["failed"] * 3)
        self.assertEqual(self.typed("hub"), [])


if __name__ == "__main__":
    unittest.main()
