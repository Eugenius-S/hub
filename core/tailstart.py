"""The page's reader (core/tail.Tail) right after a start: from the last checkpoint, also when other code made it.

A checkpoint (core/reader_cache.py) is a whole reader, and one of the same code is taken as it is. But the hub restarts
its page mostly because the code changed: every such start read the day's journal from its first line, 10-40 s, with an
empty page on the owner's screen all that time. So a checkpoint of other code is taken too, for the time being: the page
has its list and every feed in seconds, and the state is the core's (Tail.adopt_core_state), as `hub show` does it
(core/tail.cached). Only the rows of the feeds are as the earlier code made them, and for as long as it takes to make
them anew: a thread folds the journal into a second reader by this code (renew), aside, without the read lock, and puts
it in place of the first one. The new reader has an epoch of its own: the page asks for its open feed again."""
import json
import os
import sys
import threading

from core import journal, reducer, views

SLICE = 200    # events folded in a row before the page's requests get their turn
BREATH = 0.02  # s: that turn
TRIES = 3      # the journal was rotated under it: again, on the new one


def restore(tail):
    """At the reader's first read: its checkpoint, if there is one -> whether it was taken. tail.renewing — it is of
    other code: to be made anew (renew)."""
    if not tail.checkpoint or tail.checkpoint_tried:
        return False
    tail.checkpoint_tried = True
    saved = tail.checkpoint.load()
    if saved is None:
        return False
    reader, tail.offset, tail.ino, exact = saved
    reader.epoch = tail.reader.epoch   # a restarted web invalidates clients' old timeline revisions
    if not exact:   # the lines after it fold on a state with this code's keys, until the core's own takes its place
        reader.state = reducer.loaded({**reducer.empty(), **reader.state})
    tail.reader, tail.fresh, tail.had, tail.renewing = reader, False, True, not exact
    return True


def renew(tail, stop):
    """After a read of the reader's own thread: the thread that makes a reader of other code anew, once."""
    if tail.renewing and tail.ready:
        tail.renewing = False
        threading.Thread(target=_renew, args=(tail, stop), daemon=True, name="reader-renew").start()


def _renew(tail, stop):
    try:
        renewed(tail, stop)
    except Exception as e:  # noqa: BLE001 — the reader in place goes on: its state is right, its rows are the earlier code's
        sys.stderr.write(f"journal reader: not made anew after the start - {e!r}\n")


def renewed(tail, stop):
    """The journal folded from its start by this code, up to the place the tail stands at, in place of tail.reader.
    False — not needed any more (the tail has read the journal anew itself: another language, a journal it could not go
    on into) or a stop."""
    was = tail.reader
    for _ in range(TRIES):
        with tail.reading:
            end, ino = tail.offset, tail.ino
        reader = views.Reader()
        whole = _fold(reader, tail.path, ino, 0, end, stop)
        with tail.reading:
            if tail.reader is not was or stop.is_set():
                return False
            if not whole or tail.ino != ino or not _fold(reader, tail.path, ino, end, tail.offset):
                continue   # rotated meanwhile
            reader.state = was.state   # at the same place, and the core's own
            tail.reader = reader
            tail.adopted += 1   # the snapshot changes with no new event: the streams see it by this (Tail.rev)
            tail.checkpoint.next_write = 0.0
            tail._publish(True)
            return True
    return False


def _fold(reader, path, ino, start, end, stop=None):
    """The lines of journal file ino from start to end into the reader; every one of them is settled: the tail has read
    past them. stop — in slices, with a breath between them for the page's requests. False — another file or a stop."""
    events, at = [], start
    with open(path, "rb") as f:
        if os.fstat(f.fileno()).st_ino != ino:
            return False
        f.seek(start)
        while at < end:
            line = f.readline()
            at += len(line)
            if not line:
                return False   # cut short
            try:
                event = json.loads(line)
            except ValueError:
                continue
            # a rejection goes with the fact before it: the fold learns a fact's verdict from its next line
            if stop is not None and len(events) >= SLICE and event.get("type") != "core.rejected":
                reader.feed_all(events, last="accepted")
                events = []
                if stop.wait(BREATH):
                    return False
            events.append(event)
    reader.feed_all(events, last="accepted")
    return journal.identity(path) == ino
