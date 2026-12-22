"""A thin first snapshot on /api/stream?delta=2&lean=thin (feature `stream.lean`, modules/web/stream_lean.py): on a
long-lived hub a thousand and more retired executors make most of the first `snapshot` event, and a phone draws nothing
before it has the whole event. The first snapshot of such a stream carries every session, the retired ones with only
the fields the list reads; the next patch brings the rest as an ordinary item delta. The snapshot plus that patch is the
snapshot a plain stream sends; a small hub and a client that does not ask get the stream as before."""
import tests  # noqa: F401 — hide the machine's settings (~/.config/hub-core), see tests/__init__.py
import http.client
import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import platforms
from core import journal
from modules.testchrome import chrome as testchrome
from modules.web import server as web_server
from modules.web import stream_delta, stream_lean
from modules.web.server import Web
from tests import test_web_e2e as e2e
from tests.test_web_stream_delta import apply

ROOT = Path(__file__).resolve().parents[1]
OWNER ={"channel": "cli", "owner": True}
HEAVY = {"model": "opus", "effort": "high", "builtins": ["/cmd"] * 80, "plugins": ["p"] * 20, "mcp": ["srv"] * 10}
OWN = ("clock", "reader", "seq")   # what differs between two builds of one state: not part of the comparison
dumps = lambda v: json.dumps(v, ensure_ascii=False)


def hand_in(j, name, read=True):
    """An executor of the lead that does its task and hands in the ordinary way (a result, then the retiring close, not
    the owner's stop): asleep and retired, its answer unread until the owner looks at it (`read`)."""
    j.append("session.requested", name, {"cwd": "/w/x", "session_id": "s-" + name, "raised_by": "lead",
                                         "executor": True, **OWNER})
    j.append("session.started", name, {})
    j.append("session.info", name, HEAVY)
    j.append("turn.started", name, {"prompt_head": "task"})
    said = j.append("turn.result", name, {"text": f"Done: {name}"})
    j.append("turn.stopped", name, {})
    j.append("session.close_requested", name, {"retire": True, **OWNER})
    if read:
        j.append("owner.seen", name, {"seq": said["seq"], **OWNER})


def hub(j, retired, live=2, handed=0):
    """A lead with `live` live sessions and `retired` executors the owner stopped, each with a heavy info, and `handed`
    executors that handed in the ordinary way, the last of them unread."""
    j.append("session.requested", "lead", {"cwd": "/w", "session_id": "s-lead", **OWNER})
    j.append("session.started", "lead", {})
    for i in range(live):
        j.append("session.requested", f"live{i}", {"cwd": "/w/live", "session_id": f"s-live{i}", **OWNER})
    for i in range(retired):
        name = f"x{i:03}"
        j.append("session.requested", name, {"cwd": "/w/x", "session_id": "s-" + name, "raised_by": "lead",
                                             "executor": True, **OWNER})
        j.append("session.started", name, {})
        j.append("session.info", name, HEAVY)
        j.append("session.stop_requested", name, OWNER)
    for i in range(handed):
        hand_in(j, f"d{i:03}", read=i < handed - 1)


def bare(state):
    return {k: v for k, v in state.items() if k not in OWN and k != "_n"}


