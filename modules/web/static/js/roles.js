// The list by roles (hub.json sidebar.roles, off by default; spec "one role on the screen — the agent"): everything raised
// that can be written to is an agent (the hub, the agents with a role, directions, plain sessions), and an executor is
// shown as a task of whoever raised it. Only the words and the layout of the list change: roles, events and the core's
// state machines stay as they are, and turning the setting off brings the old view back.
import { S, isRunner } from "./state.js";
import { t } from "./i18n.js";

export const rolesOn = () => !!S.snap?.roles_view;

// a task row's status — from the task's outcome, not from the process: a session asleep has not necessarily handed in.
// The table "session state × task state → status" is the spec's; first match decides:
//   failed → error; a question to you (pending, needs-owner, a spec to accept) → waiting; a turn → working;
//   stopped at once (owner, hub, raiser) → stopped; its open task broke off with an error (delegation "stopped") → error;
//   closed by a human → stopped; asleep: handed in (retired) → done, with its task still open → stopped (asleep without a
//   result), otherwise done if it ever reported, else stopped; idle: its task is open → free, it reported → done, else free
export function taskStatus(s, crew = 0) {
  if (s.status === "failed") return "error";
  if (s.status === "waiting") return "waiting";
  if (s.status === "working" || crew) return "working";
  if (s.stopped && ["asleep", "closed"].includes(s.state)) return "stopped";
  const open = (S.snap.delegations || []).filter((d) => d.session === s.name);
  if (open.some((d) => d.state === "stopped")) return "error";
  if (s.state === "closed") return "stopped";
  if (s.state === "asleep") return s.retired ? "done" : open.length || !s.last_out ? "stopped" : "done";
  return open.length || !s.last_out ? "free" : "done";
}
// the status word of a task row ("in progress", "waiting for you", "done", "stopped", "error", "free")
const TASK_WORDS = { working: "web.roles.task_working", waiting: "web.roles.task_waiting", done: "web.roles.task_done",
  stopped: "web.roles.task_stopped", error: "web.roles.task_error", free: "web.roles.task_free" };   // whole keys: the catalog check reads them
export const taskWord = (k) => t(TASK_WORDS[k]);
// the theme's old status keys for the row icon (themes color by data-s): a task's own key goes into data-task
export const TASK_LOOK = { working: "busy", waiting: "dialog", done: "done", stopped: "stopped", error: "failed", free: "idle" };
export const TASK_GLYPH = { working: "⠋", waiting: "●", done: "✓", stopped: "■", error: "✕", free: "○" };

// an agent's status in the list and its header: there is no "asleep" — a sleeping or parked agent is free (any message
// answers it); working, waiting for you and failed are the core's own
export const agentWord = (s) => (s.status === "asleep" ? t("web.roles.agent_free") : null);

// a session's state word from the core: a mini-hub whose task is with its executors is "waiting for executors · N" there
// (label_crew) — by roles they are its tasks
export const labelOf = (s) => (rolesOn() && s.label_crew ? t("web.roles.waits_tasks") : s.label);

// the button and menu item that stops an executor at once
export const stopTaskLabel = () => t(rolesOn() ? "web.roles.stop_task" : "web.main.stop_executor");

// whose task an executor is: the session that raised it (the hub too); none — not a task
export const taskOf = (s) => (rolesOn() && (isRunner(s) || s.critic) && s.raised_by ? s.raised_by : null);
