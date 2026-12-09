"""The development signature of the phone app for one iPhone (spec d3121706 §9, §16): the Mac whose account holds an
Apple Development certificate runs it on a kit of the unsigned app and gives back the signed one — nothing else of the
repository is needed there. `tools/package/mobile.py ios-kit` makes the kit and puts this file into it as sign.py;
`mobile.py ios-finish` checks what comes back.

  python3 sign.py <kit> --profile-app <app.mobileprovision> --profile-push <push.mobileprovision>
                  [--identity <SHA-1 of the certificate>] [--install <UDID>]

A kit made with `ios-kit --store` (kit.json "store": true) is the App Store's: the profiles are App Store distribution
profiles (no devices, no debugger; push of production), the certificate an Apple Distribution one, the entitlements
without get-task-allow and with TestFlight's beta-reports-active where the profile has it; besides the signed zip it
writes <kit>/signed/Hub.ipa (Payload/App.app) for App Store Connect, and --install is refused.

<kit> is the folder `ios-kit` made: kit.json, the unsigned app as a zip (ditto) and this file as sign.py. The two
profiles are iOS App Development profiles of one team: one for the app's bundle id, one for its push extension's (kit.json
names both), each with the phone's UDID and the certificate. On the first failure it stops and says why:
1. the zip is the one kit.json names (size and sha256), unpacked by ditto;
2. each profile read (`security cms -D`): its App ID is the team's prefix and that bundle id, development push
   (aps-environment development) where kit.json asks for it, the keychain group allowed, not expired, the same team in
   both, and with --install the UDID among its devices;
3. the certificate: --identity, else the one valid code signing identity of this account whose certificate both
   profiles carry (none or two — refused, naming them);
4. the team's keychain group written into both Info.plists (HubKeychainGroup: the kit has KIT_TEAM there), each
   profile in as embedded.mobileprovision, then the signature from the inside out — the frameworks, any other program
   (a loose dylib), the extension, the app last — with exactly the entitlements kit.json names for each, the team's
   prefix in;
5. codesign --verify --deep --strict, every program's Team ID (verify takes an ad hoc one for good, the phone does
   not), and the entitlements read back;
6. the signed app zipped again by ditto into <kit>/signed/Hub.signed.zip, and <kit>/signed/signed.json (its size and
   sha256, the team, the certificate's SHA-1, the profiles' names and UUIDs);
7. with --install: `xcrun devicectl device install app --device <UDID>` (the phone connected and unlocked, developer
   mode on).
Codes: 0 — signed and checked (and installed); 1 — refused (the reason is printed); 2 — wrong input. Nothing leaves
the Mac but the app to the phone."""
import argparse
import datetime
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile

PLACEHOLDER = "KIT_TEAM"
# the entitlements this signer ever gives, whatever a kit asks: the keychain shared by the app and its extension, the
# push of development, the debugger's door of a development build, the domains whose pairing QR opens the app
DOMAINS = "com.apple.developer.associated-domains"
ALLOWED = {"keychain-access-groups", "aps-environment", "get-task-allow", "application-identifier",
           "com.apple.developer.team-identifier", DOMAINS, "beta-reports-active"}
APPLINK = re.compile(r"applinks:[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")


class Refused(Exception):
    """A step failed: code 1, the reason printed."""