class Thin(unittest.TestCase):
    """stream_lean.thin on the parts the stream builds from a real journal."""

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="hublean-")
        self.addCleanup(platforms.current.rmtree, self.state)
        self.j = journal.Journal(os.path.join(self.state, "journal.jsonl"))

    def parts(self, retired, handed=0):
        hub(self.j, retired, handed=handed)
        web = Web(self.state)
        web.tail.poll()
        snap = web.with_clock(web.tail.snapshot)
        return {k: dumps(v) for k, v in snap.items()}

    def test_the_first_snapshot_plus_the_next_patch_is_the_whole_snapshot(self):
        parts = self.parts(12)
        first = stream_lean.thin(parts, least=10)
        self.assertIsNotNone(first)
        self.assertLess(len(first["sessions"]), len(parts["sessions"]) / 2)
        self.assertEqual({k: v for k, v in first.items() if k != "sessions"}, {k: v for k, v in parts.items() if k != "sessions"})
        cut = json.loads(first["sessions"])
        whole = {s["name"]: s for s in json.loads(parts["sessions"])}
        self.assertEqual([s["name"] for s in cut], list(whole), "every session, in the same order")
        for s in cut:
            if whole[s["name"]].get("retired"):
                self.assertLessEqual(set(s), stream_lean.THIN)
                self.assertTrue({"name", "state", "status", "label", "retired", "raised_by"} <= set(s), s)
                self.assertEqual(list(s), [k for k in whole[s["name"]] if k in stream_lean.THIN], "the keys keep their order")
            else:
                self.assertEqual(s, whole[s["name"]], "a live session goes whole")
        rest = json.loads(stream_delta.patch(first, parts, 1))
        self.assertEqual(rest["_n"], 1)
        self.assertEqual(set(rest) - {"_n", "_delta", "sessions"}, set(), "only the sessions follow")
        got = apply({k: json.loads(v) for k, v in first.items()}, rest)
        self.assertEqual(dumps(bare(got)), dumps(bare({k: json.loads(v) for k, v in parts.items()})))

    def test_an_executor_that_handed_in_is_cut_once_read_and_goes_whole_while_unread(self):
        # not only the ones the owner stopped: a result handed in the ordinary way leaves the executor asleep and retired,
        # with its answer unread until the owner looks at it
        parts = self.parts(3, handed=4)
        first = stream_lean.thin(parts, least=7)
        cut = {s["name"]: s for s in json.loads(first["sessions"])}
        whole = {s["name"]: s for s in json.loads(parts["sessions"])}
        for name in ("d000", "d001", "d002"):
            self.assertTrue(whole[name]["retired"] and not whole[name].get("stopped"), name)
            self.assertLessEqual(set(cut[name]), stream_lean.THIN, name)
            self.assertTrue({"last_out", "seen", "retired", "label", "status"} <= set(cut[name]), cut[name])
        self.assertTrue(whole["d003"]["unread"])
        self.assertEqual(cut["d003"], whole["d003"], "the unread one goes whole")

    def test_a_retired_session_that_wants_the_owner_goes_whole(self):
        # what puts a row into the list's sections of what needs the owner (sidebar.js needsYou): the row is there from
        # the first frame with what it shows, not a second later
        parts = self.parts(8)
        rows = json.loads(parts["sessions"])
        marks = [{"unread": True}, {"attention": {"text": "stuck"}}, {"pending": [{"id": "q1", "since": 1}]},
                 {"terminal": True}, {"status": "waiting"}, {"requests": [{"tool": "x", "state": "needs-owner"}]}]
        retired = [s for s in rows if s.get("retired")]
        for s, mark in zip(retired, marks):
            s.update(mark)
        first = stream_lean.thin({**parts, "sessions": dumps(rows)}, least=8)
        cut = {s["name"]: s for s in json.loads(first["sessions"])}
        for s, mark in zip(retired, marks):
            self.assertEqual(cut[s["name"]], s, mark)
        for s in retired[len(marks):]:
            self.assertLessEqual(set(cut[s["name"]]), stream_lean.THIN, "a quiet one is cut")

    def test_a_hub_with_few_retired_sessions_is_not_cut(self):
        parts = self.parts(3)
        self.assertIsNone(stream_lean.thin(parts))
        self.assertIsNone(stream_lean.thin(parts, least=4))
        self.assertIsNotNone(stream_lean.thin(parts, least=3))
        self.assertIsNone(stream_lean.thin({**parts, "sessions": "[1, 2]"}, least=0))
        self.assertIsNone(stream_lean.thin({k: v for k, v in parts.items() if k != "sessions"}, least=0))

    def test_only_lean_thin_asks(self):
        self.assertTrue(stream_lean.asked("/api/stream?delta=2&lean=thin"))
        for path in ("/api/stream?delta=2", "/api/stream?delta=2&lean=1", "/api/stream?delta=2&lean=thin&lean=thin",
                     "/api/stream?delta=2&lean=Thin", "/api/stream?lean=thin", "/api/stream?delta=1&lean=thin"):
            self.assertFalse(stream_lean.asked(path), path)


