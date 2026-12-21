"""The folder of an executor's copy for hosts/worktree.prepare: a half copy git did not finish is made again, a folder git
no longer knows moves to the kept files (hosts/orphancopy), and a missing one is added (`git worktree add`). Apart from
hosts/worktree for its size (tools/code_size.py); it calls the names there through the module, so a test that patches
worktree._add or worktree._git patches them here too."""
import os
import subprocess

from core import coretext
from hosts import orphancopy, worktree

BLOCK = 4096   # bytes: a file takes at least one block of the disk (ext4, APFS, NTFS)
ROOMY = 8 << 30   # bytes: with this much free the checkout is not measured (one git call less per executor)


def make(top, here, path, info, from_main, name, state, clouds):
    """The copy's folder for prepare -> (made: the branch created here and its start, for _drop_half if the rest fails —
    None when the copy was there; the refusal or None)."""
    branch, note = info["branch"], None
    # the previous git was killed halfway (a hub restart in the middle of checkout): the record is locked "initializing"; redo it
    if worktree._redo_or_unlock(top, path):
        worktree._drop_half(top, path)   # keeping the branch: its commit is HEAD, add will take it
    elif os.path.lexists(path):   # a folder git no longer knows goes to the kept files
        note, err = orphancopy.clear(top, path, name, info, state, clouds)
        if err:
            return None, err
        if note:
            info["checks"].append([note, True])
    if os.path.exists(path):
        return None, None
    worktree.hide_copies(top)
    worktree._note_repo(path, top)
    # a branch from origin without a local one: git creates its own, tracking it
    has_branch = info.get("keep_branch") or worktree._git(top, "rev-parse", "--verify", "--quiet", branch)[0] == 0
    start = None if has_branch else worktree._start(here, from_main, info)
    err = worktree._add(top, path, branch, has_branch, start)
    if err and note:   # the refusal is all the caller records: where the files went goes with it
        err = coretext.join(err, "; ", note)
    return (None, err) if err else ((None if has_branch else branch, start), None)


def checkout_bytes(top, rev):
    """Bytes the files of the commit rev take checked out, each rounded up to a block; None when git does not say (no
    such commit here: a branch only on origin)."""
    try:
        code, out, _ = worktree._git(top, "ls-tree", "-r", "-l", "-z", rev, raw=True)
    except (OSError, subprocess.SubprocessError):
        return None
    if code != 0:
        return None
    sizes = (entry.split("\t", 1)[0].rsplit(" ", 1)[-1].strip() for entry in out.split("\0") if "\t" in entry)
    return sum(-(-int(s) // BLOCK) * BLOCK for s in sizes if s.isdigit())   # a submodule's size is "-"


def room(top, path, branch, has_branch, start):
    """None — there is room for a new copy at path (of the existing branch, else of start: HEAD when None), on the disk
    of its nearest existing folder (in the repo or, for a repo in a synced folder, under the hub's state): its checkout
    and ADD_MIN_FREE after it. Otherwise DISK_FULL.
    2026-12: a constant 512 MB was less than a big repo's checkout; git filled the disk, and the hub's own journal could
    not be written. An unreadable disk is not a full one, a checkout git does not measure counts as nothing: git will say."""
    disk = worktree.nearest(path)
    free = worktree.free_space(disk)
    if free is None or free >= ROOMY + worktree.ADD_MIN_FREE:
        return None
    rev = branch if has_branch else start or "HEAD"
    if free >= worktree.ADD_MIN_FREE and free >= worktree.ADD_MIN_FREE + (checkout_bytes(top, rev) or 0):
        return None
    return worktree.disk_full(disk, free)
