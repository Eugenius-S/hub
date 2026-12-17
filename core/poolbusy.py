"""The Claude pool's "none free" (account.exhausted) as the owner reads it: the fold of the fact, its notice and the time
every view names for it.

All busy is said once per episode, again only for an earlier reset. While the active account's token command still
hands out fresh tokens (an organization gateway: another account on every call), the episode is told by the time of
the next fresh token (retry, accounts.decide), not by the reset of the account the last token was of: the gateway has
others, and sessions on a token the API still accepts keep working (a hub with one command slot read "sessions wait
until <that token's week reset>; the owner adds another account" with about thirty accounts behind its gateway). Such an
episode is not said again for an earlier reset of one of its tokens; the command stopping (no token, the same one) is
said: now it is a stand until a reset.

A pure function of the pool record, the fact and its time: a replay of the journal folds the same."""


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def retry(acc, now=None):
    """When the active command account's next fresh token comes, if the "none free" episode is told by it; else None.
    A time just past is the token being taken (the command runs up to a minute): still the same story. now — only while
    the episode holds (its reset not passed: the core is about to end it)."""
    ex = (acc or {}).get("exhausted") or {}
    at = ex.get("retry")
    return at if _num(at) and (now is None or (ex.get("until") or 0) > now) else None


def until(acc):
    """The time a view names for "none free": the command's next fresh token when the episode is told by it, else the
    episode's nearest reset."""
    return retry(acc) or ((acc or {}).get("exhausted") or {}).get("until")


def goes_on(acc, now):
    """The queue comes up on the active command account while all busy is not over (core/budget.decide: released): a
    fresh token nobody read was released, or the episode is told by the next fresh token — not "the limit has reset"
    for the hub, the card stays until a known reserve ends it."""
    return bool((acc or {}).get("released") or retry(acc, now))


def ends(acc, active, refusal, read, now):
    """When a turn the limit cut on the active account may go on (core/limitresume.held): the refusal's reset, and once
    the active token's limits are read, the account's block and the episode's end — or, told by the command's next fresh
    token, that one alone (the refusal and the block are the busy token's, the next one is another account); once its
    time is past and the token not taken yet, the busy token's again (a turn sent now would be refused)."""
    if not read:
        return list(refusal)
    at = retry(acc, now)
    return [at] if at and at > now else [*refusal, ((acc or {}).get("blocked") or {}).get(active),
                            ((acc or {}).get("exhausted") or {}).get("until")]


def block(acc, name, renewable, now):
    """The "busy until" mark of a pool account as the executors' queue counts it (core/budget.decide): the active
    command account's while the episode is told by its next fresh token does not hold the queue — the command hands
    out another account then (a gateway at the end of one account's week gave four at 90% in a row, the queue stood
    on the owner's word until that first one's reset, days), and a gateway's share is not counted anyway."""
    if name in renewable and name == (acc or {}).get("active") and retry(acc, now):
        return 0
    return ((acc or {}).get("blocked") or {}).get(name) or 0


def key(acc, until):
    """The text of "all busy" by what holds the active account: its token command giving nothing is the issuer not
    answering, a refused sign-in (until is its own recheck) is a retry, not a reset; a limit stays the nearest reset."""
    seen = (acc.get("seen") or {}).get(acc.get("active")) or {}
    kind = seen.get("type")
    own = ((seen.get("windows") or {}).get(kind) or {}).get("resets")   # the time its own cause gives; another's is a reset
    if kind == "no_token" and own == until:
        return "core.account.exhausted_issuer"
    if kind == "auth" and own == until:
        return "core.account.exhausted_auth"
    return "core.account.exhausted"


def _next(data, now):
    """The fact's time of the next fresh token, if it is one ahead."""
    at = data.get("retry")
    return at if _num(at) and at > now else None


def _said(acc):
    """Until when all busy was said: the episode's, or the one a fresh token nobody read was released from."""
    return ((acc.get("exhausted") or acc.get("released") or {}).get("until")) or 0


def _quiet(was, said, until, nxt, now):
    """The fact belongs to the episode said already: a later reset (a gateway's next token), or the next fresh token's
    time of one told by it. Not quiet: an earlier reset; the command stopping in an episode told by its next token (a
    stand now); its fresh tokens again after a stand (told by the next one again, the queue goes on)."""
    if said <= now:
        return False
    return not was.get("stood") if nxt else until >= said and not was.get("retry")


def _record(until, nxt, was, data, now):
    """The episode's record: until when, and told by the next fresh token (retry) or said as a stand of its command
    (stood: since when — a fresh token after it tells it by the next one again, accounts.decide)."""
    if nxt:
        return {"until": until, "retry": nxt}
    stood = now if data.get("stand") else was.get("stood")
    return {"until": until, **({"stood": stood} if stood else {})}


def fold(acc, data, now, claude=True):
    """account.exhausted into the pool record acc: (catalog key, time) of the notice for the hub, or None — the same
    episode, said already. The episode a fresh token nobody read was released from (reducer: released) and read at the
    limit since is the same one. retry is only the Claude pool's (accounts.decide); the Codex pool has its own text."""
    was = acc.get("exhausted") or acc.get("released") or {}
    said = _said(acc)
    until = data.get("until") or 0
    nxt = _next(data, now) if claude else None
    acc.pop("waiting", None)
    acc.pop("released", None)
    if _quiet(was, said, until, nxt, now):   # the earliest reset holds, said already
        acc["exhausted"] = _record(min(until, said) if until else said, nxt, was, data, now)
        return None
    until = min(until, said) if said > now and until else until   # told by the token until now: the earliest reset
    acc["exhausted"] = _record(until, nxt, was, data, now)
    return ("core.account.exhausted_retry", nxt) if nxt else (key(acc, until), until)


def kept(acc, data, now):
    """The episode's record across a fresh token taken while all are busy (reducer: account.switched refresh, or a try
    of another command account): one told by the next fresh token names the one after this (accounts.decide: retry);
    a move with none is not told by it any more (the other account's try holds until its limits)."""
    was, nxt = acc.get("exhausted"), _next(data, now)
    if not (was and was.get("retry")):
        return was
    return {**was, "retry": nxt} if nxt else {k: v for k, v in was.items() if k != "retry"}


def released(data, until, block, now):
    """The record of an episode whose fresh token nobody read (reducer: account.switched unread): until when it was said,
    the account's own block, and — told by the next fresh token — that it goes on so when the queue reads it at the
    limit (accounts.decide)."""
    nxt, stood = _next(data, now), data.get("stood")
    return {"until": until, **({"block": block} if block else {}), **({"retry": nxt} if nxt else {}),
            **({"stood": stood} if _num(stood) else {})}
