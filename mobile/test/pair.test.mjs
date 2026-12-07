import assert from "node:assert/strict";
import { test } from "node:test";

import { firstTime, pairedHub, parseOpen, parsePair } from "../shell/pair.mjs";

const R = "abcdefghijklmnopqrstuvwxyz";
const K = "qX45uK3k7fz-mWhn-5nxtbCyYso2VhkTrAVrxuPgFxM";
const T = "Zm9vYmFyYmF6cXV4MTIzNA";
const link = (extra = "") => `icons8-hub://pair?v=1&s=s1.hub-connect.example.test&r=${R}&k=${K}&t=${T}&n=maps%20hub${extra}`;

test("a pairing link of the hub's QR is read whole, or not at all", () => {
  assert.deepEqual(parsePair(link()), { s: "s1.hub-connect.example.test", r: R, k: K, t: T, n: "maps hub" });
  assert.equal(parsePair(link("&dial=127.0.0.1:18943")).dial, "127.0.0.1:18943");
  assert.equal(parsePair(link("&dial=203.0.113.5:443")).dial, undefined);
  assert.equal(parsePair(link().replace("v=1", "v=2")).error, "version");
  for (const bad of [link().replace(R, R.slice(1)), link().replace(K, K + "x"), link().replace(T, "short"),
    link().replace("s1.hub-connect.example.test", "evil.example/x"), link().replace("s1.hub-connect", "-s1")]) {
    assert.equal(parsePair(bad).error, "bad", bad);
  }
  assert.equal(parsePair("https://example.test/pair?v=1").error, "not_pair");
  assert.equal(parsePair(`icons8-hub://open?hub=${R}`).error, "not_pair");
  // control characters of a name never reach the screen
  assert.equal(parsePair(link().replace("maps%20hub", "a%0Ab%07")).n, "a b");
});

test("an open link only navigates, to a session or its question", () => {
  assert.deepEqual(parseOpen(`icons8-hub://open?hub=${R}&to=s/maps/q12`), { hub: R, to: "s/maps/q12" });
  assert.deepEqual(parseOpen(`icons8-hub://open?hub=${R}`), { hub: R, to: "" });
  for (const bad of [`icons8-hub://open?hub=x&to=s/maps`, `icons8-hub://open?hub=${R}&to=../settings`,
    `icons8-hub://open?hub=${R}&to=s/maps/q1?x=1`, link()]) {
    assert.equal(parseOpen(bad), null, bad);
  }
});

test("a link is acted on once: the stale launch intent of a cold start does not come back", () => {
  const m = new Map();
  const s = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)) };
  assert.equal(firstTime(s, link()), true);
  assert.equal(firstTime(s, link()), false);
  assert.equal(firstTime(s, link("&x=1")), true);
  for (let i = 0; i < 30; i++) firstTime(s, `icons8-hub://open?hub=${R}&to=s/m${i}`);
  assert.equal(JSON.parse(m.get("links.v1")).length, 20);
  m.set("links.v1", "{broken");
  assert.equal(firstTime(s, link()), true);
});

test("the paired hub keeps the channel, the hub's name and its status address", () => {
  const h = pairedHub(parsePair(link("&dial=127.0.0.1:18943")), { device: "d".repeat(26), hub: "Main hub",
    status: "https://hub-connect.example.test/v1/route/" + R });
  assert.deepEqual(h, { id: R, name: "Main hub", channel: { s: "s1.hub-connect.example.test", k: K, dial: "127.0.0.1:18943" },
    device: "d".repeat(26), status: "https://hub-connect.example.test/v1/route/" + R });
  assert.equal(pairedHub(parsePair(link()), { status: "http://x" }).status, null);
});
