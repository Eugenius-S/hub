#!/usr/bin/env python3
"""The phone app's builds (mobile/, spec d3121706 §9): one script, steps in order, the first failure stops it, and a
build sheet with the versions and sha256 of what it made.

    tools/package/mobile.py android [--release] [--out DIR]   the APK of a test build, or the release AAB signed with
                                                              the upload key (through the hub's secrets)
    tools/package/mobile.py android-key                       make the upload key once and put it into the hub's
                                                              secrets (mobile-upload-keystore, mobile-upload-pass)
    tools/package/mobile.py check <aab|apk>                   the release checks alone

Tools: Node 24 (`npm`), JDK 21 and the Android SDK — HUB_MOBILE_NODE, JAVA_HOME, ANDROID_HOME, or ~/.cache/hub-mobile.
A release build comes only from a clean tree; nothing of a test build (the debug door for pushes, WebView debugging)
may be in it, and only the permissions listed here — anything else is a refusal, not a warning. The upload key never
shows: `hub secret exec` gives it to this script's own `sign` step in its environment, the keystore lives in a 0600
file only while jarsigner runs. Google keeps the app's signing key (Play App Signing); a lost upload key is reset
through Play's support."""
import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MOBILE = os.path.join(ROOT, "mobile")
ANDROID = os.path.join(MOBILE, "android")
TOOLS = os.path.join(os.path.expanduser("~"), ".cache", "hub-mobile")
KEYSTORE_SECRET = "mobile-upload-keystore"
PASS_SECRET = "mobile-upload-pass"
ALIAS = "upload"
# what the release may ask of the phone: the network, the voice, the camera (its QR scanner and photos), notifications;
# the rest come from the libraries and are checked by name too
PERMISSIONS = {
    "android.permission.INTERNET", "android.permission.RECORD_AUDIO", "android.permission.MODIFY_AUDIO_SETTINGS",
    "android.permission.CAMERA", "android.permission.POST_NOTIFICATIONS", "android.permission.ACCESS_NETWORK_STATE",
    "android.permission.WAKE_LOCK", "com.google.android.c2dm.permission.RECEIVE",
    "com.icons8.hub.mobile.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION",
}
SIZE_BUDGET = 40 * 1024 * 1024   # bytes of the AAB; more is a question to ask before a store sees it


class Refused(Exception):
    pass


def tools_env():
    env = dict(os.environ)
    node = os.environ.get("HUB_MOBILE_NODE") or os.path.join(TOOLS, "node", "bin")
    env.setdefault("JAVA_HOME", os.path.join(TOOLS, "jdk"))
    env.setdefault("ANDROID_HOME", os.path.join(TOOLS, "android-sdk"))
    env["PATH"] = os.pathsep.join([node, os.path.join(env["JAVA_HOME"], "bin"), env["PATH"]])
    return env


def run(cmd, cwd, env, quiet=False):
    print(f"$ {' '.join(cmd)}", flush=True)
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=quiet, text=True)
    if r.returncode != 0:
        raise Refused(f"{cmd[0]} failed ({r.returncode})" + (f": {(r.stdout + r.stderr)[-2000:]}" if quiet else ""))
    return r.stdout if quiet else ""


def out(cmd, cwd=ROOT, env=None):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def versions(env):
    def v(cmd):
        try:
            return out(cmd, env=env).splitlines()[0]
        except (OSError, subprocess.CalledProcessError, IndexError):
            return None
    pkg = json.load(open(os.path.join(MOBILE, "package.json")))
    lock = json.load(open(os.path.join(MOBILE, "package-lock.json")))
    cap = lock.get("packages", {}).get("node_modules/@capacitor/android", {}).get("version")
    return {"app": pkg["version"], "capacitor": cap, "node": v(["node", "--version"]), "javac": v(["javac", "-version"]),
            "compile_sdk": re.search(r"compileSdkVersion = (\d+)",
                                     open(os.path.join(ANDROID, "variables.gradle")).read()).group(1)}


