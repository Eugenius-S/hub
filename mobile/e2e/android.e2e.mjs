// The phone app end to end on an Android emulator (spec d3121706 §11): a stand of the hub's page, the hub's end of the
// channel (test/fakehub.py), the test build of the app, and the paths a person takes — pairing by a link, the window
// over the channel, the launch secret, the hub's key changed, a push shown, tapped and taken away, unpairing.
//
//   HUB_E2E_SERIAL=emulator-5560 HUB_E2E_APK=dist/mobile/hub-…-test.apk node --test --test-concurrency=1 e2e/
//
// Without HUB_E2E_SERIAL the tests skip. The emulator is the caller's (only `adb -s <serial>`: others may run theirs).
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const core = path.join(here, "..", "..");
const SERIAL = process.env.HUB_E2E_SERIAL;
const APK = process.env.HUB_E2E_APK;
const PKG = "com.icons8.hub.mobile";
const ROUTE = "abcdefghijklmnopqrstuvwxyz";
const S = "s1.example.test";
const skip = !SERIAL || !APK ? "HUB_E2E_SERIAL and HUB_E2E_APK name the emulator and the test build" : false;
const ANDROID = process.env.ANDROID_HOME || path.join(os.homedir(), ".cache", "hub-mobile", "android-sdk");
const PYLIB = path.join(os.homedir(), ".hub-core", "pylib");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const adb = (...a) => execFileSync(path.join(ANDROID, "platform-tools", "adb"), ["-s", SERIAL, ...a], { encoding: "utf8" });
const procs = [];
let tmp, web, files, hubPort, devtools, pin, token;

function freePort() {
  return new Promise((res) => {
    const s = net.createServer().listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => res(p)); });
  });
}

function start(cmd, args, env, log) {
  const p = spawn(cmd, args, { cwd: core, env: { ...process.env, ...env }, stdio: ["ignore", fs.openSync(log, "w"), fs.openSync(log, "a")] });
  procs.push(p);
  return p;
}

async function until(what, fn, ms = 20000) {
  const t0 = Date.now();
  for (;;) {
    try {
      const v = await fn();
      if (v) return v;
    } catch { /* not yet */ }
    if (Date.now() - t0 > ms) throw new Error(`timed out: ${what}`);
    await sleep(250);
  }
}

// the DevTools of the app's WebViews (a test build only): evaluate in the page whose URL contains `match`
async function cdp(match, expression, ms = 15000) {
  const targets = await (await fetch(`http://127.0.0.1:${devtools}/json`, { signal: AbortSignal.timeout(5000) })).json();
  const t = targets.find((x) => x.type === "page" && x.url.includes(match));
  if (!t) throw new Error(`no page ${match}: ${targets.map((x) => x.url)}`);
  const ws = new WebSocket(t.webSocketDebuggerUrl);
  // a page that navigates or closes mid-call never answers: every wait has its end
  const late = (what) => new Promise((_, j) => setTimeout(() => j(new Error(`cdp ${what}: no answer in ${ms} ms`)), ms));
  try {
    await Promise.race([new Promise((r, j) => { ws.onopen = r; ws.onerror = j; }), late("open")]);
    ws.send(JSON.stringify({ id: 1, method: "Runtime.evaluate", params: { expression, awaitPromise: true, returnByValue: true } }));
    var d = await Promise.race([new Promise((r) => { ws.onmessage = (m) => { const x = JSON.parse(m.data); if (x.id === 1) r(x); }; }), late("evaluate")]);
  } finally {
    ws.close();
  }
  if (d.result.exceptionDetails) throw new Error(JSON.stringify(d.result.exceptionDetails).slice(0, 300));
  return d.result.result.value;
}

async function relaunch() {
  adb("shell", "am", "force-stop", PKG);
  adb("shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1");
  const pid = await until("the app's process", () => adb("shell", "pidof", PKG).trim());
  try { adb("forward", "--remove", `tcp:${devtools}`); } catch { /* none yet */ }
  adb("forward", `tcp:${devtools}`, `localabstract:webview_devtools_remote_${pid}`);
  await until("the shell", () => cdp("localhost", "document.querySelector('h1')?.textContent"));
}

function pairLink() {
  return `icons8-hub://pair?v=1&s=${S}&r=${ROUTE}&k=${pin}&t=${token}&n=Stand&dial=127.0.0.1:${hubPort}`;
}

function seal(kind, key, body = "") {
  return execFileSync("python3", [path.join(here, "..", "test", "seal_push.py"), tmp, kind, key, body],
    { env: { ...process.env, PYTHONPATH: PYLIB }, encoding: "utf8" }).trim();
}

function push(h) {
  adb("shell", "am", "broadcast", "-a", "com.icons8.hub.mobile.TEST_PUSH", "-n", `${PKG}/.push.PushTestReceiver`,
    "--es", "kind", "alert", "--es", "h", h);
}

