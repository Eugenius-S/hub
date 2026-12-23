// Remarks said aloud (modules/web/bundled/dive/notes.js): what is a remark, when a picture is asked for, the list and its text.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createBook, createReader, lead } from "../../modules/web/bundled/dive/notes.js";

const catalog = (lang) => { const c = JSON.parse(readFileSync(new URL(`../../i18n/${lang}.json`, import.meta.url), "utf8")); return c.messages || c; };
const reader = (lang) => { const c = catalog(lang); return createReader((k) => c[`web.dive.shot_say_${k}`]); };
const en = reader("en"), OPEN = { open: true };

test("a remark begins the list, the request for a picture is not a part of its words", () => {
  assert.deepEqual(en.read("Remark: the label on the button is small, snap."), { kind: "note", text: "The label on the button is small", shot: true });
  assert.deepEqual(en.read("One more remark, the gap is wide"), { kind: "note", text: "The gap is wide", shot: false });
  assert.deepEqual(en.read("Remark."), { kind: "start" });
});
test("ordinary talk is not a remark, a picture word in it takes nothing", () => {
  for (const said of ["Open maps", "Also: open maps", "Snap.", "That's all for design", "He took a screenshot of it"]) assert.equal(en.read(said), null, said);
});
test("a word of the remark itself is not taken for an introduction", () => {
  assert.equal(en.read("Remark: next button does nothing").text, "Next button does nothing");
  assert.equal(en.clean("also: the gap is wide"), "The gap is wide");
  assert.deepEqual(en.read("One more snapshot", OPEN), { kind: "shot", shot: true });
});
test("with the list open: also, a picture word, all of it", () => {
  assert.deepEqual(en.read("Also: the left gap is wider", OPEN), { kind: "note", text: "The left gap is wider", shot: false });
  assert.deepEqual(en.read("The left gap is wider, snap", OPEN), { kind: "note", text: "The left gap is wider", shot: true });
  assert.deepEqual(en.read("Snap!", OPEN), { kind: "shot", shot: true });
  assert.deepEqual(en.read("That's all for design.", OPEN), { kind: "collect", to: "for design" });
  assert.equal(en.read("Open maps", OPEN), null);
});
test("a not by the word takes no picture; a not elsewhere in the remark does not matter", () => {
  assert.equal(en.read("Remark: the label is small, don't snap").shot, false);
  assert.equal(en.read("Remark: no screenshot, the label is small").shot, false);
  assert.equal(en.read("Remark: the label is not seen, snap").shot, true);
});
test("a remark about a picture keeps its words", () => {
  assert.equal(en.read("Remark: the label is small, don't snap").text, "The label is small");
  assert.equal(en.read("Remark: the label is small, the screenshot is crooked").text, "The label is small, the screenshot is crooked");
  assert.deepEqual(en.read("Remark: the screenshot is crooked on the right side"), { kind: "note", text: "The screenshot is crooked on the right side", shot: true });
});
test("a chosen window: the word alone is enough, a sentence with it is not", () => {
  assert.deepEqual(en.read("Snap.", { live: true }), { kind: "shot", shot: true });
  assert.equal(en.read("then he took a screenshot of it", { live: true }), null);
});
// every language with words of its own: its first words work the same way, and the English ones next to them
test("the hub's own language", () => {
  const c = catalog("ru"), ru = reader("ru"), one = (k) => c[`web.dive.shot_say_${k}`].split(",")[0];
  assert.deepEqual(ru.read(`${one("note")}: maps, ${one("shot")}.`), { kind: "note", text: "Maps", shot: true });
  assert.equal(ru.read(`${one("note")}: maps, ${one("not")} ${one("shot")}`).shot, false);
  assert.deepEqual(ru.read(`${one("more")}: maps`, OPEN), { kind: "note", text: "Maps", shot: false });
  assert.deepEqual(ru.read(`${one("all")} design.`, OPEN), { kind: "collect", to: "design" });
  assert.equal(ru.read("Remark: maps, snap").shot, true);
});
test("the list: numbered when there are several, back in its order", () => {
  const b = createBook();
  b.add("One", "p1"); b.add("Two", null);
  assert.equal(b.pictures, 1);
  const all = b.take();
  assert.equal(b.open, false);
  assert.equal(all.map((_, i) => lead(i, all)).join(""), "1. One\n2. Two");
  assert.equal(lead(0, all.slice(0, 1)), "One");
  b.add("Three", null); b.back(all);
  assert.deepEqual(b.items.map((x) => x.text), ["One", "Two", "Three"]);
});
