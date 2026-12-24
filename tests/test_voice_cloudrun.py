"""The cloud row's run (modules/voice/cloud.py): the owner's proxy for its process alone (hub.json voice.proxy), a 403
named apart from a lost sign-in, the wait by the sound's length with retries, a long recording cut into parts. The
slot's code is a company's (an embed): a fake child or a fake main stands in; no network."""
import tests  # noqa: F401 — ignore the machine's settings
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import wave
from unittest import mock

from core import nethttp
from modules.voice import transcribe as voice
from tests.fakes.exe import script

PROXY = "http://user:secret@proxy.example:1"
NAMES = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "VOICE_CMD")
RATE = 16000


def wav(path, seconds, quiet=()):
    """A loud WAV with a silent second at every moment of `quiet`."""
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        for s in range(seconds):
            w.writeframes((b"\0\0" if s in quiet else b"\0\x10") * RATE)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="voice-cloud-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.state = os.path.join(self.dir, "state")
        os.makedirs(self.state)
        claude = os.path.join(self.dir, "claude")
        os.makedirs(claude)
        with open(os.path.join(claude, "settings.json"), "w") as f:
            json.dump({"env": {"HTTPS_PROXY": PROXY}}, f)
        self.enterContext(mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": claude}))
        for name in NAMES:
            os.environ.pop(name, None)
        self.ffmpeg = script(os.path.join(self.dir, "ffmpeg"),
                             "import sys, shutil\na = sys.argv\nshutil.copy(a[a.index('-i') + 1], a[-1])\n")


class Parent(Base):
    """transcribe() with a fake child in the cloud row's place."""

    def said(self, child, raw=b"x", **setting):
        path = os.path.join(self.dir, "child.py")
        with open(path, "w") as f:
            f.write("import json, os, sys, wave\n" + child)
        self.refused = []
        self.err = io.StringIO()
        with mock.patch.object(voice, "cloud_argv", return_value=[sys.executable, path, "{wav}"]), \
                mock.patch.object(voice, "local_argv", return_value=None), \
                mock.patch.object(voice, "_cloud_refused", side_effect=lambda st, why, fb: self.refused.append(why)), \
                contextlib.redirect_stderr(self.err):
            return voice.transcribe(raw, {"voice": {"ffmpeg": self.ffmpeg, **setting}}, ".wav", state=self.state)

    ENV = "print(json.dumps({'text': '|'.join(os.environ.get(k, '-') for k in ('HTTPS_PROXY', 'https_proxy'))}))\n"

    def test_the_proxy_of_the_settings_reaches_the_child_when_asked(self):
        self.assertEqual(self.said(self.ENV, proxy=True), f"{PROXY}|{PROXY}")
        self.assertNotIn("HTTPS_PROXY", os.environ)   # the child's alone
        self.assertNotIn("secret", self.err.getvalue())

    def test_off_by_default(self):
        self.assertEqual(self.said(self.ENV), "-|-")
        self.assertEqual(self.said(self.ENV, proxy="yes"), "-|-")

    def test_a_proxy_the_process_has_stays(self):
        with mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://outer.example:1"}):
            self.assertEqual(self.said(self.ENV, proxy=True), "http://outer.example:1|-")

    def test_the_proxy_is_not_in_the_argv(self):
        self.assertNotIn("secret", self.said("print(json.dumps({'text': ' '.join(sys.argv)}))\n", proxy=True))

    def test_the_command_of_the_owner_gets_no_proxy(self):
        path = script(os.path.join(self.dir, "asr"), "import json, os\n" + self.ENV)
        cfg = {"voice": {"cmd": f"{path} {{wav}}", "ffmpeg": self.ffmpeg, "proxy": True}}
        self.assertEqual(voice.transcribe(b"x", cfg, ".wav", state=self.state), "-|-")

    def test_blocked_is_a_code_of_its_own_and_the_status_is_logged(self):
        with self.assertRaises(voice.VoiceError) as got:
            self.said("print('voice: the cloud answered HTTP 403', file=sys.stderr)\n"
                      "print('a line of its own', file=sys.stderr)\n"
                      "print(json.dumps({'error': 'cloud_blocked'}))\nsys.exit(3)\n")
        self.assertEqual((got.exception.kind, self.refused), ("cloud_blocked", ["cloud_blocked"]))
        self.assertIn("voice: the cloud answered HTTP 403\n", self.err.getvalue())
        self.assertNotIn("a line of its own", self.err.getvalue())

    LENGTH = ("w = wave.open(sys.argv[1])\nn = w.getnframes()\n"
              "open(os.path.join(os.path.dirname(__file__), 'calls'), 'a').write('%d\\n' % n)\n")

    def long(self, child, quiet=(595, 1187)):
        with open(wav(os.path.join(self.dir, "long.wav"), 1300, quiet), "rb") as f:
            raw = f.read()
        try:
            return self.said(self.LENGTH + child, raw)
        finally:
            with open(os.path.join(self.dir, "calls")) as f:
                self.lengths = [int(x) for x in f]

    def test_a_long_recording_goes_in_parts_cut_where_it_is_quiet(self):
        text = self.long("print(json.dumps({'text': 'part%d' % (n // 16000)}))\n")
        self.assertEqual(text, "part595 part592 part112")
        self.assertEqual(sum(self.lengths), 1300 * RATE)   # nothing lost, nothing twice
        self.assertLessEqual(max(self.lengths), 600 * RATE)

    def test_a_part_with_no_speech_is_skipped(self):
        self.assertEqual(self.long("print(json.dumps({'text': '' if n > 594 * 16000 else 'a'}))\n"), "a a")

    def test_no_speech_in_any_part_is_no_speech(self):
        with self.assertRaises(voice.Empty):
            self.long("print(json.dumps({'text': ''}))\n")

    def test_a_failed_part_fails_the_whole(self):
        with self.assertRaises(voice.VoiceError) as got:
            self.long("if n < 594 * 16000: print(json.dumps({'error': 'cloud_failed'})); sys.exit(3)\n"
                      "print(json.dumps({'text': 'a'}))\n")
        self.assertEqual((got.exception.kind, len(self.lengths)), ("cloud_failed", 2))

    def test_a_steady_sound_is_cut_too(self):
        self.long("print(json.dumps({'text': 'a'}))\n", quiet=())
        self.assertEqual(sum(self.lengths), 1300 * RATE)
        self.assertLessEqual(max(self.lengths), 600 * RATE)


class Child(Base):
    """run(): the slot's main with the core's request around it."""

    def setUp(self):
        super().setUp()
        from modules.voice import cloud
        self.cloud = cloud
        self.wav = wav(os.path.join(self.dir, "a.wav"), 100)

    def answers(self, *answers, args=None):
        """A main as the embed's: asks once, prints its JSON; -> (exit code, what it printed, the waits, the pauses)."""
        waits, left = [], list(answers)

        def request(method, url, body=None, headers=None, timeout=30, limit=None):
            waits.append(timeout)
            got = left.pop(0)
            if isinstance(got, Exception):
                raise got
            return got, {}, b"{}"

        def main(argv):
            try:
                status = nethttp.request("POST", "https://service.example/", b"", {}, timeout=10, limit=9)[0]
            except OSError:
                status = 0
            print(json.dumps({"text": "hello"} if status == 200 else
                             {"error": "cloud_login" if status in (401, 403) else "cloud_failed"}))
            return 0 if status == 200 else 3

        out, self.err = io.StringIO(), io.StringIO()
        with mock.patch.object(nethttp, "request", request), mock.patch.object(self.cloud.time, "sleep"), \
                mock.patch.object(self.cloud.Asker.__init__, "__defaults__", (lambda s: None, self.cloud.time.monotonic)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(self.err):
            code = self.cloud.run(main, args or [self.wav, "--state", self.state])
            self.assertIs(nethttp.request, request)   # put back
        return code, json.loads(out.getvalue()), waits

    def test_a_403_is_blocked_not_a_lost_sign_in(self):
        code, said, waits = self.answers(403)
        self.assertEqual((code, said, len(waits)), (3, {"error": "cloud_blocked"}, 1))
        self.assertEqual(self.err.getvalue(), "voice: the cloud answered HTTP 403\n")

    def test_a_401_stays_a_lost_sign_in(self):
        self.assertEqual(self.answers(401)[:2], (3, {"error": "cloud_login"}))

    def test_no_answer_and_a_5xx_are_asked_again(self):
        code, said, waits = self.answers(ConnectionResetError(f"via {PROXY}"), 502, 200)
        self.assertEqual((code, said, len(waits)), (0, {"text": "hello"}, 3))
        self.assertNotIn("secret", self.err.getvalue())

    def test_three_tries_and_no_more(self):
        code, said, waits = self.answers(502, 502, 502, 200)
        self.assertEqual((code, said, len(waits)), (3, {"error": "cloud_failed"}, 3))

    def test_the_wait_grows_with_the_sound(self):
        self.assertEqual(self.answers(200)[2], [self.cloud.answer_wait(self.cloud.seconds(self.wav))])
        self.assertGreater(self.cloud.answer_wait(300), 2 * 9.3)
        self.assertGreater(self.cloud.answer_wait(900), 2 * 20.1)
        self.assertLess(self.cloud.answer_wait(self.cloud.PART), self.cloud.START + self.cloud.PART)

    def test_no_try_past_the_end_of_the_time(self):
        now, asked = [0.0], []

        def request(*a, timeout=None, limit=None):
            asked.append(timeout)
            now[0] += timeout
            raise TimeoutError()
        ask = self.cloud.Asker(request, 10, 15, sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(TimeoutError):
            ask("POST", "https://service.example/")
        self.assertEqual(asked, [10, 4])

    def test_the_check_goes_the_same_way(self):
        self.assertEqual(self.answers(403, args=["--check", "--state", self.state])[1], {"error": "cloud_blocked"})
        seen = {}

        def child(argv, timeout, cancel, deadline, **kw):
            seen.update(kw["env"], argv=argv)
            return voice.subprocess.CompletedProcess(argv, 3, b'{"error": "cloud_blocked"}\n', b"")
        with mock.patch.object(voice, "_run", child):
            self.assertEqual(self.cloud.check(self.state, {"voice": {"proxy": True}}, "en"), "cloud_blocked")
        self.assertEqual(seen["HTTPS_PROXY"], PROXY)
        self.assertNotIn("secret", " ".join(seen["argv"]))


class Words(unittest.TestCase):
    def test_every_code_has_words_everywhere(self):
        from core import i18n
        from modules.setup import job
        from modules.telegram import bot
        from modules.web import server
        for code in voice.CLOUD_CODES:
            for table in (job.CLOUD_WHY, bot.VOICE_WHY, server.Web.VOICE_WHY):
                self.assertNotEqual(i18n.t(table[code]), table[code])
        self.assertIn("cloud_blocked", voice.CLOUD_CODES)

    def test_the_slots_code_of_an_earlier_build_learns_the_new_code(self):
        from modules.voice import cloud
        slot = mock.Mock(CODES=("cloud_login",), WHY={"cloud_login": "k"})
        cloud.teach(cloud.teach(slot))
        self.assertEqual(slot.CODES, ("cloud_login", "cloud_blocked"))
        self.assertIn("cloud_blocked", slot.WHY)
        cloud.teach(object())   # neither table: nothing to add


if __name__ == "__main__":
    unittest.main()
