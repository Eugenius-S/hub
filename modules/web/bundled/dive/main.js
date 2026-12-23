// Voice control of the page (spec d4041261): the strip with the cloud over the page and the hands of the hub on it. This
// part has no ears: what was said comes in from outside as steps (js/pageacts.js), and until the ears are there the plugin
// offers nothing on the page. Off by default.
import { acts, fieldFree } from "/static/js/pageacts.js";
import { go } from "/static/js/dialogs.js";
import { createCloud } from "./cloud.js";
import { createRunner } from "./plan.js";
import { attach } from "./shots.js";
import { said, undone } from "./words.js";

const NARROW = matchMedia("(max-width: 760px)"), TOUCH = matchMedia("(pointer: coarse)");
const MODIFIERS = new Set(["Shift", "Control", "Alt", "Meta", "CapsLock", "Fn"]);
const LOOK = 250;   // ms the light stands on the target before the step, so that the eye finds it

export function createDive(hub, { onOff = () => {} } = {}) {
  let on = false, first = true;
  const t = hub.t;
  const words = (st, narrow = NARROW.matches) => said(t, st, { first, narrow, touch: TOUCH.matches });
  // on the strip and in the small window of remarks (shots.js), which is as narrow as a phone
  const show = (view, small = view) => { cloud.show(view); shots.show(small); };
  const runner = createRunner({
    async approach(step) {
      const target = step.target?.();
      if (!target) return cloud.aim(null);
      target.scrollIntoView?.({ block: "nearest" });
      await cloud.aim(target);
      await new Promise((r) => setTimeout(r, LOOK));
    },
    changed(st) {
      if (!on) return;
      if (st.mode !== "acting" && st.mode !== "frozen") first = false;
      show(words(st), words(st, true));
    },
  });
  const cloud = createCloud({ el: hub.el, t, onStop: () => runner.stop(), onOff: () => turn(false), onName: (name) => go(name) });

  // the person's own hand on the page: the hub lets go at once, and their press goes on as usual
  function hand(e) {
    if (!runner.busy() || cloud.owns(e.target)) return;
    if (e.type === "keydown" && (MODIFIERS.has(e.key) || e.key === "Escape")) return;
    runner.stop();
  }
  // Esc takes the hands off the page and does nothing else; with nothing to stop it is the page's own (main.js keeps it
  // from stopping a session's turn or closing a card while the strip is on)
  function esc(e) {
    if (e.key !== "Escape" || !runner.busy()) return;
    e.preventDefault(); e.stopImmediatePropagation();
    runner.stop();
  }
  const HANDS = ["pointerdown", "wheel", "touchmove", "keydown"];

  function turn(next) {
    if (next === on) return;
    on = next;
    if (on) {
      first = true;
      addEventListener("keydown", esc, true);
      for (const k of HANDS) addEventListener(k, hand, { capture: true, passive: true });
      cloud.on();
      show(words(runner.state()), words(runner.state(), true));
      shots.on();
    } else {
      runner.stop(); runner.rest();
      removeEventListener("keydown", esc, true);
      for (const k of HANDS) removeEventListener(k, hand, { capture: true });
      cloud.off();
      shots.off();
      onOff();
    }
  }

  const dive = {
    acts, fieldFree, runner,
    name: (name) => go(name),
    get on() { return on; },
    turn,
    // a line of a part's own; press — the second line is a button. aside — nobody asked for it now: it does not cover what
    // the hub is doing or the outcome of a stop
    say({ line, more = "", press = null, stay = false, aside = false }) {
      if (!on || runner.busy() || (aside && runner.state().mode === "stopped")) return;
      show({ mode: "answer", word: t("web.dive.answer"), sign: "wave", line, more, press, stay });
    },
    // "take it back": says what is back and what cannot be
    undo() {
      const r = runner.undo();
      show({ mode: "answer", word: t("web.dive.answer"), sign: "wave", line: r ? undone(t, r) : t("web.dive.nothing"), more: "" });
      return r;
    },
  };
  const shots = dive.shots = attach(dive, hub);
  return dive;
}

export let dive = null;
export default function register(hub) { dive = createDive(hub); }
