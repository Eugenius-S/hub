// "Files" in the app, for the device test (android.e2e.mjs): the preinstalled plugin of the page (#/x/files) fits the
// phone, a document pressed in it goes to the sheet of Files as a path in the feed does, and a chat's panel opens from
// its "More" menu. `d` carries the device test's own helpers and stand: { adb, cdp, until, sleep, screen, windowPage,
// relaunch, shots, devtools, tmp, core }.
import { execFileSync } from "node:child_process";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

// a chat with two files its feed shows, written into the stand's journal (the page reads it on)
function chatWithFiles(d) {
  const docs = path.join(d.tmp, "docs");
  fs.mkdirSync(docs, { recursive: true });
  fs.writeFileSync(path.join(docs, "plan.md"), "# Plan\n");
  fs.writeFileSync(path.join(docs, "load.csv"), "a,b\n1,2\n");
  execFileSync("python3", ["-c", `
import sys; sys.path.insert(0, sys.argv[1])
from core.daemon import Hub
from tests.test_snapshot import NullHost
h = Hub(sys.argv[2], NullHost(), registry_dir=sys.argv[2])
o = {"channel": "web", "owner": True}
h.record("session.requested", "tiles", {"session_id": "s-t", "cwd": sys.argv[3], **o}); h.record("session.started", "tiles", {})
h.record("session.said", "tiles", {"text": "The plan: " + sys.argv[3] + "/plan.md"})
h.record("session.said", "tiles", {"text": "Load times: " + sys.argv[3] + "/load.csv"})`, d.core, path.join(d.tmp, "state"), docs], { cwd: d.core });
}

async function inTheWindow(d, page) {
  const { adb, cdp, until, sleep, screen, shots } = d;
  await until("the page with its state", () => cdp(page, "['ok', 'warn'].includes(document.querySelector('#conn .dot')?.dataset.s)"));
  await cdp(page, "(location.hash = '#/x/files', 1)");
  await until("two tiles", () => cdp(page, "document.querySelectorAll('.flib-grid > *').length === 2"), 30000).catch(async (e) => {
    // what the section showed and what the library answered, in the failure itself
    const seen = await cdp(page, `(async () => ({ hash: location.hash, tiles: [...document.querySelectorAll('.flib-grid > *')].map((t) => t.textContent.trim().slice(0, 40)),
      view: document.querySelector('.flib')?.textContent.trim().slice(0, 200),
      api: await (await fetch('/api/library', { headers: { 'X-Hub': '1' } })).text().then((x) => x.slice(0, 600)) }))()`).catch((x) => String(x));
    throw new Error(`${e.message}: ${JSON.stringify(seen)}`);
  });
  assert.deepEqual(await cdp(page, "[getComputedStyle(document.querySelector('.flib-side')).display, document.documentElement.scrollWidth <= innerWidth]"),
    ["none", true], "the phone's section: no column of groups, nothing wider than the window");
  await shots("library-1-section");
  // pressed as a person does (a user gesture): the WebView opens no window for a press it did not see a finger in
  await cdp(page, "(window.__stay = 1, [...document.querySelectorAll('.flib-grid > *')].find((t) => t.textContent.includes('plan.md')).click(), 1)", 15000, true);
  await until("Files over the page", () => screen().includes('content-desc="Back to the hub"'), 20000);
  await shots("library-2-sheet");
  // Back walks Files' own history first (the folder above the file, as for a path from the feed), then closes the sheet
  for (let i = 0; i < 3 && screen().includes('content-desc="Back to the hub"'); i++) {
    adb("shell", "input", "keyevent", "KEYCODE_BACK");
    await sleep(1500);
  }
  await until("the layer gone", () => !screen().includes('content-desc="Back to the hub"'), 10000);
  assert.equal(await cdp(page, "window.__stay"), 1, "the section as it was, not loaded again");
  await cdp(page, "(location.hash = '#/s/tiles', 1)");
  await until("the chat's menu", () => cdp(page, "!!document.querySelector('.head .menu-btn')"));
  await cdp(page, "(document.querySelector('.head .menu-btn').click(), 1)");
  await cdp(page, "([...document.querySelectorAll('.head .menu [role^=menuitem]')].find((b) => b.textContent.trim() === 'Files').click(), 1)");
  await until("the chat's panel", () => cdp(page, "document.querySelectorAll('.side:not([hidden]) .flib-panel .flib-row').length === 2"), 30000);
  assert.equal(await cdp(page, "document.documentElement.scrollWidth <= innerWidth"), true, "the panel fits the window");
  await shots("library-3-panel");
  await cdp(page, "(document.querySelector('.flib-panel .flib-ptop .flib-ib').click(), 1)");
  await until("the panel closed", () => cdp(page, "!document.querySelector('.side:not([hidden]) .flib-panel')"));
}

export async function filesStep(d) {
  const { cdp, until, windowPage, relaunch } = d;
  chatWithFiles(d);
  await cdp("localhost", "[...document.querySelectorAll('.hub')].find(b => b.textContent === 'Stand hub').click()");
  const port = await until("the window", async () => (await windowPage()).split(":")[2]?.replace(/\D.*$/, ""), 30000);
  try {
    await inTheWindow(d, `127.0.0.1:${port}`);
  } catch (e) {
    await relaunch();   // the app started again on its list, as the suite began: the tests after this one stand on it
    throw e;
  }
  // the hashes this step set are the page's history, which Back walks first: the window closed as the back gesture
  // leaves it (the list of the shell is always in the tree, so "closed" is the window's page gone, not the list's title)
  await cdp("localhost", "Capacitor.Plugins.HubView.close().then(() => 1)");
  await until("the window closed", async () => !(await windowPage()));
}
