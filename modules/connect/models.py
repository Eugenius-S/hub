"""How a paired phone is named — one place for the page, Telegram, the notice and the CLI.

A paired iPhone tells the hub its machine id ("iPhone18,3"), which reads like a version number, and the name iOS gives
every iPhone ("iPhone"). `describe` turns the two into what a person reads: the phone's title and, when the title is the
owner's own name, the model under it. A model id not in the table (an Android "Pixel 8", a newer iPhone) is shown as it
came. The desktop app on a Mac pairs the same way and says the model "Mac" and the system "macOS …". Names: Apple's list of model identifiers (https://gist.github.com/adamawolf/3048717), as of the iPhone 17 generation."""
import re

NAMES = {
    "iPhone11,2": "iPhone XS", "iPhone11,4": "iPhone XS Max", "iPhone11,6": "iPhone XS Max", "iPhone11,8": "iPhone XR",
    "iPhone12,1": "iPhone 11", "iPhone12,3": "iPhone 11 Pro", "iPhone12,5": "iPhone 11 Pro Max",
    "iPhone12,8": "iPhone SE (2nd generation)",
    "iPhone13,1": "iPhone 12 mini", "iPhone13,2": "iPhone 12", "iPhone13,3": "iPhone 12 Pro", "iPhone13,4": "iPhone 12 Pro Max",
    "iPhone14,2": "iPhone 13 Pro", "iPhone14,3": "iPhone 13 Pro Max", "iPhone14,4": "iPhone 13 mini", "iPhone14,5": "iPhone 13",
    "iPhone14,6": "iPhone SE (3rd generation)", "iPhone14,7": "iPhone 14", "iPhone14,8": "iPhone 14 Plus",
    "iPhone15,2": "iPhone 14 Pro", "iPhone15,3": "iPhone 14 Pro Max", "iPhone15,4": "iPhone 15", "iPhone15,5": "iPhone 15 Plus",
    "iPhone16,1": "iPhone 15 Pro", "iPhone16,2": "iPhone 15 Pro Max",
    "iPhone17,1": "iPhone 16 Pro", "iPhone17,2": "iPhone 16 Pro Max", "iPhone17,3": "iPhone 16", "iPhone17,4": "iPhone 16 Plus",
    "iPhone17,5": "iPhone 16e",
    "iPhone18,1": "iPhone 17 Pro", "iPhone18,2": "iPhone 17 Pro Max", "iPhone18,3": "iPhone 17", "iPhone18,4": "iPhone Air",
    "iPhone18,5": "iPhone 17e",
}
GENERIC = re.compile(r"^(iphone|ipad|ipod)$", re.I)   # iOS names every device after its kind


def is_mac(d):
    """the desktop app on a Mac, by the system it named at its pairing (the phone app on a Mac says "iOS …": a phone)"""
    return str(d.get("os") or "").startswith("macOS")


def phones(devices):
    """whether a phone is among the paired devices: the direct path at home (modules/connect/direct.py) is a phone's only —
    a Mac goes through the server and opens no port on this computer"""
    return any(not is_mac(d) for d in devices.values())


def model_name(model):
    return NAMES.get(model) or model


def describe(d, dev=""):
    """-> {"title", "model_name"}: the title of the phone's row, and the model's name to show beside the rest (empty when the
    title already is the model). A name that is empty, a bare "iPhone"/"iPad"/"iPod", or the model itself (its id or its
    name) says nothing the model does not: the model's name is the title. A name of the owner's own stays the title."""
    model = d.get("model") or ""
    name = (d.get("name") or "").strip()
    shown = model_name(model)
    if not name or GENERIC.match(name) or name.lower() in (model.lower(), shown.lower()):
        return {"title": shown or name or dev[:8], "model_name": ""}   # no model at all: the name as it came
    return {"title": name, "model_name": shown}


def label(d, dev=""):
    """one line for a message: the title, the model if the title is a name of the owner's own, the system"""
    about = describe(d, dev)
    return " · ".join(x for x in (about["title"], about["model_name"], d.get("os")) if x)
