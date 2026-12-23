// Where the plate of voice control lies (modules/web/bundled/dive/spot.js): over the page, off the header, the field and the cards.
import test from "node:test";
import assert from "node:assert/strict";
import { spot } from "../../modules/web/bundled/dive/spot.js";

const area = { left: 300, right: 1300, top: 0, bottom: 800 }, size = { width: 400, height: 44 };
const box = (left, top, right, bottom) => ({ left, top, right, bottom });
const head = box(300, 0, 1300, 56), field = box(300, 680, 1300, 800);

test("under the header, in the middle", () => {
  const p = spot({ area, size, busy: [head, field] });
  assert.equal(p.x, 800);
  assert.ok(p.y >= 56 && p.y < 90, String(p.y));
});
test("a card there: past the card", () => assert.ok(spot({ area, size, busy: [head, field, box(320, 60, 1280, 300)] }).y >= 300));
test("the place it has is kept while it is free, and left when it is not", () => {
  const was = { x: 800, y: 400 };
  assert.equal(spot({ area, size, busy: [head, field], was }).y, 400);
  assert.notEqual(spot({ area, size, busy: [head, field, box(320, 380, 1280, 480)], was }).y, 400);
});
test("no free place: where it covers least, still inside", () => {
  const p = spot({ area, size, busy: [head, field, box(300, 56, 1300, 640)] });
  assert.ok(p.y >= 600 && p.y + 64 <= 800, String(p.y));
});
test("from the bottom on a phone's list", () => {
  assert.ok(spot({ area: box(0, 40, 390, 760), size: { width: 374, height: 44 }, busy: [], from: "bottom" }).y > 650);
});
