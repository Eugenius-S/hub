"""Voice control of the page (spec d4041261; the bundled plugin "dive"): the page's way to its ears, the slot "listen"
(modules/voice/listen.py of a build's embed). A build without them answers {ok: false, why: "no_ears"}.

- GET /api/dive — can it start on this machine: {ok} or {ok: false, why: code};
- POST /api/dive/start {sdp, names?} — the browser's WebRTC offer → {run, sdp} (the sound goes to OpenAI from the browser), 409
  {why: code} when it cannot;
- GET /api/dive/events?run=&after=N — what was heard and planned past event N (waits up to 25 s);
- POST /api/dive/ask {run, no, text, ctx} — a finished phrase to the small model; its steps come as an event;
- POST /api/dive/stop {run}.
Nothing here writes to the journal, sends a message or answers a card."""
import json
from urllib.parse import parse_qs, urlsplit

from core import cutout

PATHS = ("/api/dive/start", "/api/dive/ask", "/api/dive/stop")
SDP_MAX, TEXT_MAX, NAMES_MAX = 64_000, 2000, 120


def carried(slot):
    """The build has the code of the slot. A page started on an earlier release keeps that release's core/embed.py in
    memory, with no such slot in its table: for it the answer is no, until its restart."""
    try:
        return cutout.present(slot)
    except KeyError:
        return False


def _ears():
    if not carried("listen"):
        return None
    from modules.voice import listen
    return listen


def status(web, handler=None):
    ears = _ears()
    return ears.status(web.state_dir) if ears else {"ok": False, "why": "no_ears"}


def events(web, handler):
    q = parse_qs(urlsplit(handler.path).query)
    run, after = (q.get("run") or [""])[0], (q.get("after") or [""])[0]
    ears = _ears()
    if not ears or not after.isdecimal():
        return 400, json.dumps({"error": "run and after"})
    return 200, json.dumps(ears.events(run, int(after)), ensure_ascii=False)


def _start(web, ears, body):
    sdp, names = body.get("sdp"), body.get("names")
    if not isinstance(sdp, str) or not 0 < len(sdp) <= SDP_MAX:
        return 400, {"error": "sdp"}
    names = [n for n in names if isinstance(n, str)][:NAMES_MAX] if isinstance(names, list) else []
    try:
        return 200, ears.start(web.state_dir, sdp, names)
    except ears.Failure as e:
        return 409, {"error": e.code, "why": e.code}


def act(web, path, body):
    ears = _ears()
    if not ears:
        return 409, {"error": "no_ears", "why": "no_ears"}
    run = str(body.get("run") or "")
    if path == "/api/dive/stop":
        ears.stop(run)
        return 200, {"ok": True}
    if path == "/api/dive/start":
        return _start(web, ears, body)
    text, no = body.get("text"), body.get("no")
    if not isinstance(text, str) or not 0 < len(text) <= TEXT_MAX or not isinstance(no, int) or isinstance(no, bool):
        return 400, {"error": "no and text"}
    try:
        return (200, {"ok": True}) if ears.ask(run, no, text, body.get("ctx")) else (409, {"error": "over", "why": "over"})
    except ears.Failure as e:
        return 409, {"error": e.code, "why": e.code}
