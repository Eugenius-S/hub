#!/usr/bin/env python3
"""The cloud row's run (the slot voice_cloud, core/embed.py): one recording in a process of its own, and what the core
holds around the slot's code whichever company's build it came with.

    cloud.py <wav> --state <state folder> [--lang <code>]   → the slot's own JSON line and exit code
    cloud.py --check --state <state folder> [--lang <code>]

- The network. The parts of the hub go out directly (bin/hub-up net_env): where the service is closed to this network,
  hub.json `voice.proxy: true` (off by default, like telegram.proxy) gives this process alone the proxy of the Claude
  Code settings, through its environment. A process that already has a proxy keeps it.
- The wait for an answer grows with the sound (answer_wait); no answer and a 5xx are asked again within the same time.
- A 403 is the service closed to this network, not a lost sign-in: cloud_blocked.
- A long recording goes in parts (parts): a request of its own for each.
The HTTP status goes to the log as a number; the token, the answer and the proxy's address never do."""
import array
import contextlib
import io
import json
import os
import subprocess
import sys
import time
import wave

RATE = 16000
SECOND = 2 * RATE     # bytes of a 16 kHz mono 16-bit WAV
START = 30            # s of the process besides the sound's own length
LEAVE = 3             # s of it kept for the start and the answer's way back
CHECK_WAIT = 90       # s for the check: a sign-in refresh fits in
PAUSES = (1, 2)       # s before the second and the third try
PART = 600            # s of sound in one request
REACH = 15            # s: a seam is looked for in the last 2 * REACH seconds of a part
QUIET = 0.1           # s: the quiet moment a seam stands in
BLOCKED = "cloud_blocked"
WHY_BLOCKED = "web.srv.voice_why_cloud_blocked"
MARK = "voice: the cloud "   # the lines of the child the hub's log takes; the rest of its stderr stays out


def seconds(wav):
    return os.path.getsize(wav) / SECOND


def budget(wav):
    """How long the process may take for this recording, s."""
    return START + int(seconds(wav))


def answer_wait(sound):
    """How long one answer may take, s: measured 5 s for 2 min of sound, 9 for 5, 20 for 15 — twice that and more."""
    return 10 + sound * 0.04


def env(cfg):
    """The environment of the cloud's process: None — this one's; with voice.proxy on — the proxy names of the Claude
    Code settings added, unless this process has a proxy already. One value under both spellings, as for the bot."""
    if ((cfg or {}).get("voice") or {}).get("proxy") is not True:
        return None
    if os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY"):
        return None
    from core import catalog
    got, out = catalog.user_env(), {}
    for name in ("https_proxy", "http_proxy"):
        value = got.get(name) or got.get(name.upper())
        if value:
            out[name] = out[name.upper()] = value
    return {**os.environ, **out} if out else None


def parts(wav):
    """A recording longer than PART → WAV files next to it, each up to PART and cut at the quietest moment near its end;
    a shorter one, or a file wave cannot read, → [wav]."""
    from modules.voice import local
    if seconds(wav) <= PART:
        return [wav]
    out = []
    try:
        with wave.open(wav) as w:
            total, at = w.getnframes(), 0
            while at < total:
                end = total
                if total - at > PART * RATE:
                    start = at + (PART - 2 * REACH) * RATE
                    w.setpos(start)
                    x = array.array("h", w.readframes(2 * REACH * RATE))
                    if sys.byteorder != "little":
                        x.byteswap()
                    end = start + local.quietest(x, REACH * RATE, RATE, REACH, QUIET) + int(QUIET * RATE / 2)
                out.append(f"{wav}.{len(out)}.wav")
                w.setpos(at)
                with wave.open(out[-1], "wb") as piece:
                    piece.setnchannels(1)
                    piece.setsampwidth(2)
                    piece.setframerate(RATE)
                    piece.writeframes(w.readframes(end - at))
                at = end
    except (wave.Error, EOFError):
        return [wav]
    return out or [wav]


