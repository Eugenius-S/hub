"""The phone app's development signature for one iPhone (tools/package/ios_sign.py, run as sign.py of a kit on the Mac
that holds the certificate): which profiles it takes, which entitlements it gives, which certificate it picks. The
codesign and devicectl steps themselves run only on a Mac (the kit's run on the bridge)."""
import datetime
import hashlib
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "package"))
import ios_sign  # noqa: E402

TEAM = "ABCDE12345"
APP = "com.icons8.hub.mobile"
UDID = "00008140-000A1B2C3D4E5F60"
GROUP = "KIT_TEAM.com.icons8.hub.mobile.shared"
WANT_APP = {"aps-environment": "development", "keychain-access-groups": [GROUP]}
NOW = datetime.datetime(2026, 12, 7, tzinfo=datetime.timezone.utc)


def prof(**over):
    p = {"Name": "maps dev", "UUID": "u-1", "TeamIdentifier": [TEAM],
         "Entitlements": {"application-identifier": f"{TEAM}.{APP}", "aps-environment": "development",
                          "keychain-access-groups": [f"{TEAM}.*", "com.apple.token"], "get-task-allow": True},
         "ExpirationDate": datetime.datetime(2027, 12, 7), "ProvisionedDevices": [UDID],
         "DeveloperCertificates": [b"cert-one"]}
    for k, v in over.items():
        if k in ("application-identifier", "aps-environment", "keychain-access-groups"):
            p["Entitlements"] = dict(p["Entitlements"], **{k: v})
            if v is None:
                del p["Entitlements"][k]
        else:
            p[k] = v
    return p


class Profiles(unittest.TestCase):
    def test_a_fitting_profile_names_its_team(self):
        self.assertEqual(ios_sign.check_profile(prof(), APP, WANT_APP, UDID, NOW), TEAM)

    def test_another_app_id_no_push_a_closed_group_or_an_old_profile_are_refused(self):
        for bad, words in ((prof(**{"application-identifier": f"{TEAM}.com.example.other"}), "App ID"),
                           (prof(**{"aps-environment": None}), "push"),
                           (prof(**{"aps-environment": "production"}), "push"),
                           (prof(**{"keychain-access-groups": [f"{TEAM}.com.example.only"]}), "keychain group"),
                           (prof(ExpirationDate=datetime.datetime(2026, 1, 1)), "expired"),
                           (prof(TeamIdentifier=[]), "team"),
                           (prof(ProvisionedDevices=["00008140-0000000000000000"]), "not among its devices")):
            with self.assertRaises(ios_sign.Refused) as e:
                ios_sign.check_profile(bad, APP, WANT_APP, UDID, NOW)
            self.assertIn(words, str(e.exception))

    def test_the_extension_needs_no_push_and_no_udid_check_without_install(self):
        p = prof(**{"application-identifier": f"{TEAM}.{APP}.push", "aps-environment": None}, ProvisionedDevices=[])
        self.assertEqual(ios_sign.check_profile(p, APP + ".push", {"keychain-access-groups": [GROUP]}, None, NOW), TEAM)


    def test_the_pairing_links_domains_need_the_profiles_capability(self):
        # the audit (08.12): the hub's QR is an https link the camera hands only to the app its domain names; the app
        # names the domain back in Associated Domains, which a development profile allows only with the capability on
        want = dict(WANT_APP, **{ios_sign.DOMAINS: ["applinks:connect.example.test"]})
        with self.assertRaises(ios_sign.Refused) as e:
            ios_sign.check_profile(prof(), APP, want, UDID, NOW)
        self.assertIn("Associated Domains", str(e.exception))
        wild = prof()
        wild["Entitlements"][ios_sign.DOMAINS] = "*"                  # what Xcode's development profiles carry
        self.assertEqual(ios_sign.check_profile(wild, APP, want, UDID, NOW), TEAM)
        with self.assertRaises(ios_sign.Refused):
            ios_sign.check_profile(wild, APP, dict(want, **{ios_sign.DOMAINS: ["webcredentials:connect.example.test"]}),
                                   UDID, NOW)
        self.assertEqual(ios_sign.entitlements(want, TEAM, APP)[ios_sign.DOMAINS], ["applinks:connect.example.test"])


