// The live waveform of a voice recording in Clean (the composer strip). The core's recorder (js/recorder.js) opens the
// microphone; main.js hands Clean a getter of that stream (micStream), so the theme listens to the same stream and never
// opens the microphone a second time. While a recording strip with the clock [data-rec-clock] is on the page, a 54×24
// canvas stands before the clock and shows the level of that stream: 14 bars (2 wide, step 4, radius 1) glide left, the
// newest enters at the right; the last 4 are pale (28% opacity), as in the design. A strip that shows before the stream is open listens from the moment it is. When the stream
// ends or the strip is gone, the loop stops and the audio context is closed. With reduced motion the bars stand still at
// half height and no audio context is made at all (the core's own timer keeps counting).
//
// The strip is rebuilt by the core from time to time and the clock text is rewritten every 500 ms, so
// the canvas lives in its own host node that is put back before the clock after every rebuild (sweep), never inside .t.
//
// A field's microphone that records (the question card's own answer, the feed search: .btn.dictate.mini.stop) gets the same
// wave in a smaller size, 8 bars 14 high that step left whole (no glide: none is cut by the plate's edge), inside the button:
// it looks like the composer's recording and follows the same stream.

const STEP = 4, H = 24, MIN = 4;   // bar 2 wide, step 4, r1; the strip: 14 bars 54×24
const EVERY = 80;   // ms between two new bars: 14 bars are about a second of sound
export const PALE = 0.28;   // the strip's last bars are drawn at this opacity, as in the design
// where a wave stands: the strip before the clock, or inside a field's recording button; the width follows from the bars;
// pale — how many of the last bars of the strip are pale
const KINDS = [
  { sel: "form.composer.rec .recstrip > .t[data-rec-clock]", bars: 14, h: H, min: MIN, pale: 4,
    glide: true, put: (at, host) => at.before(host), placed: (at, host) => host.nextSibling === at },
  { sel: ".btn.round.dictate.mini.stop", bars: 8, h: 14, min: 3,   // no glide: every bar stands whole inside the plate
    put: (at, host) => at.append(host), placed: (at, host) => host.parentNode === at },
];
const widthOf = (bars) => (bars - 1) * STEP + 2;

// level of a block of samples in 0..1: -60 dB is silence, -18 dB a loud voice; the low end is never zero (MIN px)
export const levelOf = (buf) => {
  let sum = 0;
  for (let i = 0; i < buf.length; i++) { const v = (buf[i] - 128) / 128; sum += v * v; }
  const db = 20 * Math.log10(Math.sqrt(sum / buf.length) || 1e-6);
  return Math.min(1, Math.max(0, (db + 60) / 38));
};
export const barHeight = (level, h = H, min = MIN) => min + Math.round(level * (h - min));

