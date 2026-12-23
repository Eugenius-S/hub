// Sooner than the finished text: that one comes about two seconds after the words, the live words — in half a second. Once
// the person is silent and the live words have settled, a plain request is done at once, and any other goes to the small
// model ahead of time; the finished text confirms it or, if it says something else, takes it back.
const PAUSE = 250;     // ms of silence
// ms the live words stay the same: for a request that is clear, for a name only alike, for a name that may go on
// ("shop-site…"), and for the model — the rest of the words may still be on its way
const CLEAR = 80, ALIKE = 300, LONGER = 550, ASK = 300;
const LOOK = 40;
const TRIES = 2;       // requests to the model ahead of time for one phrase

// quiet() — ms of silence (absent: nothing is done ahead); read(text) → a plain request or null; act(got) → its key;
// ask(text) → its number, or 0
export function createSoon({ quiet, read, act, ask, drop }) {
  let text = "", timer = 0, since = 0, done = null, sent = null, tries = 0;
  function look() {
    timer = 0;
    const still = quiet(), steady = performance.now() - since;
    if (still < PAUSE) { timer = setTimeout(look, LOOK); return; }
    const got = read(text);
    if (got) {
      if (got.wait) return;   // free words, or a name to ask about: the finished text says
      if (steady < (got.longer ? LONGER : got.sure ? CLEAR : ALIKE)) { timer = setTimeout(look, LOOK); return; }
      if (done?.key !== got.key) done = { key: got.key, no: act(got) };
      return;
    }
    if (tries >= TRIES || sent?.text === text) return;
    if (steady < ASK) { timer = setTimeout(look, LOOK); return; }
    if (sent) drop(sent.no);
    const no = ask(text);
    if (no) { tries += 1; sent = { text, no }; }
  }
  return {
    live(next) {
      if (!quiet || next === text) return;
      text = next; since = performance.now();
      timer ||= setTimeout(look, CLEAR);
    },
    // the finished text → what was done ahead by its live words: { done, sent }, each null when there is none
    final() { const was = { done, sent }; this.reset(); return was; },
    reset() { clearTimeout(timer); timer = 0; text = ""; done = sent = null; tries = 0; },
  };
}
