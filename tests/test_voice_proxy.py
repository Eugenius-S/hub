"""hub.json `voice.proxy` (off by default, like telegram.proxy): where ChatGPT is closed to the machine's network, its
recognition alone goes through the proxy of the Claude Code settings. The parts of the hub are started without it."""
import tests  # noqa: F401 — keeps the machine's settings out
import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

from modules.voice import transcribe as voice
from platforms import current
from tests.fakes.exe import script

PROXY = "http://user:secret@settings.example:443"
NAMES = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")


class VoiceProxy(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="voice-proxy-")
        self.addCleanup(current.rmtree, self.dir)
        self.enterContext(mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.dir}))
        for name in NAMES:
            os.environ.pop(name, None)
        self.settings({"HTTPS_PROXY": PROXY})
        self.ffmpeg = script(os.path.join(self.dir, "ffmpeg"),
                             "import sys, shutil\na = sys.argv\nshutil.copy(a[a.index('-i') + 1], a[-1])\n")
        # a recognizer that answers with what it got: the proxy of its environment and its command line
        self.asr = script(os.path.join(self.dir, "asr"),
                          "import json, os, sys\ngot = [os.environ.get(n) for n in ('HTTPS_PROXY', 'https_proxy')]\n"
                          "print(json.dumps({'text': json.dumps([got, sys.argv[1:]])}))\n")

    def settings(self, env):
        with open(os.path.join(self.dir, "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"env": env}, f)

    def recognized(self, proxy=None, cmd=False):
        """(the proxy names the recognizer's process saw, its arguments, what the hub logged)."""
        cfg = {"voice": {"ffmpeg": self.ffmpeg, **({} if proxy is None else {"proxy": proxy}),
                         **({"cmd": f"{self.asr} {{wav}}"} if cmd else {})}}
        said = io.StringIO()
        with mock.patch.object(voice, "cloud_argv", lambda state=None: [self.asr, "{wav}"]), \
                mock.patch.object(voice, "local_argv", lambda state=None: None), contextlib.redirect_stderr(said):
            got, argv = json.loads(voice.transcribe(b"rec", cfg))
        return got, argv, said.getvalue()

    def test_on_the_cloud_process_takes_the_proxy_of_the_settings(self):
        got, argv, said = self.recognized(proxy=True)
        self.assertEqual(got, [PROXY, PROXY])
        self.assertNotIn("secret", " ".join(argv) + said)
        self.assertNotIn("HTTPS_PROXY", os.environ)   # the hub's own process stays direct

    def test_off_by_default(self):
        self.assertEqual(self.recognized()[0], [None, None])
        self.assertEqual(self.recognized(proxy="yes")[0], [None, None])

    def test_a_proxy_already_in_the_environment(self):
        os.environ["https_proxy"] = "http://outer.example:1"
        self.assertEqual(self.recognized()[0][1], "http://outer.example:1")   # off: the environment as it is
        self.assertEqual(self.recognized(proxy=True)[0], [PROXY, PROXY])      # on: the settings', as for telegram.proxy
        self.settings({})
        self.assertEqual(self.recognized(proxy=True)[0][1], "http://outer.example:1")

    def test_the_owners_command_is_not_touched(self):
        self.assertEqual(self.recognized(proxy=True, cmd=True)[0], [None, None])

    def test_the_check_before_the_row_is_chosen_goes_the_same_way(self):
        from core import catalog, cutout
        from modules.setup import job as setup_job
        from modules.voice import install
        for proxy, want in ((True, PROXY), (False, None)):
            seen = []
            row = types.SimpleNamespace(check=lambda state, lang=None: seen.append(os.environ.get("HTTPS_PROXY")),
                                        choose=lambda state: None)
            job = mock.Mock(state=self.dir, arg="chatgpt", cancelled=lambda: False)
            with mock.patch.dict(os.environ), mock.patch.dict(sys.modules, {"modules.voice.chatgpt": row}), \
                    mock.patch("modules.voice.chatgpt", row, create=True), \
                    mock.patch.object(cutout, "present", lambda slot: True), \
                    mock.patch.object(install, "ffmpeg_pin", lambda cfg: None), \
                    mock.patch.object(catalog, "config_or_last", lambda state: {"voice": {"proxy": proxy}}):
                setup_job.step_voice(job)
            self.assertEqual(seen, [want])


if __name__ == "__main__":
    unittest.main()
