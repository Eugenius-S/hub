"""A secret of the Secrets to another hub over the bus (core/bussecret.py), the page's two ways — no value goes through
the browser in either: the page names a secret, the core reads and seals it.

- POST /api/secrets/send {card, pick: give|no, pin?}: the owner's answer to a session's card. «Give» counts only here —
  the general answer of a card, Telegram and words give nothing; with the tab's PIN set it needs the PIN, checked for
  this press alone (a try counted as on the tab; the browser stays closed). The fact secret.send_answered carries the
  card and the pick, never the PIN.
- POST /api/secrets/give {name, contact, text}: the owner's own press on the Secrets tab ("Give to a hub…"), behind the
  tab's PIN as any action of the tab: the request bus.secret_requested with the press of the owner, the secret's version
  and what it holds as the vault names them.
The core decides both (the fold); the page gets its refusal in words."""
import json

from core import secretpin
from modules.secrets import vault
from modules.web import secretcardweb, secretsweb


def _answer(code, out):
    return code, json.dumps(out, ensure_ascii=False)


def _decided(web, kind, data):
    seq, why, _ = web.decide(kind, None, data)
    if why:
        return _answer(409, {"error": web.said(why)})
    if seq is None:
        return _answer(202, {"ok": True, "queued": True})
    return _answer(200, {"ok": True, "seq": seq})


def send(web, handler, body):
    """The answer to a card for a secret to a hub. -> (code, body as a JSON string)."""
    card, pick = body.get("card"), body.get("pick")
    if not (isinstance(card, str) and card[:1] == "q" and card[1:].isdigit() and pick in ("give", "no")):
        return _answer(400, {"error": web.t("web.srv.no_action")})
    refused = secretcardweb._pin(web, body) if pick == "give" else None
    return refused or _decided(web, "secret.send_answered", {"card": card, "pick": pick})


def give(web, handler, body):
    """The owner's own press on the tab: the secret's name, the contact, his words to that hub."""
    from core import bussecretcli
    if secretpin.state() != "unset" and not secretpin.opened(handler.headers, touch=True):
        return secretsweb.pin_refused(web)
    name, contact, text = body.get("name"), body.get("contact"), body.get("text")
    if not (isinstance(name, str) and vault.NAME.match(name) and isinstance(contact, str) and contact
            and isinstance(text, str) and text.strip()):
        return _answer(400, {"error": web.t("web.secrets.give_args")})
    try:
        meta = vault.items(web.state_dir).get(name)
    except vault.Error as e:
        return _answer(502, secretsweb._err(web, e))
    if meta is None:
        return _answer(404, {"error": web.t("cli.secrets.not_listed")})
    return _decided(web, "bus.secret_requested", {"press": True, "contact": contact, "text": text, "item": name,
                                                  "as": name, "rev": meta["rev"],
                                                  "parts": bussecretcli.parts_of(meta)})
