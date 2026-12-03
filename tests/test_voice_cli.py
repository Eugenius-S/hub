"""`hub voice transcribe <file> [--remove]`: a saved recording (a plugin's audio cache, a voice message kept on disk) ->
its text on stdout, through the same voice the page microphone and Telegram use (modules/voice/transcribe). Before it
there was no command: a plugin that kept a recording for later told the session to run it and got «no command voice».
--remove deletes the file only after the text is out; a failure leaves the file where it was."""
import tests  # noqa: F401 — ignore the machine's settings
import json
import os
import subprocess
import sys
import tempfile
import unittest

from tests.fakes.exe import script

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB = os.path.join(REPO, "bin", "hub")


class VoiceCli(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="voice-cli-")
        self.state = os.path.join(self.dir, "state")
        os.makedirs(self.state)
        # a fake ffmpeg copies the input to the output; the fake recognizer says what the recording holds
        self.ffmpeg = script(os.path.join(self.dir, "ffmpeg"),
                             "import sys, shutil\na = sys.argv\nshutil.copy(a[a.index('-i') + 1], a[-1])\n")
        self.asr = script(os.path.join(self.dir, "asr"),
                          "import sys, json\ndata = open(sys.argv[1], 'rb').read().decode()\n"
                          "print(json.dumps({'text': ' heard ' + data + ' '}))\n")
        self.bad = script(os.path.join(self.dir, "bad"),
                          "import sys\nprint('error: model crashed', file=sys.stderr)\nsys.exit(3)\n")
        self.rec = os.path.join(self.dir, "feedback.webm")
        with open(self.rec, "wb") as f:
            f.write(b"hello")

    def hub(self, *args, cmd=None):
        cfg = os.path.join(self.dir, "hub.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump({"voice": {"cmd": f"{cmd} {{wav}}", "ffmpeg": self.ffmpeg}} if cmd else {}, f)
        env = {**os.environ, "HUB_STATE_DIR": self.state, "HUB_CONFIG": cfg, "HUB_CLI_WAIT": "0", "PYTHONUTF8": "1"}
        for k in ("HUB_SESSION", "VOICE_CMD"):
            env.pop(k, None)
        return subprocess.run([sys.executable, HUB, "voice", *args], env=env, capture_output=True, text=True,
                              encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)

    def test_the_text_goes_to_stdout_and_the_file_stays(self):
        r = self.hub("transcribe", self.rec, cmd=self.asr)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "heard hello"), r.stderr)
        self.assertTrue(os.path.exists(self.rec))

    def test_remove_deletes_the_file_after_the_text(self):
        r = self.hub("transcribe", self.rec, "--remove", cmd=self.asr)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "heard hello"), r.stderr)
        self.assertFalse(os.path.exists(self.rec))

    def test_a_failure_keeps_the_file_and_says_why(self):
        r = self.hub("transcribe", "--remove", self.rec, cmd=self.bad)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        self.assertIn("model crashed", r.stderr)
        self.assertTrue(os.path.exists(self.rec))

    def test_voice_off_keeps_the_file_and_names_the_way_to_turn_it_on(self):
        r = self.hub("transcribe", self.rec, "--remove")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("hub setup voice", r.stderr)
        self.assertTrue(os.path.exists(self.rec))

    def test_no_speech_is_not_a_text_and_the_file_stays(self):
        empty = script(os.path.join(self.dir, "empty"), "print('{\"text\": \"  \"}')\n")
        r = self.hub("transcribe", self.rec, "--remove", cmd=empty)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        self.assertTrue(os.path.exists(self.rec))

    def test_a_missing_file_is_named(self):
        gone = os.path.join(self.dir, "gone.webm")
        r = self.hub("transcribe", gone, cmd=self.asr)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("gone.webm", r.stderr)

    def test_help_names_the_command(self):
        r = self.hub("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hub voice transcribe", r.stdout)
        self.assertIn("--remove", r.stdout)


if __name__ == "__main__":
    unittest.main()
