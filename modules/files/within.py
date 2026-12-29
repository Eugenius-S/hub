"""Does a path from an address stay in the folder it is joined onto. Told by the text alone: the disk is not asked.

A module of its own, not part of paths.py: during an update a server of the previous release still holds its own paths.py
in memory and loads the new modules/web/server.py from disk. A name added to paths.py is not there and the page does not
start; a new file is loaded from disk with the check as it is now (tests/test_old_page_server.py)."""
import os


def leaves(rel):
    """rel is no inner path: it is absolute or names a disk."""
    return os.path.isabs(rel) or bool(os.path.splitdrive(rel)[0])


def inner(rel):
    """rel, or "" (the folder itself) when joined onto a folder it would leave it."""
    return "" if leaves(rel) else rel