def run(cmd, timeout=600, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise Refused(f"{' '.join(cmd[:3])}…: {(r.stderr or r.stdout).strip()[-800:]}")
    return r


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def profile(path):
    """The profile's plist, decoded by the system (the CMS signature checked by `security`)."""
    r = run(["security", "cms", "-D", "-i", path])
    return plistlib.loads(r.stdout.encode())


def cert_sha1(der):
    return hashlib.sha1(der).hexdigest().upper()


def check_profile(p, bundle, want, udid, now=None, store=False):
    """The team of a profile that fits `bundle` and the entitlements `want` (kit.json's, KIT_TEAM in them); a store
    kit's — an App Store profile: no devices, no debugger."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    teams = p.get("TeamIdentifier") or []
    if len(teams) != 1 or not re.fullmatch(r"[A-Z0-9]{10}", teams[0]):
        raise Refused(f"profile {p.get('Name')}: no single team")
    team = teams[0]
    ent = p.get("Entitlements") or {}
    if ent.get("application-identifier") != f"{team}.{bundle}":
        raise Refused(f"profile {p.get('Name')}: its App ID is {ent.get('application-identifier')}, not {team}.{bundle}")
    if "aps-environment" in want and ent.get("aps-environment") != want["aps-environment"]:
        raise Refused(f"profile {p.get('Name')}: no push of {want['aps-environment']} (the App ID needs Push Notifications)")
    groups = ent.get("keychain-access-groups") or []
    for g in want.get("keychain-access-groups", []):
        g = g.replace(PLACEHOLDER, team)
        if not any(x == g or (x.endswith(".*") and g.startswith(x[:-1])) for x in groups):
            raise Refused(f"profile {p.get('Name')}: the keychain group {g} is not allowed")
    if want.get(DOMAINS):
        bad = [d for d in want[DOMAINS] if not isinstance(d, str) or not APPLINK.fullmatch(d)]
        if bad:
            raise Refused(f"the kit asks for associated domains of another form: {bad}")
        have = ent.get(DOMAINS) or []
        have = [have] if isinstance(have, str) else have
        if not ("*" in have or all(d in have for d in want[DOMAINS])):
            raise Refused(f"profile {p.get('Name')}: no Associated Domains {want[DOMAINS]} (turn the capability on for "
                          f"the App ID {team}.{bundle} and download its profile again)")
    exp = p.get("ExpirationDate")
    if exp is not None:
        exp = exp if exp.tzinfo else exp.replace(tzinfo=datetime.timezone.utc)
        if exp < now:
            raise Refused(f"profile {p.get('Name')}: expired {exp:%Y-%m-%d}")
    if udid and udid not in (p.get("ProvisionedDevices") or []):
        raise Refused(f"profile {p.get('Name')}: the phone {udid} is not among its devices")
    if store and (p.get("ProvisionedDevices") or p.get("ProvisionsAllDevices") or ent.get("get-task-allow")):
        raise Refused(f"profile {p.get('Name')}: not an App Store distribution profile (it names devices or allows "
                      f"a debugger)")
    if not store and ent.get("get-task-allow") is False:
        raise Refused(f"profile {p.get('Name')}: a distribution profile, and this kit is a development build")
    return team


def entitlements(want, team, bundle, store=False, profile_ent=None):
    """kit.json's entitlements of one bundle, the team in; a kit asking for anything else is refused. A store build:
    no debugger, and TestFlight's flag where the App Store profile carries it."""
    extra = set(want) - ALLOWED
    if extra:
        raise Refused(f"the kit asks for entitlements this signer never gives: {sorted(extra)}")
    out = json.loads(json.dumps(want).replace(PLACEHOLDER, team))
    out["application-identifier"] = f"{team}.{bundle}"
    out["com.apple.developer.team-identifier"] = team
    out["get-task-allow"] = not store
    if store and (profile_ent or {}).get("beta-reports-active") is True:
        out["beta-reports-active"] = True
    return out


def identities():
    """{SHA-1: name} of this account's valid code signing identities."""
    r = run(["security", "find-identity", "-v", "-p", "codesigning"])
    return {m.group(1): m.group(2) for m in re.finditer(r'\)\s+([0-9A-F]{40})\s+"([^"]+)"', r.stdout)}


def choose_identity(profiles, given, found):
    carried = set.intersection(*[{cert_sha1(c) for c in p.get("DeveloperCertificates") or []} for p in profiles])
    if given:
        given = given.upper()
        if given not in found:
            raise Refused(f"no valid identity {given} in this account's keychains")
        if given not in carried:
            raise Refused(f"the profiles do not carry the certificate {given}")
        return given
    fit = sorted(carried & set(found))
    if len(fit) != 1:
        names = [f"{s} {found[s]}" for s in fit] or ["none"]
        raise Refused("one identity is needed whose certificate both profiles carry, found: " + "; ".join(names)
                      + " (--identity <SHA-1> picks one)")
    return fit[0]


def set_group(info_plist, team):
    with open(info_plist, "rb") as f:
        info = plistlib.load(f)
    g = info.get("HubKeychainGroup", "")
    if not g.startswith(PLACEHOLDER + "."):
        raise Refused(f"{info_plist}: HubKeychainGroup is {g!r}, not the kit's {PLACEHOLDER}.…")
    info["HubKeychainGroup"] = team + g[len(PLACEHOLDER):]
    with open(info_plist, "wb") as f:
        plistlib.dump(info, f, fmt=plistlib.FMT_BINARY)


def sign(path, identity, ent=None, work=None):
    cmd = ["codesign", "--force", "--sign", identity, "--timestamp=none", "--generate-entitlement-der"]
    if ent is not None:
        e = os.path.join(work, os.path.basename(path) + ".entitlements")
        with open(e, "wb") as f:
            plistlib.dump(ent, f)
        cmd += ["--entitlements", e]
    run(cmd + [path])


MAGIC = {b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce", b"\xca\xfe\xba\xbe"}


def machos(root):
    """Every Mach-O file under root (relative paths), the deepest first."""
    found = []
    for d, _, files in os.walk(root):
        for n in files:
            p = os.path.join(d, n)
            if not os.path.islink(p):
                with open(p, "rb") as f:
                    if f.read(4) in MAGIC:
                        found.append(os.path.relpath(p, root))
    return sorted(found, key=lambda r: (-r.count(os.sep), r))


def team_of(path):
    r = run(["codesign", "-dv", path], check=False)
    m = re.search(r"^TeamIdentifier=(\S+)$", r.stderr, re.M)
    return m.group(1) if m else None


def read_entitlements(path):
    r = run(["codesign", "-d", "--entitlements", "-", "--xml", path])
    return plistlib.loads(r.stdout.encode()) if r.stdout.strip() else {}


def main(argv=None):
    ap = argparse.ArgumentParser(description="the phone app's signature: development for one iPhone, or the App "
                                             "Store's (a --store kit) into an .ipa for TestFlight")
    ap.add_argument("kit")
    ap.add_argument("--profile-app", required=True)
    ap.add_argument("--profile-push", required=True)
    ap.add_argument("--identity")
    ap.add_argument("--install", metavar="UDID")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    try:
        kit = json.load(open(os.path.join(a.kit, "kit.json")))
        zip_path = os.path.join(a.kit, kit["app"]["zip"])
        if os.path.getsize(zip_path) != kit["app"]["size"] or sha256(zip_path) != kit["app"]["sha256"]:
            raise Refused(f"{zip_path} is not the zip kit.json names")
        bundles = kit["bundles"]   # {"app": {id, entitlements}, "push": {id, path, entitlements}}
        store = bool(kit.get("store"))
        if store and a.install:
            raise Refused("a store kit goes to App Store Connect, not onto a phone (--install is for development)")
        pa, pp = profile(a.profile_app), profile(a.profile_push)
        team = check_profile(pa, bundles["app"]["id"], bundles["app"]["entitlements"], a.install, store=store)
        if check_profile(pp, bundles["push"]["id"], bundles["push"]["entitlements"], a.install, store=store) != team:
            raise Refused("the two profiles are of different teams")
        identity = choose_identity([pa, pp], a.identity, identities())

        work = tempfile.mkdtemp(prefix="hub-ios-sign-")
        run(["ditto", "-x", "-k", zip_path, work])
        app = os.path.join(work, kit["app"]["name"])
        ext = os.path.join(app, bundles["push"]["path"])
        if not os.path.isdir(app) or not os.path.isdir(ext):
            raise Refused("the zip holds no app with its push extension")
        for bundle, prof in ((app, a.profile_app), (ext, a.profile_push)):
            set_group(os.path.join(bundle, "Info.plist"), team)
            shutil.copyfile(prof, os.path.join(bundle, "embedded.mobileprovision"))
        # inside out: the frameworks as bundles, then any other program that is not a bundle's own (a loose dylib —
        # left with the linker's signature, the phone refuses it in a team's app and the app dies at its start), then
        # the extension, the app last
        frameworks = os.path.join(app, "Frameworks")
        names = sorted(os.listdir(frameworks)) if os.path.isdir(frameworks) else []
        for name in names:
            sign(os.path.join(frameworks, name), identity)
        own = {"App", os.path.join(bundles["push"]["path"], os.path.splitext(os.path.basename(ext))[0])}
        for rel in machos(app):
            if rel in own or rel.startswith("Frameworks" + os.sep):
                continue
            sign(os.path.join(app, rel), identity)
        ent_push = entitlements(bundles["push"]["entitlements"], team, bundles["push"]["id"], store,
                                pp.get("Entitlements"))
        ent_app = entitlements(bundles["app"]["entitlements"], team, bundles["app"]["id"], store, pa.get("Entitlements"))
        sign(ext, identity, ent_push, work)
        sign(app, identity, ent_app, work)
        run(["codesign", "--verify", "--deep", "--strict", app])
        others = [rel for rel in machos(app) if team_of(os.path.join(app, rel)) != team]
        if others:   # (--verify takes an ad hoc signature for a good one: the team is checked program by program)
            raise Refused(f"not signed by the team {team}: {others}")
        for path, want in ((app, ent_app), (ext, ent_push)):
            got = read_entitlements(path)
            if got != want:
                raise Refused(f"{os.path.basename(path)}: the entitlements read back differ: {got}")

        out = os.path.join(a.kit, "signed")
        os.makedirs(out, exist_ok=True)
        signed = os.path.join(out, "Hub.signed.zip")
        run(["ditto", "-c", "-k", "--keepParent", app, signed])
        sheet = {"zip": os.path.basename(signed), "size": os.path.getsize(signed), "sha256": sha256(signed),
                 "team": team, "identity": identity, "store": store,
                 "profiles": {k: {"name": p.get("Name"), "uuid": p.get("UUID")} for k, p in (("app", pa), ("push", pp))}}
        if store:   # the App Store's package: Payload/App.app zipped, the same signed app
            payload = os.path.join(work, "Payload")
            os.makedirs(payload)
            run(["ditto", app, os.path.join(payload, kit["app"]["name"])])
            ipa = os.path.join(out, "Hub.ipa")
            if os.path.exists(ipa):
                os.remove(ipa)
            run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", payload, ipa])
            sheet["ipa"] = {"name": "Hub.ipa", "size": os.path.getsize(ipa), "sha256": sha256(ipa)}
        json.dump(sheet, open(os.path.join(out, "signed.json"), "w"), indent=1)
        print(f"signed: {signed} (team {team}, certificate {identity})")
        if store:
            print(f"for TestFlight: {ipa} — upload it with Transporter or "
                  f"`xcrun altool --upload-app -t ios -f <ipa> --apiKey <id> --apiIssuer <issuer>`")
        if a.install:
            run(["xcrun", "devicectl", "device", "install", "app", "--device", a.install, app], timeout=900)
            print(f"installed on {a.install}")
        shutil.rmtree(work, ignore_errors=True)
        return 0
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    except (OSError, KeyError, ValueError) as e:
        print(f"wrong input: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