class LinkHosts(unittest.TestCase):
    def test_the_builds_hosts_go_to_the_apps_entitlements_only(self):
        import mobile
        b = mobile.ios_bundles(mobile.link_hosts("connect.example.test, stage.example.test"))
        self.assertEqual(b["app"]["entitlements"][ios_sign.DOMAINS],
                         ["applinks:connect.example.test", "applinks:stage.example.test"])
        self.assertNotIn(ios_sign.DOMAINS, b["push"]["entitlements"])
        self.assertNotIn(ios_sign.DOMAINS, mobile.IOS_BUNDLES["app"]["entitlements"])   # the table itself untouched
        self.assertNotIn(ios_sign.DOMAINS, mobile.ios_bundles([])["app"]["entitlements"])
        for bad in ("https://connect.example.test", "a.test,b.test,c.test", "connect", "x_y.example.test"):
            with self.assertRaises(mobile.Refused):
                mobile.link_hosts(bad)


class Entitlements(unittest.TestCase):
    def test_the_kits_entitlements_with_the_team_in(self):
        self.assertEqual(ios_sign.entitlements(WANT_APP, TEAM, APP), {
            "aps-environment": "development", "keychain-access-groups": [f"{TEAM}.com.icons8.hub.mobile.shared"],
            "application-identifier": f"{TEAM}.{APP}", "com.apple.developer.team-identifier": TEAM,
            "get-task-allow": True})

    def test_a_kit_asking_for_more_is_refused(self):
        with self.assertRaises(ios_sign.Refused):
            ios_sign.entitlements(dict(WANT_APP, **{"com.apple.developer.icloud-services": ["CloudKit"]}), TEAM, APP)


def store_prof(**over):
    """An App Store distribution profile: no devices, no debugger, production push, TestFlight's flag."""
    p = prof(**{"aps-environment": "production", **over})
    p.pop("ProvisionedDevices")
    p["Entitlements"] = dict(p["Entitlements"], **{"get-task-allow": False, "beta-reports-active": True})
    return p


class Store(unittest.TestCase):
    """A kit of `ios-kit --store` (TestFlight): App Store profiles only, the entitlements of a distribution build."""
    WANT = dict(WANT_APP, **{"aps-environment": "production"})

    def test_the_store_build_asks_for_production_pushes(self):
        import mobile
        self.assertEqual(mobile.ios_bundles([], store=True)["app"]["entitlements"]["aps-environment"], "production")
        self.assertEqual(mobile.ios_bundles([])["app"]["entitlements"]["aps-environment"], "development")
        self.assertEqual(mobile.IOS_BUNDLES["app"]["entitlements"]["aps-environment"], "development")

    def test_an_app_store_profile_fits_a_store_kit_only(self):
        self.assertEqual(ios_sign.check_profile(store_prof(), APP, self.WANT, None, NOW, store=True), TEAM)
        with self.assertRaises(ios_sign.Refused):   # a development profile for the store
            ios_sign.check_profile(prof(**{"aps-environment": "production"}), APP, self.WANT, None, NOW, store=True)
        with self.assertRaises(ios_sign.Refused):   # an ad hoc one: devices named
            ios_sign.check_profile(dict(store_prof(), ProvisionedDevices=[UDID]), APP, self.WANT, None, NOW, store=True)
        with self.assertRaises(ios_sign.Refused):   # an enterprise one: every device
            ios_sign.check_profile(dict(store_prof(), ProvisionsAllDevices=True), APP, self.WANT, None, NOW, store=True)
        with self.assertRaises(ios_sign.Refused):   # a distribution profile for a development kit
            ios_sign.check_profile(store_prof(**{"aps-environment": "development"}), APP, WANT_APP, None, NOW)

    def test_no_debugger_and_testflights_flag_where_the_profile_has_it(self):
        got = ios_sign.entitlements(self.WANT, TEAM, APP, True, store_prof()["Entitlements"])
        self.assertIs(got["get-task-allow"], False)
        self.assertIs(got["beta-reports-active"], True)
        self.assertNotIn("beta-reports-active", ios_sign.entitlements(self.WANT, TEAM, APP, True, {}))
        self.assertNotIn("beta-reports-active", ios_sign.entitlements(WANT_APP, TEAM, APP, False,
                                                                      store_prof()["Entitlements"]))


