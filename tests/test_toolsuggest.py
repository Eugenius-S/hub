"""The hub's advice on a session's tools (core/toolsuggest.py, spec d3716993). The journal of 16.12: the owner wrote a
session "do it by the icons8 design skill", the session had no such plugin, read the skill's files from the disk and went
through its checklists by hand; the owner asked "did you connect the design skills?" an hour later, then answered a card
and approved another. The core saw both signs and said nothing."""
import tests  # noqa: F401 — keep the machine's settings out
import os
import unittest

from core import langdata, reducer, toolsuggest
from tests.test_executors import OWNER, by

HOME = os.path.expanduser("~")
DESIGN = os.path.join(HOME, "x", "plugins", "shop-design")   # a plugin folder under the home: its ~ form counts too


def catalog():
    return {"design@shop": {"kind": "plugin", "risk": ["code"], "path": DESIGN, "plugin_name": "shop",
                            "skills": ["shop-design", "ouch", "shop"], "runs": ["MCP shopmcp: npx shop-mcp"]},
            "shop@other": {"kind": "plugin", "risk": [], "path": "/home/x/other/shop", "plugin_name": "shop",
                           "skills": ["jira-task"]},
            "conduit": {"kind": "mcp", "risk": ["owner-data", "prod"]},
            "notes@kit": {"kind": "plugin", "risk": [], "path": "/home/x/kit/notes", "skills": ["notes-write"]},
            "atlas": {"kind": "mcp", "risk": [], "with": ["design@shop"]},
            "tg": {"kind": "mcp", "risk": [], "exclusive": True},
            "core:hub-base": {"kind": "plugin", "risk": [], "base": True, "path": "/home/x/core/hub-base", "skills": ["hub"]}}