def clean_tree():
    return out(["git", "status", "--porcelain", "--untracked-files=no"]) == ""


def version_code():
    """Grows with every build of the history: the commits up to this one."""
    return int(out(["git", "rev-list", "--count", "HEAD"]))


def android(args):
    env = tools_env()
    if args.release and not clean_tree():
        raise Refused("a release build only from a clean tree (git status shows changes)")
    run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], MOBILE, env)
    run(["npm", "run", "-s", "texts"], MOBILE, env)
    run(["npx", "cap", "sync", "android"], MOBILE, env)
    with open(os.path.join(ANDROID, "local.properties"), "w") as f:
        f.write(f"sdk.dir={env['ANDROID_HOME']}\n")
    pkg = json.load(open(os.path.join(MOBILE, "package.json")))
    props = [f"-PhubVersionName={pkg['version']}", f"-PhubVersionCode={version_code()}"]
    task = "bundleRelease" if args.release else "assembleDebug"
    run(["./gradlew", "--no-daemon", "-q", task, "testDebugUnitTest", *props], ANDROID, env)
    os.makedirs(args.out, exist_ok=True)
    if args.release:
        built = os.path.join(ANDROID, "app", "build", "outputs", "bundle", "release", "app-release.aab")
        target = os.path.join(args.out, f"hub-{pkg['version']}-{version_code()}.aab")
        shutil.copyfile(built, target)
        sign_via_secrets(target)
        check(target)
    else:
        built = os.path.join(ANDROID, "app", "build", "outputs", "apk", "debug", "app-debug.apk")
        target = os.path.join(args.out, f"hub-{pkg['version']}-{version_code()}-test.apk")
        shutil.copyfile(built, target)
    sheet = {"made": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "core": out(["git", "rev-parse", "HEAD"]),
             "clean": clean_tree(), "kind": "release" if args.release else "test", "version_code": version_code(),
             "versions": versions(env), "file": os.path.basename(target), "bytes": os.path.getsize(target),
             "sha256": sha256(target)}
    with open(target + ".json", "w") as f:
        json.dump(sheet, f, indent=1)
        f.write("\n")
    print(json.dumps(sheet, indent=1))


def sign_via_secrets(aab):
    """The upload key through the hub's secrets: this script's own `sign` step gets them in its environment."""
    r = subprocess.run(["hub", "secret", "exec", "--env", f"HUB_UPLOAD_KEYSTORE={KEYSTORE_SECRET}",
                        "--env", f"HUB_UPLOAD_PASS={PASS_SECRET}", "--", sys.executable, os.path.abspath(__file__),
                        "sign", aab], env=tools_env())
    if r.returncode != 0:
        raise Refused(f"signing failed ({r.returncode}): is the upload key in the hub's secrets? "
                      f"(tools/package/mobile.py android-key makes it once)")


