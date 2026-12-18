"""`hub task show|note|head`: the task record on the command line (owner decision 2026-10-04: all present may write and
read it, with overwrite control). Apart from bin/hub; what the command line owns — the journal write, the option parser,
the free-text reader, the caller's name and the state folder — comes in as arguments (a `Cli` of them)."""
import sys
from types import SimpleNamespace

from core import i18n, minihub, reqs, taskrec


def Cli(me, state, outsider, put, value_of, text_words):
    return SimpleNamespace(me=me, state=state, outsider=outsider, put=put, value_of=value_of, text_words=text_words)


def _own_task(cli, st, note, ref):
    """The task the command is about when none is named: the caller's own (the latest, for a note), or an exit."""
    did = taskrec.resolve(st, ref, cli.me, latest=note)
    if not did and note and not ref and cli.me in st["sessions"] and st["sessions"][cli.me].get("kind") != "hub":
        sys.exit(i18n.t("cli.task.no_tasks", name=cli.me))
    if not did:
        sys.exit(i18n.t("cli.task.unknown"))
    if note and not ref and len(taskrec.open_of(st, cli.me)) > 1:   # no number and several open: it would guess
        sys.exit(i18n.t("cli.task.note_which", name=cli.me, tasks="\n".join(
            f"  {d['id']}  {' '.join(taskrec.brief(d).split())[:80]}" for d in taskrec.open_of(st, cli.me))))
    return did


def _target(cli, st, verb, ref):
    """The task the command is about, or an exit with the reason; a note on a task of someone else's, closed, is
    refused."""
    note = verb == "note"
    did = _own_task(cli, st, note, ref)
    if verb != "show" and not taskrec.may_write(st, did, cli.me, outsider=bool(cli.outsider)):
        sys.exit(i18n.t("cli.task.closed_foreign", did=did, name=st["delegations"][did]["session"]))
    if note and taskrec.closed(st, did) and not ref:   # no open one of its own: the latest, closed one was taken, so say which
        print(i18n.t("cli.task.latest_closed", did=did))
    return did


def _show(cli, st, did, full):
    text = taskrec.read(cli.state, st, did)
    # the one doing it already has the brief as its first message: not a second copy (--full — whole)
    shown = text if full or cli.me != st["delegations"][did]["session"] else taskrec.for_doer(text, st, did)
    print(shown + "\n" + i18n.t("cli.task.show_fingerprint", sha=taskrec.fingerprint(text)))
    if st["delegations"].get(did, {}).get("state") == "archived":
        print(i18n.t("cli.task.archived_note"))
    busy = minihub.waiting_on(st, st["delegations"][did]) if did in st["delegations"] else []
    if busy:   # the mini-hub delegated it: the task is "with the executors", the answer comes after their result
        print(i18n.t("cli.task.show_with_executors", names=', '.join(busy)))
    print(reqs.of_task_text(st, did), end="")   # the owner's requirements of its work (hub.json owner_reqs)


def _note(cli, st, did, args):
    if not args:
        sys.exit(i18n.t("cli.task.note_usage"))
    args = cli.text_words(args)
    # the record is kept for the owner (the page shows it): his language whoever writes the line
    mark = i18n.tr(i18n.owner(), "cli.task.closed_mark") + " " if taskrec.closed(st, did) else ""
    taskrec.note(cli.state, st, did, cli.me or cli.outsider or i18n.tr(i18n.owner(), "cli.task.note_by_owner"),
                 mark + " ".join(args))
    cli.put("task.noted", did, {"text": " ".join(args)[:300]})


def _head(cli, st, did, args):
    sha, words = cli.value_of(args, "--sha")
    if sha is None:
        sys.exit(i18n.t("cli.task.head_usage"))
    try:
        print(i18n.t("cli.task.head_fingerprint", sha=taskrec.set_task(cli.state, st, did, " ".join(words), sha)))
    except taskrec.Conflict as e:
        sys.exit(str(e))
    cli.put("task.noted", did, {"text": i18n.tr(i18n.owner(), "cli.task.head_noted"), "head": True})   # a journal field for the owner


def run(cli, st, rest):
    """rest: show|note|head and the rest of the command's words."""
    verb, args = rest[0], rest[1:]
    full = verb == "show" and "--full" in args
    if full:
        args = [a for a in args if a != "--full"]
    ref = args[0] if args and (args[0] in st["delegations"] or args[0] in st["sessions"]) else None
    did = _target(cli, st, verb, ref)
    args = args[1:] if ref else args
    if verb == "show":
        _show(cli, st, did, full)
    elif verb == "note":
        _note(cli, st, did, args)
    else:
        _head(cli, st, did, args)
