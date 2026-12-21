"""The files on a question card (core/cardresults.py, {"file": true}) go to the chat as documents just above the question.

A helper sent the owner a PDF and its lead asks about it in a card: in Telegram the file was somewhere
up the chat — or not there at all, when the chain began on the page (telegram.page_results). A link would not do: the
"Files" service over the tailnet does not serve the attachments folder. So the bot sends the file with the card, as it
sends an option's picture (bot.option_previews). Only what the page's /api/file would serve (the same index); a file
that is gone stays a path in the card's text. One the bot sent a moment ago (the before and after pictures a session
sends right before its "merge?" card) is still on the screen above, in the same chat and topic: it is not sent again."""
import json
import os

import platforms
from core import cardresults
from modules.telegram import rich

FRESH = 600   # s: a file the bot sent this recently is still right above the card
KEPT = 100    # sent paths remembered (bot state "files_out")


def upload(bot, path, caption):
    """Every file the bot uploads (bot.send_file) goes through here: sent, and its path remembered for FRESH."""
    ref = bot.send_file_once(path, caption)
    # gone, over the limit or no chat: nothing went (the number of the message is not always given back)
    if bot.chat() is not None and os.path.isfile(path) and os.path.getsize(path) <= rich.UPLOAD_MAX:
        out = bot.st.setdefault("files_out", {})
        out[_key(bot, path)] = bot.clock()
        for old in sorted(out, key=out.get)[:-KEPT]:
            del out[old]
    return ref


def send(bot, results):
    """Send the card's files; -> the files not sent (gone, not served), for the text under the question. Only sent files
    (cardresults.shown): an address a card of an earlier core kept is not shown."""
    rest, out = [], bot.st.get("files_out") or {}
    for r in cardresults.shown(results):
        real = bot.shown_index().servable(r["link"])
        if real is None:
            rest.append(r)
        elif bot.clock() - out.get(_key(bot, real), float("-inf")) >= FRESH:
            bot.send_file(real, caption=f"📎 {r.get('from') or ''}: {r.get('name') or ''}")
    return rest or None


def _key(bot, path):
    """The file where it went: the chat and the topic of the message being sent (a group's topic is its session's), and
    the path as /api/file names it (the same form on every system)."""
    return json.dumps([bot.where(), os.path.realpath(platforms.current.page_path(path))])
