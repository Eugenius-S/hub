"""The daemon's side of a critic request (spec d3173829 §4, §7): which model takes it (the owner's pick or, when its engine
cannot take it now, the other engine's default once), which conversation (a round of the same one, or a new one), and
the session itself — then the facts: session.requested for a critic not there yet, critic.routed, or critic.failed with
the reason. critic_done writes the end the fold found (critic.answered / critic.failed).

No host here: `unready(engine)` is the daemon's answer to «can a session on this engine start now» (None — yes, or why
not); `record(type, entity, data)` writes a fact."""
import os
import uuid

from core import critic, criticflow, engines

ABOUT = "Critic: reads the draft, the code and the evidence of the session above and tries to refute it; changes nothing"


def route(state, cfg, allowed, listed, unready, record, rid, spare=False, why=None):
    """critic_route: a request the core took (or one whose model refused it: spare=True, why — the refusal). allowed —
    the engines the hub may start now (the fold's record, reducer.hub_engines), listed — the Codex sign-in's models."""
    req = criticflow.requests(state).get(rid)
    if not req or req["state"] not in criticflow.OPEN:
        return
    if not critic.enabled(cfg):   # turned off since the command read the settings, or a fact put past it
        return record("critic.failed", rid, {"why": "the critic is off on this hub", "channel": "core"})
    if spare:
        pick = critic.spare(req.get("engine") or critic.use(cfg, allowed, listed)["engine"], allowed, listed)
        instead = f"{critic.label(req.get('model'))}: {why or 'refused'}"
        if not pick or unready(pick["engine"]):
            return record("critic.failed", rid, {"why": why or (unready(pick["engine"]) if pick else "refused"),
                                                 "channel": "core"})
    else:
        pick, instead = critic.use(cfg, allowed, listed), None
        own = unready(pick["engine"]) if pick["engine"] in allowed else \
            f"{engines.label(pick['engine'])} is off on this hub"
        if own:
            other = critic.spare(pick["engine"], allowed, listed)
            if not other or unready(other["engine"]):
                return record("critic.failed", rid, {"why": own, "channel": "core"})
            pick, instead = other, f"{critic.label(pick['model'])}: {own}"
    name = req["session"]
    sess = state["sessions"].get(name) or {}
    dirs = critic.folders(req["folder"], req["draft"], req["evidence"])
    key = [req["draft"], pick["model"], req["folder"]]
    gone = not sess or sess.get("state") in ("removed", "closed", "failed")
    if not gone and not sess.get("critic"):   # a session of the owner's from before the critics took the name
        return record("critic.failed", rid, {"why": f"{name} is a session of yours, not a critic — rename it "
                                                    f"(hub session rename {name} <new name>)", "channel": "core"})
    same = not gone and not spare and sess.get("critic_key") == key and set(dirs) <= set(sess.get("critic_dirs") or [])
    if same:   # the round keeps the folders it has: fewer this time would restart it and lose the conversation next;
        # one removed since is dropped (its next start would name a folder that is not there)
        dirs = sorted(d for d in sess.get("critic_dirs") or [] if d in dirs or os.path.isdir(d))
    new_id = None if same else str(uuid.uuid4())
    if gone:
        record("session.requested", name, {"cwd": req["folder"], "session_id": new_id, "critic": True,
                                           "raised_by": req["by"], "model": pick["model"], "effort": pick["effort"],
                                           "engine": pick["engine"], "critic_dirs": dirs, "about": ABOUT,
                                           "channel": "core"})
    last = int(sess.get("critic_round") or 0) if same else 0
    record("critic.routed", rid, {"session": name, "model": pick["model"], "effort": pick["effort"],
                                  "engine": pick["engine"], "dirs": dirs, "key": key, "round": last + 1,
                                  **({"session_id": new_id} if new_id else {}),
                                  **({"instead": instead, "spare": True} if instead else {}), "channel": "core"})


def done(record, action):
    """critic_done: the end the fold found, as a fact the command reads."""
    if action["state"] == "answered":
        record("critic.answered", action["id"], {"text": action.get("text") or "", "who": action.get("who"),
                                                 "channel": "core"})
    else:
        record("critic.failed", action["id"], {"why": action.get("why") or "", "channel": "core"})
