"""ffmpeg on first need (modules/setup/ffmpeg.py; owner 2026-12-04: not in the package — the hub downloads it from its
build's author): the pinned archives into <state>/runtime/ffmpeg/<version>/, only what the hub runs, named in
runtime/ffmpeg.json; found after the setting and before PATH; voice turning on and the first `hub video` bring it.
Downloads are faked (core.fetch.download copies a local file): no network."""
import tests  # noqa: F401 — keeps the machine's settings out
import hashlib
import io
import json
import os
import shutil
import stat
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock

import platforms
from core import fetch, runtime
from modules.setup import ffmpeg

PROGRAM = b"#!/bin/sh\necho ffmpeg version 9.1\n"


def zipped(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFREG | 0o755) << 16
            z.writestr(info, data)


def txz(path, files):
    with tarfile.open(path, "w:xz") as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o755
            t.addfile(info, io.BytesIO(data))


class Base(unittest.TestCase):
    """A state folder and faked downloads (no tests of its own)."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="hub-ffmpeg-")
        self.addCleanup(platforms.current.rmtree, self.root)
        self.state = os.path.join(self.root, "state")
        os.makedirs(self.state)
        self.src = {}   # url -> local file
        self.got = []

    def pin_of(self, name):
        path = os.path.join(self.root, name)
        with open(path, "rb") as f:
            data = f.read()
        url = f"https://example.test/{name}"
        self.src[url] = path
        return {"url": url, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}

    def download(self, url, dest, sha, size, what, again, **kw):
        self.got.append(url)
        if fetch.sha256(self.src[url]) != sha:
            raise fetch.Failed("checksum", f"{what}: not the pinned file — {again}")
        shutil.copy(self.src[url], dest)
        return dest

    def install(self, pin):
        with mock.patch("core.fetch.download", self.download):
            return ffmpeg.install(self.state, pin)

    def mac_pin(self):
        """As the Mac builds pinned: ffmpeg and ffprobe, a bare program in each archive, into bin/."""
        zipped(os.path.join(self.root, "ffmpeg.zip"), {"ffmpeg": PROGRAM})
        zipped(os.path.join(self.root, "ffprobe.zip"), {"ffprobe": PROGRAM})
        files = [self.pin_of("ffmpeg.zip"), self.pin_of("ffprobe.zip")]
        return {"version": "9.1", "files": files, "dir": "bin", "keep": ffmpeg_keep(),
                "size": sum(f["size"] for f in files)}


@unittest.skipIf(os.name == "nt", "the fake programs are shell scripts")
class Ffmpeg(Base):
    def test_a_mac_build_of_two_archives_lands_in_bin_and_is_named(self):
        exe = self.install(self.mac_pin())
        final = os.path.join(self.state, "runtime", "ffmpeg", "9.1")
        self.assertEqual(exe, os.path.join(final, "bin", "ffmpeg"))
        self.assertTrue(os.access(os.path.join(final, "bin", "ffprobe"), os.X_OK))   # voice's reply finds it beside
        with open(os.path.join(self.state, "runtime", "ffmpeg.json")) as f:
            self.assertEqual(json.load(f), {"version": "9.1", "path": os.path.join("ffmpeg", "9.1", "bin", "ffmpeg")})
        self.assertEqual(runtime.ffmpeg(self.state), exe)
        self.assertEqual(os.listdir(os.path.join(self.state, "downloads")), [])         # the archives went
        self.assertEqual(len(self.got), 2)
        self.assertEqual(self.install(self.mac_pin()), exe)                              # in place: nothing again
        self.assertEqual(len(self.got), 2)

    def test_a_linux_build_keeps_only_what_the_hub_runs(self):
        txz(os.path.join(self.root, "ff.tar.xz"), {
            "ffmpeg-x/bin/ffmpeg": PROGRAM, "ffmpeg-x/bin/ffprobe": PROGRAM, "ffmpeg-x/bin/ffplay": PROGRAM,
            "ffmpeg-x/lib/libavcodec.so.62": b"so", "ffmpeg-x/lib/pkgconfig/x.pc": b"pc", "ffmpeg-x/include/a.h": b"h",
            "ffmpeg-x/LICENSE.txt": b"LGPL"})
        f = self.pin_of("ff.tar.xz")
        exe = self.install({"version": "8.1.3", "files": [f], "dir": "", "keep": ffmpeg_keep(), "size": f["size"]})
        final = os.path.join(self.state, "runtime", "ffmpeg", "8.1.3")
        self.assertEqual(exe, os.path.join(final, "bin", "ffmpeg"))
        got = sorted(os.path.relpath(os.path.join(d, n), final) for d, _, names in os.walk(final) for n in names)
        self.assertEqual(got, ["LICENSE.txt", "bin/ffmpeg", "bin/ffprobe", "lib/libavcodec.so.62"])

    def test_what_does_not_start_or_is_not_its_pin_or_reaches_outside_is_not_named(self):
        zipped(os.path.join(self.root, "ffmpeg.zip"), {"ffmpeg": b"#!/bin/sh\nexit 3\n"})
        f = self.pin_of("ffmpeg.zip")
        pin = {"version": "9.1", "files": [f], "dir": "bin", "keep": ffmpeg_keep(), "size": f["size"]}
        with self.assertRaises(fetch.Failed) as e:
            self.install(pin)
        self.assertEqual(e.exception.why, "start")
        self.assertEqual(len(os.listdir(os.path.join(self.state, "downloads"))), 1)   # a verified archive stays
        with self.assertRaises(fetch.Failed):
            self.install(pin)
        self.assertEqual(len(self.got), 1)                                              # not downloaded again
        platforms.current.rmtree(os.path.join(self.state, "downloads"))
        zipped(os.path.join(self.root, "ffmpeg.zip"), {"ffmpeg": PROGRAM})               # other bytes than pinned
        with self.assertRaises(fetch.Failed) as e:
            self.install(pin)
        self.assertEqual(e.exception.why, "checksum")
        zipped(os.path.join(self.root, "evil.zip"), {"../../outside": PROGRAM})
        f = self.pin_of("evil.zip")
        with self.assertRaises(ffmpeg.Refused):
            self.install({**pin, "files": [f], "size": f["size"]})
        self.assertFalse(os.path.exists(os.path.join(self.state, "outside")))
        self.assertIsNone(runtime.ffmpeg(self.state))
        self.assertEqual(os.listdir(os.path.join(self.state, "runtime", "ffmpeg")), [])

    def test_the_setting_first_then_the_hub_s_then_path_and_a_gone_setting_hides_nothing(self):
        exe = self.install(self.mac_pin())
        own = os.path.join(self.root, "own-ffmpeg")
        with open(own, "wb") as f:
            f.write(PROGRAM)
        empty = os.path.join(self.root, "empty")
        os.makedirs(empty)
        with mock.patch.dict(os.environ, {"PATH": empty}), mock.patch.object(ffmpeg, "HOMEBREW", "/nope/ffmpeg"):
            self.assertEqual(ffmpeg.find(own, self.state), own)
            # an environment of an older package named its own ffmpeg, gone with it: the hub's is taken
            self.assertEqual(ffmpeg.find("/gone/app/runtime/ffmpeg/bin/ffmpeg", self.state), exe)
            self.assertIsNone(ffmpeg.find(None, os.path.join(self.root, "other-state")))
            with mock.patch.object(ffmpeg, "pinned", lambda *a, **k: None):
                with self.assertRaises(ffmpeg.Refused) as e:
                    ffmpeg.ensure(None, os.path.join(self.root, "other-state"))
                self.assertEqual(e.exception.why, "platform")
            self.assertEqual(ffmpeg.ensure(None, self.state), exe)                   # there: nothing downloaded

    def test_voice_turned_on_brings_ffmpeg_first_and_counts_it(self):
        from modules.voice import install as voice
        pin = self.mac_pin()
        empty = os.path.join(self.root, "empty")
        os.makedirs(empty)
        with mock.patch.dict(os.environ, {"PATH": empty, "HUB_STATE_DIR": self.state}), \
                mock.patch.object(ffmpeg, "HOMEBREW", "/nope/ffmpeg"), \
                mock.patch.object(ffmpeg, "pinned", lambda *a, **k: pin):
            self.assertEqual(voice.ffmpeg_pin({}), pin)
            offer = voice.offer("en", cfg={}, state=self.state)
            if "why" not in offer:   # a platform with an engine build: the size counts ffmpeg too
                self.assertGreaterEqual(offer["extra"], pin["size"])
            with mock.patch.object(ffmpeg, "pinned", lambda *a, **k: None):
                with self.assertRaises(voice.Refused) as e:
                    voice.ffmpeg_pin({})
                self.assertEqual(e.exception.why, "ffmpeg")
            self.install(pin)
            self.assertIsNone(voice.ffmpeg_pin({}))                                   # the hub's is there now
            self.assertTrue(voice.has_ffmpeg({}))


@unittest.skipIf(os.name == "nt", "the fake programs are shell scripts")
class BackAfterTheEnvironment(Base):
    """A packaged hub with voice on whose environment changes from 2 (it carried ffmpeg) to 3 (none): at its next
    start auto.py brings ffmpeg back with no step of the person's; a failure for the network is tried again, any other
    is the voice card's."""

    def hub(self, cfg):
        from modules.setup import auto, job, setup

        def spawn(argv, env):   # the step's own process, here in this one (job.py <state> <step>)
            with mock.patch("core.fetch.download", self.download), \
                    mock.patch("core.catalog.config_or_last", lambda state: cfg):
                job.main(argv[2:])
        real = setup.Setup(self.state, lambda: cfg, app=True, spawn=spawn)
        done = {"state": "ok", "job": {"state": "done"}}
        fake = type("S", (), {
            "cfg": lambda s: cfg, "item_ffmpeg": lambda s: real.item_ffmpeg(),
            "status": lambda s, full=True, working=False: {"ready": True, "blocking": [], "items": [
                {"id": "claude", **done}, {"id": "login", **done}, {"id": "chrome", **done},
                {"id": "doctor", **done, "stale": False}]},
            "run": lambda s, step, lang=None: real.run(step, lang)})()
        return auto.Auto(self.state, fake, clock=lambda: 100.0, sleep=lambda s: None, working=True), real

    def test_voice_on_environment_2_then_3_has_ffmpeg_back_by_itself(self):
        env2 = os.path.join(self.root, "shells", "2-team", "runtime", "ffmpeg", "bin", "ffmpeg")
        os.makedirs(os.path.dirname(env2))
        with open(env2, "wb") as f:
            f.write(PROGRAM)
        os.chmod(env2, 0o755)
        cfg = {"voice": {"cmd": "asr {wav}", "ffmpeg": env2}}   # voice on, its ffmpeg the environment's
        empty = os.path.join(self.root, "empty")
        os.makedirs(empty)
        pin = self.mac_pin()
        with mock.patch.dict(os.environ, {"PATH": empty}), mock.patch.object(ffmpeg, "HOMEBREW", "/nope/ffmpeg"), \
                mock.patch.object(ffmpeg, "pinned", lambda *a, **k: pin):
            a, real = self.hub(cfg)
            self.assertFalse(a.round())                                    # environment 2: nothing to do
            self.assertEqual(self.got, [])
            platforms.current.rmtree(os.path.join(self.root, "shells"))   # environment 3 carries none
            a, real = self.hub(cfg)
            a.round()
            self.assertEqual(len(self.got), 2)                             # ffmpeg and ffprobe, by the hub itself
            exe = runtime.ffmpeg(self.state)
            self.assertTrue(exe and os.access(exe, os.X_OK))
            from modules.voice import transcribe
            with mock.patch.dict(os.environ, {"HUB_STATE_DIR": self.state}):   # the hub's own processes
                self.assertEqual(transcribe.ffmpeg(cfg), exe)              # the next recording runs it
            self.assertEqual((real.job("ffmpeg") or {}).get("state"), "done")
            self.assertFalse(a.round())                                    # in place: nothing more
            # a download that fails for the network is tried again by itself; another failure waits for the person
            platforms.current.rmtree(os.path.join(self.state, "runtime"))
            self.src = {}
            a, real = self.hub(cfg)
            with mock.patch.object(self, "download", lambda *a_, **k: (_ for _ in ()).throw(
                    fetch.Failed("broken", "the download broke off"))):
                a.round()
                self.assertEqual((real.job("ffmpeg") or {}).get("why"), "broken")
                self.assertTrue(a.round())                                 # it waits to try again
                self.assertIn("ffmpeg", a.waits)


def ffmpeg_keep():
    with open(ffmpeg.VERSIONS, encoding="utf-8") as f:
        return json.load(f)["ffmpeg"]["keep"]


class Pinned(unittest.TestCase):
    def test_every_platform_has_a_whole_build_to_download(self):
        for plat in ("linux-x64", "linux-arm64", "mac-arm64", "mac-x64", "windows-x64", "windows-arm64"):
            with self.subTest(platform=plat):
                pin = ffmpeg.pinned(plat=plat)
                self.assertIsNotNone(pin)
                self.assertEqual(len(pin["files"]), 2 if plat.startswith("mac-") else 1)
                self.assertEqual(pin["dir"], "bin" if plat.startswith("mac-") else "")
                self.assertEqual(pin["size"], sum(f["size"] for f in pin["files"]))
                self.assertRegex(pin["version"], r"^\d+(\.\d+)+$")
        self.assertIsNone(ffmpeg.pinned(plat="plan9-x64"))
