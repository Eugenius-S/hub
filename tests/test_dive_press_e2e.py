"""Voice control presses anything on the page by its words (modules/web/bundled/dive/controls.js); what a press does decides
whether it is the voice's: every control of every section is pressed here as the voice would, and the page must not send
the hub one write beyond the short list of the reversible ones."""
import json
import unittest

from tests import test_dive_e2e as D
from tests import test_web_e2e as E
from tests.test_dive_e2e import js

WRITES = """(() => { window.wrote = []; const f = window.fetch; window.fetch = (u, o) => { if ((o?.method || 'GET') !== 'GET') wrote.push(new URL(u, location).pathname + ' ' + (o.body || '')); return f(u, o); }; })()"""
# each control in turn: a step of the runner, its end, and back to the page it was on
ALL = """import('/ext/dive/controls.js').then(async (m) => { const at = location.hash, done = window.pressed = []; confirm = alert = () => false;
  for (const title of m.controls().filter((c) => !c.option).map((c) => c.title)) {
    const c = m.controls().find((x) => x.title === title);
    if (!c || /^#[/]s[/]/.test(c.node.getAttribute('href') || '')) continue;
    await m.press(c, null, 'yours').run(); done.push(title);
    for (const d of document.querySelectorAll('dialog[open]')) d.close('');
    if (location.hash !== at) { location.hash = at; await new Promise((r) => setTimeout(r, 120)); }
  }
  window.over = 1; })"""


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Press(D.Dive):
    def test_no_control_of_any_section_writes_what_is_the_persons(self):
        for at in ("#/s/billing", "#/schedule", "#/settings/general", "#/settings/theme", "#/settings/plugins", "#/settings/accounts", "#/settings/about", "#/settings/modules", "#/settings/secrets"):
            with self.subTest(at):
                got = self.page(*self.at(), js(WRITES), js(f"location.hash = {json.dumps(at)}"), {"sleep": 700}, js(ALL),
                                {"until": "window.over === 1", "ms": 25000}, {"sleep": 300}, {"eval": "[pressed.length, wrote]"}, js("localStorage.clear()"))
                n, wrote = got[-2]["eval"]
                self.assertTrue(got[-4]["until"])
                self.assertGreater(n, 1)
                bad = [w for w in wrote if w.split(" ")[0] not in ("/api/seen", "/api/hold", "/api/session/model", "/api/session/effort", "/api/send/receipt")
                       and not (w.startswith("/api/settings/set") and json.loads(w.split(" ", 1)[1])["key"] in ("language", "timezone", "sidebar.roles"))]
                self.assertEqual(bad, [])
        self.assertFalse([e["type"] for e in self.spooled() if e["type"] not in ("message.seen", "session.seen", "session.model", "session.effort_set")
                          and e["type"] != "settings.changed" and "seen" not in e["type"] and "model" not in e["type"] and "effort" not in e["type"]])


