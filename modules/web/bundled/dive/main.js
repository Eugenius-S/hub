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
import { release } from "./controls.js";
import { context, intend, obey, places, pressable, spoken, theirs } from "./intents.js";
import { createPhrases, plain, without } from "./phrases.js";
import { createRunner } from "./plan.js";
import { createQuick } from "./quick.js";
import { attachSend } from "./send.js";
import { attach as remarks } from "./shots.js";
import { createSoon } from "./soon.js";
import { createSounds } from "./sounds.js";
import { NAME, said, undone, unheard, which } from "./words.js";
import { trouble } from "./why.js";

const TOUCH = matchMedia("(pointer: coarse)");
const MODIFIERS = new Set(["Shift", "Control", "Alt", "Meta", "CapsLock", "Fn"]);
const LOOK = 150;            // ms the light stands on the target before the step, so that the eye finds it
const SILENT = 3000;         // ms after the person fell silent: no words came — the frozen plan is stopped
const TYPING = 2000;         // ms since the last key: the person is typing, the page is not theirs to lose
const TAIL = 8000;           // ms after the person fell silent: the text of those words may still come
const SOON = 600;            // ms: no text comes sooner than this after its words, so it is not of the words that ended just now
const PLAN = 20_000;         // ms for the small model to answer about a phrase
const ANSWER = 60_000;       // ms the strip's own question waits for a "yes": a later one is not about it
const IDLE = 5 * 60_000;     // ms with nothing said to the hub: the microphone goes off by itself