class ThinStream(unittest.TestCase):
    """The stream itself: the thin snapshot, the rest as patch 1, a cut stream and a reconnect, a stream as before."""

    RETIRED = 6

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="hublean-")
        self.j = journal.Journal(os.path.join(self.state, "journal.jsonl"))
        hub(self.j, self.RETIRED)
        self.web = Web(self.state)
        self.web.tail.poll()
        self.server = self.web.serve(port=0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        for patch in (mock.patch.object(stream_lean, "MIN", self.RETIRED), mock.patch.object(stream_lean, "REST_AFTER", 0.2)):
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self.web.stop.set()
        self.server.shutdown()
        self.server.server_close()
        platforms.current.rmtree(self.state)

    def open(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}"})
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        return c, r

    def event(self, r):
        """(kind, data) of the next event; ("ping", "") for a comment."""
        kind = None
        while True:
            line = r.fp.readline().decode()
            self.assertTrue(line, "stream closed before an event")
            if line.startswith(":"):
                return "ping", ""
            if line.startswith("event:"):
                kind = line[6:].strip()
            elif line.startswith("data:"):
                return kind, line[5:].strip()

    def whole(self):
        """The state a plain delta stream starts with now."""
        c, r = self.open("/api/stream?delta=2")
        kind, raw = self.event(r)
        c.close()
        self.assertEqual(kind, "snapshot")
        return json.loads(raw)

    def until(self, r, state, done):
        for _ in range(30):
            kind, raw = self.event(r)
            if kind == "patch":
                state = apply(state, json.loads(raw))
                self.assertIsNotNone(state, "a patch that does not fit")
                if done(state):
                    return state
        self.fail("the stream never reached the state")

    def retired(self, state):
        return [s for s in state["sessions"] if s.get("retired")]

    def test_the_first_snapshot_is_thin_and_the_rest_is_the_next_patch(self):
        c, r = self.open("/api/stream?delta=2&lean=thin")
        self.addCleanup(c.close)
        kind, raw = self.event(r)
        self.assertEqual(kind, "snapshot")
        first = json.loads(raw)
        self.assertIn("stream.lean", first["features"])
        self.assertEqual(len(self.retired(first)), self.RETIRED)
        for s in self.retired(first):
            self.assertLessEqual(set(s), stream_lean.THIN)
        kind, raw = self.event(r)
        self.assertEqual(kind, "patch")
        rest = json.loads(raw)
        self.assertEqual(rest["_n"], 1, "the rest is the first patch of the connection")
        state = apply(first, rest)
        self.assertNotIn("info", set().union(*map(set, self.retired(first))))
        self.assertEqual(dumps(bare(state)), dumps(bare(self.whole())))
        # what changes after it comes as usual, numbered on
        self.j.append("session.requested", "maps", {"cwd": "/w", "session_id": "s-maps", **OWNER})
        self.web.tail.poll()
        state = self.until(r, state, lambda s: "maps" in [x["name"] for x in s["sessions"]])
        self.assertGreater(state["_n"], 1)
        self.assertEqual(dumps(bare(state)), dumps(bare(self.whole())))

    def test_a_stream_cut_before_the_rest_and_opened_again_gets_the_whole_state(self):
        with mock.patch.object(stream_lean, "REST_AFTER", 30):   # the rest is not sent while the first stream lives
            c, r = self.open("/api/stream?delta=2&lean=thin")
            kind, raw = self.event(r)
            self.assertEqual(kind, "snapshot")
            self.assertEqual(len(self.retired(json.loads(raw))), self.RETIRED)
            c.close()   # the phone lost the network between the first frame and the rest
        self.j.append("session.requested", "maps", {"cwd": "/w", "session_id": "s-maps", **OWNER})   # meanwhile
        self.web.tail.poll()
        c, r = self.open("/api/stream?delta=2&lean=thin")
        self.addCleanup(c.close)
        kind, raw = self.event(r)
        self.assertEqual(kind, "snapshot", "a new connection starts with a snapshot")
        first = json.loads(raw)
        self.assertNotIn("_n", first)
        kind, raw = self.event(r)
        state = apply(first, json.loads(raw))
        self.assertEqual(state["_n"], 1)
        names = [s["name"] for s in state["sessions"]]
        self.assertEqual(len(names), len(set(names)), "no session twice")
        self.assertIn("maps", names, "nothing lost")
        self.assertEqual(dumps(bare(state)), dumps(bare(self.whole())))

    def test_a_small_hub_and_a_client_that_does_not_ask_get_the_stream_as_before(self):
        # one shared build for every stream (Web.stream_view): the first events are comparable byte for byte
        with mock.patch.object(web_server, "STREAM_GAP", 60.0):
            plain, lean = self.open("/api/stream?delta=2"), self.open("/api/stream?delta=2&lean=thin")
            for c, _ in (plain, lean):
                self.addCleanup(c.close)
            asked = self.event(lean[1])
            with mock.patch.object(stream_lean, "MIN", self.RETIRED + 1):   # one retired session too few to pay
                small = self.open("/api/stream?delta=2&lean=thin")
                self.addCleanup(small[0].close)
                not_cut = self.event(small[1])
            whole = self.event(plain[1])
        self.assertEqual(not_cut, whole, "a small hub: the first snapshot byte for byte as a plain stream's")
        self.assertNotEqual(asked, whole)
        self.assertEqual(len(self.retired(json.loads(whole[1]))[0]), len(self.retired(self.whole())[0]))
        small[1].fp.raw._sock.settimeout(1.0)   # no rest follows the whole snapshot: nothing comes within the gap
        with self.assertRaises(TimeoutError):
            self.event(small[1])


@unittest.skipUnless(e2e.READY, "Google Chrome and node are needed")
class ThinPage(e2e.PageInChrome):
    """The page on a thin first snapshot: a retired executor's chat, its tools and the list open without errors while
    its heavy fields (info, usage, tools) have not come yet. The page asks `lean=thin` itself (appkept.js): a page that
    has not seen the hub yet asks when an earlier start kept that the hub names `stream.lean`, which ASK sets up. Both
    kinds of retired executor are there: the ones the owner stopped (x…) and the ones that handed in the ordinary way
    (d…, the last of them unread)."""

    ASK = "localStorage.setItem('hub.stream.lean', '1')"
    STATE = {"eval": "import('/static/js/state.js').then((m) => { window.__m = m; }), 1"}
    THIN = """(() => { const S = ((window.__m || {}).S || {}).snap || {}; const of = (n) => (S.sessions || []).find((x) => x.name === n);
      return ['x000', 'd000'].every((n) => of(n) && !('info' in of(n)) && !('usage' in of(n)) && !('tools' in of(n))); })()"""

    def test_a_retired_chat_its_tools_and_the_list_open_on_a_thin_snapshot(self):
        hub(self.j, 3, handed=3)
        self.settle()
        with mock.patch.object(stream_lean, "MIN", 3), mock.patch.object(stream_lean, "REST_AFTER", 60):
            got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/x000", "init": self.ASK},
                            {"errors": 500},   # from here on every error of the page is collected
                            self.STATE, {"until": self.THIN, "ms": 15000},
                            {"until": "document.querySelector('#app').dataset.view === 'session' && "
                                      "!!document.querySelector('.dock .status')", "ms": 8000},
                            {"eval": "location.hash = '#/kit/x000'"},
                            {"until": "!!document.querySelector('main > .kit-head')", "ms": 8000},
                            {"eval": "location.hash = '#/'"},
                            {"until": "[...document.querySelectorAll('#list li')].some((li) => "
                                      "li.textContent.includes('lead'))", "ms": 8000},
                            {"until": self.THIN, "ms": 1000},
                            {"errors": 1500},   # a reload: a new stream, thin again
                            self.STATE, {"until": self.THIN, "ms": 15000})
        self.assertTrue(got[3]["until"], "the page holds a thin snapshot")
        self.assertTrue(got[4]["until"], "the chat of a retired executor with its status line")
        self.assertTrue(got[6]["until"], "its skills and tools")
        self.assertTrue(got[8]["until"], "the list")
        self.assertTrue(got[9]["until"], "still thin: everything above was checked on the thin snapshot")
        self.assertEqual(got[10]["errors"], [])
        self.assertTrue(got[12]["until"], "thin again after a reload")

    LIST = "[...document.querySelectorAll('#list li')].map((li) => li.className + ':' + li.textContent).join('\\n')"
    # each executor's row: its height and where it stands in the list
    PLACE = """[...document.querySelectorAll('#list li[data-f]')].map((li) => { const r = li.getBoundingClientRect();
      return `${li.dataset.f} ${Math.round(r.height)}@${Math.round(r.top)}`; }).join(', ')"""
    WHOLE = """(() => { const S = ((window.__m || {}).S || {}).snap || {}; const of = (n) => (S.sessions || []).find((x) => x.name === n);
      return ['x000', 'd000'].every((n) => of(n) && 'info' in of(n)); })()"""

    def roles(self):
        """The list by roles (sidebar.roles): an executor is a task row, a handed-in one shows the start of its answer."""
        cfg = os.path.join(self.state, "hub.json")
        with open(cfg, "w") as f:
            json.dump({"sidebar": {"roles": True}}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)

    def test_the_list_on_a_thin_snapshot_is_the_list_of_the_whole_one(self):
        self.roles()
        hub(self.j, 3, handed=3)
        self.settle()
        with mock.patch.object(stream_lean, "MIN", 3), mock.patch.object(stream_lean, "REST_AFTER", 4):
            # an open executor unfolds its lead's executors: the retired rows are drawn
            got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/x000", "init": self.ASK}, self.STATE,
                            {"until": self.THIN, "ms": 15000},
                            {"until": "[...document.querySelectorAll('#list li')].some((li) => "
                                      "li.textContent.includes('x002'))", "ms": 8000},
                            {"sleep": 300}, {"eval": self.LIST}, {"eval": self.PLACE}, {"until": self.THIN, "ms": 1000},
                            {"until": self.WHOLE, "ms": 15000}, {"sleep": 600}, {"eval": self.LIST}, {"eval": self.PLACE})
        self.assertTrue(got[2]["until"], "thin first")
        self.assertTrue(got[7]["until"], "still thin when the first list was read")
        self.assertTrue(got[8]["until"], "then whole")
        # the classic list keeps the empty second line's height: nothing moves when the rest comes
        self.assertEqual(got[6]["eval"], got[11]["eval"], "every row of the list has its height and place before the rest")
        self.assertIn("lead", got[5]["eval"])
        self.assertIn("x002", got[5]["eval"], "the retired rows are in the list")
        self.assertIn("x000stopped", got[5]["eval"], "a stopped executor's caption on the thin snapshot")
        thin, whole = got[5]["eval"], got[10]["eval"]
        # an executor that handed in and was read (d001) is cut: its answer's start (out_head) is not in the thin
        # snapshot, so its row is the mark and the name with no second line (no placeholder text) until the rest comes
        self.assertIn("\n:✓d001\n", thin, "a handed-in row on the thin snapshot: the mark and the name only")
        self.assertNotIn("Done: d001", thin)
        self.assertIn("Done: d002", thin, "the one nobody has read is whole, its second line is there")
        self.assertIn("\n:✓d001Done: d001\n", whole, "the rest brings the second line")
        self.assertEqual(re.sub(r"(✓d00[01])Done: d00[01]", r"\1", whole), thin,
                         "the rest adds those second lines and nothing else: the same rows, sections and words")

    # the streams the page opens, in order (only recorded: the page's own EventSource does the work)
    URLS = ("window.__urls = []; const ES = window.EventSource; window.EventSource = class extends ES { "
            "constructor(u, o) { super(u, o); window.__urls.push(String(u)); } }")
    # a reconnect over the whole list (a broken stream, a phone back from the lock screen, connect(true)); while the new
    # stream starts, every 25 ms: does the read executor that handed in still show its second line
    RECONNECT = """(() => { window.__lost = 0; window.__looks = 0; window.__t = setInterval(() => { window.__looks++;
      const lb = document.querySelector('#list li[data-f="d001"] .lb'); if (!lb || !lb.textContent) window.__lost++; }, 25);
      import('/static/js/api.js').then((m) => m.connect(true)); return 1; })()"""

    def test_a_reconnect_over_the_whole_list_keeps_its_rows(self):
        self.roles()
        hub(self.j, 3, handed=3)
        self.settle()
        with mock.patch.object(stream_lean, "MIN", 3), mock.patch.object(stream_lean, "REST_AFTER", 4):
            got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/x000", "init": self.ASK + "; " + self.URLS}, self.STATE,
                            {"until": self.WHOLE, "ms": 20000},
                            {"until": "[...document.querySelectorAll('#list li')].some((li) => "
                                      "li.textContent.includes('Done: d001'))", "ms": 8000},
                            {"sleep": 300}, {"eval": self.LIST}, {"eval": self.PLACE},
                            {"eval": self.RECONNECT},
                            {"until": "window.__urls.length === 2 && window.__looks > 100", "ms": 15000},
                            {"eval": "clearInterval(window.__t), [window.__lost, window.__urls]"},
                            {"eval": self.LIST}, {"eval": self.PLACE})
        self.assertTrue(got[2]["until"] and got[3]["until"], "the whole list first")
        self.assertTrue(got[8]["until"], "a second stream, watched for more than 2.5 s (less than the rest's wait)")
        lost, urls = got[9]["eval"]
        self.assertEqual(lost, 0, "the handed-in row never lost its second line")
        self.assertIn("lean=thin", urls[0], "the cold start asks the thin snapshot")
        self.assertNotIn("lean=", urls[1], "a page with the whole list in hand asks the plain stream")
        self.assertEqual(got[5]["eval"], got[10]["eval"], "the same list after the reconnect")
        self.assertEqual(got[6]["eval"], got[11]["eval"], "and nothing moved")


