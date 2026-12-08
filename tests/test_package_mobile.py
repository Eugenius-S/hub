"""The phone app's Android release checks (tools/package/mobile.py check): what the app's own manifest asks for passes
them, a permission no one listed does not. The Gradle build itself runs where the Android SDK is (the app's e2e)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "package"))
import mobile  # noqa: E402

MANIFEST = os.path.join(mobile.ANDROID, "app", "src", "main", "AndroidManifest.xml")


class ReleaseCheck(unittest.TestCase):
    def setUp(self):
        fd, self.bundle = tempfile.mkstemp(suffix=".aab")
        os.write(fd, b"x")
        os.close(fd)
        self.addCleanup(os.remove, self.bundle)

    def test_every_permission_the_apps_manifest_asks_for_is_listed(self):
        # a permission added to the app (the local network of the direct way at home) without the list made every
        # release build refuse itself
        with open(MANIFEST, encoding="utf-8") as f:
            mobile.check(self.bundle, f.read())

    def test_a_permission_beyond_the_list_is_refused(self):
        manifest = ('<manifest xmlns:android="http://schemas.android.com/apk/res/android">'
                    '<uses-permission android:name="android.permission.READ_CONTACTS"/><application/></manifest>')
        with self.assertRaises(mobile.Refused) as e:
            mobile.check(self.bundle, manifest)
        self.assertIn("READ_CONTACTS", str(e.exception))


if __name__ == "__main__":
    unittest.main()
