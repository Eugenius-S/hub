// The plain requests of voice control (quick.js) and the names by their sound (sounds.js), on texts as the recognizer wrote
// them; the phrases of the page's language come from the catalog the page reads.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { createQuick } from "../../modules/web/bundled/dive/quick.js";
import { createSounds } from "../../modules/web/bundled/dive/sounds.js";
const book = (lang) => JSON.parse(readFileSync(new URL(`../../i18n/${lang}.json`, import.meta.url)));
const make = (lang) => { const all = book(lang), t = (k) => all[k] ?? k; return createQuick(t, createSounds(t)); };
// other languages' texts lie with the build that has the ears
const cases = {}, talk = {}, names = {}, controls = {};
for (const at of ["../data/dive-phrases.json", "../../embed/icons8/tests/dive-phrases.json"].map((x) => new URL(x, import.meta.url)).filter(existsSync)) {
  const got = JSON.parse(readFileSync(at));
  Object.assign(cases, got.cases); Object.assign(talk, got.talk); Object.assign(names, got.names); Object.assign(controls, got.controls);
}
const world = (lang) => { const b = book(lang), s = b["web.dive.to_settings"], plugins = b["web.settings.tab.plugins"];
  return { places: [...names[lang].map((n) => ({ id: n, names: [n] })), { id: "to-settings", names: [s] }, { id: "to-schedule", names: [b["web.dive.to_schedule"]] }, { id: "set-plugins", names: [plugins, `${s} ${plugins}`] }], controls: controls[lang] }; };
const told = (got) => (got ? [got.do, got.id || got.ids?.join() || ""].join(" ").trim() : "");

for (const lang of Object.keys(cases)) {
  const quick = make(lang), here = world(lang);
  test(`plain requests, ${lang}`, () => {
    for (const [want, texts] of Object.entries(cases[lang])) for (const text of texts) assert.equal(told(quick.read(text, here)), want, text);
  });
  test(`talk that is not for the hub, ${lang}`, () => { for (const text of talk[lang]) assert.equal(told(quick.read(text, here)), "", text); });
}
test("a name that goes on as another one asks to wait", () => {
  const quick = make("en"), here = world("en");
  assert.equal(quick.read("open shop site", here).longer, true);
  assert.equal(quick.read("open dmg2", here).longer, false);
});
