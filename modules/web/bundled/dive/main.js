// Voice control of the page (spec d4041261): the person speaks, the hub opens, searches, scrolls and puts words into a
// field, and a strip over the page shows every moment who is in control. On by default where the build has the ears
// (GET /api/dive); the microphone is turned on only by the person's press.
//
// What was heard goes: the first sound → everything freezes (and a send is cancelled); the live words → "stop"; the finished
// phrase → the page's own phrases, then the parts attached (remarks with pictures), then the small model; its plan → steps.
import { acts, fieldFree } from "/static/js/pageacts.js";
import { go } from "/static/js/dialogs.js";
import { S } from "/static/js/state.js";
import { setLiveKey } from "/static/js/livekey.js";
import { createCloud } from "./cloud.js";
import { createEars } from "./ears.js";
import { context, intend } from "./intents.js";
import { createPhrases, plain } from "./phrases.js";
import { createRunner } from "./plan.js";
import { attachSend } from "./send.js";
import { attach as remarks } from "./shots.js";
import { NAME, said, undone } from "./words.js";

const NARROW = matchMedia("(max-width: 760px)"), TOUCH = matchMedia("(pointer: coarse)");
const MODIFIERS = new Set(["Shift", "Control", "Alt", "Meta", "CapsLock", "Fn"]);
const LOOK = 250;            // ms the light stands on the target before the step, so that the eye finds it
const SILENT = 3000;         // ms after the person fell silent: no words came — the frozen plan is stopped
const TYPING = 2000;         // ms since the last key: the person is typing, the page is not theirs to lose
const IDLE = 5 * 60_000;     // ms with nothing said to the hub: the microphone goes off by itself

