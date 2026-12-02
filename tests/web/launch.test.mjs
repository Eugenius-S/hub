// A click on a .md link on this computer opens the file in its app (modules/web/static/js/launch.js); everything else
// keeps the link as it was.
import test from "node:test";
import assert from "node:assert/strict";
import { launchFor, launchTarget } from "../../modules/web/static/js/launch.js";

const ON = { features: ["files.open_md_in_app"], hostname: "127.0.0.1", filesPort: 8788 };
const click = (more = {}) => ({ button: 0, defaultPrevented: false, ...more });
const open = (q) => `http://127.0.0.1:8788/open?${q}`;

test("a link from a path in the text: the path, the session folder and the session go to the server", () => {
  assert.deepEqual(launchFor(click(), open("path=docs%2Fplan.md&cwd=%2Fw%2Fproj&line=3&session=dev"), ON),
                   { path: "docs/plan.md", cwd: "/w/proj", session: "dev" });
  assert.deepEqual(launchFor(click(), open("path=%2Fw%2Fproj%2FREADME.markdown"), ON), { path: "/w/proj/README.markdown" });
});

test("a link the server already resolved: the root and the path in it, spaces, \"!\" and Cyrillic too", () => {
  const rel = "My notes ! 1/отчёт по задаче.md";
  const href = `http://127.0.0.1:8788/#/proj/${rel.split("/").map(encodeURIComponent).join("/")}?line=12`;
  assert.deepEqual(launchFor(click(), href, ON), { root: "proj", path: rel });
  assert.deepEqual(launchTarget("http://127.0.0.1:8788/#/D%3A/notes/a.md", "127.0.0.1", 8788), { root: "D:", path: "notes/a.md" });
});

test("not a .md file or not a link into Files: the link works as before", () => {
  assert.equal(launchFor(click(), open("path=run.cmd"), ON), null);
  assert.equal(launchFor(click(), open("path=notes.md.cmd"), ON), null);
  assert.equal(launchFor(click(), "http://127.0.0.1:8788/#/proj/docs", ON), null);
  assert.equal(launchFor(click(), "http://127.0.0.1:8787/open?path=a.md", ON), null, "the page's own port");
  assert.equal(launchFor(click(), "https://example.com/a.md", ON), null);
  assert.equal(launchFor(click(), "http://127.0.0.1:8788/#/proj/%E0%A4%A.md", ON), null, "a broken escape");
  assert.equal(launchFor(click(), "", ON), null);
});

test("off, from a phone or another computer, a modifier key or another button: the link works as before", () => {
  const href = open("path=docs%2Fplan.md");
  assert.equal(launchFor(click(), href, { ...ON, features: [] }), null);
  assert.equal(launchFor(click(), href.replace("127.0.0.1", "100.64.0.7"), { ...ON, hostname: "100.64.0.7" }), null);
  for (const k of ["metaKey", "ctrlKey", "shiftKey", "altKey"]) assert.equal(launchFor(click({ [k]: true }), href, ON), null, k);
  assert.equal(launchFor(click({ button: 1 }), href, ON), null);
  assert.equal(launchFor(click({ defaultPrevented: true }), href, ON), null);
  assert.deepEqual(launchFor(click(), href.replace("127.0.0.1", "localhost"), { ...ON, hostname: "localhost" }), { path: "docs/plan.md" });
});
