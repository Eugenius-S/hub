// The Android window's script before the page (hubview/PageTheme.kt SCRIPT): it tells the window the page's theme-color, as
// a browser and the iOS window take it — the first tag whose media matches — at the start and on every change of the tags
// or of the system's look, each colour once. The script is read from the Kotlin file and run here on a small fake page.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const kt = fs.readFileSync(path.join(here, "..", "android", "app", "src", "main", "java", "com", "icons8", "hub", "mobile",
  "hubview", "PageTheme.kt"), "utf8");
const channel = kt.match(/const val CHANNEL = "(\w+)"/)[1];
const script = kt.slice(kt.indexOf('val SCRIPT = """') + 16, kt.indexOf('""".trimIndent()')).replaceAll("$CHANNEL", channel);

function page({ tags, dark = false, loading = false, frame = "top", listener = true }) {
  const sent = [], observers = [], schemes = [], ready = [];
  const meta = (content, media) => ({ getAttribute: (a) => (a === "content" ? content : a === "media" ? media ?? null : null), set: (c) => { content = c; } });
  const metas = tags.map(([c, m]) => meta(c, m));
  const state = { dark };
  const matches = (q) => q === "(prefers-color-scheme: dark)" ? state.dark : q === "(prefers-color-scheme: light)" ? !state.dark : false;
  const document = {
    readyState: loading ? "loading" : "complete",
    head: {}, documentElement: {},
    querySelectorAll: (q) => { assert.equal(q, 'meta[name="theme-color"]'); return metas; },
    addEventListener: (e, f) => { assert.equal(e, "DOMContentLoaded"); ready.push(f); },
  };
  const window = {};
  window.top = frame === "top" ? window : {};
  if (listener) window[channel] = { postMessage: (m) => sent.push(m) };
  const ctx = {
    window, document,
    matchMedia: (q) => ({ matches: matches(q), addEventListener: (e, f) => { assert.equal(e, "change"); schemes.push(f); } }),
    MutationObserver: class { constructor(f) { this.f = f; observers.push(this); } observe(node, o) { this.node = node; this.o = o; } },
  };
  vm.runInNewContext(script, ctx);
  return {
    sent, metas, observers,
    load: () => { document.readyState = "interactive"; ready.forEach((f) => f()); },
    change: () => observers.forEach((o) => o.f([])),
    scheme: (d) => { state.dark = d; schemes.forEach((f) => f()); },
  };
}

const CORE = [["#f4f4f5", "(prefers-color-scheme: light)"], ["#161619", "(prefers-color-scheme: dark)"]];

test("the tag whose media matches is the colour, at once on a page already parsed", () => {
  assert.deepEqual(page({ tags: CORE }).sent, ["#f4f4f5"]);
  assert.deepEqual(page({ tags: CORE, dark: true }).sent, ["#161619"]);
  assert.deepEqual(page({ tags: [["#ffffff"]] }).sent, ["#ffffff"], "a tag with no media is for every look");
  assert.deepEqual(page({ tags: [] }).sent, [""], "no tag: the window keeps its own");
});

test("a page still loading is read when its head is there, and its head is watched for the tags it changes", () => {
  const p = page({ tags: CORE, loading: true });
  assert.deepEqual(p.sent, []);
  p.load();
  assert.deepEqual(p.sent, ["#f4f4f5"]);
  assert.equal(p.observers.length, 1);
  assert.deepEqual([...p.observers[0].o.attributeFilter], ["content", "media", "name"]);
  assert.equal(p.observers[0].o.subtree && p.observers[0].o.childList, true, "a tag added or taken away counts too");
});

test("another screen's colour (a chat's ground) is told, each colour once", () => {
  const p = page({ tags: CORE });
  p.metas.forEach((m) => m.set("#121214"));
  p.change();
  p.change();   // the same colour again: an attribute written with the value it had
  p.metas.forEach((m) => m.set("#1c1c1f"));
  p.change();
  assert.deepEqual(p.sent, ["#f4f4f5", "#121214", "#1c1c1f"]);
});

test("the system's look switched: the other tag's colour", () => {
  const p = page({ tags: CORE });
  p.scheme(true);
  p.scheme(true);
  p.scheme(false);
  assert.deepEqual(p.sent, ["#f4f4f5", "#161619", "#f4f4f5"]);
});

test("nothing from a frame, nor without the window's channel (an earlier WebView, another origin's page)", () => {
  assert.deepEqual(page({ tags: CORE, frame: "inner" }).sent, []);
  assert.deepEqual(page({ tags: CORE, listener: false }).sent, []);
  assert.equal(page({ tags: CORE, listener: false }).observers.length, 0);
});

test("the window takes only an opaque #rrggbb and keeps its own for anything else", () => {
  const hw = fs.readFileSync(path.join(here, "..", "android", "app", "src", "main", "java", "com", "icons8", "hub", "mobile",
    "hubview", "HubWindow.kt"), "utf8");
  assert.match(kt, /fun parse\(text: String\?\): Int\? = HubColor\.parse\(text\?\.trim\(\)\)/);
  assert.match(hw, /addWebMessageListener\(web, PageTheme\.CHANNEL, setOf\(ruleOrigin\(\)\)\)/);
  assert.match(hw, /addDocumentStartJavaScript\(web, PageTheme\.SCRIPT, setOf\(ruleOrigin\(\)\)\)/);
  assert.match(hw, /if \(covered\) loading\.ground else pageColor \?: background/);
});