class Suggest(unittest.TestCase):
    marks = {"lead_tools": 2, "tool_suggest": 1, "tools_self": 1}

    def setUp(self):
        self.st, self.seq, self.actions = reducer.empty(), 0, []
        self.ev("core.started", None, **self.marks)
        self.ev("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        self.ev("session.started", "hub")
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-maps", role="agent", **OWNER)
        self.ev("session.started", "maps")
        self.ev("catalog.loaded", tools=catalog())

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type,
                                                      "entity": entity, "data": data})
        self.actions += acts
        return why

    def says(self, text, to="maps"):
        return self.ev("message.received", None, to=to, text=text, channel="web", owner=True)

    def busy(self, name="maps", marker=None):
        """A turn begins; marker — the message it takes (the host types it: delivered)."""
        self.ev("turn.started", name, marker=marker)
        self.assertEqual(self.st["sessions"][name]["state"], "busy")

    def step(self, command, name="maps"):
        return self.ev("turn.tool", name, id=f"t{self.seq}", name="Bash", input={"command": command})

    def open_(self, name="maps"):
        return [(a["tool"], a["why"], a["name"]) for a in self.st["sessions"][name].get("suggest") or []]

    def notes(self, name="maps"):
        return [m for m in self.st["messages"].values() if m["session"] == name and "hub offered" in str(m["text"])]

    # --- owner_named ------------------------------------------------------------------------------------------------

    def test_the_owner_naming_a_skill_offers_the_plugin_that_has_it_not_its_namesake(self):
        self.says("do it properly, by the shop design skill")
        self.assertEqual(self.open_(), [("design@shop", "owner_named", "shop-design")])
        snap = self.st["sessions"]["maps"]["suggest"][0]
        self.assertEqual(snap["quote"], "do it properly, by the shop design skill")

    def test_an_entry_named_next_to_a_word_about_tools(self):
        self.says("connect conduit to have a look")
        self.assertEqual(self.open_(), [("conduit", "owner_named", "conduit")])

    def test_the_word_about_tools_in_the_owners_own_language(self):
        word = langdata.get("ru", "words", "tool_words").split("|")[2]   # a stem of the language data, not a literal
        self.says(f"{word} conduit")
        self.assertEqual(self.open_(), [("conduit", "owner_named", "conduit")])

    def test_a_name_without_a_word_about_tools_or_inside_an_address_offers_nothing(self):
        self.says("we sign it through shop")
        self.says("maybe mcp-ai.conduit.com for the mcp then")
        self.says("look at https://example.com/conduit/notes-write as a plugin")
        self.assertEqual(self.open_(), [])

    def test_a_plugins_action_or_a_pasted_text_is_not_his_word_about_a_tool(self):
        # the week's replay: a plugin's digest of a profile (action, 15 000 characters) named three tools in passing
        self.ev("message.received", None, to="maps", text="connect conduit", channel="web", owner=True, action=True)
        self.says("Retell these lines: " + "the conduit plugin reads data; " * 100)
        self.assertEqual(self.open_(), [])

    def test_no_advice_of_what_the_session_has_a_base_tool_or_to_the_hub(self):
        self.assertIsNone(self.ev("tools.granted", "maps", tool="conduit", **OWNER))
        self.says("connect conduit, and the hub skill too")
        self.says("connect conduit", to="hub")
        self.assertEqual(self.open_(), [])
        self.assertEqual(self.open_("hub"), [])

    def test_a_journal_of_an_earlier_core_folds_without_advice(self):
        self.ev("core.started", None, lead_tools=2)
        self.says("do it by the shop design skill")
        self.assertEqual(self.open_(), [])

    # --- skill_file ---------------------------------------------------------------------------------------------------

    def test_reading_a_skill_of_a_plugin_the_session_lacks_offers_it(self):
        self.busy()
        self.step(f"cat {DESIGN.replace(HOME, '~', 1)}/skills/shop-design/SKILL.md")
        self.assertEqual(self.open_(), [("design@shop", "skill_file", "shop-design")])
        self.step(f"d={DESIGN}/skills; cat $d/ouch/SKILL.md")
        self.assertEqual(len(self.open_()), 1, "one advice per tool")

    def test_windows_paths_of_a_skill_read_and_of_a_loaded_plugin(self):
        # Windows: the catalog's folder and the step's path come with backslashes (in the step's JSON doubled), the ~ form
        # with either slash; a plugin the session loaded is matched by its folder the same way
        from unittest import mock
        win = "C:\\Users\\x\\plugins\\shop-design"
        tools = catalog()
        tools["design@shop"] = {**tools["design@shop"], "path": win}
        self.ev("catalog.loaded", tools=tools)
        self.busy()
        with mock.patch.object(toolsuggest.os.path, "expanduser", lambda p: "C:\\Users\\x" if p == "~" else p):
            self.ev("turn.tool", "maps", id="t-read", name="Read", input={"file_path": "~\\plugins\\shop-design\\skills\\ouch\\SKILL.md"})
        self.assertEqual(self.open_(), [("design@shop", "skill_file", "ouch")])
        self.ev("session.requested", "deck", cwd="/home/x/deck", session_id="s-deck", role="agent", **OWNER)
        self.ev("session.started", "deck")
        self.ev("session.kit", "deck", skills=[{"name": "shop:ouch", "path": "c:\\users\\x\\plugins\\shop-design\\skills\\ouch\\SKILL.md"}],
                mcp=[])
        self.busy("deck")
        self.ev("turn.tool", "deck", id="t-read2", name="Read", input={"file_path": win + "\\skills\\ouch\\SKILL.md"})
        self.assertEqual(self.open_("deck"), [], "a plugin it has loaded is not advised")
        # a doubled backslash of a quoted command, another case of the drive, Git Bash's /c/ form
        for command in ('cat "C:\\\\Users\\\\x\\\\plugins\\\\shop-design\\\\skills\\\\ouch\\\\SKILL.md"',
                        "cat c:\\users\\x\\Plugins\\shop-design\\skills\\ouch\\SKILL.md",
                        "cat /c/Users/x/plugins/shop-design/skills/ouch/SKILL.md"):
            self.assertEqual(toolsuggest.read_skill(self.st, {"name": "Bash", "input": {"command": command}}, ["design@shop"]),
                             ("design@shop", "ouch"), command)

    def test_a_clone_elsewhere_is_reviewed_code_not_a_missing_tool(self):
        self.busy()
        self.step("cat /tmp/review/shop-design/skills/shop-design/SKILL.md")
        self.step("cat /home/x/maps/plugins/hub-base/skills/hub/SKILL.md")
        self.assertEqual(self.open_(), [])

    # --- the session's note ---------------------------------------------------------------------------------------------

    def test_a_busy_session_hears_it_in_its_turn_a_free_one_with_its_next_message(self):
        self.busy()
        self.step(f"cat {DESIGN}/skills/shop-design/SKILL.md")
        (note,) = self.notes()
        self.assertTrue(note.get("injected"), note)
        self.ev("turn.result", "maps", result="done", subtype="success")
        self.says("connect conduit")
        fyi = [m for m in self.notes() if "conduit" in m["text"]]
        self.assertTrue(fyi and fyi[0].get("fyi"), fyi)

    def test_a_note_not_delivered_is_taken_back_when_the_advice_ends(self):
        self.says("connect conduit")
        (note,) = self.notes()
        self.assertIn(note["state"], ("queued", "aside"))   # "FYI": waits for the next message, does not wake
        self.assertIsNone(self.ev("tools.requested", "maps", tool="conduit", why="read", **by("maps")))
        self.assertEqual(self.open_(), [])
        self.assertNotIn(self.st["messages"][note["id"]]["state"], ("queued", "aside"))

    # --- how it ends ---------------------------------------------------------------------------------------------------

    def test_the_owners_not_needed_is_remembered_and_only_his(self):
        self.says("connect conduit")
        self.assertIsNotNone(self.ev("tools.suggest_dismissed", "maps", tool="conduit", **by("maps")))
        self.assertIsNone(self.ev("tools.suggest_dismissed", "maps", tool="conduit", channel="web", owner=True))
        self.assertEqual(self.open_(), [])
        self.says("connect conduit, really")
        self.assertEqual(self.open_(), [])

    def test_a_grant_ends_it_and_the_session_hears_connected(self):
        self.says("by the shop design skill")
        self.assertIsNone(self.ev("tools.granted", "maps", tool="design@shop", channel="web", owner=True))
        self.assertEqual(self.open_(), [])
        new = self.st["sessions"]["maps"].get("new_tools") or []
        self.assertEqual([(t["tool"], t["asked"]) for t in new], [("design@shop", True)])

    def test_without_a_task_it_ends_with_the_next_turn_after_its_own(self):
        self.says("connect conduit")
        self.busy(marker=f"m{self.seq}")
        self.ev("turn.result", "maps", result="done", subtype="success")
        self.assertEqual(len(self.open_()), 1, "the owner may still press after the turn")
        self.busy()
        self.assertEqual(self.open_(), [])

    def test_the_owners_word_to_a_busy_session_outlives_the_turn_that_ran_before_it(self):
        # review: the turn running while his message waited ended, the message's own turn began — and the band went
        self.busy()
        self.says("connect conduit")
        mid = f"m{self.seq}"
        self.ev("turn.result", "maps", result="done", subtype="success")
        self.busy(marker=mid)   # the turn that takes his message
        self.assertEqual(len(self.open_()), 1)
        self.ev("turn.result", "maps", result="done", subtype="success")
        self.assertEqual(len(self.open_()), 1, "he may still press after it")
        self.busy()
        self.assertEqual(self.open_(), [])

    def test_a_session_that_goes_to_sleep_drops_it(self):
        self.says("connect conduit")
        self.st["sessions"]["maps"]["state"] = "parked"   # the parking itself is core/parking's: here — what follows it
        self.ev("session.gist", "maps", text="parked", **by("maps"))
        self.assertEqual(self.open_(), [])

    # --- a session's own request -------------------------------------------------------------------------------------

    def test_a_safe_tool_is_granted_by_the_core_without_the_hubs_turn(self):
        before = len([m for m in self.st["messages"].values() if m["session"] == "hub"])
        self.assertIsNone(self.ev("tools.requested", "maps", tool="notes@kit", why="notes", **by("maps")))
        self.assertIn("notes@kit", self.st["sessions"]["maps"]["tools"])
        self.assertEqual(len([m for m in self.st["messages"].values() if m["session"] == "hub"]), before)

    def test_risky_one_for_all_or_risky_with_what_comes_with_it_goes_the_old_way(self):
        for tool in ("conduit", "tg", "atlas"):
            self.assertIsNone(self.ev("tools.requested", "maps", tool=tool, why="x", **by("maps")))
            self.assertNotIn(tool, self.st["sessions"]["maps"]["tools"], tool)
        self.assertEqual(toolsuggest.with_risk(self.st, self.st["catalog"]["atlas"])["risk"], ["code"])

    def test_a_base_tool_is_not_put_into_the_set(self):
        # review: every session has it; granting it put a copy no revoke can take and restarted the session for nothing
        self.ev("tools.requested", "maps", tool="core:hub-base", why="x", **by("maps"))
        self.assertNotIn("core:hub-base", self.st["sessions"]["maps"]["tools"])
        self.assertFalse(self.st["sessions"]["maps"].get("dirty"))

    def test_an_earlier_core_folds_a_grant_with_what_comes_with_it_as_it_did(self):
        # review: the risk of `with` must not turn an old direct grant into the owner's card on a replay
        self.ev("core.started", None, lead_tools=2)
        self.assertIsNone(self.ev("tools.granted", "maps", tool="atlas", **by("hub")))
        self.assertIn("atlas", self.st["sessions"]["maps"]["tools"])

    def test_an_earlier_core_sends_a_safe_request_to_the_hub(self):
        self.ev("core.started", None, lead_tools=2)
        self.assertIsNone(self.ev("tools.requested", "maps", tool="notes@kit", why="notes", **by("maps")))
        self.assertNotIn("notes@kit", self.st["sessions"]["maps"]["tools"])

    # --- what the owner was shown ------------------------------------------------------------------------------------

    def test_a_press_holds_only_while_the_conditions_shown_hold(self):
        fp = toolsuggest.fingerprint(self.st, "design@shop")
        changed = catalog()
        changed["design@shop"]["runs"] = ["MCP shopmcp: npx shop-mcp", "hook SessionStart: x"]
        self.ev("catalog.loaded", tools=changed)
        why = self.ev("tools.granted", "maps", tool="design@shop", fp=fp, channel="web", owner=True)
        self.assertIn("changed", str(why))
        fp = toolsuggest.fingerprint(self.st, "design@shop")
        self.assertIsNone(self.ev("tools.granted", "maps", tool="design@shop", fp=fp, channel="web", owner=True))

    def test_the_page_learns_where_each_entry_comes_from_and_no_server(self):
        # owner 16.12: the "Tools" panel listed the hub's own, the services and every set in one alphabet — it groups by
        # `source` now; what runs a server stays off the page
        cat = catalog()
        cat["conduit"].update(source="config", server={"command": "npx", "args": ["conduit-mcp"]})
        cat["notes@kit"]["source"] = "kit"
        self.ev("catalog.loaded", tools=cat)
        got = toolsuggest.page_catalog(self.st)
        self.assertEqual((got["conduit"]["source"], got["notes@kit"]["source"]), ("config", "kit"))
        self.assertNotIn("server", got["conduit"])
        self.assertNotIn("source", got["tg"])   # an entry without one: the page groups it by its id

    def test_an_approval_of_a_replaced_request_is_refused(self):
        self.assertIsNone(self.ev("tools.requested", "maps", tool="conduit", why="x", **by("maps")))
        self.assertIsNone(self.ev("tools.granted", "maps", tool="conduit", **by("hub")))
        req = next(r for r in self.st["sessions"]["maps"]["requests"] if r["tool"] == "conduit")
        self.assertEqual(req["state"], "needs-owner")
        self.assertIsNotNone(self.ev("tools.approved", "maps", tool="conduit", rid=req["rid"] - 1, channel="web",
                                     owner=True))
        self.assertIsNone(self.ev("tools.approved", "maps", tool="conduit", rid=req["rid"], channel="web", owner=True))
        self.assertIn("conduit", self.st["sessions"]["maps"]["tools"])

    # --- hub task run ---------------------------------------------------------------------------------------------------

    def test_the_hint_of_a_brief_that_names_a_tool_its_executor_will_not_have(self):
        lead = self.st["sessions"]["maps"]
        lines = toolsuggest.brief_hint(self.st, lead, "check the page by the shop design skill", [])
        self.assertEqual(len(lines), 1)
        self.assertIn("design@shop", lines[0])
        self.assertEqual(toolsuggest.brief_hint(self.st, lead, "check the page by the shop design skill",
                                                ["design@shop"]), [])
        self.assertEqual(toolsuggest.brief_hint(self.st, lead, "check the page by the shop design skill", ["design"]), [],
                         "--tools takes a short name too")


if __name__ == "__main__":
    unittest.main()