NODE, NODE_WHY = testchrome.node()


@unittest.skipUnless(NODE, NODE_WHY or "Node is required for the stream address fixture")
class PageAsks(unittest.TestCase):
    """appkept.js streamUrl: the page asks `lean=thin` only when nothing is drawn yet (no snapshot in hand) and a start
    before it saw the hub name `stream.lean`; a page with a snapshot (a reconnect, a reroute) and a page of an older hub
    get the address they always got. Node with a fake localStorage."""

    def js(self, body, agent="Mozilla/5.0 Chrome/140"):
        prelude = r'''
import assert from 'node:assert/strict';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
const store = new Map();
globalThis.localStorage = {getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k)};
Object.defineProperty(globalThis, 'navigator', {value: {userAgent: AGENT}, configurable: true});
globalThis.document = {visibilityState: 'visible', addEventListener: () => {}};   // appdata.js, which appkept.js reads
globalThis.addEventListener = () => {};
const m = await import(pathToFileURL(path.resolve('modules/web/static/js/appkept.js')).href);
'''.replace("AGENT", repr(agent))
        result = subprocess.run([NODE, "--input-type=module", "-e", prelude + body], cwd=ROOT, capture_output=True,
                                text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr[-4000:])

    def test_an_older_hub_gets_the_address_it_always_got_and_a_new_one_is_asked_thin_on_a_cold_start(self):
        self.js(r"""
const older = {features: ['upload.raw', 'stream.delta2']}, newer = {features: ['upload.raw', 'stream.delta2', 'stream.lean']};
assert.equal(m.streamUrl(), '/api/stream?delta=2', 'nothing seen yet');
m.learnLean(older);
assert.equal(m.streamUrl(), '/api/stream?delta=2', 'an older hub');
m.learnLean({});   // a snapshot with no features says nothing
m.learnLean({features: 'stream.lean'});   // features that are not a list neither
assert.equal(m.streamUrl(), '/api/stream?delta=2');
m.learnLean(newer);
assert.equal(m.streamUrl(), '/api/stream?delta=2&lean=thin', 'the next start asks before its first snapshot');
assert.equal(m.streamUrl(true), '/api/stream?delta=2&lean=thin', 'the same on a stream opened afresh');
m.learnLean(older);   // the hub went back to an older server
assert.equal(m.streamUrl(), '/api/stream?delta=2');
""")

    def test_a_page_with_a_snapshot_in_hand_reconnects_to_the_plain_stream(self):
        self.js(r"""
const older = {features: ['stream.delta2']}, newer = {features: ['stream.delta2', 'stream.lean']};
m.learnLean(newer);
// a reconnect, a reroute, connect(true): the whole list is on the screen, a thin frame would replace it
assert.equal(m.streamUrl(false, newer), '/api/stream?delta=2', 'a reconnect to a hub that names it');
assert.equal(m.streamUrl(true, newer), '/api/stream?delta=2');
assert.equal(m.streamUrl(false, older), '/api/stream?delta=2');
assert.equal(m.streamUrl(false, {}), '/api/stream?delta=2', 'any snapshot in hand, even one with no features');
assert.equal(m.streamUrl(), '/api/stream?delta=2&lean=thin', 'the flag is still there for the next cold start');
localStorage.getItem = () => { throw new Error('refused'); };   // a store that refuses: the plain address
assert.equal(m.streamUrl(), '/api/stream?delta=2');
assert.doesNotThrow(() => m.learnLean(newer));
""")

    def test_in_the_app_the_keeper_query_goes_after_it(self):
        self.js(r"""
const newer = {features: ['stream.lean']};
assert.equal(m.keeping, true);
assert.equal(m.streamUrl(), '/api/stream?delta=2&kept=1');
m.learnLean(newer);
assert.equal(m.streamUrl(), '/api/stream?delta=2&lean=thin&kept=1');
assert.equal(m.streamUrl(true), '/api/stream?delta=2&lean=thin&kept=fresh');
assert.equal(m.streamUrl(false, newer), '/api/stream?delta=2&kept=1', 'a reconnect of the app');
""", agent="Mozilla/5.0 AgentsHub/1.0 (iOS) AgentsHubSwitch/1 AgentsHubCache/1 AgentsHubData/1")


def load_tests(loader, standard, pattern):
    """Only our own: PageInChrome's tests run in test_web_e2e."""
    suite = unittest.TestSuite()
    for case in (Thin, ThinStream, ThinPage, PageAsks):
        suite.addTests(case(n) for n in case.__dict__ if n.startswith("test"))
    return suite


if __name__ == "__main__":
    unittest.main()
