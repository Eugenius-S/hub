// The words of the voice strip (modules/web/bundled/dive/words.js): after a stop the line says what was done and what was not.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { outcome, parts, said, undone, unheard, which } from "../../modules/web/bundled/dive/words.js";

const EN = JSON.parse(readFileSync(new URL("../../i18n/en.json", import.meta.url), "utf8"));
const text = EN.messages || EN;
const t = (key, p = {}) => { assert.ok(text[key], `no phrase ${key}`); return text[key].replace(/\{(\w+)\}/g, (_, k) => p[k] ?? ""); };
const plain = (s) => parts(s).map((x) => x.name || x).join("");
const step = (id, over = {}) => ({ id, name: "billing", text: "tiles", ...over });
const row = (id, result, over) => ({ id, result, step: step(id, over) });

test("two steps: the done one, then the one that did not happen", () => {
  assert.equal(plain(outcome(t, [row("open", "done"), row("write", "not")])), "Opened billing, the text is not in the field");
});
test("more than two: the count and the first not done", () => {
  const r = [row("open", "done"), row("find", "done"), row("write", "not"), row("scroll", "not")];
  assert.equal(plain(outcome(t, r)), "Done 2 of 4, the text is not in the field");
});
test("nothing done is said so", () => assert.equal(outcome(t, [row("open", "not"), row("write", "not")]), "Nothing has changed"));
test("an unknown step comes before everything", () => {
  assert.match(plain(outcome(t, [row("open", "done"), row("write", "unknown")])), /^I can't tell/);
});
test("a stop says so and then what was done; a plan that broke off by itself says only that", () => {
  const st = { mode: "stopped", why: "asked", results: [row("open", "done"), row("write", "not")] };
  assert.equal(said(t, st).stay, true);
  assert.equal(said(t, st).line, "Stopped");
  assert.equal(plain(said(t, st).more), "Opened billing, the text is not in the field");
  assert.deepEqual([said(t, { ...st, why: "changed" }).line, said(t, { ...st, why: "changed" }).more], ["The page has changed, say it again", ""]);
});
test("only while the hub acts the whole cloud is a stop", () => {
  const acting = (mode) => said(t, { mode, step: step("open"), results: [] }).act === true;
  assert.deepEqual(["acting", "frozen", "stopped", "done"].map(acting), [true, true, false, false]);
  assert.equal(said(t, { mode: "idle", results: [] }), null);
});
test("every kind of step has all its words", () => {
  for (const id of ["open", "view", "back", "find", "scroll", "write"])
    for (const end of ["doing", "done", "not", "unknown"]) assert.ok(text[`web.dive.${id}_${end}`], `${id}_${end}`);
});
test("undo names what cannot come back", () => {
  assert.equal(undone(t, { undone: ["open"], kept: [], cannot: ["send"] }), "Everything is back. The sent message can't be recalled");
});
test("a name in the line is a part of its own", () => {
  assert.deepEqual(parts(outcome(t, [row("open", "done")])), ["Opened ", { name: "billing" }]);
});
test("names to choose from are told apart by the language's own word", () => {
  assert.deepEqual(parts(which(t, ["maps", "mail"], "en")), ["Which one: ", { name: "maps" }, " or ", { name: "mail" }, "?"]);
  assert.match(plain(which(t, ["maps", "mail"], "de")), /maps oder mail/);
  assert.match(unheard(t, "the lighthouse").line, /the lighthouse/);
});
