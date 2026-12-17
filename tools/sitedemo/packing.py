"""The recording of the site demo in two parts, small on the wire (player.js reads both).

The passes of a hub's recording (one per branch of the story, each a list of scenes with full snapshots and feeds) say
the same things many times over: a gzip window (32 KB) sees none of it, so the pack went 1.4 MB on the wire. Here:

- split(pack) -> (opening, passes): the opening is what the page draws first — every field but the passes and the page
  strings, the scenes the page opens on of the first pass whole, every other scene as its id and time only (the player
  takes the rest when it needs it). The passes go whole into the rest.
- packed(passes) -> {"t": [...], "b": ...}: every repeated part (an object, a list or a text of MIN characters or more
  in JSON) once in t, its places {"$r": i}; a recorded JSON text (a stream message, a JSON answer) as {"$j": value}, so
  its parts are shared too. unpacked(packed(x)) is x, the JSON texts as JSON.stringify writes them (player.js).
"""
import json

MIN = 48   # characters of JSON: a shorter repeated part costs more as a reference than as itself
REF, JSONTEXT = "$r", "$j"


def _compact(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def opening_at(pack):
    """The scene the page opens on (as player.js finds it): the one before the first scene with a trigger, the last
    when none has one."""
    ids = [s["id"] for s in pack["passes"][0]["scenes"]]
    trig = pack.get("triggers") or {}
    first = next((i for i, x in enumerate(ids) if trig.get(x)), -1)
    return len(ids) - 1 if first < 0 else max(0, first - 1)


def split(pack):
    """(the opening, the passes whole): see the module's docstring."""
    pos = opening_at(pack)
    stub = lambda s: {"id": s["id"], "at": s["at"], "stream": [], "http": [], "timelines": {}}   # noqa: E731
    passes = [{"choices": p.get("choices", {}),
               "scenes": [s if n == 0 and i <= pos else stub(s) for i, s in enumerate(p["scenes"])]}
              for n, p in enumerate(pack["passes"])]
    opening = {k: v for k, v in pack.items() if k not in ("passes", "i18n")}
    return {**opening, "passes": passes}, pack["passes"]


def _texts(passes):
    """The passes with their recorded JSON texts as values ({"$j": v}): stream messages and JSON answers."""
    def value(text):
        try:
            v = json.loads(text)
        except (ValueError, TypeError):
            return text
        return {JSONTEXT: v} if isinstance(v, (dict, list)) else text
    out = []
    for p in passes:
        scenes = []
        for s in p["scenes"]:
            s = dict(s)
            s["stream"] = [[t, e, value(d)] for t, e, d in s.get("stream", [])]
            s["http"] = [[*h[:5], value(h[5])] for h in s.get("http", [])]
            scenes.append(s)
        out.append({**p, "scenes": scenes})
    return out


def _marked(v):
    """A recorded object that looks like a reference or a JSON text: packing it would change it."""
    if isinstance(v, dict):
        return (len(v) == 1 and next(iter(v)) in (REF, JSONTEXT)) or any(_marked(x) for x in v.values())
    if isinstance(v, list):
        return any(_marked(x) for x in v)
    return False


def packed(passes):
    """{"t": the shared parts, "b": the passes with references}: see the module's docstring."""
    if _marked(passes):
        raise SystemExit('the recording holds an object {"$r": …} or {"$j": …}: it cannot be packed')
    root = _texts(passes)
    counts = {}

    def count(v):   # -> its compact JSON; every part of MIN or more counted by it
        if isinstance(v, dict):
            key = "{" + ",".join(_compact(k) + ":" + count(x) for k, x in v.items()) + "}"
        elif isinstance(v, list):
            key = "[" + ",".join(count(x) for x in v) + "]"
        else:
            key = _compact(v)
            if not isinstance(v, str):
                return key
        if len(key) >= MIN:
            counts[key] = counts.get(key, 0) + 1
        return key
    count(root)
    table, index = [], {}

    def build(v):   # -> (its compact JSON, its packed form)
        if isinstance(v, dict):
            parts = [(k, build(x)) for k, x in v.items()]
            key = "{" + ",".join(_compact(k) + ":" + kx for k, (kx, _) in parts) + "}"
            out = {k: px for k, (_, px) in parts}
        elif isinstance(v, list):
            parts = [build(x) for x in v]
            key = "[" + ",".join(kx for kx, _ in parts) + "]"
            out = [px for _, px in parts]
        else:
            key, out = _compact(v), v
            if not isinstance(v, str):
                return key, out
        if counts.get(key, 0) > 1:
            if key not in index:
                index[key] = len(table)
                table.append(out)
            return key, {REF: index[key]}
        return key, out
    return {"t": table, "b": build(root)[1]}


def unpacked(got):
    """packed() back (the same as player.js does it): for the tests and the build's own check."""
    t = got["t"]

    def out(v):
        if isinstance(v, list):
            return [out(x) for x in v]
        if isinstance(v, dict):
            if len(v) == 1 and REF in v:
                return out(t[v[REF]])
            if len(v) == 1 and JSONTEXT in v:
                return {JSONTEXT: out(v[JSONTEXT])}
            return {k: out(x) for k, x in v.items()}
        return v
    return out(got["b"])


def same(passes, got):
    """unpacked(got) holds what passes hold (a JSON text by its value)."""
    return _texts(passes) == unpacked(got)