export function createDive(hub, { ears = createEars, parts = [attachSend], changed = () => {} } = {}) {
  const t = hub.t, words = createPhrases(t), quick = createQuick(t, createSounds(t));
  let on = false, first = true, heard = "", note = null, last = null;
  let no = 0, closed = 0, starts = 0, stopped = 0;   // phrases and beginnings of speech; those up to the last stop are closed
  let begun = [];              // stretches of speech whose text has not come yet: { from, to } (to 0 — still going on)
  let doubt = "", stoppedAt = 0;   // after a stop: "tail" — text of the words before it may still come, "word" — of the stop word itself
  let talking = false, quiet = 0, silent = 0, idle = 0, typed = 0, hands = 0, saidFrom = 0, round = 0;
  const asked = new Map();     // phrase number → { text, focus }
  let ahead = false;           // a request is done by its live words: the person has fallen silent already
  let question = null;         // { yes(), names?: (name) → void }
  let focus = "", draft = null;   // the session last spoken of; the draft put by voice: { name, text, files? }
  const named = (name) => NAME + name + NAME;

  // the light and the pointer on what the step is about to touch
  async function near(step) {
    const target = step.target?.();
    if (!target || step.swift) return cloud.aim(null);   // a plain request: what it opens is the answer by itself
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
      const end = st.mode === "done" && st.results.at(-1), no = st.mode === "stopped" && st.results.find((r) => r.step.refused);
      if (no) return say({ line: t("web.dive.press_only"), aim: no.step.target?.() });
      if (end?.id === "collect") draft = { name: end.step.name, text: S.drafts[end.step.name], files: [...(S.pending[end.step.name] || [])] };   // the remarks put into a field
      if (end && draft && ["write", "collect"].includes(end.id)) say({ line: t("web.dive.send_ready", { name: named(draft.name) }), more: t(sendable() ? "web.dive.send_how" : "web.dive.send_press"), stay: true });
    },
  });
  const cloud = createCloud({ el: hub.el, t, onStop: stop, onClose: shut, onName: pick });
  const mic = ears({ speech, live, final, plan, over: (why) => turn(false, why), names: spoken, level: (v) => cloud.level(v) });
  // a plain request by the live words, and any other sent to the model ahead of its finished text
  const soon = createSoon({ quiet: mic.quiet,
    read: (text) => (question || doubt || words.kind(text) || starts <= stopped ? null : request(text)),
    act(got) {
      const was = runner.state().no;
      awake(); closed = no; asked.clear(); ahead = true;
      try { obeyed(got, heard); } finally { ahead = false; }
      return runner.state().no === was ? 0 : runner.state().no;   // an answer or a question has begun no plan: nothing to take back
    },
    ask: (text) => (question || doubt || words.kind(text) || starts <= stopped || plain(text).split(" ").length < 2 || attached.some((p) => p.notes?.()) ? 0 : inquire(text, true)),
    drop: (n) => asked.delete(n), same: (a, b) => plain(a) === plain(b) });
  // somebody is speaking: a plan goes on only after the end of these words
  const thaw = () => { if (!talking) runner.thaw(); };
  const sendable = () => attached.some((p) => p.send && p.ready());

  // --- what the strip shows: the runner's state, else a line of our own, else what is being heard
  function draw() {
    if (!on) return;
    const st = runner.state();
    const quiet = { mode: "listening", word: t("web.dive.listening"), sign: "wave", line: "", more: "" };
    // what is being said is not printed: the wave shows that it is heard
    const view = () => {
      const own = said(t, st, { first, touch: TOUCH.matches });
      const thinking = !question && note?.no !== no && [...asked.values()].some((a) => !a.ahead) ? { mode: "thinking", word: t("web.dive.thinking"), sign: "dots", line: "", more: "", act: true } : null;
      return (own?.act && own) || (!note && own?.stay && own) || thinking || note || own || quiet;
    };
    cloud.show(view());
    for (const p of attached) p.show?.(view());
  }
  // a line of the strip: an answer goes out by itself, `stay` — it stands until the next request; press — the second line is
  // a button; aside — nobody asked for it now: it does not cover a question or the outcome of a stop
  function say({ line, more = "", stay = false, mode = "answer", aim = null, press = null, aside = false }) {
    if (aside && (question || ["acting", "frozen", "stopped"].includes(runner.state().mode))) return;
    last = { line, more, stay, mode, press };
    note = { mode, word: t(mode === "ask" ? "web.dive.ask" : "web.dive.answer"), sign: "wave", line, more, stay, press, no };
    draw();
    if (aim) cloud.aim(aim);
  }
  // why the voice went off or did not answer; a code without words of its own is a lost connection
  const reason = (code) => { const key = `web.dive.why_${code}`, line = t(key); return line === key ? t("web.dive.why_network") : line; };
  const tell = (key, args = {}) => say({ line: t(`web.dive.${key}`, { ...args, ...(args.name ? { name: named(args.name) } : {}) }) });
  function ask(line, more, yes, names) {
    say({ line, more, mode: "ask", stay: true });
    const q = question = { yes, names };
    if (yes) setTimeout(() => { if (question === q) { question = null; note = null; draw(); } }, ANSWER);
  }
  // which of the names said about as clearly: the answer is a name, said or pressed
  function choose(ids, go) {
    const all = places(), near = ids.map((id) => all.find((p) => p.id === id)).filter(Boolean);
    if (!near.length) return say(unheard(t, heard));
    const by = (title) => near.find((p) => p.title === title);
    ask(which(t, near.map((p) => p.title)), t("web.dive.which_more"), null, (title) => { if (by(title)) go(by(title).id); });
    question.said = (text) => { const id = quick.name(text, near); return near.find((p) => p.id === id)?.title || ""; };
    thaw();
  }
  function pick(name) {
    if (question?.names) { const q = question; question = null; note = null; q.names(name); } else go(name);
  }
  // the phrase is a name and nothing else: "billing", "to billing", also one the list writes in other letters; not a request
  // of its own ("open billing") and not a refusal ("not billing")
  const nots = new Set(["not", "don", "no", "without", ...t("web.dive.shot_say_not").split(",").map(plain)]);
  function bare(text, name) {
    const said = plain(text), own = plain(name), at = ` ${said} `.indexOf(` ${own} `);
    const words = (at < 0 ? said.split(" ").slice(0, -1) : ` ${said} `.replace(` ${own} `, " ").trim().split(" ")).filter(Boolean);
    return words.length < 2 && words.every((w) => w.length < 4 && !nots.has(w));
  }

  // --- stopping
  // words whose text has not come; what is older than TAIL was no speech
  function owed() {
    const old = Date.now() - TAIL;
    begun = begun.filter((b) => !b.to || b.to > old);
    return begun.length > 0;
  }
  // a text has come: it is of the first words, and of all that ended early enough to be a part of the same phrase
  function came() {
    owed();
    const first = begun[0], cut = Date.now() - SOON, left = begun.filter((b) => !b.to || (b !== first && b.to > cut));
    saidFrom = begun.filter((b) => !left.includes(b)).at(-1)?.from || Date.now();
    begun = left;
  }
  function stop() {
    // what was said before the stop and has not come as text yet may come later and look like the next phrase
    if (!doubt && owed()) doubt = "tail";
    begun = talking ? begun.slice(-1) : [];
    closed = no; stopped = starts; stoppedAt = Date.now(); asked.clear(); question = null; heard = "";
    note = null; soon.reset();
    if (!runner.stop()) draw();
  }

  // --- hearing
  function speech(start) {
    clearTimeout(silent);
    if (start) {
      if (doubt && !talking && Date.now() - Math.max(stoppedAt, quiet) > TAIL) doubt = "";   // the text it waited for never came
      talking = true; starts += 1; heard = "";
      begun.push({ from: Date.now(), to: 0 });
      soon.next(); runner.freeze(); for (const p of attached) p.speech?.(true);
      return;
    }
    talking = false; quiet = Date.now();
    if (begun.length) begun.at(-1).to = Date.now();
    for (const p of attached) p.speech?.(false);
    silent = setTimeout(() => { if (runner.state().mode === "frozen" && !asked.size) runner.stop(); }, SILENT);
  }
  function live(text) {
    heard += text;
    if (words.stops(heard)) { stop(); doubt = "word"; return; }   // its own finished text is still to come
    soon.live(heard);
  }
  // a request the page reads by itself: { do, key, … } or null
  function request(text) {
    const got = quick.read(text, { places: places(), controls: pressable(), theirs: theirs() });
    return got && { ...got, key: [got.do, got.id || "", got.want ?? "", got.do === "find" ? plain(text) : ""].join(" ") };
  }
  function obeyed(got, text) {
    if (got.do === "which") return choose(got.ids, (id) => obeyed({ do: "open", id }, text));
    const what = obey(got, text, { focus });
    for (const s of what.steps || []) s.swift = true;
    done(what, text);
  }
  function final(text) {
    clearTimeout(silent);
    heard = "";
    const before = soon.final(text), early = before.sent && asked.get(before.sent.no);
    if (early) asked.delete(before.sent.no);   // put back below, if these are the very words it was asked about
    if (!text) { came(); return thaw(); }
    // nothing was said since the stop: whatever comes now was said before it
    const late = starts <= stopped && Date.now() - stoppedAt < TAIL, was = doubt;
    came();
    if (was || late) {
      doubt = "";
      if (was === "word" && words.stops(text)) stoppedAt = 0;   // the stop's own words are here: what comes next was said after it
      if (words.stops(text)) return runner.busy() ? stop() : draw();
      // "stop the session": its first word has stopped the hub, the whole of it is a request
      if (was !== "word" || !words.begins(text)) return late || question ? draw() : tell("again");
    }
    if (words.stops(text)) return stop();
    if (before.done) {
      if (plain(before.done.text) === plain(text) || request(text)?.key === before.done.key) return;   // done already, by the live words
      if (before.done.no && runner.state().no === before.done.no) { if (runner.busy()) runner.stop(); runner.undo(); }   // it was the beginning of something else
    }
    runner.freeze();   // a text may come without its beginning heard: a send does not go under it either
    awake();
    const kind = words.kind(text);
    if (kind) return own[kind](text);
    if (words.refuses(text)) { runner.stop(); question = null; }
    if (question?.names) {
      const names = question.said ? [question.said(text)].filter(Boolean) : dive.names(text);
      if (names.length === 1 && (question.said || bare(text, names[0]))) return pick(names[0]);
    }
    const p = { no: no + 1, text, at: Date.now() };
    for (const part of attached) {
      const got = part.phrase?.(p);
      if (got === true) { question = null; return thaw(); }
      if (Array.isArray(got)) return run(got);
    }
    const got = request(text);
    if (got) return obeyed(got, text);
    if (early && plain(before.sent.text) === plain(text)) {   // the model has been reading these very words
      asked.set(before.sent.no, Object.assign(early, { ahead: false, text })); draw();
      if (early.plan) plan(early.plan);
      return;
    }
    inquire(text);
  }
  // to the small model; ahead — by the live words: its answer waits for the finished text
  function inquire(text, ahead = false) {
    const n = ++no;
    asked.set(n, { text, ahead, held: runner.busy() ? runner.state().no : 0 });
    if (!ahead) draw();
    setTimeout(() => lost(n, "failed"), PLAN);
    mic.ask(n, text, context(t, { focus, near: quick.near(text, places()), notes: attached.some((x) => x.notes?.()) }, text)).then((r) => { if (r?.error) lost(n, r.data?.why || "failed"); });
    return n;
  }
  // no answer about a phrase: the plan it held up may have been what the phrase was against
  function lost(n, code) {
    const was = asked.get(n);
    if (!was) return;
    asked.delete(n);
    if (n !== no) return;   // something newer was said since: the page is about that now
    heard = "";
    const st = runner.state();
    if (st.mode === "frozen" && st.no === was.held) runner.stop();
    if (question) draw(); else say({ line: reason(code) });
  }
  const own = {
    off: () => turn(false),
    undo: () => undo(),
    resume() { if (question) return own.yes(); if (runner.busy()) return thaw(); note = null; const r = runner.resume(); if (r === "unknown") draw(); else if (r === "nothing") tell("nothing"); },
    yes() { if (question && !question.yes) { thaw(); return draw(); } const q = question; question = null; if (q?.yes) { note = null; q.yes(); } else thaw(); },
    no() { question = null; note = null; if (!runner.stop()) draw(); },
    send(text) {
      if (question?.glued) return own.yes();
      if (runner.busy()) return thaw();   // the words are still on their way into the field
      if (question) return draw();
      if (talking || begun.length || asked.size) return tell("again");   // somebody speaks again: whose words these are is not known
      if (hands > saidFrom) return tell("page_changed");
      if (!draft || S.drafts[draft.name] !== draft.text || S.cur?.name !== draft.name) return tell("nothing_to_send");
      const by = attached.find((p) => p.send);
      if (!by?.ready()) return tell("send_press");
      by.send(draft, text);
    },
  };

  // --- the plan of the small model
  function plan(answer) {
    const { no: n, steps, why: code } = answer, was = asked.get(n);
    if (!was || n <= closed) return;
    if (was.ahead) { was.plan = answer; return; }
    if (code) return lost(n, code);
    asked.delete(n);
    heard = "";
    for (const part of attached) {
      const mine = part.plan?.(steps, was.text);
      if (mine) return run(mine);
    }
    const got = intend(steps, was.text, { focus });
    // a question of the strip stands until something else is asked for
    if (got.ignore || (question && got.say === "clarify")) { thaw(); return draw(); }
    if (question?.names && steps.length === 1 && got.steps?.[0].id === "open" && got.about && bare(was.text, got.about)) return pick(got.about);
    done(got, was.text);
  }
  // what a phrase came to: steps of the page, an answer or a question
  function done(got, text) {
    question = null;
    if (got.about) focus = got.about;
    // a place that opens is seen by itself: the light is for what is written into and pressed
    if (got.steps) return run(got.steps.map((s) => (["open", "view", "back", "close", "scroll"].includes(s.id) ? Object.assign(s, { swift: true }) : s)), got.draft && text);
    thaw();
    if (got.undo) return undo();
    if (got.repeat) return last ? say(last) : tell("nothing");
    if (got.whom) return whom(got, text);
    if (got.answer === "waiting") return say({ line: t("web.dive.wait_one", { names: got.names.map(named).join(", ") }) });
    if (got.answer === "status") return say({ line: t("web.dive.status", { name: named(got.names[0]), text: got.text }) });
    if (got.say === "clarify") {
      const all = places(), sole = quick.sole(text, all), near = quick.guess(text, all);
      if (sole) return obeyed({ do: "open", id: sole }, text);
      return near.length ? choose(near, (id) => obeyed({ do: "open", id }, text)) : say(unheard(t, text));
    }
    tell(got.say, got.args);
    if (got.aim) cloud.aim(got.aim);
  }
  function whom(got, text) {
    if (!got.names.length) return say(unheard(t, text));
    ask(t("web.dive.whom"), t("web.dive.whom_more", { names: got.names.map(named).join(", ") }), null,
      (name) => {
        if (!fieldFree(name)) { tell("field_busy", { name }); setTimeout(() => { if (on && !question && !runner.busy()) whom(got, text); }, 2500); return; }   // the words are not lost: asked again
        focus = name; run([acts.open(name), acts.write(name, got.whom)], text);
      });
  }
  function run(steps, spoken = "", now = ahead) {
    const begin = () => {
      note = null; question = null;
      const put = steps.find((s) => s.id === "write");
      if (put) {
        draft = { name: put.name, text: put.text };
        if (spoken && words.glued(put.text)) runner.start([...steps, glued(put)]);
        else runner.start(steps);
      } else runner.start(steps);
      if (talking && !now) runner.freeze(); else runner.thaw();
    };
    if (Date.now() - typed > TYPING || steps.some((s) => s.send)) return begin();   // a send does not take the page away
    thaw();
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
          if (!on) return;
          ask(t("web.dive.glued"), t("web.dive.glued_more"), () => {
            if (S.drafts[put.name] !== put.text) return tell("page_changed");
            const cut = without(put.text, extra);
            runner.start([{ ...acts.write(put.name, cut), guard: () => S.drafts[put.name] === put.text, undo: () => "kept" }]);
            draft = { name: put.name, text: cut };
          });
          question.glued = true;
        });
      } };
  }
  function undo() {
    question = null;
    if (runner.busy()) runner.stop();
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
    hands = Date.now(); release();
    if (runner.busy()) stop();
  }
  // Esc takes the hands off the page and drops the words being said; with nothing to stop it is the page's own (main.js
  // keeps it from stopping a session's turn or closing a card while the strip is on)
  function esc(e) {
    if (e.key !== "Escape" || !(runner.busy() || talking || owed() || asked.size || question)) return;
    e.preventDefault(); e.stopImmediatePropagation();
    stop();
  }
  const HANDS = ["pointerdown", "wheel", "touchmove", "keydown"];
  // only while it can be seen: another tab, a minimised window — nothing is heard, back here it goes on
  const seen = () => mic.hear(document.visibilityState === "visible" || attached.some((p) => p.seen?.()));
  function awake() { clearTimeout(idle); idle = setTimeout(() => turn(false, "quiet"), IDLE); }

  const leave = () => turn(false);   // the tab closes or loads anew: the microphone and the conversation go with it

  function up() {
    first = true;
    addEventListener("pagehide", leave);
    addEventListener("keydown", esc, true);
    for (const k of HANDS) addEventListener(k, hand, { capture: true, passive: true });
    document.addEventListener("visibilitychange", seen);
    cloud.on();
  }
  function down() {
    release();
    removeEventListener("pagehide", leave);
    removeEventListener("keydown", esc, true);
    for (const k of HANDS) removeEventListener(k, hand, { capture: true });
    document.removeEventListener("visibilitychange", seen);
    cloud.off();
  }
  function shut() { clearTimeout(leaving); if (on) turn(false); else cloud.off(); }
  // the microphone is off and the plate says why, with the way to turn it on again; it stands until its cross is pressed
  let leaving = 0;
  function why(code) {
    cloud.on();
    cloud.show(trouble(t, code, { again: () => turn(true) }));
    clearTimeout(leaving);
    if (code === "quiet") leaving = setTimeout(function go() { if (on) return; if (Date.now() - typed < TYPING) { leaving = setTimeout(go, TYPING); return; } cloud.off(); }, 10_000);
  }

  async function turn(next, code = "") {
    if (next === on) return;
    on = next;
    document.documentElement.classList.toggle("dive-on", on);   // Esc is the voice's own only while it is on (dialogs.js voiceOn)
    changed(on);
    soon.reset();
    const mine = ++round;
    clearTimeout(leaving);
    if (!on) {
      runner.stop(); runner.rest(); clearTimeout(idle); clearTimeout(silent);
      asked.clear(); question = null; note = null; heard = ""; talking = false; doubt = ""; begun = []; draft = null; closed = no;
      mic.stop();
      for (const p of attached) p.off?.();
      down();
      if (code) why(code);
      return;
    }
    up();
    cloud.show({ mode: "listening", word: t("web.dive.connecting"), sign: "dots", line: "", more: "" });
    let bad = "failed";
    try { bad = await mic.start(); } catch {}
    if (mine !== round) return;   // turned off meanwhile, or off and on again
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
  let key = null;
  dive = createDive(hub, { parts: [attachSend, remarks], changed: () => key && setLiveKey(key) });
  // a machine where it cannot start still has the button when the reason is the person's to mend (a sign-in, Codex itself)
  let can = { ok: false, why: "failed" };
  try { can = await (await fetch("/api/dive")).json(); } catch { return; }
  if (!can.ok && can.why === "no_ears") return;
  // switched off in Settings, the page reloads without the plugin: the button, the strip and the microphone go with it
  setLiveKey(key = { label: hub.t("web.dive.key"), icon: "wave", press: () => dive.turn(!dive.on), on: () => dive.on });
}
