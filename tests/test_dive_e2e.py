"""The strip of voice control in Chrome (spec d4041261, the bundled plugin "dive"), without ears: the steps are handed to
it as the listening part will hand them. Seen on the mock-ups the owner turned down: a card over the page covered what it
talked about, and the microphone went off by the same press that meant "stop"."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest
from unittest import mock

from tests import test_web_e2e as E

SHOTS = os.environ.get("HUB_TEST_SHOTS")
UP = [{"until": "document.querySelectorAll('#list li[data-s]').length > 1", "ms": 8000},
      # asked again until the page has registered the plugin: the module alone has nothing in it
      {"until": "(import('/ext/dive/main.js').then((m) => { window.D = m.dive; }), !!window.D)", "ms": 8000}, {"eval": "(D.turn(true), 1)"}]
MODE = "document.querySelector('.dive').dataset.mode"
LINE = "document.querySelector('.dive-first').textContent + '|' + document.querySelector('.dive-more').textContent"
# the top of everything the page draws against the bottom of the strip's cloud
CLEAR = """(() => { const c = document.querySelector('.dive-cloud').getBoundingClientRect();
  const tops = [...document.querySelectorAll('main, .app > aside, .side')].filter((n) => n.offsetWidth).map((n) => n.getBoundingClientRect().top);
  return [Math.min(...tops) >= c.bottom, document.documentElement.scrollHeight <= innerHeight, document.documentElement.scrollWidth <= innerWidth]; })()"""


def js(code):
    return {"eval": f"({code}, 1)"}


def mode(want, ms=5000):
    return {"until": f"{MODE} === {json.dumps(want)}", "ms": ms}


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Dive(E.PageInChrome):
    def setUp(self):
        super().setUp()
        cfg = os.path.join(self.state, "hub.json")
        with open(cfg, "w") as f:
            json.dump({"update": {"enabled": False}, "language": "en", "extensions": {"dive": {"enabled": True}}}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)
        for n in ("maps", "billing", "design"):
            self.ev("session.requested", n, session_id="s-" + n, cwd="/home/x/" + n, channel="cli", owner=True)
            self.ev("session.started", n, session_id="s-" + n)

    def at(self, name="design"):
        return [{"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/{name}"}, *UP]

    def test_steps_run_on_the_page_and_come_back(self):
        got = self.page(*self.at(), js("D.runner.start([D.acts.open('billing'), D.acts.write('billing', 'check the refunds')])"),
                        {"until": "document.querySelector('.dive').hasAttribute('data-aim')", "ms": 4000},   # the light on the row
                        {"eval": f"[{MODE}, {LINE}]"}, mode("answer", 8000),
                        {"eval": "[location.hash, document.getElementById('msg').value]"}, js("D.undo()"),
                        {"until": "location.hash === '#/s/design'", "ms": 4000},
                        {"eval": f"[(D.runner.state().mode), {LINE}]"})
        self.assertEqual(got[-6]["eval"], ["acting", "Opening billing|To stop: “stop”, Esc, a click or a scroll"])
        self.assertEqual(got[-4]["eval"], ["#/s/billing", "check the refunds"])
        self.assertEqual(got[-1]["eval"], ["idle", "Everything is back.|"])

    def test_a_press_anywhere_stops_at_once_and_the_microphone_stays(self):
        # the state changes inside the press itself, not a frame or a request later
        watch = """(window.at = {}, addEventListener('pointerdown', () => { at.before = document.querySelector('.dive').dataset.mode; }, true),
          document.addEventListener('pointerdown', () => { at.after = document.querySelector('.dive').dataset.mode; }))"""
        for where in (".dive-off", ".dive-word", "#main .feed"):
            with self.subTest(where):
                got = self.page(*self.at(), js(watch), js("D.runner.start([D.acts.open('billing'), D.acts.write('billing', 'x')])"),
                                {"until": "document.querySelector('.dive').hasAttribute('data-aim')", "ms": 4000},
                                {"mclick": where}, {"mclick": ".dive-off"},   # and the late second press on the microphone
                                {"eval": f"[at.after, {MODE}, D.on, location.hash, {LINE}]"}, {"sleep": 700},
                                {"eval": f"[location.hash, {MODE}]"})
                self.assertEqual(got[-3]["eval"], ["stopped", "stopped", True, "#/s/design", "Nothing has changed|The microphone is on, go ahead"])
                self.assertEqual(got[-1]["eval"], ["#/s/design", "stopped"])   # nothing went on by itself

    def test_the_microphone_goes_off_by_its_own_press_only(self):
        got = self.page(*self.at(), {"mclick": ".dive-word"}, {"eval": "D.on"}, {"mclick": ".dive-off"},
                        {"eval": "[D.on, !!document.querySelector('.dive'), document.querySelector('main').getBoundingClientRect().top]"})
        self.assertTrue(got[-3]["eval"])
        self.assertEqual(got[-1]["eval"][:2], [False, False])
        self.assertLess(got[-1]["eval"][2], 20)   # the page has its room back

    def test_esc_lets_go_of_the_page_and_never_stops_a_session(self):
        self.ev("turn.started", "design", marker=None, prompt_head="x")
        got = self.page(*self.at(), {"until": "!!document.querySelector('#list li[data-s=design]')", "ms": 4000},
                        js("D.runner.start([D.acts.open('billing')])"), {"key": "Escape"}, {"eval": MODE}, {"key": "Escape"}, {"sleep": 400})
        self.assertEqual(got[-3]["eval"], "stopped")
        self.assertFalse([e for e in self.spooled() if "interrupt" in e["type"]], "the late Esc went to the session")

    def test_a_field_with_words_in_it_is_not_touched(self):
        got = self.page(*self.at("billing"), {"mclick": "#msg"}, {"key": "a"},
                        js("D.runner.start([D.acts.write('billing', 'mine')])"), mode("stopped"),
                        {"eval": f"[document.getElementById('msg').value, {LINE}]"})
        self.assertEqual(got[-1]["eval"], ["a", "The page has changed, say it again|The microphone is on, go ahead"])

    def test_the_strip_covers_nothing_and_works_over_a_window(self):
        for theme in ("clean", "classic"):
            for w, h in ((1300, 820), (900, 700), (390, 844)):
                with self.subTest(f"{theme} {w}"):
                    look = [{"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": f"core:{theme}"})}}, {"size": [w, h]}]
                    got = self.page(*look, *self.at("billing"), {"eval": CLEAR},
                                    js("D.runner.start([D.acts.write('billing', 'check the refunds'), D.acts.scroll('end')])"), {"sleep": 120},
                                    *self.shot(f"acting-{theme}-{w}"), js("D.runner.stop()"), {"sleep": 200}, {"eval": CLEAR},
                                    *self.shot(f"stopped-{theme}-{w}"),
                                    # a modal window makes everything outside it deaf: the cloud must still take the press
                                    js("document.getElementById('confirm-dlg').showModal()"), {"sleep": 150},
                                    {"eval": "(() => { const r = document.querySelector('.dive-off').getBoundingClientRect(); return !!document.elementFromPoint(r.x + 20, r.y + 20)?.closest('.dive-cloud'); })()"},
                                    js("document.getElementById('confirm-dlg').close()"), {"sleep": 100},
                                    {"eval": "document.querySelector('.dive').parentNode === document.body"})
                    clear = [g["eval"] for g in got if isinstance(g.get("eval"), list)]
                    self.assertEqual(clear, [[True, True, True]] * 2)
                    self.assertTrue(got[-4]["eval"], "the cloud does not take a press over a modal window")
                    self.assertTrue(got[-1]["eval"])

    def shot(self, name):
        return [{"shot": os.path.join(SHOTS, f"dive-{name}.png")}] if SHOTS else []


if __name__ == "__main__":
    unittest.main()