export function createDive(hub, { ears = createEars, parts = [attachSend] } = {}) {
  const t = hub.t, words = createPhrases(t);
  let on = false, first = true, heard = "", note = null, last = null;
  let no = 0, closed = 0, starts = 0, stopped = 0;   // phrases and beginnings of speech; those up to the last stop are closed
  let doubt = false, talking = false, silent = 0, idle = 0, typed = 0;
  const asked = new Map();     // phrase number → { text, focus }
  let question = null;         // { yes(), names?: (name) → void }
  let focus = "", draft = null;   // the session last spoken of; the draft put by voice: { name, text, files? }
  const named = (name) => NAME + name + NAME;

  // the light and the pointer on what the step is about to touch
  async function near(step) {
    const target = step.target?.();
    if (!target) return cloud.aim(null);
    target.scrollIntoView?.({ block: "nearest" });
    await cloud.aim(target);
    await new Promise((r) => setTimeout(r, LOOK));
  }
  const runner = createRunner({
    async approach(step) {
      await near(step);
      await step.hold?.();
    },
    changed(st) {
      if (!on) return;
      if (st.mode === "done" || st.mode === "stopped") first = false;
      if (st.mode === "done" || st.mode === "stopped") note = null;
      draw();
      const end = st.mode === "done" && st.results.at(-1);
      if (end?.id === "collect") draft = { name: end.step.name, text: S.drafts[end.step.name], files: [...(S.pending[end.step.name] || [])] };   // the remarks put into a field
      if (end && draft && ["write", "collect"].includes(end.id)) say({ line: t("web.dive.send_ready", { name: named(draft.name) }), more: t(sendable() ? "web.dive.send_how" : "web.dive.send_press"), stay: true });
    },
  });
  const cloud = createCloud({ el: hub.el, t, onStop: stop, onOff: micPress, onName: pick });
  const mic = ears({ speech, live, final, plan, over: (why) => turn(false, why) });
  const sendable = () => attached.some((p) => p.send && p.ready());

  // --- what the strip shows: the runner's state, else a line of our own, else what is being heard
  function draw() {
    if (!on) return;
    const st = runner.state();
    const quiet = { mode: "listening", word: t("web.dive.listening"), sign: "wave", line: "", more: "" };
    const view = (narrow) => {
      const own = said(t, st, { first, narrow, touch: TOUCH.matches });
      const hearing = heard && !own?.act ? { ...quiet, line: heard, hear: true } : null;
      return (own?.act && own) || (!note && own?.stay && own) || hearing || note || own || quiet;
    };
    cloud.show(view(NARROW.matches));
    for (const p of attached) p.show?.(view(true));   // the small window of remarks is as narrow as a phone
  }
  // a line of the strip: an answer goes out by itself, `stay` — it stands until the next request; press — the second line is
  // a button; aside — nobody asked for it now: it does not cover a question or the outcome of a stop
  function say({ line, more = "", stay = false, mode = "answer", aim = null, press = null, aside = false }) {
    if (aside && (question || ["acting", "frozen", "stopped"].includes(runner.state().mode))) return;
    last = { line, more, stay, mode, press };
    note = { mode, word: t(mode === "ask" ? "web.dive.ask" : "web.dive.answer"), sign: "wave", line, more, stay, press };
    draw();
    if (aim) cloud.aim(aim);
  }
  const tell = (key, args = {}) => say({ line: t(`web.dive.${key}`, { ...args, ...(args.name ? { name: named(args.name) } : {}) }) });
  function ask(line, more, yes, names) { say({ line, more, mode: "ask", stay: true }); question = { yes, names }; }
  function pick(name) {
    if (question?.names) { const q = question; question = null; note = null; q.names(name); } else go(name);
  }

  // --- stopping
  function stop() {
    // what was said before the stop and has not come as text yet may come later and look like the next phrase
    doubt = doubt || talking;
    closed = no; stopped = starts; asked.clear(); question = null; heard = "";
    note = null;
    if (!runner.stop()) draw();
  }

  // --- hearing
  function speech(start) {
    talking = start;
    clearTimeout(silent);
    if (start) { starts += 1; heard = ""; runner.freeze(); for (const p of attached) p.speech?.(true); return; }
    for (const p of attached) p.speech?.(false);
    silent = setTimeout(() => { if (runner.state().mode === "frozen" && !asked.size) runner.stop(); }, SILENT);
  }
  function live(text) {
    heard += text;
    if (words.stops(heard)) { stop(); heard = ""; doubt = true; return; }   // its own finished text is still to come
    draw();
  }
  function final(text) {
    clearTimeout(silent);
    heard = "";
    if (!text) return runner.thaw();
    if (doubt) {   // the tail of what a stop closed: not a request, unless it was said after the stop
      doubt = false;
      if (words.stops(text) || starts <= stopped) return draw();
      return tell("again");
    }
    if (words.stops(text)) return stop();
    awake();
    const kind = words.kind(text);
    if (kind) return own[kind](text);
    if (words.refuses(text)) { runner.stop(); question = null; }
    const p = { no: ++no, text, at: Date.now() };
    for (const part of attached) {
      const got = part.phrase?.(p);
      if (got === true) return runner.thaw();
      if (Array.isArray(got)) return run(got);
    }
    asked.set(p.no, { text });
    heard = text; draw();
    mic.ask(p.no, text, context(t, { focus, notes: attached.some((x) => x.notes?.()) }, text)).then((r) => {
      if (r?.error && asked.delete(p.no)) { heard = ""; tell("why_failed"); }
    });
  }
  const own = {
    off: () => turn(false),
    undo: () => undo(),
    resume() { note = null; const r = runner.resume(); if (r === "unknown") draw(); else if (r === "nothing") tell("nothing"); },
    yes() { const q = question; question = null; if (q?.yes) { note = null; q.yes(); } else runner.thaw(); },
    no() { question = null; note = null; if (!runner.stop()) draw(); },
    send(text) {
      if (question?.glued) return own.yes();
      if (!draft || S.drafts[draft.name] !== draft.text || S.cur?.name !== draft.name) return tell("nothing_to_send");
      const by = attached.find((p) => p.send);
      if (!by?.ready()) return tell("send_press");
      by.send(draft, text);
    },
  };

  // --- the plan of the small model
  function plan({ no: n, steps }) {
    const was = asked.get(n);
    if (!was || n <= closed) return;
    asked.delete(n);
    heard = "";
    for (const part of attached) {
      const mine = part.plan?.(steps, was.text);
      if (mine) return run(mine);
    }
    const got = intend(steps, was.text, { focus });
    if (got.ignore) { runner.thaw(); return draw(); }
    if (got.about) focus = got.about;
    if (got.steps) return run(got.steps, got.draft && was.text);
    runner.thaw();
    if (got.undo) return undo();
    if (got.repeat) return last ? say(last) : tell("nothing");
    if (got.whom) return whom(got, was.text);
    if (got.answer === "waiting") return say({ line: t("web.dive.wait_one", { names: got.names.map(named).join(", ") }) });
    if (got.answer === "status") return say({ line: t("web.dive.status", { name: named(got.names[0]), text: got.text }) });
    tell(got.say, got.args);
    if (got.aim) cloud.aim(got.aim);
  }
  function whom(got, text) {
    if (!got.names.length) return tell("clarify");
    ask(t("web.dive.whom"), t("web.dive.whom_more", { names: got.names.map(named).join(", ") }), null,
      (name) => { focus = name; run([acts.open(name), acts.write(name, got.whom)], text); });
  }
  function run(steps, spoken = "") {
    const begin = () => {
      note = null;
      const put = steps.find((s) => s.id === "write");
      if (put) {
        draft = { name: put.name, text: put.text };
        if (spoken && words.glued(put.text)) runner.start([...steps, glued(put)]);
        else runner.start(steps);
      } else runner.start(steps);
      runner.thaw();
    };
    if (Date.now() - typed > TYPING) return begin();
    runner.thaw();
    ask(t("web.dive.typing"), t("web.dive.typing_more"), begin);
  }
  // "… send" at the end of the dictated words: they are all in the field, the word goes only by the person's answer
  function glued(put) {
    let done = false;
    const extra = words.glued(put.text);
    return { id: "write", name: put.name, text: put.text, check: () => done, undo: () => "undone",
      run() {
        done = true;
        setTimeout(() => {
          ask(t("web.dive.glued"), t("web.dive.glued_more"), () => {
            if (S.drafts[put.name] !== put.text) return tell("page_changed");
            const cut = put.text.replace(new RegExp(`(?:[\\s.,!?]*[\\p{L}\\p{N}]+){${extra}}[\\s.,!?]*$`, "u"), "");
            runner.start([{ ...acts.write(put.name, cut), guard: () => S.drafts[put.name] === put.text, undo: () => "kept" }]);
            draft = { name: put.name, text: cut };
          });
          question.glued = true;
        });
      } };
  }
  function undo() {
    const r = runner.undo();
    say({ line: r ? undone(t, r) : t("web.dive.nothing") });
    return r;
  }

  // --- the person's own hand on the page: the hub lets go at once, and their press goes on as usual
  function hand(e) {
    if (cloud.owns(e.target)) return;
    if (e.type === "keydown") {
      if (MODIFIERS.has(e.key) || e.key === "Escape") return;
      typed = Date.now();
    }
    if (runner.busy()) stop();
  }
  // Esc takes the hands off the page and drops the words being said; with nothing to stop it is the page's own (main.js
  // keeps it from stopping a session's turn or closing a card while the strip is on)
  function esc(e) {
    if (e.key !== "Escape" || !(runner.busy() || talking || asked.size || question)) return;
    e.preventDefault(); e.stopImmediatePropagation();
    stop();
  }
  const HANDS = ["pointerdown", "wheel", "touchmove", "keydown"];
  // only while it can be seen: another tab, a minimised window — nothing is heard, back here it goes on
  const seen = () => mic.hear(document.visibilityState === "visible" || attached.some((p) => p.seen?.()));
  function awake() { clearTimeout(idle); idle = setTimeout(() => turn(false, "quiet"), IDLE); }

  function up() {
    first = true;
    addEventListener("keydown", esc, true);
    for (const k of HANDS) addEventListener(k, hand, { capture: true, passive: true });
    document.addEventListener("visibilitychange", seen);
    cloud.on();
  }
  function down() {
    removeEventListener("keydown", esc, true);
    for (const k of HANDS) removeEventListener(k, hand, { capture: true });
    document.removeEventListener("visibilitychange", seen);
    cloud.off();
  }
  // the microphone is off and the strip says why; it goes away by itself, or its microphone turns everything on again
  let leaving = 0;
  function why(code) {
    cloud.on();
    const line = t(`web.dive.why_${code}`);
    cloud.show({ mode: "off", word: t("web.dive.off"), sign: "none", line, more: t("web.dive.turn_on") });
    clearTimeout(leaving);
    leaving = setTimeout(function go() { if (on) return; if (Date.now() - typed < TYPING) { leaving = setTimeout(go, TYPING); return; } cloud.off(); }, code === "quiet" ? 10_000 : 20_000);
  }
  function micPress() { turn(!on); }

  async function turn(next, code = "") {
    if (next === on) return;
    on = next;
    clearTimeout(leaving);
    if (!on) {
      runner.stop(); runner.rest(); clearTimeout(idle); clearTimeout(silent);
      asked.clear(); question = null; note = null; heard = ""; talking = doubt = false; draft = null; closed = no;
      mic.stop();
      for (const p of attached) p.off?.();
      down();
      if (code) why(code);
      return;
    }
    up();
    cloud.show({ mode: "listening", word: t("web.dive.connecting"), sign: "none", line: "", more: "" });
    const bad = await mic.start();
    if (!on) return;
    if (bad) return turn(false, bad === "off" ? "" : bad);
    awake(); seen(); draw();
  }

  const dive = { t, hub, acts, tell, redraw: draw, beginnings: () => starts, heardUntil: () => mic.until?.() ?? performance.now(), fieldFree, runner, cloud, say, ask, run, stop, undo, turn, pick, seen, named, words, context, get on() { return on; }, get draft() { return draft; },
    // sessions whose name is in the words, by the list's own names
    names: (text) => { const p = ` ${plain(text)} `; return (S.snap?.sessions || []).map((s) => s.name).filter((n) => p.includes(` ${plain(n)} `)); },
    hear: { speech, live, final, plan } };   // what the ears call: a test speaks through it
  const attached = parts.map((attach) => attach(dive, hub));
  return dive;
}

export let dive = null;
export default async function register(hub) {
  dive = createDive(hub, { parts: [attachSend, remarks] });
  // a machine where it cannot start still has the button when the reason is the person's to mend (a sign-in, Codex itself)
  let can = { ok: false, why: "failed" };
  try { can = await (await fetch("/api/dive")).json(); } catch { return; }
  if (!can.ok && can.why === "no_ears") return;
  // switched off in Settings, the page reloads without the plugin: the button, the strip and the microphone go with it
  setLiveKey({ label: hub.t("web.dive.key"), icon: "wave", press: () => dive.turn(!dive.on) });
}
