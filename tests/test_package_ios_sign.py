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


class Entitlements(unittest.TestCase):
    def test_the_kits_entitlements_with_the_team_in(self):
        self.assertEqual(ios_sign.entitlements(WANT_APP, TEAM, APP), {
            "aps-environment": "development", "keychain-access-groups": [f"{TEAM}.com.icons8.hub.mobile.shared"],
            "application-identifier": f"{TEAM}.{APP}", "com.apple.developer.team-identifier": TEAM,
            "get-task-allow": True})

    def test_a_kit_asking_for_more_is_refused(self):
        with self.assertRaises(ios_sign.Refused):
            ios_sign.entitlements(dict(WANT_APP, **{"com.apple.developer.icloud-services": ["CloudKit"]}), TEAM, APP)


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


def macho(code, signature, linkedit_size):
    """A thin arm64 Mach-O: __TEXT (header + code), __LINKEDIT (symbols, then the signature at its end)."""
    import struct
    symbols = b"\x01" * 64
    cmds_size = 72 + 72 + 16
    text_size = 32 + cmds_size + len(code)
    sig_off = text_size + len(symbols)
    seg = lambda name, off, size: struct.pack("<II16sQQQQIIII", 0x19, 72, name, 0, size, off, size, 7, 5, 0, 0)  # noqa: E731
    head = struct.pack("<IiiIIIII", 0xFEEDFACF, 0x0100000C, 0, 2, 3, cmds_size, 0, 0)
    cmds = seg(b"__TEXT", 0, text_size) + seg(b"__LINKEDIT", text_size, linkedit_size) + \
        struct.pack("<IIII", 0x1D, 16, sig_off, len(signature))
    return head + cmds + code + symbols + signature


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
        linker = self.digest(macho(b"\xaa" * 100, b"S" * 40, 104))
        team = self.digest(macho(b"\xaa" * 100, b"T" * 900, 964))
        other = self.digest(macho(b"\xab" + b"\xaa" * 99, b"S" * 40, 104))
        self.assertEqual(linker, team)
        self.assertNotEqual(linker, other)


class Codes(unittest.TestCase):
    def test_wrong_input_is_2(self):
        self.assertEqual(ios_sign.main(["/nonexistent-kit", "--profile-app", "a", "--profile-push", "b"]), 2)
        self.assertEqual(ios_sign.main([]), 2)


if __name__ == "__main__":
    unittest.main()
