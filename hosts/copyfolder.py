"""The folder of an executor's copy for hosts/worktree.prepare: a half copy git did not finish is made again, a folder git
no longer knows moves to the kept files (hosts/orphancopy), and a missing one is added (`git worktree add`). Apart from
hosts/worktree for its size (tools/code_size.py); it calls the names there through the module, so a test that patches
worktree._add or worktree._git patches them here too."""
import os

from core import coretext
from hosts import orphancopy, worktree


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

