"""Which lines Claude Code took from its stdin, by its own replay of them (--replay-user-messages): what a second write of
the same message asks first (hosts/streamjson.type)."""


class Seen(set):
    """Ids of the messages in every line claude took, whether or not its hook said so."""

    def note(self, data):
        """data — the turn.started fields of the line (hooks.hub_hook.translate). -> its marker"""
        self.update(mid for mid in (data.get("marker"), *(data.get("also") or [])) if mid)
        return data.get("marker")


def answer(proc, message, again):
    """What type() answers without writing, None — write. A write to stdin is not lost, so a repeat by timeout must not
    double it. again: the message was put into a turn that ended without it (core/wordnet.py): it is written once more,
    unless claude took the line."""
    if not message or message not in proc.sent:
        return None
    if not again:
        return "already sent"
    return "read" if proc.hooks and message in proc.hooks.seen else None
