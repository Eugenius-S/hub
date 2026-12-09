#!/usr/bin/env python3
"""The app's shell as it is on an Apple Silicon Mac (an iPhone app there: no camera), in headless Chrome at the sizes of
a Mac's window — the screens a person sees before a hub is paired, and the three ways the hub's code gets in (a picture
dropped, a picture pasted, the Paste button), each ending in the same words the scanner's string gets.

    python3 mobile/e2e/mac_shell.py [--shots DIR]     # from the core's root; PASS/FAIL per step, exit 0 when all pass

HubPair is a stub of the plugin (what the app's own `environment`, `decode` and `paste` return is the stub's to say: the
reading of the picture itself is HubKit's QRImageTests); the page is the shell's real files. Nothing of the machine
changes: its own Chrome profile and ports, gone with the run."""
import functools
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
MOBILE = os.path.dirname(HERE)
CORE = os.path.dirname(MOBILE)
CDP = os.path.join(CORE, "tests", "e2e", "cdp.mjs")
LINK = ("https://connect.example.test/pair#v=1&s=s1.example.test&r=abcdefghijklmnopqrstuvwxyz&k=" + "A" * 43
        + "&t=" + "b" * 22 + "&n=Maps%20hub")
LEGACY = ("icons8-hub://pair?v=1&s=s1.example.test&r=abcdefghijklmnopqrstuvwxyz&k=" + "A" * 43 + "&t=" + "b" * 22)
STUB = ("window.Capacitor={Plugins:{HubPair:{environment:async()=>({mac:true}),forget:async()=>{},openSettings:async()=>{},"
        "decode:async(o)=>{window.__decoded=(o.image||'').length;return{codes:window.__codes||[]}},"
        "paste:async()=>{window.__pasted=(window.__pasted||0)+1;return{codes:window.__codes||[]}}}}};")
