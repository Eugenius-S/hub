"""The owner's off-by-default settings of hub.json that the daemon turns into `owner.settings` fields (daemon.load_catalog),
apart from it: each field is written only if set, or set before — the journal of a hub without it stays as it was."""
from core import goals, questions


def extra(config, own):
    """(fields for the owner.settings event, what the owner state holds now, what hub.json asks for) of
      - owner_reqs: the owner's requirements of a work (core/reqs.py);
      - goals: the owner's word opens a goal with a term, true or {"fallback_minutes": N} (core/goals.py);
      - question_links_days: how long a closed card's number stays a link (core/questions.py).
    The last two are tuples of the same shape: unequal, the settings changed."""
    want = {}
    reqs_on = config.get("owner_reqs") is True
    if reqs_on or own.get("owner_reqs"):
        want["owner_reqs"] = reqs_on
    term = goals.minutes_of(config.get("goals"))
    if term or own.get("goals"):
        want["goals"] = config.get("goals") if term else False
    days = questions.days_of(config.get("question_links_days"))
    if days or "question_days" in own:
        want["question_links_days"] = days
    return want, (bool(own.get("owner_reqs")), own.get("goals") or 0, own.get("question_days", 0)), \
        (reqs_on, term or 0, days)


def apply(st, data):
    """owner.settings `data` into the owner state (reducer._owner_settings): each setting is touched only if the event
    carries it."""
    owner = st["owner"]
    if "goals" in data:   # the owner's word is a goal with a term, off by default
        owner["goals"] = goals.minutes_of(data["goals"])
        if not owner["goals"]:
            del owner["goals"]
    if "question_links_days" in data:   # 0 is off
        questions.configure(st, questions.days_of(data["question_links_days"]))
    if "owner_reqs" in data:   # the owner's requirements of a work, core/reqs.py
        owner.pop("owner_reqs", None)
        if data["owner_reqs"] is True:
            owner["owner_reqs"] = True
