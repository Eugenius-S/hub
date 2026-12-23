"""How a paired phone is named (modules/connect/models.py): one function for the page's /api/connect, the Telegram messages,
the owner's notice «Device paired» and `hub remote connect`. iOS names every iPhone "iPhone" and sends a model id that reads
like a version ("iPhone18,3"): the title is the model's name then; a name of the owner's own stays the title."""
import tests  # noqa: F401 — keeps the machine's settings out
import json
import os
import tempfile
import types
import unittest
from unittest import mock

from modules.connect import cli, keys, link, models

DEV = "d" * 26


class Describe(unittest.TestCase):
    def test_a_generic_name_gives_way_to_the_models_name_and_nothing_repeats(self):
        for name in ("iPhone", "iphone", " iPad ", "", "iPhone18,3", "iphone18,3", "iPhone 17"):
            with self.subTest(name=name):
                self.assertEqual(models.describe({"name": name, "model": "iPhone18,3", "os": "iOS 27.2.1"}),
                                 {"title": "iPhone 17", "model_name": ""})

    def test_a_name_of_the_owners_own_stays_the_title_and_the_model_goes_beside_it(self):
        self.assertEqual(models.describe({"name": "Work phone", "model": "iPhone18,3"}),
                         {"title": "Work phone", "model_name": "iPhone 17"})

    def test_a_model_out_of_the_table_is_shown_as_it_came(self):
        self.assertEqual(models.describe({"name": "iPhone", "model": "iPhone99,1"}), {"title": "iPhone99,1", "model_name": ""})
        self.assertEqual(models.describe({"name": "Next", "model": "iPhone99,1"}), {"title": "Next", "model_name": "iPhone99,1"})

    def test_an_android_phone(self):
        self.assertEqual(models.describe({"name": "Pixel", "model": "Pixel 8"}), {"title": "Pixel", "model_name": "Pixel 8"})
        self.assertEqual(models.describe({"name": "Pixel 8", "model": "Pixel 8"}), {"title": "Pixel 8", "model_name": ""})

    def test_a_device_that_said_nothing_is_its_id(self):
        self.assertEqual(models.describe({}, DEV), {"title": "d" * 8, "model_name": ""})
        self.assertEqual(models.label({}, DEV), "d" * 8)

    def test_a_phone_that_sent_no_model_keeps_its_name(self):
        self.assertEqual(models.describe({"name": "iPhone", "os": "iOS 27.2.1"}, DEV), {"title": "iPhone", "model_name": ""})

    def test_a_line_is_the_title_the_model_if_the_title_is_a_name_and_the_system_joined_by_dots(self):
        self.assertEqual(models.label({"name": "iPhone", "model": "iPhone18,3", "os": "iOS 27.2.1"}), "iPhone 17 · iOS 27.2.1")
        self.assertEqual(models.label({"name": "Work phone", "model": "iPhone18,3", "os": "iOS 27.2.1"}),
                         "Work phone · iPhone 17 · iOS 27.2.1")
        self.assertNotIn(",", models.label({"name": "iPhone", "model": "iPhone18,3", "os": "iOS 27.2.1"}))


class Everywhere(unittest.TestCase):
    """the same words in the owner's notice and in the CLI's list (the page's field and Telegram: their own tests)"""

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="connect-models-")
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(self.state, "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        with open(os.path.join(self.state, "hub.json"), "w") as f:
            json.dump({}, f)
        s = keys.read(self.state)
        s["devices"][DEV] = {"name": "iPhone", "model": "iPhone18,3", "os": "iOS 27.2.1", "paired": 1}
        s["devices"]["e" * 26] = {"name": "Work phone", "model": "iPhone18,3", "os": "iOS 27.2.1", "paired": 2}
        keys.write(self.state, s)

    def test_the_notice_of_a_new_phone_names_the_model_and_has_no_comma_of_the_id(self):
        put = mock.Mock()
        me = types.SimpleNamespace(refresh=lambda force=False: None, state_dir=self.state, role="page")
        with mock.patch("core.spool.put", put):
            link.Link.paired(me, DEV)
        _, _, _, event = put.call_args.args
        self.assertIn("iPhone 17 · iOS 27.2.1", event["title"])
        self.assertNotIn("18,3", event["title"])
        self.assertEqual(event["connect"]["model"], "iPhone18,3")          # the card's data stays what the phone said

    def test_the_cli_lists_the_phones_by_the_same_words(self):
        code, text = cli.status(self.state)
        self.assertEqual(code, 0)
        self.assertIn(f"{DEV}  iPhone 17 · iOS 27.2.1", text)
        self.assertIn("Work phone · iPhone 17 · iOS 27.2.1", text)
        self.assertNotIn("18,3", text)


if __name__ == "__main__":
    unittest.main()
