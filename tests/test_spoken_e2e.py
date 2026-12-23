"""The feed's mark on the owner's words sent by voice (core/spoken.py, js/who.js heard), in Chrome: said next to the time,
in "Brief" too, and only on them."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest
from unittest import mock

from core import i18n
from tests import test_web_e2e as E

SHOTS = os.environ.get("HUB_TEST_SHOTS")
WEB = {"channel": "web", "owner": True}
MARKS = """[...document.querySelectorAll('.row.mine')].map((r) => [r.querySelector('.own-text').textContent,
  r.querySelector('.meta .said-aloud')?.textContent || ''])"""
FITS = "document.querySelector('#main').scrollWidth <= document.querySelector('#main').clientWidth"


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Spoken(E.PageInChrome):
    def test_words_sent_by_voice_say_so(self):
        for lang in ("en", "ru"):
            cfg = os.path.join(self.state, "hub.json")
            with open(cfg, "w", encoding="utf-8") as f:
                json.dump({"update": {"enabled": False}, "language": lang}, f)
            with mock.patch.dict(os.environ, {"HUB_CONFIG": cfg}):
                name = f"maps-{lang}"
                self.ev("session.requested", name, session_id="s-" + name, cwd="/home/x/maps", channel="cli", owner=True)
                self.ev("session.started", name, session_id="s-" + name)
                for how in ("sent", "draft", None):
                    e = self.j.append("message.received", None, {"to": name, "text": f"words {how}", **WEB,
                                                                 **({"spoken": how} if how else {})})
                    self.ev("turn.started", name, marker=f"m{e['seq']}")
                    self.ev("turn.result", name, text="Done.")
                    self.ev("turn.stopped", name)
                said = ", " + i18n.tr(lang, "web.feed.spoken")
                for theme in ("clean", "classic"):
                    for w in (1300, 390):
                        with self.subTest(f"{lang} {theme} {w}"):
                            got = self.page({"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": f"core:{theme}"})}},
                                            {"size": [w, 800]}, {"go": f"http://127.0.0.1:{self.port}/#/s/{name}"},
                                            {"until": "document.querySelectorAll('.row.mine').length === 3", "ms": 8000},
                                            {"eval": MARKS}, {"eval": FITS},
                                            *([{"shot": os.path.join(SHOTS, f"spoken-{lang}-{theme}-{w}.png")}] if SHOTS else []))
                            marks, fits = [g["eval"] for g in got if "eval" in g][-2:]
                            self.assertEqual(marks, [["words sent", said], ["words draft", ""], ["words None", ""]])
                            self.assertTrue(fits)


def load_tests(loader, standard, pattern):
    """Only this module's test: the page's own run in tests/test_web_e2e.py."""
    return unittest.TestSuite([Spoken("test_words_sent_by_voice_say_so")])


if __name__ == "__main__":
    unittest.main()