def sign(aab):
    keystore = os.environ.get("HUB_UPLOAD_KEYSTORE")
    if not keystore or not os.environ.get("HUB_UPLOAD_PASS"):
        raise Refused("no upload key in the environment: run through `hub secret exec` (mobile.py android --release)")
    env = tools_env()
    with tempfile.TemporaryDirectory() as d:
        ks = os.path.join(d, "upload.p12")
        fd = os.open(ks, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(base64.b64decode(keystore))
        run(["jarsigner", "-keystore", ks, "-storetype", "PKCS12", "-storepass:env", "HUB_UPLOAD_PASS",
             "-sigalg", "SHA256withRSA", "-digestalg", "SHA-256", aab, ALIAS], ROOT, env, quiet=True)
    # the upload certificate is self-signed by design (Play pins it, no CA): -strict would refuse that, so the check is
    # that every entry is signed and verifies
    said = run(["jarsigner", "-verify", aab], ROOT, env, quiet=True)
    if "jar verified." not in said or "unsigned" in said:
        raise Refused("the signature does not verify")


def android_key():
    """The upload key, made once on this machine: RSA 2048 (Play's floor; a secret of the hub is one line of at most 4096
    characters, and a 4096-bit keystore in base64 does not fit), 30 years; straight into the hub's secrets."""
    env = tools_env()
    password = secrets.token_urlsafe(32)
    with tempfile.TemporaryDirectory() as d:
        ks = os.path.join(d, "upload.p12")
        run(["keytool", "-genkeypair", "-alias", ALIAS, "-keyalg", "RSA", "-keysize", "2048", "-validity", "10950",
             "-storetype", "PKCS12", "-keystore", ks, "-storepass:env", "PW", "-dname", "CN=Hub upload key"],
            ROOT, {**env, "PW": password}, quiet=True)
        cert = os.path.join(ROOT, "dist", "mobile", "upload-cert.pem")
        os.makedirs(os.path.dirname(cert), exist_ok=True)
        run(["keytool", "-exportcert", "-rfc", "-alias", ALIAS, "-keystore", ks, "-storepass:env", "PW", "-file", cert],
            ROOT, {**env, "PW": password}, quiet=True)
        blob = base64.b64encode(open(ks, "rb").read()).decode()
        for name, value, note in ((KEYSTORE_SECRET, blob, "the phone app's Play upload key (PKCS12, base64)"),
                                  (PASS_SECRET, password, "the password of mobile-upload-keystore")):
            r = subprocess.run(["hub", "secret", "add", name, "--from-file", "-", "--commands", "--note", note],
                               input=value, text=True, capture_output=True)
            if r.returncode != 0:
                raise Refused(f"hub secret add {name}: {r.stdout}{r.stderr}")
    print(f"the upload key is in the hub's secrets ({KEYSTORE_SECRET}, {PASS_SECRET}); its certificate for Play: {cert}")


def manifest_of(path, env):
    """The merged manifest of a release, as aapt2 reads it from the package."""
    tools = os.path.join(env["ANDROID_HOME"], "build-tools")
    aapt2 = os.path.join(tools, sorted(os.listdir(tools))[-1], "aapt2")
    if path.endswith(".aab"):
        with zipfile.ZipFile(path) as z:
            # bundletool is not needed: the base module's manifest is proto XML; its strings are plain in it
            return z.read("base/manifest/AndroidManifest.xml").decode("latin-1")
    return out([aapt2, "dump", "xmltree", "--file", "AndroidManifest.xml", path], env=env)


def check(path):
    """The release checks: no test door, no WebView debugging, only the listed permissions, within the size budget."""
    env = tools_env()
    text = manifest_of(path, env)
    found = set(re.findall(r"(?:android|com)\.[A-Za-z0-9_.]*permission\.[A-Z0-9_]+", text))
    extra = sorted(p for p in found if p not in PERMISSIONS and "uses-permission" not in p)
    problems = []
    if "PushTestReceiver" in text or "TEST_PUSH" in text:
        problems.append("the debug door for test pushes is in the release")
    if re.search(r"debuggable[^\n]{0,40}(true|0xffffffff)", text):
        problems.append("the release is debuggable")
    if extra:
        problems.append("permissions beyond the list: " + ", ".join(extra))
    size = os.path.getsize(path)
    if size > SIZE_BUDGET:
        problems.append(f"{size} bytes, over the budget of {SIZE_BUDGET}")
    if problems:
        raise Refused("; ".join(problems))
    print(f"release checks: OK ({size} bytes, {len(found)} permissions)")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("android")
    a.add_argument("--release", action="store_true")
    a.add_argument("--out", default=os.path.join(ROOT, "dist", "mobile"))
    sub.add_parser("android-key")
    s = sub.add_parser("sign")
    s.add_argument("path")
    c = sub.add_parser("check")
    c.add_argument("path")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "android":
            android(args)
        elif args.cmd == "android-key":
            android_key()
        elif args.cmd == "sign":
            sign(args.path)
        else:
            check(args.path)
    except Refused as e:
        print(f"mobile.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