SIZES = [(1000, 800), (1440, 900), (600, 800)]   # a default window, a big one, a narrow one
HUBS = [{"id": "abcdefghijklmnopqrstuvwxyz", "name": "Maps hub", "channel": {"s": "s1.example.test", "k": "A" * 43}},
        {"id": "bcdefghijklmnopqrstuvwxyz2", "name": "Docs hub", "channel": {"s": "s1.example.test", "k": "A" * 43}}]


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Stand:
    def __init__(self, shots):
        self.shots, self.failed, self.procs = shots, 0, []
        self.tmp = tempfile.mkdtemp(prefix="hub-mac-shell-")
        self.port, self.cdp = free_port(), free_port()

    def up(self):
        subprocess.run(["node", os.path.join(MOBILE, "tools", "i18n.mjs")], check=True, capture_output=True)
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass

        handler = functools.partial(Quiet, directory=os.path.join(MOBILE, "shell"))
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        chrome = os.environ.get("HUB_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
        if not chrome:
            sys.exit("no Chrome (HUB_TEST_CHROME)")
        self.procs.append(subprocess.Popen(
            [chrome, "--headless=new", "--no-sandbox", "--disable-gpu", f"--remote-debugging-port={self.cdp}",
             f"--user-data-dir={os.path.join(self.tmp, 'profile')}", "--window-size=1000,800", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.cdp}/json/version", timeout=1)
                return
            except OSError:
                time.sleep(0.2)
        sys.exit("Chrome did not open its port")

    def down(self):
        self.httpd.shutdown()
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            p.wait(timeout=10)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def steps(self, steps):
        r = subprocess.run(["node", CDP, str(self.cdp), json.dumps(steps)], capture_output=True, text=True, timeout=120)
        if r.returncode:
            raise RuntimeError(r.stdout[-600:] + r.stderr[-300:])
        return json.loads(r.stdout)

    def open(self, hubs=(), size=(1000, 800), scheme="light", codes=None):
        url = f"http://127.0.0.1:{self.port}/index.html"
        out = self.steps([{"go": "about:blank"}, {"local": {"hubs.v1": json.dumps(list(hubs))}},
                          {"size": list(size), "scheme": scheme}, {"go": url, "init": STUB}, {"sleep": 600},
                          *([{"eval": "window.__codes=%s;1" % json.dumps(codes)}] if codes is not None else [])])
        return out

    def text(self):
        return self.steps([{"eval": "document.getElementById('app').innerText"}])[0]["eval"]

    def check(self, name, ok, detail=""):
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" — {detail}"), flush=True)
        self.failed += 0 if ok else 1

    def shot(self, name):
        if self.shots:
            self.steps([{"shot": os.path.join(self.shots, name + ".png")}])


def main():
    shots = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else ""
    if shots:
        os.makedirs(shots, exist_ok=True)
    s = Stand(shots)
    s.up()
    try:
        import pathlib
        icon = str(pathlib.Path(MOBILE, "shell", "icon.png"))   # any picture: the stub says what is in it
        for size in SIZES:
            for scheme in ("light", "dark"):
                for hubs, what in (([], "welcome"), (HUBS, "list")):
                    s.open(hubs, size, scheme)
                    t = s.text()
                    s.check(f"{what} {size[0]}x{size[1]} {scheme}: the zone, no scan button",
                            "Paste or drop" in t and "Scan the hub's code" not in t, t[:120])
                    over = s.steps([{"eval": "document.documentElement.scrollWidth > document.documentElement.clientWidth"}])
                    s.check(f"{what} {size[0]}x{size[1]} {scheme}: nothing sideways", over[0]["eval"] is False)
                    s.shot(f"{what}-{scheme}-{size[0]}x{size[1]}")
        s.open()
        s.check("welcome: step 3 is for a Mac", "⌘V" in s.text() and "phone's camera" not in s.text())
        for name, codes, want in (
            ("a hub's code dropped", [LINK], "Pair this phone with the hub “Maps hub”?"),
            ("another code dropped", ["https://example.test/menu"], "This is not a hub's pairing code"),
            ("a picture without a code dropped", [], "No QR code found"),
            # the old scheme pairs only off the camera's live view, not off a picture from anywhere
            ("an old-scheme code dropped", [LEGACY], "This is not a hub's pairing code"),
        ):
            s.open(codes=codes)
            s.steps([{"dropfiles": [icon], "on": "#drop"}, {"sleep": 600}])
            t = s.text()
            s.check(name, want in t, t[:160])
            s.check(name + ": the picture reached the app", s.steps([{"eval": "window.__decoded > 0"}])[0]["eval"] is True)
            s.shot("drop-" + name.replace(" ", "-"))
        paste = ("(()=>{const d=new DataTransfer();d.items.add(new File([new Uint8Array([137,80,78,71])],'s.png',"
                 "{type:'image/png'}));const e=new ClipboardEvent('paste',{clipboardData:d,bubbles:true,cancelable:true});"
                 "document.dispatchEvent(e);return e.defaultPrevented})()")
        s.open(codes=[LINK])
        s.steps([{"eval": paste}, {"sleep": 600}])
        s.check("a pasted picture", "Pair this phone with the hub" in s.text())
        # no picture in the paste event (the system keeps it): the app asks the clipboard itself
        s.open(codes=[LINK])
        s.steps([{"eval": "(()=>{const e=new ClipboardEvent('paste',{clipboardData:new DataTransfer(),bubbles:true,"
                          "cancelable:true});document.dispatchEvent(e);return 1})()"}, {"sleep": 600}])
        s.check("⌘V with a picture the page cannot see: the clipboard is asked natively",
                s.steps([{"eval": "window.__pasted"}])[0]["eval"] == 1)
        s.open(codes=[LINK])
        s.steps([{"eval": "document.getElementById('drop-paste').click();1"}, {"sleep": 600}])
        s.check("the Paste button", "Pair this phone with the hub" in s.text())
        # a text on the clipboard is not a picture: left as it is, no question to the clipboard, no refusal
        s.open(codes=[LINK])
        r = s.steps([{"eval": "(()=>{const d=new DataTransfer();d.setData('text/plain','hello');const e=new ClipboardEvent("
                              "'paste',{clipboardData:d,bubbles:true,cancelable:true});document.dispatchEvent(e);"
                              "return [e.defaultPrevented, window.__pasted||0]})()"}, {"sleep": 300}])
        s.check("a text paste outside a field is left alone", r[0]["eval"] == [False, 0] and "No QR" not in s.text(), r)
        # the address field takes its own paste
        s.open()
        r = s.steps([{"eval": "(()=>{document.querySelector('details.dev summary').click();const i=document.getElementById('addr');"
                              "i.focus();const d=new DataTransfer();d.setData('text/plain','https://h.example.test');"
                              "const e=new ClipboardEvent('paste',{clipboardData:d,bubbles:true,cancelable:true});"
                              "i.dispatchEvent(e);return [e.defaultPrevented, window.__pasted||0]})()"}])
        s.check("text pasted into the address field is left alone", r[0]["eval"] == [False, 0], r)
    finally:
        s.down()
    print("failed:", s.failed)
    return 1 if s.failed else 0


if __name__ == "__main__":
    sys.exit(main())
