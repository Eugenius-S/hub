// The live waveform of a recording (wave.js): levels, bar heights, listening to the core recorder's stream and the lifecycle
// of the canvas.
// No browser: the page is a handful of stubs.
import test from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import path from "node:path";

const WAVE = pathToFileURL(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean", "wave.js")).href;
const { levelOf, barHeight, mountWave } = await import(WAVE);

const block = (amp) => Uint8Array.from({ length: 512 }, (_, i) => 128 + Math.round(Math.sin(i / 3) * amp * 128));

test("silence is level 0 and still a visible bar, a loud voice is full height", () => {
  assert.equal(levelOf(block(0)), 0);
  assert.equal(barHeight(0), 4);
  assert.equal(barHeight(levelOf(block(0.5))), 24);
  const quiet = levelOf(block(0.01)), loud = levelOf(block(0.2));
  assert.ok(quiet < loud && barHeight(quiet) < barHeight(loud));
});

// a page with a recording strip: the clock node, a host, a fake audio context and a manual frame clock
function page({ calm = false, strip = true } = {}) {
  const w = { frames: [], closed: 0, opened: 0, inserted: [], level: 128 };
  const clock = { before: (n) => { w.inserted.push(n); n.isConnected = true; } };
  const canvas = { width: 0, height: 0, getContext: () => ({ setTransform() {}, clearRect() {}, beginPath() {}, roundRect() {}, rect() {}, fill() {}, set fillStyle(v) {} }) };
  const host = { className: "", isConnected: false, nextSibling: null, setAttribute() {}, append() {}, remove() { host.isConnected = false; } };
  globalThis.document = { createElement: (t) => (t === "canvas" ? canvas : host), querySelector: () => (w.strip ? clock : null) };
  w.strip = strip;
  globalThis.window = { devicePixelRatio: 2, AudioContext: class {
    constructor() { this.state = "running"; w.opened++; }
    resume() { return Promise.resolve(); }
    close() { w.closed++; return Promise.resolve(); }
    createAnalyser() { return { fftSize: 0, getByteTimeDomainData: (b) => b.fill(w.level) }; }
    createMediaStreamSource() { return { connect() {}, disconnect() {} }; }
  } };
  globalThis.matchMedia = () => ({ matches: calm });
  globalThis.performance = { now: () => w.now };
  globalThis.getComputedStyle = () => ({ color: "#000" });
  globalThis.requestAnimationFrame = (f) => { w.frames.push(f); return w.frames.length; };
  globalThis.cancelAnimationFrame = () => {};
  const track = { readyState: "live" };
  w.track = track;
  w.stream = { getAudioTracks: () => [track] };
  w.mic = w.stream;   // what the core's recorder holds open (micStream)
  w.micStream = () => w.mic;
  w.now = 0;
  w.step = (ms = 100) => { w.now += ms; const f = w.frames.shift(); f?.(w.now); };
  return w;
}

test("the wave listens to the stream the core's recorder opened, once", () => {
  const w = page();
  const wave = mountWave(() => true, w.micStream);
  wave.sweep();
  assert.equal(w.opened, 1, "one analysis context for the recording");
  assert.equal(w.inserted.length, 1, "the canvas stands before the clock");
  wave.sweep();
  assert.equal(w.opened, 1, "a second sweep does not start a second run");
});

test("the strip's last 4 bars are pale (28%), the others are full", () => {
  const w = page({ calm: true });
  const drawn = [];
  const g = { globalAlpha: 1, setTransform() {}, clearRect() {}, beginPath() {}, rect() {}, fill() {}, set fillStyle(v) {},
    roundRect(x) { drawn.push([x, g.globalAlpha]); } };
  const canvas = { width: 0, height: 0, getContext: () => g };
  const make = document.createElement;
  document.createElement = (t) => (t === "canvas" ? canvas : make(t));
  mountWave(() => true, w.micStream).sweep();
  const seen = drawn.filter(([x]) => x < 54);   // the 15th bar waits beyond the right edge to glide in
  assert.equal(seen.length, 14);
  const pale = seen.filter(([, a]) => a === 0.28).map(([x]) => x);
  assert.deepEqual(pale, [40, 44, 48, 52], "the last four, at the right");
  assert.equal(seen.filter(([, a]) => a === 1).length, 10);
  assert.equal(g.globalAlpha, 1, "the opacity is put back after the bars");
});

test("a strip before the microphone is open stays low and listens from the moment the stream is live", () => {
  const w = page();
  w.mic = null;
  const wave = mountWave(() => true, w.micStream);
  wave.sweep();
  assert.equal(w.opened, 0, "no stream yet: nothing is opened");
  assert.equal(w.inserted.length, 1, "the canvas already stands before the clock");
  w.step();
  assert.equal(w.opened, 0);
  w.mic = w.stream;
  w.step();
  assert.equal(w.opened, 1, "the stream opened: one analysis context");
  w.step();
  assert.equal(w.opened, 1, "and not a second one on the next frame");
});

test("without a stream getter (an old caller) the wave stands and never touches the microphone", () => {
  const w = page();
  const wave = mountWave(() => true);
  wave.sweep();
  w.step(); w.step();
  assert.equal(w.opened, 0);
  assert.equal(w.inserted.length, 1);
});

test("the page hands Clean the recorder's stream; the theme does not wrap getUserMedia", async () => {
  const fs = await import("node:fs");
  const web = path.join(import.meta.dirname, "..", "..", "modules", "web", "static");
  const main = fs.readFileSync(path.join(web, "js", "main.js"), "utf8");
  assert.match(main, /registerClean\(hub, \{ micStream: \(\) => voiceNow\.stream \}\)/);
  assert.match(main, /import \{ V as voiceNow \} from "\.\/recorder\.js"/);
  for (const f of fs.readdirSync(path.join(web, "clean")).filter((f) => f.endsWith(".js")))
    assert.doesNotMatch(fs.readFileSync(path.join(web, "clean", f), "utf8"), /getUserMedia/, f);
});

test("the context is closed when the stream ends, and when the strip goes away", async () => {
  const w = page();
  const wave = mountWave(() => true, w.micStream);
  wave.sweep();
  w.step(); w.step();
  w.track.readyState = "ended";
  w.step();
  assert.equal(w.closed, 1);
  const w2 = page();
  const wave2 = mountWave(() => true, w2.micStream);
  wave2.sweep();
  w2.strip = false;
  wave2.sweep();
  assert.equal(w2.closed, 1);
});

test("reduced motion makes no audio context", async () => {
  const w = page({ calm: true });
  const wave = mountWave(() => true, w.micStream);
  wave.sweep();
  assert.equal(w.opened, 0);
  assert.equal(w.inserted.length, 1);
});

test("the theme off: nothing is started", async () => {
  const w = page();
  const wave = mountWave(() => false, w.micStream);
  wave.sweep();
  assert.equal(w.opened, 0);
  assert.equal(w.inserted.length, 0);
});

test("Clean stands the live wave before the clock: its own column, no drawn static wave", async () => {
  const fs = await import("node:fs");
  const css = fs.readFileSync(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean", "clean.css"), "utf8");
  assert.match(css, /\.composer\.rec \.recstrip > \.clean-wave \{ grid-area: 1 \/ 4;/);
  assert.match(css, /\.composer\.rec \.recstrip > \.t \{ grid-area: 1 \/ 5;/);
  assert.doesNotMatch(css, /--clean-wave|data-rec-clock\]::before/);
});

test("a field's recording button gets the same wave, smaller, inside the button; the strip wins when both are there", async () => {
  const w = page();
  const button = { appended: [], append(n) { this.appended.push(n); n.parentNode = this; n.isConnected = true; } };
  const asked = [];
  document.querySelector = (sel) => { asked.push(sel); return /dictate/.test(sel) ? button : null; };
  const wave = mountWave(() => true, w.micStream);
  wave.sweep();
  assert.equal(w.opened, 1, "the stream of the field's recording is analysed once");
  assert.equal(button.appended.length, 1, "the canvas stands inside the button");
  assert.equal(w.inserted.length, 0, "not before a clock: there is none");
  wave.sweep();
  assert.equal(button.appended.length, 1, "a second sweep keeps the canvas where it is");
  // the button is rebuilt without the canvas (the core repaints it): the canvas comes back
  button.appended[0].parentNode = null;
  wave.sweep();
  assert.equal(button.appended.length, 2);
  // the composer starts recording: the strip takes over and the button's run ends
  w.strip = true;
  document.querySelector = () => ({ before: (n) => { w.inserted.push(n); n.isConnected = true; } });
  wave.sweep();
  assert.equal(w.closed, 1, "the field's run is closed");
  assert.equal(w.inserted.length, 1, "the strip got its own canvas");
});

test("Clean stands the same live wave in a field's recording plate and keeps the static bars as the fallback", async () => {
  const fs = await import("node:fs");
  const css = fs.readFileSync(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean", "clean.css"), "utf8");
  assert.match(css, /\.btn\.round\.dictate\.mini\.stop > \.clean-wave \{ width: 30px; height: 14px;/);
  assert.match(css, /\.btn\.round\.dictate\.mini\.stop:has\(> \.clean-wave\)::before \{ display: none; \}/);
  assert.match(css, /\.btn\.round\.dictate\.mini\.stop::before \{ content: ""; width: 21px;/);
});