class Identity(unittest.TestCase):
    one = hashlib.sha1(b"cert-one").hexdigest().upper()
    two = hashlib.sha1(b"cert-two").hexdigest().upper()

    def test_the_one_certificate_both_profiles_carry(self):
        found = {self.one: "Apple Development: maps", self.two: "Apple Development: other"}
        self.assertEqual(ios_sign.choose_identity([prof(), prof()], None, found), self.one)

    def test_none_or_two_is_refused_and_a_given_one_must_be_carried(self):
        with self.assertRaises(ios_sign.Refused):
            ios_sign.choose_identity([prof(), prof()], None, {self.two: "x"})
        both = prof(DeveloperCertificates=[b"cert-one", b"cert-two"])
        with self.assertRaises(ios_sign.Refused):
            ios_sign.choose_identity([both, both], None, {self.one: "a", self.two: "b"})
        self.assertEqual(ios_sign.choose_identity([both, both], self.two.lower(), {self.one: "a", self.two: "b"}),
                         self.two)
        with self.assertRaises(ios_sign.Refused):
            ios_sign.choose_identity([prof(), prof()], self.two, {self.one: "a", self.two: "b"})


def macho(code, signature=None):
    """A thin arm64 Mach-O as a linker writes it: __TEXT (the header, the load commands, zeros, then its __text
    section where the linker put it), __LINKEDIT (symbols; signed — zeros to 16 bytes, then the signature). Unsigned
    (a build with signing off) — no LC_CODE_SIGNATURE: the load commands are 16 bytes shorter."""
    import struct
    symbols = b"\x01" * 60
    code_off = 512
    text_size = code_off + len(code)
    pad = b"\0" * (-len(symbols) % 16)
    linkedit = symbols + (pad + signature if signature is not None else b"")
    seg = lambda name, off, size, n: struct.pack(  # noqa: E731
        "<II16sQQQQIIII", 0x19, 72 + 80 * n, name, 0, size, off, size, 7, 5, n, 0)
    section = struct.pack("<16s16sQQIIIIIIII", b"__text", b"__TEXT", 0, len(code), code_off, 2, 0, 0, 0, 0, 0, 0)
    sig = struct.pack("<IIII", 0x1D, 16, text_size + len(symbols) + len(pad), len(signature)) if signature else b""
    cmds = seg(b"__TEXT", 0, text_size, 1) + section + seg(b"__LINKEDIT", text_size, len(linkedit), 0) + sig
    head = struct.pack("<IiiIIIII", 0xFEEDFACF, 0x0100000C, 0, 2, 3 if sig else 2, len(cmds), 0, 0)
    return (head + cmds).ljust(code_off, b"\0") + code + linkedit


class Programs(unittest.TestCase):
    """mobile.py ios-finish: a program signed again (by the linker, then the team) is the same program."""

    def digest(self, data):
        import tempfile
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "package"))
        import mobile
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(data)
        try:
            return mobile.code_sha(f.name)
        finally:
            os.remove(f.name)

    def test_another_signature_the_same_program_another_byte_another_one(self):
        unsigned = self.digest(macho(b"\xaa" * 100))
        linker = self.digest(macho(b"\xaa" * 100, b"S" * 40))
        team = self.digest(macho(b"\xaa" * 100, b"T" * 900))
        other = self.digest(macho(b"\xab" + b"\xaa" * 99))
        self.assertEqual(linker, team)
        self.assertEqual(unsigned, team, "the kit's build has no signature command at all")
        self.assertNotEqual(unsigned, other)
        self.assertNotEqual(team, self.digest(macho(b"\xaa" * 99 + b"\xab", b"T" * 900)))


class Codes(unittest.TestCase):
    def test_wrong_input_is_2(self):
        self.assertEqual(ios_sign.main(["/nonexistent-kit", "--profile-app", "a", "--profile-push", "b"]), 2)
        self.assertEqual(ios_sign.main([]), 2)


if __name__ == "__main__":
    unittest.main()
