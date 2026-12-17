// Small marks and labels of the Clean theme are readable: a control's sign (the folded row's chevron, the executors badge, the
// warning dot) is 3:1 and better on the plates it stands on in light and in dark, without opacity; the grey labels of the list and
// of the settings are 13 px and 4.5:1. clean.css and palette.css are read as text.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const dir = path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean");
const css = fs.readFileSync(path.join(dir, "clean.css"), "utf8").replace(/\r\n/g, "\n");
const palette = fs.readFileSync(path.join(dir, "palette.css"), "utf8").replace(/\r\n/g, "\n");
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
const hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const alphas = (name) => {
  const m = new RegExp(`${name}: light-dark\\(rgb\\(0 0 0 \\/ ([\\d.]+)\\), rgb\\(255 255 255 \\/ ([\\d.]+)\\)\\)`).exec(css);
  assert.ok(m, name);
  return [+m[1], +m[2]];
};
const LIGHT = [[255, 255, 255], [241, 241, 243]];   // the card and the grey panel
const DARK = [[28, 28, 31], [18, 18, 20]];

const muted = () => [...palette.matchAll(/--muted-foreground: (#[0-9a-f]{6});/g)].map((m) => hex(m[1]));   // [light, dark]

test("the folded row's chevron is the Schedule's (--muted-foreground), opaque, 3:1 and better in light and in dark", () => {
  const r = rule("html.th-clean .chat-chev");
  assert.match(r, /color: var\(--muted-foreground\)/);
  assert.doesNotMatch(r, /opacity/);
  const [l, d] = muted();
  for (const bg of LIGHT) assert.ok(ratio(l, bg) >= 3, `light over ${bg}`);
  for (const bg of DARK) assert.ok(ratio(d, bg) >= 3, `dark over ${bg}`);
});

test("the executors badge is opaque, its sign 3:1 and better on its own plate, and it is pressed on 24 x 24", () => {
  const r = rule("html.th-clean .fork-toggle");
  assert.doesNotMatch(r, /opacity: \.4|opacity: 0\.4/);
  assert.match(r, /background: var\(--c-fill\)/);
  assert.match(r, /color: var\(--muted-foreground\)/);
  assert.match(rule("html.th-clean .fork-toggle::after"), /position: absolute; inset: -4px/, "16 high + 4 on each side");
  const [l, d] = muted();
  const [fl, fd] = alphas("--c-fill");
  for (const bg of LIGHT) { const plate = over([0, 0, 0], fl, bg); assert.ok(ratio(l, plate) >= 3, `light over ${bg}`); }
  for (const bg of DARK) { const plate = over([255, 255, 255], fd, bg); assert.ok(ratio(d, plate) >= 3, `dark over ${bg}`); }
});

test("the light warning colour is 3:1 and better on the card and the grey panel; the dark one is as it was", () => {
  const w = [...palette.matchAll(/--warning: (#[0-9a-f]{6});/g)].map((m) => m[1]);
  assert.equal(w.length, 2, "light and dark");
  for (const bg of LIGHT) assert.ok(ratio(hex(w[0]), bg) >= 3, `light ${w[0]} over ${bg}`);
  assert.equal(w[1], "#f59a4a");
});

// the size and the colour a selector ends with: a later rule of the same selector wins over an earlier one
const last = (r, re) => [...r.matchAll(re)].at(-1)?.[1];
const SIZE = /(?:font: \d+ |font-size: )var\((--c-fs-[a-z0-9]+)\)/g;
const COLOR = /(?:^|[ ;{])color: var\((--[a-z0-9-]+)\)/g;

test("the grey labels of the list and the settings are 13 px and not in t3", () => {
  for (const sel of ["html.th-clean .sgroup-h", "html.th-clean .gcount", "html.th-clean .setnav-gt", "html.th-clean .theme-badge",
    "html.th-clean.th-clean-detail #list .sgroup-h", "html.th-clean.th-clean-detail #list .sgroup-h .gcount"]) {
    const r = rule(sel);
    assert.equal(last(r, SIZE), "--c-fs-13", sel);
    assert.notEqual(last(r, COLOR), "--c-t3", sel);
  }
  assert.match(rule("html.th-clean .gcount"), /background: none/, "a plain number: t2 on the 5% plate over the grey panel was under 4.5:1");
  assert.equal(last(rule("html.th-clean .theme-badge"), COLOR), "--c-t1", "on its 10% plate t2 is under 4.5:1");
});

test("the 80–95% share of a usage limit is text: 4.5:1 and better on the grey panel and the card, in light and in dark", () => {
  assert.match(rule('html.th-clean .clean-lim .limseg[data-tone="warn"] .limpct'), /color: var\(--c-warn-text\)/);
  const m = /--c-warn-text: light-dark\((#[0-9a-f]{6}), var\(--warning\)\)/.exec(css);
  assert.ok(m, "--c-warn-text");
  const dark = hex([...palette.matchAll(/--warning: (#[0-9a-f]{6});/g)][1][1]);
  for (const bg of LIGHT) assert.ok(ratio(hex(m[1]), bg) >= 4.5, `light over ${bg}`);
  for (const bg of DARK) assert.ok(ratio(dark, bg) >= 4.5, `dark over ${bg}`);
});
