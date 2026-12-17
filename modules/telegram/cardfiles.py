"""The files on a question card (core/cardresults.py, {"file": true}) go to the chat as documents just above the question.

A helper sent the owner a PDF and its lead asks about it in a card: in Telegram the file was somewhere
up the chat — or not there at all, when the chain began on the page (telegram.page_results). A link would not do: the
"Files" service over the tailnet does not serve the attachments folder. So the bot sends the file with the card, as it
sends an option's picture (bot.option_previews). Only what the page's /api/file would serve (the same index); a file
that is gone stays a path in the card's text."""


def send(bot, results):
    """Send the card's files; -> the rest of the results, for the text under the question."""
    rest = []
    for r in results or []:
        real = bot.shown_index().servable(r["link"]) if r.get("file") else None
        if real is None:
            rest.append(r)
            continue
        bot.send_file(real, caption=f"📎 {r.get('from') or ''}: {r.get('name') or ''}")
    return rest or None
