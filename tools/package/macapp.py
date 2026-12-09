"""The Mac shell (installer spec S5): "Agents Hub.app" from a mac-arm64 platform folder of build.py.

  python3 tools/package/macapp.py <platform folder> --out <dir>

On a Mac only (the Mac bridge): clang, codesign, sips, iconutil. Result in <out>:

  Agents Hub.app/                     Contents/MacOS/Agents Hub — deploy/mac/launcher.c, arm64
                                      Contents/Resources/hub — the platform folder + appshell.py (frozen) + bin/git
                                      Contents/Resources/logo.icns, Contents/Info.plist (version of the tag, macOS 13+)

No signing certificate (owner 2026-11-01: the app is unsigned): every Mach-O without a Developer ID gets an ad-hoc
signature, then the app itself (S0-6: `codesign --verify --deep --strict` then holds; node, gh and Git Credential Manager
keep their Developer ID). Python's own modules get bytecode in unchecked-hash mode before signing: a missing .pyc would be
written into the app at the first run and break its seal. Links leaving the app stop the build (codesign --strict
refuses them). Not a zip: the system `unzip` breaks the signature (S0-6). The stdlib only."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
MAC = os.path.join(REPO, "deploy", "mac")
sys.path.insert(0, HERE)
from build import Refused, run, tree  # noqa: E402 — the factory's own: one way to run a step and to count a folder

NAME = "Agents Hub"
MIN_MACOS = "13.0"   # Claude Code's own minimum (spec §13 scenario 1); the launcher is built for it too
# dugite's git is built with prefix "/": without these it looks for its helpers (https!) and templates in /libexec
GIT = """#!/bin/sh
# git of the app (tools/package/macapp.py): dugite's git finds its helpers and templates only through these
G=$(cd "$(dirname "$0")/../runtime/git" && pwd)
GIT_EXEC_PATH="$G/libexec/git-core" GIT_TEMPLATE_DIR="$G/share/git-core/templates" exec "$G/bin/git" "$@"
"""
MAGIC = {b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce", b"\xca\xfe\xba\xbf"}


def macho(path):
    """A Mach-O file (thin or fat); a Java class shares the fat magic — its next word is a version, not a count."""
    try:
        with open(path, "rb") as f:
            head = f.read(8)
    except OSError:
        return False
    if head[:4] in MAGIC:
        return True
    return head[:4] == b"\xca\xfe\xba\xbe" and 0 < int.from_bytes(head[4:8], "big") < 30


def machos(root):
    return sorted(os.path.join(d, n) for d, _, names in os.walk(root) for n in names
                  if not os.path.islink(os.path.join(d, n)) and macho(os.path.join(d, n)))


def outside(root):
    """Links that leave root or are absolute — codesign --strict does not take them."""
    real = os.path.realpath(root)
    bad = []
    for d, dirs, names in os.walk(root):
        for n in dirs + names:
            p = os.path.join(d, n)
            if os.path.islink(p):
                target = os.readlink(p)
                if os.path.isabs(target) or os.path.commonpath([real, os.path.realpath(p)]) != real:
                    bad.append(os.path.relpath(p, root))
    return bad


def developer_id(path):
    """Signed by a Developer ID (node, gh, Git Credential Manager): their signature stays."""
    r = subprocess.run(["codesign", "-dv", "--verbose=2", path], capture_output=True, text=True)
    return r.returncode == 0 and "Authority=Developer ID Application" in r.stderr


def version_of(top):
    with open(os.path.join(top, "PACKAGED")) as f:
        mark = json.load(f)
    if mark.get("format") != "app" or not mark.get("version") or mark.get("platform") != "mac-arm64":
        raise Refused(f"{top}: not the mac-arm64 app folder of build.py (PACKAGED {mark})")
    return mark["version"]


def app(top, out):
    """Agents Hub.app in out from the platform folder top. -> (path, what was signed)."""
    version = version_of(top)
    for need in ("code-seed", "launch.py", "appcode.py", "paths.json", "runtime/python/bin/python3"):
        if not os.path.exists(os.path.join(top, need)):
            raise Refused(f"{top}: no {need}")
    path = os.path.join(out, NAME + ".app")
    shutil.rmtree(path, ignore_errors=True)
    contents = os.path.join(path, "Contents")
    hub = os.path.join(contents, "Resources", "hub")
    os.makedirs(os.path.join(contents, "MacOS"))
    shutil.copytree(top, hub, symlinks=True)
    shutil.copy2(os.path.join(MAC, "appshell.py"), os.path.join(hub, "appshell.py"))
    os.makedirs(os.path.join(hub, "bin"))
    with open(os.path.join(hub, "bin", "git"), "w") as f:
        f.write(GIT)
    os.chmod(os.path.join(hub, "bin", "git"), 0o755)
    bad = outside(path)
    if bad:
        raise Refused(f"links leading outside (codesign --strict does not take them): {', '.join(bad[:5])}")
    python = os.path.join(hub, "runtime", "python", "bin", "python3")
    lib = run([python, "-I", "-c", "import sysconfig; print(sysconfig.get_path('stdlib'))"]).strip()
    # Python writes a missing or stale .pyc next to the module: into the app, breaking its seal — unchecked-hash
    # bytecode is never rewritten, whatever the files' times after a copy
    for where in (lib, *(os.path.join(hub, n) for n in ("launch.py", "appcode.py", "shellswap.py")
                         if os.path.exists(os.path.join(hub, n)))):   # appshell.py is the script: never read from bytecode
        # Python's own tests are never imported, and some are broken on purpose (compileall would fail on them)
        run([python, "-I", "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash", "-x",
             "^" + re.escape(lib.rstrip("/")) + "/(test|idlelib/idle_test)/", where], timeout=1800)
    run(["clang", "-Os", "-arch", "arm64", f"-mmacosx-version-min={MIN_MACOS}", "-o",
         os.path.join(contents, "MacOS", NAME), os.path.join(MAC, "launcher.c")])
    mac_app = _deploy_app()
    mac_app.make_icon(os.path.join(REPO, "modules", "web", "favicon.svg"),
                      os.path.join(contents, "Resources", mac_app.ICON + ".icns"))
    import plistlib
    with open(os.path.join(contents, "Info.plist"), "wb") as f:
        plistlib.dump(mac_app.info_plist(version, MIN_MACOS, mac_app.APP_ID), f)
    signed, kept = [], []
    for f in machos(hub):
        if developer_id(f):
            kept.append(os.path.relpath(f, hub))
            continue
        run(["codesign", "--force", "--sign", "-", f])
        signed.append(os.path.relpath(f, hub))
    run(["codesign", "--force", "--sign", "-", path])
    run(["codesign", "--verify", "--deep", "--strict", path])
    return path, {"ad-hoc": signed, "developer-id": kept}


def _deploy_app():
    import importlib.util
    spec = importlib.util.spec_from_file_location("mac_deploy_app", os.path.join(MAC, "app.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build(top, out):
    if sys.platform != "darwin":
        raise Refused("the Mac app is built only on a Mac (the Mac bridge): codesign, clang")
    os.makedirs(out, exist_ok=True)
    path, signed = app(os.path.abspath(top), out)
    disk, files = tree(path)
    return {"app": {"disk": disk, "files": files}, "signed": signed}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="macapp.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("top")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        sheet = build(a.top, a.out)
    except Refused as e:
        sys.exit(f"macapp.py: {e}")
    print(f"app: {sheet['app']['disk'] / 1e6:.1f} MB, {sheet['app']['files']} files; signed ad-hoc "
          f"{len(sheet['signed']['ad-hoc'])}, Developer ID kept on {len(sheet['signed']['developer-id'])}")


if __name__ == "__main__":
    main()
