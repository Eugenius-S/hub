// A lone "~" is "about" (~6 000 photos, ~$2), not a strikethrough: the page strikes text through only in the double form
// ~~text~~. Runs the page's own marked (vendor) with the extension of js/mdtilde.js. Browserless.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { onlyDoubleTilde } from "../../modules/web/static/js/mdtilde.js";

const root = path.join(import.meta.dirname, "..", "..", "modules", "web");
const ctx = { module: { exports: {} } };
ctx.exports = ctx.module.exports;
vm.runInNewContext(fs.readFileSync(path.join(root, "vendor", "marked.min.js"), "utf8"), ctx);
const { Marked } = ctx.module.exports;
const render = (text, plain = false) => {
  const m = plain ? new Marked({ gfm: true, breaks: true }) : new Marked({ gfm: true, breaks: true }, onlyDoubleTilde);
  return m.parse(text);
};

const CARD = "wants ~6 000 photos of kids aged 6-17, one per child. I ran a trial on 32 photos (~$2): all passed; " +
  "cost ~$0.08-0.13 per photo, about ~5 working days.";

test("two single tildes in a paragraph strike nothing through", () => {
  assert.doesNotMatch(render(CARD), /<del>/);
  assert.match(render(CARD), /~6 000 photos/);
  assert.match(render(CARD), /\(~\$2\)/);
  assert.match(render(CARD), /~5 working days/);
});

test("the guard is real: marked as it is would strike the card through", () => {
  assert.match(render(CARD, true), /<del>/);
});

test("the double form still strikes through", () => {
  assert.match(render("keep ~~this~~ out"), /<del>this<\/del>/);
  assert.match(render("~~whole line~~"), /<del>whole line<\/del>/);
});

test("a single tilde next to a double one stays a character", () => {
  const html = render("about ~6 items, ~~old~~, about ~7");
  assert.match(html, /<del>old<\/del>/);
  assert.match(html, /about ~6 items/);
  assert.match(html, /about ~7/);
});

test("tildes in code and fences are untouched", () => {
  assert.match(render("run `a ~ b ~ c` now"), /<code>a ~ b ~ c<\/code>/);
  assert.match(render("~~~\nx ~ y ~ z\n~~~"), /<pre><code>x ~ y ~ z/);
});

test("markdown.js installs the extension", () => {
  const src = fs.readFileSync(path.join(root, "static", "js", "markdown.js"), "utf8");
  assert.match(src, /marked\.use\(onlyDoubleTilde\)/);
});