const banners = (key) => adb("shell", "dumpsys", "notification", "--noredact").split("\n")
  .filter((l) => l.includes(`tag=${ROUTE}|${key}`)).length;

before(async () => {
  if (skip) return;
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), "hub-mobile-e2e-"));
  [web, files, hubPort, devtools] = [await freePort(), await freePort(), await freePort(), await freePort()];
  token = Buffer.from(crypto.getRandomValues(new Uint8Array(16))).toString("base64url");
  for (const d of ["state", "cfg"]) fs.mkdirSync(path.join(tmp, d));
  fs.writeFileSync(path.join(tmp, "cfg", "hub.json"), "{}");
  const hubEnv = { HUB_WEB_PORT: String(web), HUB_FILES_PORT: String(files), HUB_STATE_DIR: path.join(tmp, "state"),
    HUB_CONFIG_DIR: path.join(tmp, "cfg"), HUB_CONFIG: path.join(tmp, "cfg", "hub.json"), HUB_NO_STATS: "1", HUB_SESSION: "" };
  start("python3", ["-m", "modules.web.server"], hubEnv, path.join(tmp, "page.log"));
  start("python3", [path.join(here, "..", "test", "fakehub.py"), "--listen", `127.0.0.1:${hubPort}`, "--web", String(web),
    "--files", String(files), "--route", ROUTE, "--s", S, "--dir", tmp, "--pair-token", token, "--name", "Stand hub"],
  {}, path.join(tmp, "fakehub.log"));
  pin = await until("the stand's pin", () => JSON.parse(fs.readFileSync(path.join(tmp, "fakehub.log"), "utf8").split("\n")[0]).k);
  await until("the page", async () => (await fetch(`http://127.0.0.1:${web}/`)).ok);
  adb("reverse", `tcp:${hubPort}`, `tcp:${hubPort}`);
  adb("uninstall", PKG);   // a clean app: no hubs, no seen links
  adb("install", APK);
  adb("shell", "pm", "grant", PKG, "android.permission.POST_NOTIFICATIONS");
  adb("shell", "pm", "grant", PKG, "android.permission.RECORD_AUDIO");
  await relaunch();
});

after(() => {
  for (const p of procs) p.kill();
  if (SERIAL && hubPort) { try { adb("reverse", "--remove", `tcp:${hubPort}`); } catch { /* gone */ } }
});

test("pairing by a link asks first, then pairs over the pinned channel", { skip, timeout: 120000 }, async () => {
  adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", `'${pairLink()}'`, PKG);
  const ask = await until("the question", () => cdp("localhost", "document.querySelector('.ask')?.textContent"));
  assert.match(ask, /Stand/);
  assert.equal(fs.existsSync(path.join(tmp, "paired.json")), false, "nothing paired before the yes");
  await cdp("localhost", "document.getElementById('pair-yes').click()");
  const note = await until("paired", () => cdp("localhost", "document.querySelector('.note')?.textContent"));
  assert.match(note, /Stand hub/);
  const paired = JSON.parse(fs.readFileSync(path.join(tmp, "paired.json"), "utf8"));
  assert.match(paired.device, /^[a-z2-7]{26}$/);
  assert.match(paired.os, /^Android /);
});

test("the hub's window: no bridge, the page whole over mutual TLS, the launch secret guards the loopback", { skip, timeout: 120000 }, async () => {
  await cdp("localhost", "[...document.querySelectorAll('.hub')].find(b => b.textContent === 'Stand hub').click()");
  const port = await until("the window", async () => {
    const t = await (await fetch(`http://127.0.0.1:${devtools}/json`)).json();
    return t.map((x) => x.url).find((u) => u.startsWith("http://127.0.0.1:"))?.split(":")[2].replace(/\D.*$/, "");
  });
  const page = await until("the page styled", () => cdp(`127.0.0.1:${port}`, `(async () => ({
    sheets: document.styleSheets.length,
    bad: performance.getEntriesByType("resource").filter(e => e.responseStatus >= 400).map(e => e.name.replace(location.origin, "") + " " + e.responseStatus),
    bridge: [typeof window.Capacitor, typeof window.webkit, typeof window.androidBridge],
    secure: isSecureContext, files: String(window.__hubFilesOrigin) }))()`).then((v) => v.sheets > 5 && v));
  page.stranger = await cdp(`127.0.0.1:${port}`, `fetch(location.origin + "/", { credentials: "omit" }).then(r => r.status)`);
  assert.deepEqual(page.bad, []);
  assert.deepEqual(page.bridge, ["undefined", "undefined", "undefined"]);
  assert.equal(page.secure, true);
  assert.match(page.files, /^http:\/\/127\.0\.0\.1:\d+$/);
  assert.equal(page.stranger, 403, "a request without the launch secret");
  const mic = await cdp(`127.0.0.1:${port}`, `navigator.mediaDevices.getUserMedia({audio: true}).then(s => (s.getTracks().forEach(t => t.stop()), "ok"), e => e.name)`);
  assert.equal(mic, "ok");
  const cam = await cdp(`127.0.0.1:${port}`, `navigator.mediaDevices.getUserMedia({video: true}).then(() => "granted", e => e.name)`);
  assert.equal(cam, "NotAllowedError");
  adb("shell", "input", "keyevent", "KEYCODE_BACK");
  await until("back in the list", () => cdp("localhost", "document.querySelector('h1')?.textContent"));
});

