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
      {"until": "!!document.querySelector('.live-key')", "ms": 8000},   # the plugin is up, its button in the field
      {"eval": """import('/ext/dive/main.js').then((m) => { window.asked = [];
        window.D = m.createDive(m.dive.hub, { ears: () => ({ start: async () => '', hear() {}, stop() {}, ask: async (no, text) => { asked.push([no, text]); return window.unheard || {}; } }) });
        window.phrase = (text) => { D.hear.speech(true); D.hear.live(text); D.hear.speech(false); D.hear.final(text); };
        window.plan = (...steps) => D.hear.plan({ no: asked.at(-1)[0], steps }); return !!D; })"""},
      {"until": "!!window.D", "ms": 5000}, {"eval": "(D.turn(true), 1)"}]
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
        self.assertEqual(got[-1]["eval"], ["idle", "Everything is back|"])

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
        got = self.page(*self.at("billing"), js("(document.getElementById('msg').value = 'a', document.getElementById('msg').dispatchEvent(new Event('input', { bubbles: true })))"),
                        js("D.runner.start([D.acts.write('billing', 'mine')])"), mode("stopped"),
                        {"eval": f"[document.getElementById('msg').value, {LINE}]"})
        self.assertEqual(got[-1]["eval"], ["a", "The page has changed, say it again|The microphone is on, go ahead"])

    def test_a_phrase_opens_writes_and_a_strangers_does_nothing(self):
        got = self.page(*self.at(), js("phrase('Tell billing to check the refunds')"), js("plan(['draft', 'billing', 'check the refunds'])"),
                        {"until": "document.querySelector('.dive-first').textContent.includes('is in the field')", "ms": 8000},
                        {"eval": f"[location.hash, document.getElementById('msg').value, {LINE}]"},
                        js("phrase('Mum, I will call you back')"), js("plan(['ignore', '', ''])"), {"sleep": 500},
                        {"eval": f"[location.hash, document.getElementById('msg').value, {MODE}]"})
        self.assertEqual(got[-5]["eval"], ["#/s/billing", "check the refunds", "The text is in the field of billing|Send it with the button"])
        self.assertEqual(got[-1]["eval"][:2], ["#/s/billing", "check the refunds"])

    def test_no_answer_of_the_model_sends_or_presses(self):
        got = self.page(*self.at("billing"), js("phrase('check the refunds')"), js("plan(['draft', 'billing', 'check the refunds'])"), {"sleep": 900},
                        *[x for s in (["send", "billing", ""], ["press", "", ""], ["answer", "q1", "yes"]) for x in
                          (js("phrase('whatever')"), js(f"plan({json.dumps(s)})"), {"sleep": 300})],
                        js("phrase('send')"), {"sleep": 600}, {"eval": f"[document.getElementById('msg').value, {LINE}]"})
        self.assertEqual(got[-1]["eval"], ["check the refunds", "Send it with the button|"])
        self.assertFalse([e for e in self.spooled() if e["type"] in ("message.received", "permission.answered")])

    def sent(self):
        return [e["data"] for e in self.spooled() if e["type"] == "message.received"]

    def ready(self):
        """The draft put by voice in billing, on a core that takes words sent by voice."""
        self.ev("core.started", None, i18n=1, spoken=1)
        return [*self.at("billing"), {"until": "(D.hub.snapshot().features || []).includes('message.spoken')", "ms": 5000},
                js("phrase('Tell billing to check the refunds')"), js("plan(['draft', 'billing', 'check the refunds'])"),
                {"until": "document.querySelector('.dive-more').textContent.includes('say “send”')", "ms": 8000}]

    def test_send_goes_after_the_ring_marked_as_said_aloud(self):
        got = self.page(*self.ready(), js("phrase('Send')"), {"sleep": 900}, {"eval": f"[{MODE}, {LINE}]"}, {"sleep": 2500},
                        {"eval": "document.getElementById('msg').value"})
        self.assertEqual(got[-3]["eval"], ["sending", "Sending to billing|You can stop it"])
        (data,) = self.sent()
        self.assertEqual((data["to"], data["text"], data["spoken"]), ("billing", "check the refunds", "sent"))

    def test_dictated_words_sent_by_the_button_are_the_persons_word_but_no_answer(self):
        self.page(*self.ready(), {"mclick": "#main form.composer .send"}, {"sleep": 1200})
        (data,) = self.sent()
        self.assertEqual((data["text"], data.get("spoken")), ("check the refunds", "draft"))

    def test_the_first_sound_during_the_ring_cancels_the_send(self):
        for how in ("D.hear.speech(true)", "D.stop()", "document.querySelector('.dive-cloud').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))"):
            with self.subTest(how):
                got = self.page(*self.ready(), js("phrase('Send')"), {"sleep": 700}, js(how), {"eval": f"[{MODE}, {LINE}]"}, {"sleep": 2200},
                                {"eval": "document.getElementById('msg').value"}, js("localStorage.clear()"))
                self.assertEqual(got[-4]["eval"], ["stopped", "The text is in the field, not sent|The microphone is on, go ahead"])
                self.assertEqual(got[-2]["eval"], "check the refunds")
                self.assertEqual(self.sent(), [])

    def test_only_the_whole_phrase_and_the_untouched_draft_are_sent(self):
        touch = "(document.getElementById('msg').value += ' now', document.getElementById('msg').dispatchEvent(new Event('input', { bubbles: true })))"
        self.page(*self.ready(), js("phrase('and he says send me the contract')"), js("plan(['ignore', '', ''])"), {"sleep": 2200},
                  js(touch), js("phrase('Send')"), {"sleep": 2300})
        self.assertEqual(self.sent(), [])

    def test_a_stop_word_closes_what_was_said_and_a_late_plan_does_nothing(self):
        got = self.page(*self.at(), js("phrase('open billing')"), js("D.hear.speech(true)"), js("D.hear.live('stop')"),
                        js("D.hear.plan({ no: asked.at(-1)[0], steps: [['open', 'billing', '']] })"), js("D.hear.final('Stop.')"), {"sleep": 700},
                        {"eval": "[location.hash, D.runner.state().mode, D.on]"})
        self.assertEqual(got[-1]["eval"], ["#/s/design", "idle", True])

    WHOM = [js("phrase('Tell him to check the refunds')"), js("plan(['draft', '?', 'check the refunds'])"),
            {"until": "document.querySelector('.dive-first').textContent === 'For whom?'", "ms": 4000}]

    def test_a_question_is_over_once_something_else_is_asked_for(self):
        got = self.page(*self.at(), *self.WHOM, js("phrase('open maps')"), js("plan(['open', 'maps', ''])"),
                        {"until": "document.querySelector('.dive-first').textContent.includes('is open')", "ms": 8000}, {"sleep": 700}, {"mclick": ".dive-first .dive-name"},
                        {"sleep": 900}, {"eval": "[location.hash, document.getElementById('msg').value]"},
                        js("(document.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', bubbles: true })), phrase('open billing'))"), js("plan(['open', 'billing', ''])"),
                        {"eval": "document.querySelector('.dive-first').textContent"}, js("phrase('scroll down')"), js("plan(['status', 'billing', ''])"),
                        js("phrase('yes')"), {"sleep": 900}, {"eval": "location.hash"})
        said = [g["eval"] for g in got if "eval" in g and g["eval"] not in (1, True, {})]
        # the words for "whom" did not land in maps, and a "yes" long after "Go on with it?" opened nothing
        self.assertEqual(said, [["#/s/maps", ""], "Go on with it?", "#/s/maps"])

    def test_a_name_said_aloud_answers_for_whom(self):
        for how in ([js("phrase('To billing.')")], [js("phrase('Bilings')"), js("plan(['open', 'billing', ''])")]):   # as in the list, as the model heard it
            got = self.page(*self.at(), *self.WHOM, js("phrase('Mum, I will call you back')"), js("plan(['ignore', '', ''])"), *how, {"sleep": 1500},
                            {"eval": "[location.hash, document.getElementById('msg').value]"}, js("localStorage.clear()"))
            self.assertEqual(got[-2]["eval"], ["#/s/billing", "check the refunds"])

    def test_words_said_before_a_stop_do_nothing_when_their_text_comes_after_it(self):
        # the person fell silent, the text is on its way: Esc is still theirs, and the text finds everything closed
        got = self.page(*self.at(), js("(D.hear.speech(true), D.hear.speech(false))"), {"key": "Escape"}, js("D.hear.final('open billing')"),
                        {"eval": "asked.length"}, js("phrase('open maps')"), {"eval": "asked.map((x) => x[1]).join()"})
        self.assertEqual((got[-3]["eval"], got[-1]["eval"]), (0, "open maps"))

    def test_texts_that_come_late_find_the_stop_even_under_new_words(self):
        turn = "(D.hear.speech(true), D.hear.speech(false))"
        got = self.page(*self.at(), js(turn), js("D.stop()"), js(turn), js("D.hear.final('open billing')"), {"eval": "asked.length"},
                        # the stop word itself comes as text after the next words have begun: those are heard
                        js(f"(asked.length = 0, {turn})"), {"sleep": 30}, js(turn), js("(D.hear.live('Stop'), D.hear.final('Stop.'), D.hear.final('open maps'))"),
                        {"eval": "asked.map((x) => x[1]).join()"})
        self.assertEqual((got[-6]["eval"], got[-1]["eval"]), (0, "open maps"))

    def test_for_whom_is_answered_by_a_bare_name_only(self):
        for text, step in (("Not billing", ["ignore", "", ""]), ("Open maps", ["open", "maps", ""]), ("yes", None), ("go on", None)):
            with self.subTest(text):
                got = self.page(*self.at(), *self.WHOM, js(f"phrase({json.dumps(text)})"), *([js(f"plan({json.dumps(step)})")] if step else []), {"sleep": 1200},
                                {"eval": "[document.getElementById('msg').value, document.querySelector('.dive-first').textContent]"})
                self.assertEqual(got[-1]["eval"], ["", "maps is open" if step and step[1] else "For whom?"])

    def test_go_on_answers_go_on_with_it(self):
        got = self.page(*self.at(), js("(document.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', bubbles: true })), phrase('open billing'))"),
                        js("plan(['open', 'billing', ''])"), js("phrase('go on')"), {"until": "location.hash === '#/s/billing'", "ms": 4000})
        self.assertTrue(got[-1]["until"])

    def test_an_old_noise_or_an_old_phrase_does_not_touch_a_send(self):
        # Date.now goes on by itself: a noise a minute ago, a click since, then "send"
        later = js("(window.now0 = Date.now, Date.now = () => now0() + 60000)")
        self.page(*self.ready(), js("(D.hear.speech(true), D.hear.speech(false))"), later, js("document.querySelector('#main .feed').dispatchEvent(new WheelEvent('wheel', { bubbles: true }))"),
                  js("(Date.now = () => now0() + 63000, phrase('Send'))"), {"sleep": 2600})
        self.assertEqual(len(self.sent()), 1)

    def test_send_waits_for_the_answer_about_the_words_before_it(self):
        got = self.page(*self.ready(), js("phrase('no wait, not that')"), js("phrase('Send')"), {"sleep": 2300}, {"eval": LINE})
        self.assertEqual((self.sent(), got[-1]["eval"]), ([], "Say it again, please|"))

    def test_a_request_that_begins_with_a_stop_word_is_heard(self):
        got = self.page(*self.at(), js("(D.hear.speech(true), D.hear.live('Stop'), D.hear.speech(false), D.hear.final('Stop the billing session'))"),
                        {"eval": "asked.map((x) => x[1]).join()"})
        self.assertEqual(got[-1]["eval"], "Stop the billing session")

    def test_send_does_not_go_under_other_words_or_the_persons_own_hand(self):
        for after in ("D.hear.speech(true)", "document.querySelector('#main .feed').dispatchEvent(new WheelEvent('wheel', { bubbles: true }))"):
            with self.subTest(after):
                self.page(*self.ready(), js("(D.hear.speech(true), D.hear.speech(false))"), {"sleep": 30}, js(after), js("D.hear.final('Send')"), {"sleep": 2400},
                          js("localStorage.clear()"))
                self.assertEqual(self.sent(), [])

    def test_send_said_while_typing_elsewhere_needs_no_question(self):
        self.page(*self.ready(), js("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', bubbles: true }))"), {"sleep": 50}, js("phrase('Send')"), {"sleep": 2600})
        self.assertEqual(len(self.sent()), 1)

    def test_nothing_leaves_a_plan_waiting_for_good(self):
        plan = [js("phrase('open billing')"), js("plan(['open', 'billing', ''])")]
        got = self.page(*self.at(), *plan, js("phrase('go on')"), {"until": "location.hash === '#/s/billing'", "ms": 4000},
                        # the small model does not answer: what it held up is stopped, and the reason is there
                        *self.at(), js("window.unheard = { error: 'x', data: { why: 'limit' } }"), js("D.runner.start([D.acts.open('billing')])"), js("phrase('whatever')"),
                        {"sleep": 300}, {"eval": f"[D.runner.state().mode, {LINE}]"},
                        *self.at(), js("phrase('whatever')"), js("D.hear.plan({ no: asked.at(-1)[0], steps: [['clarify', '', '']], why: 'limit' })"), {"eval": LINE},
                        js("D.runner.start([D.acts.open('billing')])"), js("phrase('undo')"), {"sleep": 700}, {"eval": "[location.hash, D.runner.busy()]"})
        said = [g["eval"] for g in got if "eval" in g]
        self.assertIn(["stopped", "The ChatGPT limit is used up|"], said)
        self.assertIn("The ChatGPT limit is used up|", said)
        self.assertEqual(said[-1], ["#/s/design", False])

    def test_the_button_after_a_send_by_voice_makes_no_second_message(self):
        # the request went, its answer did not come: the words stand in the field, and the person presses Send
        cut = """(window.f1 = fetch, window.ids = [], window.fetch = async (u, o) => { if (String(u).endsWith('/api/send')) { ids.push(JSON.parse(o.body).client_id);
          if (ids.length === 1) { await f1(u, o); throw new TypeError('cut'); } } return f1(u, o); }, 1)"""
        got = self.page(*self.ready(), {"eval": cut}, js("phrase('Send')"), {"until": "ids.length === 1", "ms": 5000}, {"sleep": 300}, {"mclick": "#main form.composer .send"},
                        {"until": "ids.length === 2", "ms": 5000}, {"eval": "new Set(ids).size"})
        self.assertEqual(got[-1]["eval"], 1)

    def test_words_taken_back_leave_no_mark_on_the_typed_ones(self):
        state = "import('/static/js/state.js').then((m) => { window.S = m.S; })"
        got = self.page(*self.at("billing"), js(state), js("D.runner.start([D.acts.write('billing', 'ok')])"), mode("answer"), {"eval": "S.dictated.billing"},
                        js("D.undo()"), {"eval": "'billing' in S.dictated"})
        self.assertEqual((got[-3]["eval"], got[-1]["eval"]), ("ok", False))

    def test_the_strip_names_every_reason_in_words(self):
        go = self.at()
        go[-3] = {"eval": go[-3]["eval"].replace("ears: () => ({ start: async () => ''", "ears: (h) => (window.H = h, { start: async () => { if (window.broken) throw new Error('x'); return ''; }")}
        got = self.page(*go, {"sleep": 100}, js("H.over('gone')"), {"eval": f"[D.on, {LINE}]"},
                        js("(window.broken = 1, D.turn(true))"), {"sleep": 100}, {"eval": f"[D.on, {LINE}]"}, js("(window.broken = 0, D.turn(true))"), {"sleep": 100},
                        js("dispatchEvent(new PageTransitionEvent('pagehide'))"), {"eval": "[D.on, !!document.querySelector('.dive')]"})
        said = [g["eval"] for g in got if isinstance(g.get("eval"), list)]
        self.assertEqual(said, [[False, "The connection to ChatGPT is lost|Press the microphone to turn it on"],
                                [False, "The voice didn't connect|Press the microphone to turn it on"], [False, False]])

    def test_off_and_on_again_leaves_one_microphone(self):
        # the first press is still at the browser's question when the person turns the mode off and on
        fake = """import('/ext/dive/ears.js').then((m) => { window.tracks = []; window.give = [];
          navigator.mediaDevices.getUserMedia = () => new Promise((ok) => give.push(() => { const s = new AudioContext().createMediaStreamDestination().stream; tracks.push(s.getTracks()[0]); ok(s); }));
          window.stops = []; const f = window.fetch; window.fetch = (u, o) => { if (String(u).includes('/api/dive/start')) return Promise.resolve(new Response('{"run":"r1","sdp":"bad"}'));
            if (String(u).includes('/api/dive/stop')) stops.push(JSON.parse(o.body).run); return f(u, o); };
          window.E = m.createEars({ speech() {}, live() {}, final() {}, plan() {}, over() {} }); window.out = []; })"""
        got = self.page(*self.at(), js(fake), {"until": "!!window.E", "ms": 4000}, js("(E.start().then((x) => out.push(x)), E.stop(), E.start().then((x) => out.push(x)))"),
                        js("give.forEach((f) => f())"), {"until": "out.length === 2", "ms": 6000}, {"eval": "[tracks[0].readyState, out.join()]"},
                        js("E.stop()"), {"eval": "[tracks.map((x) => x.readyState).join(), stops.join()]"})
        self.assertEqual(got[-3]["eval"], ["ended", "off,failed"])   # an answer the browser does not take is a reason, not an exception
        self.assertEqual(got[-1]["eval"], ["ended,ended", "r1"])

    def test_a_sound_taken_away_ends_the_speech_and_is_not_silence(self):
        # a phone call takes the sound in the middle of a word: the strip does not wait for its end for good
        fake = """import('/ext/dive/ears.js').then(async (m) => { window.woken = 0; window.said = []; window.ctx = null;
          window.AudioContext = class { constructor() { this.state = 'running'; ctx = this; } resume() { woken += 1; return Promise.resolve(); } close() { return Promise.resolve(); }
            createAnalyser() { return { getFloatTimeDomainData: (b) => b.fill(0.5) }; } createMediaStreamSource() { return { connect() {} }; } };
          const track = { enabled: true, stop() {} }, stream = { getAudioTracks: () => [track], getTracks: () => [track] };
          navigator.mediaDevices.getUserMedia = async () => stream;
          window.RTCPeerConnection = class extends EventTarget { iceGatheringState = 'complete'; localDescription = { sdp: 'x' }; addTrack() {} createDataChannel() {} createOffer() {} setLocalDescription() {} setRemoteDescription() {} close() {} };
          const f = window.fetch; window.fetch = (u, o) => String(u).includes('/api/dive/start') ? Promise.resolve(new Response('{"run":"r1","sdp":"y"}')) : String(u).includes('/api/dive/events') ? new Promise(() => {}) : f(u, o);
          window.E = m.createEars({ speech: (x) => said.push(x), live() {}, final() {}, plan() {}, over() {} }); await E.start(); })"""
        got = self.page(*self.at(), js(fake), {"until": "window.said?.length === 1", "ms": 5000}, js("(ctx.state = 'interrupted', ctx.onstatechange())"), {"sleep": 150},
                        js("window.till = E.until()"), {"sleep": 200}, {"eval": "[said.join(), woken, E.until() === till]"}, js("E.stop()"))
        self.assertEqual(got[-2]["eval"], ["true,false", 1, True])

    def test_a_section_is_no_session_to_press(self):
        got = self.page(*self.at(), js("phrase('open the schedule')"), js("plan(['open', 'to-schedule', ''])"), {"until": "location.hash === '#/schedule'", "ms": 5000},
                        {"sleep": 400}, {"eval": "[document.querySelector('.dive-first').textContent, document.querySelectorAll('.dive-first .dive-name').length]"})
        self.assertEqual(got[-1]["eval"], ["“Schedule” is open", 0])

    def test_send_glued_to_the_words_is_asked_about_and_not_sent(self):
        got = self.page(*self.at("billing"), js("phrase('Tell billing check the refunds. Send')"), js("plan(['draft', 'billing', 'check the refunds'])"),
                        {"until": "document.querySelector('.dive-first').textContent.startsWith('Take')", "ms": 6000},
                        {"eval": "document.getElementById('msg').value"}, js("phrase('yes')"), {"sleep": 900}, {"eval": "document.getElementById('msg').value"})
        self.assertEqual((got[-4]["eval"], got[-1]["eval"]), ("check the refunds. Send", "check the refunds"))
        self.assertFalse([e for e in self.spooled() if e["type"] == "message.received"])

    def test_the_button_lies_on_nothing_in_the_fields_row(self):
        apart = """(() => { const k = document.querySelector('.live-key').getBoundingClientRect();
          const hits = [...document.querySelectorAll('#main .dock button, #main .dock .stat-mod')].filter((n) => !n.matches('.live-key') && n.offsetWidth).filter((n) => { const r = n.getBoundingClientRect();
            return r.left < k.right - 0.5 && k.left < r.right - 0.5 && r.top < k.bottom - 0.5 && k.top < r.bottom - 0.5; });
          return hits.map((n) => n.className); })()"""
        self.ev("session.model_set", "billing", model="opus", channel="cli", owner=True)
        for theme in ("clean", "classic"):
            for w, h in ((1300, 820), (900, 700), (390, 844)):
                with self.subTest(f"{theme} {w}"):
                    got = self.page({"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": f"core:{theme}"})}}, {"size": [w, h]},
                                    *self.at("billing"), {"sleep": 300}, *self.shot(f"key-{theme}-{w}"), {"eval": apart})
                    self.assertEqual(got[-1]["eval"], [])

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

    def test_switched_off_in_settings_it_is_gone(self):
        self.page(*self.at(), js("window.before = 1"))
        self.assertEqual(self.req("POST", "/api/plugins/toggle", {"name": "dive", "enabled": False})[0], 200)
        self.ev("session.gist", "maps", text="tiles")   # the next snapshot carries the plugins as they are now
        got = self.page({"until": "!window.before && document.querySelectorAll('#list li[data-s]').length > 1", "ms": 9000}, {"sleep": 1000},
                        {"eval": "[!!document.querySelector('.live-key'), !!document.querySelector('.dive'), document.documentElement.classList.contains('dive-on')]"})
        self.assertEqual(got[-1]["eval"], [False, False, False])   # a page of its own again: the microphone went with the old one

    def test_in_the_phone_app_the_strip_stands_under_the_status_bar(self):
        app = "Object.defineProperty(navigator, 'userAgent', { configurable: true, get: () => 'Mozilla/5.0 (iPhone) AgentsHub/1.0 (iOS) AgentsHubSwitch/1' });"
        phone = [{"size": [390, 844]}, {"safe": {"top": 47, "bottom": 34}}]
        got = self.page(*phone, *[{**x, "init": app} if x.get("go", "about:blank") != "about:blank" else x for x in self.at("billing")], {"eval": "document.documentElement.classList.contains('in-app')"}, {"eval": CLEAR},
                        {"eval": "document.querySelector('.dive-cloud').getBoundingClientRect().top - 13 >= 47"},
                        js("D.runner.start([D.acts.write('billing', 'check the refunds')])"), {"sleep": 400}, *self.shot("app-390"),
                        {"eval": "document.querySelector('form.composer').getBoundingClientRect().bottom <= 844"})
        evals = [g["eval"] for g in got if isinstance(g.get("eval"), (bool, list))]
        self.assertEqual(evals[-4:], [True, [True, True, True], True, True])

    def shot(self, name):
        return [{"shot": os.path.join(SHOTS, f"dive-{name}.png")}] if SHOTS else []


def load_tests(loader, standard, pattern):
    """Only its own tests: the class inherits the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(Dive(n) for n in Dive.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
