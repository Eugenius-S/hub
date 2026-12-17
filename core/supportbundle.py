"""Removed: «A file for support» and `hub support-bundle` are gone. Only for the processes a hub started before the
update fast-forwarded its tree (the page server and «Setup» import this lazily, tests/test_mixed_versions) — nothing in
this tree imports it. Delete it in the release after the next one: by then every hub has restarted."""


def codex_version(state):
    """The earlier «Setup» asks the codex version here (core/codexcli.version now)."""
    from core import codexcli
    return codexcli.version(state)


def build(state, claude=None, doctor_text=None):
    """The earlier page server's «A file for support» button: the file is no more."""
    raise RuntimeError("A file for support was removed: run hub doctor")