def log(who, stderr):
    """The cloud child's own lines (MARK) into the hub's log."""
    for line in stderr.decode("utf-8", "replace").splitlines() if who == "cloud" else ():
        if line.startswith(MARK):
            print(line, file=sys.stderr, flush=True)


def argv(what, state, lang=None):
    return [sys.executable, os.path.abspath(__file__), what, "--state", state, *(["--lang", lang] if lang else [])]


def check(state, cfg, lang=None):
    """The check before the row is chosen, on the same way out as a recording: None, or the code of the refusal."""
    from modules.voice import transcribe
    try:
        out = transcribe._run(argv("--check", state, lang), CHECK_WAIT, None, None, env=env(cfg),
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return "cloud_failed"
    log("cloud", out.stderr)
    if not out.returncode:
        return None
    return transcribe._local_error(out.stdout.decode("utf-8", "replace")) or "cloud_failed"


def teach(slot):
    """The slot's code of a build that does not know cloud_blocked yet shows the last refusal in words all the same."""
    codes, why = getattr(slot, "CODES", None), getattr(slot, "WHY", None)
    if isinstance(codes, tuple) and BLOCKED not in codes:
        setattr(slot, "CODES", codes + (BLOCKED,))
    if isinstance(why, dict):
        why.setdefault(BLOCKED, WHY_BLOCKED)
    return slot


class Asker:
    """nethttp.request for the slot's code in this process: its wait by the sound's length, no answer and a 5xx asked
    again until `end` (time.monotonic); status — the last one (0 — no answer)."""

    def __init__(self, request, wait, end, sleep=time.sleep, clock=time.monotonic):
        self.request, self.wait, self.end, self.sleep, self.clock = request, wait, end, sleep, clock
        self.status = None

    def __call__(self, method, url, body=None, headers=None, timeout=30, limit=None):
        for pause in (*PAUSES, None):
            left = max(1, self.end - self.clock())
            error = got = None
            try:
                got = self.request(method, url, body, headers, timeout=min(self.wait, left), limit=limit)
                self.status = got[0]
            except OSError as e:
                error, self.status = e, 0
            if self.status != 200:
                print(f"{MARK}answered HTTP {self.status}" if got else f"{MARK}gave no answer ({type(error).__name__})",
                      file=sys.stderr, flush=True)
            again = (error or self.status >= 500) and pause is not None and self.clock() + pause + 1 < self.end
            if not again:
                break
            self.sleep(pause)
        if error:
            raise error
        return got


def run(main, args):
    """The slot's main under an Asker: its line on stdout, a 403 named cloud_blocked."""
    from core import nethttp
    wav = None if args[:1] == ["--check"] or not args else args[0]
    try:
        sound, whole = (seconds(wav), budget(wav)) if wav else (1, CHECK_WAIT)
    except OSError:   # no such file: the slot's main says it
        sound, whole = 1, START
    plain = nethttp.request
    asker = nethttp.request = Asker(plain, answer_wait(sound), time.monotonic() + whole - LEAVE)
    said = io.StringIO()
    try:
        with contextlib.redirect_stdout(said):
            code = main(args)
    finally:
        nethttp.request = plain
    text = said.getvalue()
    if code and asker.status == 403:
        text = json.dumps({"error": BLOCKED}) + "\n"
    sys.stdout.write(text)
    sys.stdout.flush()
    return code


def main(args):
    import importlib
    from core import embed
    if not embed.present("voice_cloud"):
        print("voice: the cloud row's code is not in this tree", file=sys.stderr)
        return 2
    return run(importlib.import_module(embed.SLOTS["voice_cloud"]["module"]).main, args)


if __name__ == "__main__":
    sys.path[0] = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    import platforms
    platforms.current.utf8_mode([os.path.realpath(__file__)] + sys.argv[1:])   # UTF-8 output under any locale
    sys.exit(main(sys.argv[1:]))
