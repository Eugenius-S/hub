"""A page that sits open with a working session does not redraw on every frame. A looping animation (the "working" dots, the
spinner) animates only what the compositor applies by itself (transform, opacity) and in steps: Chrome then draws only when a step
changes the value. A smooth loop draws at the display's refresh rate, and a looping color (background-color, color) is painted
again on every frame even when stepped — for as long as a session works, on a 120 Hz screen a whole renderer core busy for hours."""
import time

import tests  # noqa: F401

from tests.test_web_e2e import PageInChrome

# each looping animation is walked through one iteration in 1/120 s steps (a 120 Hz screen's frames): how many times a second
# its computed value changes, i.e. how many frames the browser must draw for it. A smooth loop changes on almost every frame
SAMPLE = """(() => {
  const loops = document.getAnimations().filter((a) => a.playState === 'running' && a.effect?.getTiming().iterations === Infinity);
  return loops.flatMap((a) => {
    const t = a.effect.target, pseudo = a.effect.pseudoElement || null, dur = a.effect.getComputedTiming().duration, at = a.currentTime;
    const props = [...new Set(a.effect.getKeyframes().flatMap((k) => Object.keys(k)).filter((p) => !['offset', 'easing', 'composite', 'computedOffset'].includes(p)))];
    a.pause();
    const out = props.map((p) => {
      let last = null, changes = 0;
      for (let ms = 0; ms < dur; ms += 1000 / 120) { a.currentTime = at + ms; const v = getComputedStyle(t, pseudo)[p]; if (last !== null && v !== last) changes++; last = v; }
      return [(a.animationName || '?') + ' ' + p + (pseudo || ''), Math.round(changes / (dur / 1000))];
    });
    a.currentTime = at; a.play();
    return out;
  });
})()"""


class IdleFrames(PageInChrome):
    def working(self, name="a"):
        self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w")
        self.ev("session.started", name)
        e = self.j.append("message.received", None, {"to": name, "text": "make a report", "channel": "web", "owner": True})
        self.ev("turn.started", name, marker=f"m{e['seq']}", prompt_head="make")

    def values(self, clean):
        go = {"go": f"http://127.0.0.1:{self.port}/#/s/a", **({"look": None} if clean else {})}   # without "look" — Classic
        got = self.page(go,
                        {"until": "document.querySelectorAll('.srow > .glyph[data-s=busy], .row.working > .g.spin').length >= 1"
                                  " && document.getAnimations().some((a) => a.effect?.getTiming().iterations === Infinity)", "ms": 8000},
                        {"eval": SAMPLE})
        self.assertTrue(got[1]["until"], got)
        self.assertTrue(got[2]["eval"], got)   # the working session's animation is there to measure
        return got[2]["eval"]

    def assertCheap(self, values):
        self.assertEqual([r for r in values if r[0].split(" ")[1].split(":")[0] not in ("transform", "opacity")], [], values)

    def test_the_working_dots_in_clean_are_stepped_not_drawn_every_frame(self):
        self.working()
        values = self.values(clean=True)
        self.assertTrue(any(name.startswith("clean-dots ") for name, _ in values), values)
        self.assertCheap(values)
        self.assertEqual([r for r in values if r[1] > 12], [], values)   # a smooth loop: about 60 changes a second

    def test_the_classic_spinner_is_stepped_too(self):
        self.working()
        values = self.values(clean=False)
        self.assertCheap(values)
        self.assertEqual([r for r in values if r[1] > 12], [], values)   # steps(10): 10 a second

    def test_the_classic_spinners_of_all_rows_turn_in_one_phase(self):
        # the spinner of a row starts when it becomes busy; the page puts every one on the document's clock (startTime 0)
        spins = "document.getAnimations().filter((a) => a.animationName === 'spin-frames')"
        self.working("a")
        self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"until": f"{spins}.length >= 1", "ms": 8000})
        time.sleep(0.37)   # portable: a deliberate offset between two starts; not a whole number of the loop (1 s)
        self.working("b")
        got = self.page({"until": f"{spins}.length >= 2 && {spins}.every((a) => a.startTime === 0)", "ms": 8000},
                        {"eval": f"{spins}.map((a) => a.currentTime % 1000)"})
        phases = got[-1]["eval"]
        self.assertGreaterEqual(len(phases), 2, phases)
        self.assertLess(max(phases) - min(phases), 1, phases)


def load_tests(loader, standard, pattern):   # only its own tests, not the ~420 inherited from the page
    import unittest
    return unittest.TestSuite(IdleFrames(n) for n in IdleFrames.__dict__ if n.startswith("test_"))
