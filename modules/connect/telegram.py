"""hub-connect in the bot (spec d3121692 §4.5): every pairing is a message with «Unpair», and /devices lists the paired
phones with the same button. The only protection against a pairing nobody meant — a session of the hub that opened
the page, a QR seen over a shoulder — is that the owner hears of each one at once, where he is.

The page process writes an `owner.notify` with `connect: {kind: "paired", device, name, model, os}` when a phone pairs
(modules/connect/link.py); the bot shows it here instead of as a plain notice. «Unpair» removes the device from
connect.json: both processes close its connections within two seconds (link.watch).
"""
import html

from core import i18n
from modules.connect import keys


def esc(text):
    return html.escape(str(text or ""), quote=False)


def label(d, dev):
    return ", ".join(x for x in (d.get("model") or d.get("name"), d.get("os")) if x) or dev[:8]


def notice(bot, data):
    """owner.notify with `connect`: the pairing message with «Unpair». True — shown here."""
    about = data.get("connect") if isinstance(data.get("connect"), dict) else {}
    dev = about.get("device")
    if about.get("kind") != "paired" or not isinstance(dev, str):
        return False
    d = keys.read(bot.state_dir)["devices"].get(dev)
    if d is None:              # unpaired before the bot got to it: nothing to unpair, the plain notice tells it
        return False
    bot.send(esc(i18n.t("telegram.connect.paired_text")),
             head=f"📱 <b>{esc(i18n.t('telegram.connect.paired', device=label(d, dev)))}</b>",
             buttons=[[{"text": i18n.t("telegram.connect.revoke"),
                        "callback_data": bot.key({"do": "connect_revoke", "device": dev})}]])
    bot.register_commands()    # the menu was set at the bot's start: /devices joins it with the first phone
    return True


def devices(bot, m):
    """/devices: the paired phones, each with «Unpair»"""
    s = keys.read(bot.state_dir)
    if not s.get("enabled"):
        return bot.send(esc(i18n.t("telegram.connect.off")), reply_to=m["message_id"])
    devs = sorted(s["devices"].items(), key=lambda kv: kv[1].get("paired") or 0)
    if not devs:
        return bot.send(esc(i18n.t("telegram.connect.none")), reply_to=m["message_id"])
    rows = [[{"text": f"{i18n.t('telegram.connect.revoke')}: {label(d, dev)}"[:60],
              "callback_data": bot.key({"do": "connect_revoke", "device": dev})}] for dev, d in devs]
    lines = "\n".join(f"• {esc(label(d, dev))}" for dev, d in devs)
    return bot.send(lines, head=f"📱 <b>{esc(i18n.t('telegram.connect.devices'))}</b>", buttons=rows,
                    reply_to=m["message_id"])


def press(bot, payload):
    """«Unpair»: the device goes from connect.json; the note under the button says so"""
    dev = payload.get("device")
    d = keys.read(bot.state_dir)["devices"].get(dev) if isinstance(dev, str) else None
    if d is None:
        return i18n.t("telegram.connect.gone")
    keys.revoke(bot.state_dir, dev)
    return i18n.t("telegram.connect.revoked", device=label(d, dev))[:190]