test("a push is shown in the hub's words, a replay is not, closed takes it away, a tap opens the question", { skip, timeout: 120000 }, async () => {
  adb("shell", "input", "keyevent", "KEYCODE_HOME");
  const h = seal("question", "q12", "Ship the tile cache to the CDN?");
  push(h);
  await until("the banner", () => banners("q12") === 1);
  assert.match(adb("shell", "dumpsys", "notification", "--noredact"), /android\.text=String \(Ship the tile cache to the CDN\?\)/);
  push(seal("closed", "q12"));
  await until("taken away", () => banners("q12") === 0);
  push(h);   // the same push again: already seen
  await sleep(1500);
  assert.equal(banners("q12"), 0);
  push(seal("question", "q13", "Second question"));
  await until("the second banner", () => banners("q13") === 1);
  // the shade opens with an animation: open it once (a second "expand" turns it into the quick settings, which hide
  // the banners), then read the screen until the banner is on it
  adb("shell", "cmd", "statusbar", "expand-notifications");
  await sleep(1500);
  // uiautomator needs the screen idle, and an emulator's screen sometimes never is ("could not get idle state"): then
  // the first card of the shade — a high-importance banner sorts first — at its place on this emulator's 1080×2400
  let at = [540, 775];
  try {
    const m = adb("exec-out", "uiautomator", "dump", "/dev/tty")
      .match(/text="Second question"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"/);
    if (m) at = [(+m[1] + +m[3]) >> 1, (+m[2] + +m[4]) >> 1];
  } catch { /* the place above */ }
  adb("shell", "input", "tap", String(at[0]), String(at[1]));
  await until("the window at the question", async () => {
    const t = await (await fetch(`http://127.0.0.1:${devtools}/json`)).json();
    return t.some((x) => x.url.endsWith("#/s/maps/q13"));
  });
  await until("its banners cleared", () => banners("q13") === 0);
});

test("a hub that wants a newer app still opens, and says so", { skip, timeout: 120000 }, async () => {
  fs.writeFileSync(path.join(tmp, "mobile_min"), "99.0.0");
  try {
    const r = await cdp("localhost", `Capacitor.Plugins.HubView.open({ id: "${ROUTE}", name: "Stand hub",
      channel: JSON.parse(localStorage.getItem("hubs.v1")).find(h => h.id === "${ROUTE}").channel }).then(r => r.updateApp)`);
    assert.equal(r, true);
    adb("shell", "input", "keyevent", "KEYCODE_BACK");
    await until("back in the list", () => cdp("localhost", "document.querySelector('h1')?.textContent"));
  } finally {
    fs.rmSync(path.join(tmp, "mobile_min"));
  }
});

test("the hub's key changed: the window says so and opens nothing", { skip, timeout: 120000 }, async () => {
  const got = await cdp("localhost", `(async () => {
    const seen = []; await Capacitor.Plugins.HubView.addListener("failed", e => seen.push(e.reason));
    // the hello before the window already meets the other key: the open is refused, the event says why
    const code = await Capacitor.Plugins.HubView.open({ id: "${ROUTE}", name: "x",
      channel: { s: "${S}", k: "${"A".repeat(43)}", dial: "127.0.0.1:${hubPort}" } }).then(() => "opened", e => e.code);
    for (let i = 0; i < 40 && !seen.length; i++) await new Promise(r => setTimeout(r, 250));
    return { code, seen }; })()`);
  assert.deepEqual(got, { code: "key_changed", seen: ["key_changed"] });
});

test("unpaired on the hub: the phone drops the hub with its keys", { skip, timeout: 120000 }, async () => {
  fs.writeFileSync(path.join(tmp, "revoked"), "");
  // the list may still be redrawn after the last test (its "failed" closes a window): a press on a button about to be
  // replaced is lost — press again every few seconds until the shell says the phone was unpaired
  let pressed = 0;
  await until("unpaired", async () => {
    const t = await cdp("localhost", "document.querySelector('.note')?.textContent");
    if (/unpaired/.test(t || "")) return true;
    if (pressed++ % 12 === 0) {
      await cdp("localhost", "[...document.querySelectorAll('.hub')].find(b => b.textContent === 'Stand hub')?.click()");
    }
    return false;
  }, 30000);
  assert.equal(await cdp("localhost", "localStorage.getItem('hubs.v1').includes('Stand hub')"), false);
  assert.equal(adb("shell", "run-as", PKG, "ls", "files/hubs").trim(), "");
});
