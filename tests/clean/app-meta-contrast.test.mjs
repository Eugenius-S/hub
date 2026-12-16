// The time of a message is read: it is --c-t2 (4.5:1 and better on every plate it stands on, in light and in dark) at 13 px, on a
// computer and on a phone alike; t3 gave it 2:1. The header's "idle" word is pale on a phone (2.3:1), so the phone's block gives it
// its own token, one step darker. clean.css and palette.css are read as text.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const dir = path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean");
const css = fs.readFileSync(path.join(dir, "clean.css"), "utf8").replace(/\r\n/g, "\n");   // a Windows checkout: CRLF
const phone = (() => {
  const i = css.indexOf("@media (max-width: 760px) {\n  html.th-clean { --c-free-t:");
  assert.ok(i >= 0, "the phone's block of the idle word");
  return css.slice(i, css.indexOf("\n}", i));
})();
const root = css.slice(css.indexOf("html.th-clean {"), css.indexOf("\n}", css.indexOf("html.th-clean {")));
const rule = (sel) => {
  const out = [];
  for (let i = css.indexOf(sel + " {"); i >= 0; i = css.indexOf(sel + " {", i + 1)) out.push(css.slice(i, css.indexOf("}", i)));
  assert.ok(out.length, sel);
  return out.join("\n");
};
const lum = (rgb) => {
  const [r, g, b] = rgb.map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const over = (fg, alpha, bg) => fg.map((v, i) => v * alpha + bg[i] * (1 - alpha));

test("the time is --c-t2, the same on a computer and a phone, 4.5:1 and better on every plate in light and in dark", () => {
  assert.match(root, /--c-meta: var\(--c-t2\);/);
  assert.doesNotMatch(phone, /--c-meta/, "a phone does not set its own time colour");
  const m = /--c-t2: light-dark\(rgb\(0 0 0 \/ ([\d.]+)\), rgb\(255 255 255 \/ ([\d.]+)\)\)/.exec(root);
  assert.ok(m, "t2: light black, dark white, both with an alpha");
  // light: the white card, the grey panel and your own bubble (5.5% black over white); dark: the card, the panel and the bubble
  for (const bg of [[255, 255, 255], [241, 241, 243], [241, 241, 241]]) assert.ok(ratio(over([0, 0, 0], +m[1], bg), bg) >= 4.5, `light over ${bg}`);
  for (const bg of [[28, 28, 31], [18, 18, 20], [42, 42, 44]]) assert.ok(ratio(over([255, 255, 255], +m[2], bg), bg) >= 4.5, `dark over ${bg}`);
});

test("the time of a message is 13 px, not 12", () => {
  assert.match(rule("html.th-clean .row .meta"), /font: 400 var\(--c-fs-13\)/);
  assert.match(rule("html.th-clean :is(.row.from > .b, .reply-box) > .meta"), /font: 400 var\(--c-fs-13\)/);
});

test("on a phone the idle word is #168a33 in light (3:1 on its plate) and the dark theme's green as it was", () => {
  assert.match(phone, /--c-free-t: light-dark\(#168a33, #4cd46a\)/);
  assert.match(css, /--c-free: light-dark\(#1fb141, #4cd46a\)/, "dark stays the same green");
  const plate = over([31, 177, 65], 0.10, [255, 255, 255]);
  assert.ok(ratio([0x16, 0x8a, 0x33], plate) >= 3);
});

test("a computer keeps the idle word's colour, and --c-t3 itself is not changed", () => {
  assert.match(root, /--c-free-t: var\(--c-free\);/);
  assert.match(root, /--c-t3: light-dark\(rgb\(0 0 0 \/ 0\.28\), rgb\(255 255 255 \/ 0\.30\)\)/);
});

test("the time of a message and the idle word read the tokens; the unavailable keep --c-t3", () => {
  assert.match(rule("html.th-clean .row .meta"), /color: var\(--c-meta\)/);
  assert.match(rule("html.th-clean :is(.row.from > .b, .reply-box) > .meta"), /color: var\(--c-meta\)/);
  assert.match(rule('html.th-clean main > .head .pill:is([data-s="idle"], .idle, .free)'), /color: var\(--c-free-t\)/);
  assert.match(rule("html.th-clean .btn:disabled"), /color: var\(--c-t3\)/);
});
