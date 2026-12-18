"""`hub send liaison --to <hub> --secret <name>[:<name there>] "…"`: a session asks to give a secret of the Secrets to
another hub (core/bussecret.py). The command reads only the vault's names — the secret's version and what it holds —
never a value; the owner's card decides, the core seals the letter, the session hears the outcome."""
from core import coretext, i18n, liaison


def parts_of(meta):
    """What a secret holds, as the card shows it (the vault's names, no values): {password, login, fields: [[key, kind,
    label]], sites, commands}."""
    fields = [f for f in meta.get("fields") or [] if f.get("value")]
    return {"password": any(f["key"] == "password" and f.get("main") for f in fields),
            "login": any(f["key"] == "username" and f.get("main") for f in fields),
            "fields": [[f["key"], f["kind"], f.get("label") or f["key"]] for f in fields if not f.get("main")],
            "sites": list(meta.get("sites") or []), "commands": meta.get("commands") is True}


def _args(args):
    """(contact, thread, secret, [liaison, words…]) of the command line; a wrong one — SystemExit with the usage."""
    from core import buscli
    to, args = buscli._opt(args, "--to")
    thread, args = buscli._opt(args, "--thread")
    secret, args = buscli._opt(args, "--secret")
    args = [a for a in args if a not in ("--now", "--fyi")]
    if "--attach" in args:
        raise SystemExit(i18n.t("cli.bus.secret_files"))
    if not args or args[0] != liaison.NAME or not to or len(args) < 2 or not secret:
        raise SystemExit(i18n.t("cli.bus.request_usage"))
    return to, thread, secret, args


def _contact(cli, to):
    """The contact's local name by the one resolver of `hub send liaison` (a contact or a person of the book); None —
    said why."""
    from core import busd
    from modules.contacts import contacts as book
    try:
        rows = book.people(book.default_path())
    except (OSError, ValueError):
        rows = []
    name, _, err = book.resolve(busd.read_view(cli.state_dir), rows, to)
    if err:
        print(i18n.t("cli.bus.no_hub_path", who=to) if err[0] == "no_hub_path"
              else i18n.t("cli.bus.ambiguous_path", who=to, names=", ".join(err[1]) or "-"))
        return None
    return name


def _meta(cli, item):
    """What the vault shows of the secret (names, no values); None — said why."""
    from modules.secrets import vault
    try:
        meta = vault.items(cli.state_dir).get(item)
    except vault.Error as e:
        print(i18n.t("cli.bus.rejected", reason=i18n.t(e.key, **e.params)))
        return None
    if meta is None:
        print(i18n.t("cli.bus.secret_none", name=item))
    return meta


def request(cli, args):
    """The request; 0 — the card is up (the outcome comes as a message), 1 — refused, said why."""
    to, thread, secret, args = _args(args)
    if cli.is_liaison():
        raise SystemExit(i18n.t("cli.bus.liaison_no_send"))
    name = _contact(cli, to)
    item, _, there = secret.partition(":")
    from core import busstate, redact
    text = " ".join(args[1:])
    if name and redact.mask(text) != text:   # as any send: key-like words do not go
        print(i18n.t("cli.bus.rejected", reason=coretext.human(busstate.REFUSED_HINT["secret"])))
        return 1
    meta = _meta(cli, item) if name else None
    if meta is None:
        return 1
    seq = cli.put("bus.secret_requested", None, {"contact": name, "text": text, "item": item,
                                                 "as": there or item, "rev": meta["rev"], "parts": parts_of(meta),
                                                 **({"thread": thread} if thread else {})}, say=False)
    why = cli.rejected.get(seq) if seq is not None else None
    if why is not None:
        print(i18n.t("cli.bus.rejected", reason=coretext.human(why)))
        return 1
    if seq is not None:
        print(i18n.t("cli.bus.secret_held", name=item, contact=name, id=f"q{seq}"))
    return 0
