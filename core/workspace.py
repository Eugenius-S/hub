"""A session's own folder: where it works if no folder was named (owner decision 2026-10-08: it starts not in a shared
sandbox but in a folder with its own ID). A folder shared by several sessions mixed their files, Claude Code settings and conversations.
A new session gets it as a git repository with an empty first commit (owner 16.12, q3765345: a session born there
without git was "solo" for good — its number of executors had no way to work): its executors get copies of it, and it is
a mini-hub from the first minute (core/minihub.born). The folder is the session's, not the hub's (owned): one with files
and no git is asked about on the card (core/repocard.py), never committed silently."""
import os

FOLDERS = "workspaces"   # <state>/workspaces/<name>


def path(state_dir, name):
    """<state folder>/workspaces/<name> — created on first access."""
    d = os.path.join(state_dir, FOLDERS, name)
    os.makedirs(d, exist_ok=True)
    return d


def owned(here, state):
    """here (a real path inside the real state folder) is a session's own folder or below one: <state>/workspaces/<name>/…
    — the session's, not the hub's (hosts/worktree.hub_folder)."""
    try:
        rel = os.path.relpath(here, state).split(os.sep)
    except ValueError:   # another drive (Windows): not inside the state at all
        return False
    return len(rel) >= 2 and rel[0] == os.path.normcase(FOLDERS) and rel[1] not in ("", os.curdir, os.pardir)


def requested(state_dir, name, cwd=None):
    """The folder fields of `hub session new`'s request: none named, or the session's own one named (the hub carrying out
    another session's request names the folder that request got: core.msg.new_session_ask) — own(); another named
    folder as it is ({"cwd": …})."""
    mine = os.path.join(state_dir, FOLDERS, name)
    if cwd and os.path.normcase(os.path.realpath(cwd)) != os.path.normcase(os.path.realpath(mine)):
        return {"cwd": os.path.abspath(cwd)}
    return own(state_dir, name)


def own(state_dir, name):
    """The folder of a new session no folder was named for -> {"cwd": folder, "own_repo": True when it is a repository of
    its own with a commit now}: path(), made a repository with an empty first commit when it is new or empty
    (empty_repo); own_repo makes the session a mini-hub from its first minute (core/minihub.born). A folder inside
    another repository is not its own repo (git would give the executors copies of that one). One with files and no git
    (a name used before) stays as it is: its files go into a repository only on the owner's «Yes» of the card
    (core/repocard.py)."""
    import subprocess
    from hosts import worktree
    d = os.path.abspath(path(state_dir, name))
    try:
        repo = empty_repo(d) or worktree.folder(d)[0] == "ok" and worktree.same(worktree.top_of(d) or "", d)
    except (OSError, subprocess.SubprocessError, ValueError):   # git did not answer: the daemon's check will say
        repo = False
    return {"cwd": d, **({"own_repo": True} if repo else {})}


def whose(cwd, state_dir, hub_cwd=None):
    """Whose a folder that is not git is, for the daemon's folder check (session.folder): "hub" — the hub's own
    (hosts/worktree.hub_folder: no card, ever), "own" — a session's own folder in workspaces (the card may ask: owner
    16.12, q3765345), None — any other."""
    from hosts import worktree
    if worktree.hub_folder(cwd, state_dir, hub_cwd):
        return "hub"
    real = lambda p: os.path.normcase(os.path.realpath(p))   # noqa: E731
    return "own" if cwd and state_dir and owned(real(cwd), real(state_dir)) else None


def empty_repo(folder):
    """An empty folder as a repository with an empty first commit: no index and no files — an empty tree, then the branch
    HEAD points to (as a direction's own repository); no hooks, templates or signing; the author is the owner's git
    identity, else the hub's (hosts/worktree._identity). True — made; False — not made (the folder has files, git refused
    or is missing): the folder is as it was, and the daemon's folder check says "not git"."""
    import subprocess
    import tempfile
    import platforms
    from hosts import worktree
    try:
        if os.listdir(folder):
            return False
        quiet = tempfile.mkdtemp(prefix="hub-nohooks-")
    except OSError:
        return False
    try:
        os.mkdir(os.path.join(folder, ".git"))   # ours alone: a second command for the same name finds it and leaves it be
    except OSError:   # (FileExistsError among them)
        platforms.current.rmtree(quiet)
        return False
    safe, wait = ("-c", "commit.gpgsign=false", "-c", "core.hooksPath=" + quiet), worktree.REPO_GIT_WAIT
    try:
        code, out, _ = worktree._git(folder, *safe, "init", "-q", "--template=", timeout=wait)
        if code == 0:   # the index is empty: write-tree gives the empty tree
            code, out, _ = worktree._git(folder, "write-tree", timeout=wait)
        if code == 0:
            code, out, _ = worktree._git(folder, *safe, *worktree._identity(folder), "commit-tree", out.strip(), "-m",
                                         "Agents Hub: the session's own folder", timeout=wait)
        if code == 0 and worktree._git(folder, "update-ref", "HEAD", out.strip(), timeout=wait)[0] == 0:
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        platforms.current.rmtree(quiet)
    platforms.current.rmtree(os.path.join(folder, ".git"))
    return False
