"""hub-connect in Telegram (modules/connect/telegram.py, spec d3121692 §4.5): a pairing reaches the owner at once with
«Unpair», /devices lists the phones with the same button, a press removes the device; a notice that merely carries
the field from elsewhere (not the page or Files process) gets no button."""
import tests  # noqa: F401 — keeps the machine's settings out
import json
import os
import unittest
from unittest import mock

from tests import test_telegram as base   # the module, not its class: its tests do not run a second time here

OWNER = base.OWNER


class ConnectInTelegram(unittest.TestCase):
    # the bot's stand of tests/test_telegram.py
    tearDown, spooled, msg, ingest = (base.TelegramTest.tearDown, base.TelegramTest.spooled, base.TelegramTest.msg,
                                      base.TelegramTest.ingest)

    def setUp(self):
        base.TelegramTest.setUp(self)
        from modules.connect import keys
        self.keys = keys
        conf = os.path.join(self.dir, "conf")
        os.makedirs(conf)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(conf, "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        s = keys.read(self.state)
        s["enabled"] = True
        s["devices"] = {"d" * 26: {"name": "Pixel", "model": "Pixel 8", "os": "Android 15", "paired": 2},
                        "e" * 26: {"name": "iPhone", "model": "iPhone 16", "os": "iOS 18.2", "paired": 1}}
        keys.write(self.state, s)

    def paired(self, src="web", dev="d" * 26):
        self.j.append("owner.notify", None, {"id": f"connect-{dev}", "title": "Device paired: Pixel · Pixel 8 · Android 15",
                                             "text": "If it was not you, unpair it now", "urgent": False,
                                             "connect": {"kind": "paired", "device": dev}}, src=src)
        self.bot.tick()

    def press(self, uid, data):
        self.fake.updates = [{"update_id": uid, "callback_query": {"id": f"c{uid}", "from": {"id": OWNER},
                                                                   "message": {"message_id": 99, "chat": {
                                                                       "id": OWNER, "type": "private"}},
                                                                   "data": data}}]
        self.bot.poll(timeout=0)

    def buttons(self, sent):
        rows = (sent.get("reply_markup") or {})
        rows = json.loads(rows) if isinstance(rows, str) else rows
        return [b for row in rows.get("inline_keyboard") or [] for b in row]

    def test_an_iphone_is_named_by_its_model_everywhere_in_telegram_without_the_comma_of_its_id(self):
        # iOS names every iPhone "iPhone" and sends "iPhone18,3": the title is "iPhone 17", an own name stays (modules/connect/models.py)
        s = self.keys.read(self.state)
        s["devices"] = {"d" * 26: {"name": "iPhone", "model": "iPhone18,3", "os": "iOS 27.2.1", "paired": 1},
                        "e" * 26: {"name": "Work phone", "model": "iPhone18,3", "os": "iOS 27.2.1", "paired": 2}}
        self.keys.write(self.state, s)
        self.paired()
        sent = self.fake.sent()[-1]
        self.assertIn("iPhone 17 · iOS 27.2.1", sent["text"])
        self.assertNotIn("18,3", sent["text"])
        self.fake.updates = [self.msg("/devices", 60)]
        self.bot.poll(timeout=0)
        sent = self.fake.sent()[-1]
        self.assertIn("• iPhone 17 · iOS 27.2.1", sent["text"])
        self.assertIn("• Work phone · iPhone 17 · iOS 27.2.1", sent["text"])
        self.assertNotIn("18,3", sent["text"])
        self.assertEqual([b["text"] for b in self.buttons(sent)],
                         ["Unpair: iPhone 17 · iOS 27.2.1", "Unpair: Work phone · iPhone 17 · iOS 27.2.1"])
        self.press(61, self.buttons(sent)[0]["callback_data"])
        self.assertIn("Unpaired: iPhone 17 · iOS 27.2.1", self.fake.sent("answerCallbackQuery")[-1]["text"])

    def test_a_pairing_comes_with_unpair_and_the_press_unpairs(self):
        self.paired()
        sent = self.fake.sent()[-1]
        self.assertIn("Device paired: Pixel · Pixel 8 · Android 15", sent["text"])
        b = self.buttons(sent)
        self.assertEqual([x["text"] for x in b], ["Unpair"])
        menu = self.fake.sent("setMyCommands")[-1]                      # set at the start without it: now with it
        self.assertIn("devices", [c["command"] for c in menu["commands"]])
        self.press(40, b[0]["callback_data"])
        self.assertNotIn("d" * 26, self.keys.read(self.state)["devices"])
        note = self.fake.sent("answerCallbackQuery")[-1]["text"]
        self.assertIn("Unpaired: Pixel · Pixel 8 · Android 15", note)
        self.press(41, b[0]["callback_data"])                          # pressed again
        self.assertEqual(self.fake.sent("answerCallbackQuery")[-1]["text"], "Already unpaired")

    def test_devices_lists_each_with_unpair(self):
        self.fake.updates = [self.msg("/devices", 50)]
        self.bot.poll(timeout=0)
        sent = self.fake.sent()[-1]
        self.assertIn("iPhone 16 · iOS 18.2", sent["text"])
        self.assertIn("Pixel 8 · Android 15", sent["text"])
        self.assertEqual(len(self.buttons(sent)), 2)
        s = self.keys.read(self.state)
        s["enabled"] = False
        self.keys.write(self.state, s)
        self.fake.updates = [self.msg("/devices", 51)]
        self.bot.poll(timeout=0)
        self.assertIn("is off", self.fake.sent()[-1]["text"])

    def test_the_field_from_elsewhere_gets_no_button(self):
        self.paired(src="cli")
        self.assertEqual(self.buttons(self.fake.sent()[-1]), [])
        self.assertIn("d" * 26, self.keys.read(self.state)["devices"])
