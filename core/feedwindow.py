"""What a page that already has a session's feed gets of it (/api/timeline, core/views.Reader.timeline): the rows changed
after the edit it knows, or the whole live feed. A row is changed in place long after it appeared (a step's result, a
card's answer), and the page is given only the newest rows. A change above that window used to be left out for good: the
page showed a step that had ended as running until it was reloaded, and a page more than a window behind got a hole in
the middle of its feed. Such a change is answered with the whole live feed, once: the page then knows a newer edit."""
import json


def late(reader, name, item):
    """A row changed after it was cut off the live feed (a step that ran on past the limit): the page still has it."""
    line = reader.timelines.get(name)
    if line and item.get("k", 0) < line[0].get("k", 0):
        reader.lost[name] = item["rev"]


def cut(reader, name, gone):
    """Rows leave the live feed over its limit: the newest edit among them is remembered, the page may not have it."""
    reader.lost[name] = max(reader.lost.get(name, 0), *(it.get("rev", 0) for it in gone))


def start(line, since, lost, tail, quiet):
    """(where the given rows start, whether the feed goes whole) for a page that knows edit since."""
    at = max(0, len(line) - tail)
    if lost > since or any(it.get("rev", 0) > since and not quiet(it) for it in line[:at]):
        return 0, True   # every row there is, so that the feed the page holds goes on without a hole
    return at, False


def give(reader, name, since, epoch, tail, quiet):
    """The answer: full — the whole live timeline (since 0, another reader, or a change above the window). tail — how many
    of the newest rows go otherwise; quiet — the developer-only service rows, which only hub show gives."""
    line = reader.timelines.get(name) or []
    full, at = not since or epoch != reader.epoch or since > reader.rev, max(0, len(line) - tail)
    if not full:
        at, full = start(line, since, reader.lost.get(name, 0), tail, quiet)
    items = [it for it in line[at:] if not quiet(it) and (full or it.get("rev", 0) > since)]
    # an empty live timeline does not mean "nothing earlier": the journal may have started with a rotation, and the session history lies in the archive (10-13)
    known = bool(line) or (reader.state["sessions"].get(name) or {}).get("state") not in (None, "removed")
    # earlier — only if there is something to show there: the page does not get developer-only service rows
    older = known and (name not in reader.born or name in reader.cut or any(not quiet(it) for it in line[:at]))
    return {"epoch": reader.epoch, "rev": reader.tl_rev.get(name, 0), "full": full, "older": older,
            "items": json.loads(json.dumps(items, ensure_ascii=False)), "messages": reader.message_records(items)}