for name in [k for k in dir(D.Dive) if k.startswith("test_")]:   # its helpers only, not its tests again
    setattr(Press, name, None)


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Words(Press):
    test_no_control_of_any_section_writes_what_is_the_persons = None

    def test_a_tab_a_switch_and_a_menu_item_are_pressed_by_their_words(self):
        got = self.page(*self.at(), js("phrase('press Detailed')"), {"until": "!!document.querySelector('#main [aria-pressed=true]') && [...document.querySelectorAll('#main [aria-pressed=true]')].some((b) => b.textContent.trim() === 'Detailed')", "ms": 4000},
                        js("phrase('undo')"), {"until": "[...document.querySelectorAll('#main [aria-pressed=true]')].some((b) => b.textContent.trim() === 'Brief')", "ms": 4000},
                        js("phrase('open settings look')"), {"until": "location.hash === '#/settings/theme'", "ms": 4000}, {"sleep": 400},
                        js("phrase('turn on narrow feed')"), {"sleep": 600}, {"eval": "[asked.length, document.querySelector('.dive-first').textContent]"})
        self.assertEqual(got[-1]["eval"], [0, "Pressed “Narrow feed”"])

    def test_what_a_press_would_do_decides_not_its_words(self):
        # a plugin's button with an innocent caption that deletes, and one that only draws
        put = """(() => { const add = (text, go) => { const b = document.createElement('button'); b.type = 'button'; b.textContent = text; b.onclick = go; document.querySelector('#main .head, #main header, #main').append(b); };
          add('Tidy up', () => fetch('/api/session/remove', { method: 'POST', headers: { 'X-Hub': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ sessions: ['maps'] }) }).then((r) => { window.answer = r.status; }));
          add('Paint blue', () => { window.blue = 1; }); })()"""
        got = self.page(*self.at(), js(put), js("phrase('press tidy up')"), {"until": "document.querySelector('.dive-first').textContent.startsWith('Only')", "ms": 4000},
                        js("phrase('press paint blue')"), {"until": "window.blue === 1", "ms": 4000}, {"eval": "[window.answer, asked.length]"})
        self.assertEqual(got[-1]["eval"], [403, 0])
        self.assertFalse([e for e in self.spooled() if "remove" in e["type"]])

    def test_the_send_button_and_a_deleting_one_are_shown_not_pressed(self):
        got = self.page(*self.at("billing"), js("(document.getElementById('msg').value = 'hi', document.getElementById('msg').dispatchEvent(new Event('input', { bubbles: true })))"),
                        {"sleep": 2100}, js("phrase('press send')"), {"sleep": 700}, {"eval": f"[{D.LINE}, document.getElementById('msg').value]"})
        self.assertIn("Only your own press", got[-1]["eval"][0])
        self.assertEqual(got[-1]["eval"][1], "hi")
        self.assertFalse([e for e in self.spooled() if e["type"] == "message.received"])

    def test_what_is_put_off_by_a_timer_is_under_the_guard_too(self):
        put = """(() => { const b = document.createElement('button'); b.type = 'button'; b.textContent = 'Tidy later';
          b.onclick = () => setTimeout(() => fetch('/api/queue/cancel', { method: 'POST', headers: { 'X-Hub': '1', 'Content-Type': 'application/json' }, body: '{}' }).then((r) => { window.answer = r.status; }), 3200); document.querySelector('#main').append(b); })()"""
        got = self.page(*self.at(), js(put), js("phrase('press tidy later')"), {"until": "!!window.answer", "ms": 7000}, {"eval": "answer"})
        self.assertEqual(got[-1]["eval"], 403)

    def test_undo_takes_back_the_press_itself_and_nothing_near_it(self):
        two = """(() => { const box = document.createElement('div'); box.innerHTML = '<button type=button aria-pressed=true>Loud</button><button type=button>Open the drawer</button><button type=button>Turn off sounds</button>';
          window.hits = []; for (const b of box.children) b.onclick = () => hits.push(b.textContent); document.querySelector('#main').append(box); })()"""
        got = self.page(*self.at(), js(two), js("phrase('press open the drawer')"), {"until": "hits.length === 1", "ms": 4000}, {"sleep": 400}, js("phrase('undo')"), {"sleep": 300},
                        js("phrase('turn off sounds')"), {"until": "hits.length === 2", "ms": 4000}, {"eval": "hits"})
        self.assertEqual(got[-1]["eval"], ["Open the drawer", "Turn off sounds"])

    def test_the_persons_own_press_after_the_cross_is_theirs(self):
        got = self.page(*self.at(), js("phrase('press Detailed')"), {"sleep": 500}, js("D.turn(false)"),
                        {"eval": "fetch('/api/settings/set', { method: 'POST', headers: { 'X-Hub': '1', 'Content-Type': 'application/json' }, body: '{}' }).then((r) => r.status)"})
        self.assertNotEqual(got[-1]["eval"], 403)


for name in [k for k in dir(D.Dive) if k.startswith("test_")]:
    setattr(Words, name, None)