// on — whether Clean is the theme; micStream — the core recorder's current microphone stream (null when none is open)
export function mountWave(on, micStream = () => null) {
  const live = (s) => !!s && typeof s.getAudioTracks === "function" && s.getAudioTracks().some((t) => t.readyState === "live");
  const mic = () => { try { return micStream(); } catch { return null; } };

  let run = null;   // {kind, host, canvas, ctx, an, buf, raf, bars, at, calm, tint, w}
  const calm = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

  function draw(r, now) {
    const g = r.canvas.getContext("2d");
    const k = r.canvas.width / r.w, H = r.kind.h;
    g.setTransform(k, 0, 0, k, 0, 0);
    g.clearRect(0, 0, r.w, H);
    if (now - r.tintAt > 500) { r.tint = getComputedStyle(r.host).color; r.tintAt = now; }
    g.fillStyle = r.tint;
    const slide = r.calm || !r.kind.glide ? 0 : Math.min(1, (now - r.at) / EVERY) * STEP;   // the row glides left between two new bars
    const edge = (r.kind.bars - (r.kind.pale || 0)) * STEP;   // from this x on, the bars are pale
    for (let i = 0; i < r.bars.length; i++) {
      const h = r.bars[i], x = i * STEP - slide;
      // a gliding bar fades from full to pale over one step, so no bar flips at the edge
      g.globalAlpha = !r.kind.pale || x <= edge - STEP ? 1 : x >= edge ? PALE : 1 - (1 - PALE) * (x - edge + STEP) / STEP;
      g.beginPath();
      if (g.roundRect) g.roundRect(x, (H - h) / 2, 2, h, 1); else g.rect(x, (H - h) / 2, 2, h);
      g.fill();
    }
    g.globalAlpha = 1;
  }

  function frame(now) {
    const r = run;
    if (!r) return;
    if (!r.host.isConnected && !document.querySelector(r.kind.sel)) return stop();   // the strip is gone
    if (r.stream && !live(r.stream)) return stop();   // the recording ended
    if (!r.stream && !r.calm) listen(r);   // the strip came before the microphone was open: listen from the moment it is
    if (r.an && now - r.at >= EVERY) {
      let level = 0;
      try {
        if (r.ctx.state === "running") { r.an.getByteTimeDomainData(r.buf); level = levelOf(r.buf); }
      } catch { level = 0; }
      r.bars.push(barHeight(level, r.kind.h, r.kind.min));
      r.bars.shift();
      r.at = now;
    }
    draw(r, now);
    r.raf = requestAnimationFrame(frame);
  }

  function stop() {
    const r = run;
    run = null;
    if (!r) return;
    cancelAnimationFrame(r.raf);
    try { r.src?.disconnect(); } catch { /* already gone */ }
    r.ctx?.close?.().catch?.(() => {});
    r.host.remove();
  }

  function start(at, kind) {
    const host = document.createElement("span");
    host.className = "clean-wave";
    host.setAttribute("aria-hidden", "true");
    const canvas = document.createElement("canvas");
    const dpr = Math.min(3, Math.max(1, window.devicePixelRatio || 1));
    const w = widthOf(kind.bars);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(kind.h * dpr);
    host.append(canvas);
    kind.put(at, host);
    const r = run = { kind, w, host, canvas, ctx: null, an: null, src: null, buf: null, raf: 0, stream: null, calm: calm(),
      bars: Array.from({ length: kind.bars + (kind.glide ? 1 : 0) }, () => kind.min), at: performance.now(), tint: "currentColor", tintAt: -1e9 };
    if (r.calm) {   // standing bars at half height, drawn once; no audio context
      r.bars = r.bars.map(() => kind.h / 2);
      draw(r, performance.now());
      r.raf = requestAnimationFrame(frame);
      return;
    }
    listen(r);
    r.raf = requestAnimationFrame(frame);
  }

  // one analysis context per run, made once the core's stream is live; a context that cannot be made leaves the bars low
  function listen(r) {
    const s = mic();
    if (!live(s)) return;
    r.stream = s;
    const AC = window.AudioContext || window.webkitAudioContext;
    try {
      try { r.ctx = new AC({ sinkId: { type: "none" } }); } catch { r.ctx = new AC(); }   // as the core does: nothing is played
      r.ctx.resume?.().catch?.(() => {});
      r.an = r.ctx.createAnalyser();
      r.an.fftSize = 512;
      r.src = r.ctx.createMediaStreamSource(s);
      r.src.connect(r.an);
      r.buf = new Uint8Array(r.an.fftSize);
    } catch { r.ctx?.close?.().catch?.(() => {}); r.ctx = r.an = r.src = null; }
  }

  return {
    // after every redraw of the page: a strip with a clock (or a field's recording button) gets the canvas, a rebuilt one gets it back
    sweep() {
      if (!on()) return stop();
      let at = null, kind = null;
      for (const k of KINDS) if ((at = document.querySelector(k.sel))) { kind = k; break; }
      if (!at) return stop();
      if (run && run.kind !== kind) stop();   // the strip and the field's button never record together; the other one took over
      if (!run) start(at, kind);
      else if (!kind.placed(at, run.host)) kind.put(at, run.host);
    },
    reset: stop,
  };
}
