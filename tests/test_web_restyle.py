"""A redraw that changes nothing costs nothing. The page is built anew on every snapshot, about once a second while sessions
work; whatever it writes into the document makes the browser restyle what the rules tie to it. Two things turned one
event into 400 ms of a frozen tab on a hub of 300 sessions: a :has() rule that ends in "any element" (the browser then
restyles everything under every ancestor such a rule may look at, for every node put into the page), and blocks written
over with what they already said."""
import os
import re
import unittest

import tests  # noqa: F401
from tests.test_web_e2e import PageInChrome

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules", "web")


def selectors(css):
    """Every selector of a style sheet, one by one (a comma inside brackets does not split)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for head in re.findall(r"([^{};]+)\{", css):
        if head.strip().startswith("@"):
            continue
        depth, part = 0, ""
        for c in head + ",":
            depth += (c in "([") - (c in ")]")
            if c == "," and not depth:
                yield " ".join(part.split())
                part = ""
            else:
                part += c


def last(selector):
    """The compound a selector ends in — the element it styles."""
    depth, at = 0, 0
    for i, c in enumerate(selector):
        depth += (c in "([") - (c in ")]")
        if c in " >+~" and not depth:
            at = i + 1
    return selector[at:]


def anything(compound):
    """The compound names no class, id, attribute or tag of the element itself: "*", ":not(.x)"."""
    named = re.sub(r"::?not\((?:[^()]|\([^()]*\))*\)", "", compound)
    return not re.search(r"[.#\[]|(?<![:\w-])[a-z]", named)


class Rules(unittest.TestCase):
    def test_no_has_rule_ends_in_any_element(self):
        bad = []
        for folder, _, files in os.walk(WEB):
            for name in files:
                if name.endswith(".css"):
                    path = os.path.join(folder, name)
                    with open(path, encoding="utf-8") as f:
                        found = [s for s in selectors(f.read()) if ":has(" in s and ":has(" not in last(s) and anything(last(s))]
                    bad += [f"{os.path.relpath(path, WEB)}: {s}" for s in found]
        self.assertEqual(bad, [], "name the elements (a class, a tag) or set a variable on the anchor:\n" + "\n".join(bad))

    def test_the_check_sees_the_rules_that_froze_the_page(self):
        for s in ("main:has(> .x) > *", ".r:has(> .y) > :not(.y)", ".c:is([data-open], :has(:focus-visible)) .p > *"):
            self.assertTrue(anything(last(s)), s)
        for s in (".r:has(> .y) > .z", ".c:has(.x) .p > :is(.a, .b)", ".c:has(.x) > span", ".c:has(.x) > [data-s]"):
            self.assertFalse(anything(last(s)), s)


# redraws with nothing new, and which containers had their children written: {"feed-inner": 2}
REDRAW = """(async () => {
  const frame = () => new Promise((r) => requestAnimationFrame(() => setTimeout(r)));
  const redraw = () => document.dispatchEvent(new Event("fullscreenchange"));
  for (let i = 0; i < 3; i++) { redraw(); await frame(); await frame(); }
  const seen = {};
  const mo = new MutationObserver((list) => { for (const m of list) { const k = m.target.id || m.target.className || m.target.nodeName; seen[k] = (seen[k] || 0) + 1; } });
  mo.observe(document.body, { subtree: true, childList: true });
  for (let i = 0; i < 3; i++) { redraw(); await frame(); await frame(); }
  mo.disconnect();
  window.__seen = seen;
})(), 1"""


class SameData(PageInChrome):
    def fleet(self):
        for name in ("a", "b", "c", "d"):
            self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w")
            self.ev("session.started", name)
            m = self.j.append("message.received", None, {"to": name, "text": "make a report", "channel": "web", "owner": True})
            self.ev("turn.started", name, marker=f"m{m['seq']}", prompt_head="make")
            if name != "a":
                self.ev("turn.result", name, context=1000, text="The report is ready.")
        self.ev("session.exited", "d", why="sleep")   # the group of the sleeping ones: Clean keeps the group tools above it

    def written(self, **go):
        self.fleet()
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a", **go},
                        {"until": "document.querySelectorAll('#list .srow').length >= 4 && !!document.querySelector('.feed-inner [data-key]')", "ms": 10000},
                        {"sleep": 800}, {"eval": REDRAW}, {"until": "window.__seen", "ms": 8000})
        self.assertTrue(got[1]["until"], got)
        self.assertIsInstance(got[-1]["until"], dict, got)
        return got[-1]["until"]

    def test_clean_writes_nothing(self):
        self.assertEqual(self.written(look=None), {})

    def test_classic_writes_nothing(self):
        self.assertEqual(self.written(), {})

    def test_the_words_that_change_are_still_written(self):
        """The chips' counts, the footer's counts and "Show earlier" stay the same nodes and follow the data."""
        self.fleet()
        chip = "document.querySelector('#active-bar button').title"
        foot = "document.querySelector('#aside-foot .counts').textContent"
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"},
                        {"until": "document.querySelectorAll('#list .srow').length >= 4", "ms": 10000}, {"eval": f"[{chip}, {foot}]"},
                        {"eval": f"window.__was = [{chip}, {foot}], 1"})
        self.ev("session.requested", "e", session_id="s-e", cwd="/w")
        self.ev("session.started", "e")
        after = self.page({"until": f"{chip} !== __was[0] && {foot} !== __was[1]", "ms": 8000}, {"eval": f"[{chip}, {foot}]"})
        self.assertTrue(after[0]["until"], (got[2], after))

    def test_a_redraw_held_by_a_selection_comes_when_the_hold_ends(self):
        """Nothing else asks for it on a quiet hub: a plugin that connected meanwhile stayed unseen until the next event."""
        self.fleet()
        select = "(getSelection().selectAllChildren(document.querySelector('.feed-inner [data-key] .b')), String(getSelection()))"
        rows = "document.querySelectorAll('#list .srow').length"
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a", "init": "window.__hubHoldMs = 2500"},
                        {"until": f"{rows} >= 4 && !!document.querySelector('.feed-inner [data-key] .b')", "ms": 10000}, {"sleep": 500},
                        {"eval": select}, {"eval": f"window.__n = {rows}"})
        self.assertTrue(got[3]["eval"], got)
        self.ev("session.requested", "e", session_id="s-e", cwd="/w")
        got = self.page({"until": f"{rows} > window.__n", "ms": 8000}, {"eval": "String(getSelection()) !== ''"})
        self.assertEqual([got[0]["until"], got[1]["eval"]], [True, True], got)   # drawn with the text still selected


def load_tests(loader, standard, pattern):
    """Only its own tests: the page's class comes with the import, and its tests already run in test_web_e2e."""
    suite = unittest.TestSuite()
    for case in (Rules, SameData):
        suite.addTests(case(n) for n in case.__dict__ if n.startswith("test"))
    return suite
