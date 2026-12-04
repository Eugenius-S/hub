"""The list by roles (sidebar.roles in hub.json, off by default): one word "agent", tasks under their agent.

A journal replay: the hub a row of its own above three shelves (Team: the agents with a role; Directions; Sessions: the
rest), executors as task rows under whoever raised them with a status from the task's outcome (no "asleep"), the hub's
executors under the hub row, the counter a number (Clean's "Counts in the list" hides it), the header and the input field
of a task. Off — the list as before; the owner's own groups and order hold in both views; a plugin ordering the "workers"
group keeps working."""
import tests  # noqa: F401
import json
import os
import unittest
from unittest import mock

from tests.test_web_e2e import PageInChrome


class RolesList(PageInChrome):
    def stand(self, roles=True, layout=None):
        path = os.path.join(self.state, "plug-workers")
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "hub-plugin.json"), "w") as f:
            json.dump({"name": "workers", "description": "d", "why": "w", "web": "main.js", "hub": "^1.10"}, f)
        with open(os.path.join(path, "main.js"), "w") as f:   # a plugin written for the old list: it reads the workers group
            f.write("export default function (hub) {\n"
                    "  hub.addOrder((g, rows) => { if (g === 'workers') window.__workers = rows.map((r) => r.name);"
                    " return rows; });\n}\n")
        self.cfg = os.path.join(self.state, "hub.json")
        self.roles(roles)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": self.cfg})
        env.start()
        self.addCleanup(env.stop)
        ev = self.ev
        ev("session.requested", "hub", session_id="s-h", cwd="/h", kind="hub", channel="cli", owner=True)
        ev("session.started", "hub", session_id="s-h")
        for n, extra in (("hub-dev", {"role": "agent", "about": "Hub code"}), ("designer", {"role": "agent"}),
                         ("design-system", {}), ("notes", {}), ("a-very-long-session-name-the-owner-typed-by-hand", {})):
            ev("session.requested", n, session_id=f"s-{n}", cwd="/w", channel="cli", owner=True, **extra)
            ev("session.started", n, session_id=f"s-{n}")
        ev("task.backlog", None, slug="design-system", channel="session", owner=False, sender="design-system")
        for n, up in (("hub-dev-upd-sync", "hub-dev"), ("hub-dev-copy-drop", "hub-dev"), ("hub-dev-result-lost", "hub-dev"),
                      ("hub-dev-theme-tokens", "hub-dev"), ("hub-dev-sidebar-audit", "hub-dev"), ("cards", "design-system"),
                      ("chore", "hub"), ("chore-sub", "chore")):
            ev("session.requested", n, session_id=f"s-{n}", cwd="/w", executor=True, raised_by=up, about="task " + n)
            ev("session.started", n, session_id=f"s-{n}")
        ev("turn.started", "hub-dev-upd-sync", marker=None, prompt_head="x")                 # in progress
        ev("permission.requested", "hub-dev-copy-drop", request_id="r1", tool="Bash", input={"command": "ls"})   # waits for you
        ev("turn.result", "hub-dev-result-lost", src="hook", text="Merged the fix into main")      # its last reply
        ev("session.close_requested", "hub-dev-result-lost", retire=True)                     # handed in
        ev("session.exited", "hub-dev-result-lost", why="sleep")
        ev("session.stop_requested", "hub-dev-theme-tokens", channel="web", owner=True)       # stopped
        ev("session.exited", "hub-dev-theme-tokens", why="stop")
        ev("session.close_requested", "chore", retire=True)
        ev("session.exited", "chore", why="sleep")
        if layout:
            ev("layout.set", None, layout=layout, base=0, channel="web", owner=True)

    def roles(self, on):
        with open(self.cfg, "w") as f:
            json.dump({"extensions": {"workers": {"path": os.path.join(self.state, "plug-workers"), "web": "main.js"}},
                       **({"sidebar": {"roles": True}} if on else {})}, f)

    LIST = ("JSON.stringify([...document.querySelectorAll('#list > section, #list > details')].map((g) => ({"
            " g: g.tagName === 'DETAILS' ? 'rest' : g.dataset.g || g.dataset.sec, title: g.querySelector('.gt')?.textContent || '',"
            " rows: [...g.querySelectorAll(':scope > ul > li[data-s], :scope > ul > li[data-m]')].map((li) => li.dataset.s || li.dataset.m),"
            " tasks: Object.fromEntries([...g.querySelectorAll(':scope > ul > li.forks')].map((f) => [f.previousElementSibling.dataset.s"
            " || f.previousElementSibling.dataset.m, [...f.querySelectorAll('li[data-f]')].map((li) => [li.dataset.f,"
            " li.querySelector('.lb').textContent.trim(), li.querySelector('.glyph').dataset.task || '',"
            " li.querySelector('.srow').title])]))})))")
    OPEN_ALL = "[...document.querySelectorAll('#list .fork-toggle[aria-expanded=\"false\"]')].forEach((t) => t.click()), 1"

    def shelves(self, *pre):
        got = self.page(*pre, {"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/"},
                        {"until": "!!document.querySelector('#list li[data-s=\"hub-dev\"], #list li[data-m=\"hub-dev\"]')"},
                        {"sleep": 600}, {"eval": self.OPEN_ALL}, {"sleep": 400}, {"eval": self.OPEN_ALL}, {"sleep": 400},
                        {"eval": self.LIST}, {"eval": "document.getElementById('list').innerText"},
                        {"eval": "[...document.querySelectorAll('#list li[data-s=\"hub-dev\"] .fork-toggle .n')].map((n) => n.textContent)"},
                        {"eval": "JSON.stringify(window.__workers || null)"},
                        {"eval": "import('/static/js/ext.js').then((m) => { window.__pr = [...m.problems].length; }), 1"},
                        {"until": "window.__pr !== undefined"}, {"eval": "window.__pr"})
        ev = [g.get("eval") for g in got if "eval" in g]
        return json.loads(ev[-6]), ev[-5], ev[-4], json.loads(ev[-3]), ev[-1]

    def test_three_shelves_tasks_under_their_agent_and_the_hubs_under_the_hub(self):
        self.stand()
        groups, text, counter, workers, problems = self.shelves()
        by = {g["g"]: g for g in groups}
        self.assertEqual([g["g"] for g in groups if g["g"] != "none"][:3], ["agents", "directions", "workers"], groups)
        self.assertEqual([by[g]["title"] for g in ("agents", "directions", "workers")], ["Team", "Directions", "Sessions"])
        # the hub is a row of its own above the shelves, as without roles; the Team is the agents; a direction is on its own
        # shelf; the rest are Sessions
        self.assertEqual(groups[0]["rows"], ["hub"], groups)
        self.assertEqual(set(by["agents"]["rows"]), {"hub-dev", "designer"})
        self.assertEqual(by["directions"]["rows"], ["design-system"])
        self.assertEqual(set(by["workers"]["rows"]), {"notes", "a-very-long-session-name-the-owner-typed-by-hand"})
        self.assertNotIn("rest", by)   # nothing goes into "Asleep or failed": no sleep on the screen
        tasks = by["agents"]["tasks"]
        # the hub's executors are under the hub (one level: an executor's executor too), not in Sessions
        self.assertEqual(sorted(n for n, *_ in groups[0]["tasks"]["hub"]), ["chore", "chore-sub"])
        status = {n: (lb, mark) for n, lb, mark, _ in tasks["hub-dev"]}
        tips = {n: tip for n, _, _, tip in tasks["hub-dev"]}
        self.assertEqual({n: status[n][1] for n in status}, {
            "hub-dev-upd-sync": "working", "hub-dev-copy-drop": "waiting", "hub-dev-result-lost": "done",
            "hub-dev-theme-tokens": "stopped", "hub-dev-sidebar-audit": "free"})
        # handed in says nothing of its own: the row shows the start of its last reply, as every chat does; no "done" in the
        # tooltip either (the check mark is enough)
        self.assertEqual(status["hub-dev-result-lost"][0], "Merged the fix into main", status)
        self.assertNotIn("done", tips["hub-dev-result-lost"].lower(), tips)
        self.assertTrue(status["hub-dev-theme-tokens"][0].startswith("stopped"), status)
        self.assertTrue(status["hub-dev-sidebar-audit"][0].startswith("free"), status)
        self.assertEqual(by["directions"]["tasks"]["design-system"][0][0], "cards")
        self.assertEqual(counter, ["5"])   # the counter counts the task rows: the core's number, no "tasks" word next to it
        for word in ("asleep", "Specialists", "Executors"):
            self.assertNotIn(word, text)
        self.assertEqual(workers, ["notes", "a-very-long-session-name-the-owner-typed-by-hand"])   # the plugin still runs
        self.assertEqual(problems, 0)

    def test_in_clean_the_counts_in_the_list_option_still_hides_the_counter(self):
        # Clean's "Counts in the list" (off by default) decides whether the counter carries a number; by roles too
        self.stand()
        seen = ("(() => { const t = document.querySelector('#list li[data-s=\"hub-dev\"] .fork-toggle');"
                " const row = t.closest('li').querySelector(':scope > .srow');"
                " return [getComputedStyle(t.querySelector('.n')).display, t.querySelector('.n').textContent,"
                " getComputedStyle(row, '::after').content]; })()")
        got = []
        for opt in ("{}", '{"counts":true}'):
            r = self.page({"go": "about:blank", "look": None},
                          {"local": {"hub.theme": '{"id":"core:clean-light"}', "hub.opt.core:clean": opt}},
                          {"go": f"http://127.0.0.1:{self.port}/#/"},
                          {"until": "document.documentElement.classList.contains('th-clean')"
                                    " && !!document.querySelector('#list li[data-s=\"hub-dev\"] .fork-toggle')"},
                          {"sleep": 600}, {"eval": seen})
            got.append(r[-1]["eval"])
        self.assertEqual(got[0][0], "none", got)            # off: the badge is "›" alone, no number
        self.assertIn(got[0][2], ('""', "none"), got)
        self.assertNotEqual(got[1][0], "none", got)         # on: the number, as without roles
        self.assertEqual(got[1][1], "5", got)
        self.assertNotIn("task", got[1][2], got)

    def test_in_clean_detailed_a_handed_in_task_says_its_reply_once(self):
        # the caption of a handed-in task is the start of its reply; the detailed list's own preview line does not repeat it
        self.stand()
        seen = ("(() => { const li = document.querySelector('#list li[data-f=\"hub-dev-result-lost\"]');"
                " return [li.querySelector('.lb').textContent.trim(), getComputedStyle(li.querySelector('.lb')).display,"
                " getComputedStyle(li.querySelector('.txt'), '::after').display]; })()")
        r = self.page({"go": "about:blank", "look": None},
                      {"local": {"hub.theme": '{"id":"core:clean-light"}', "hub.opt.core:clean": '{"detail":true}'}},
                      {"go": f"http://127.0.0.1:{self.port}/#/"},
                      {"until": "document.documentElement.classList.contains('th-clean-detail')"
                                " && !!document.querySelector('#list li[data-s=\"hub-dev\"] .fork-toggle')"},
                      {"sleep": 600}, {"eval": self.OPEN_ALL}, {"sleep": 600}, {"eval": seen})
        lb, shown, after = r[-1]["eval"]
        self.assertEqual((lb, shown), ("Merged the fix into main", "block"))
        self.assertEqual(after, "none")

    GEO = r"""(() => {
      const R = (e) => e.getBoundingClientRect(), mid = (b) => [b.x + b.width / 2, b.y + b.height / 2];
      const agent = document.querySelector('#list li[data-s="hub-dev"] > .srow'), txt = agent.querySelector(':scope > .txt');
      const face = getComputedStyle(txt, '::before'), av = R(txt).x + parseFloat(face.left) + parseFloat(face.width) / 2;
      const time = (r) => { const b = getComputedStyle(r, '::before'); return b.content && !['none', 'normal', '""'].includes(b.content) ? R(r).y + parseFloat(b.top) : null; };
      const right = (r) => R(r).right - parseFloat(getComputedStyle(r, '::before').right);   // where the time ends
      // where a name's letters start (past a hidden or emoji avatar inside .nm)
      const ink = (nm) => { const w = document.createTreeWalker(nm, NodeFilter.SHOW_TEXT); let s;
        while ((s = w.nextNode()) && (!s.textContent.trim() || s.parentElement.closest('.avatar')));
        if (!s) return R(nm).x; const t = document.createRange(), i = s.textContent.search(/\S/); t.setStart(s, i); t.setEnd(s, i + 1); return t.getBoundingClientRect().x; };
      const parentOf = (r) => r.closest('li.forks').previousElementSibling;
      const rows = [...document.querySelectorAll('#list li[data-f] > .srow')].map((r) => {
        const g = r.querySelector(':scope > .glyph'), nm = r.querySelector('.nm'), k = g.dataset.task;
        const up = parentOf(r), bt = getComputedStyle(r, '::before');
        const lead = k === 'working' ? Math.min(R(g).x, R(g).x + parseFloat(getComputedStyle(g, '::before').left), R(g).x + parseFloat(getComputedStyle(g, '::after').left)) : null;
        const dots = k === 'working' ? ['::before', '::after'].map((p) => parseFloat(getComputedStyle(g, p).width)) : null;
        const mark = k === 'working' ? R(g) : (() => { const b = R(g), s = getComputedStyle(g, '::before');
          return { x: b.x + (b.width - parseFloat(s.width)) / 2, y: b.y + (b.height - parseFloat(s.height)) / 2, width: parseFloat(s.width), height: parseFloat(s.height), mask: s.maskImage || s.webkitMaskImage }; })();
        const box = R(g);
        return { k, dots, box: [box.width, box.height], cx: mid(box)[0], cy: mid(box)[1], mark: [mark.width, mark.height], mask: mark.mask || '',
          nmx: R(nm).x, nmy: mid(R(nm))[1], nmTop: R(nm).y, time: time(r), right: right(r), h: R(r).height, x: R(r).x, rx: R(r).right,
          f: r.closest('li[data-f]').dataset.f, up: up.dataset.s || up.dataset.m || '', upNm: ink(up.querySelector(':scope > .srow .nm')), upX: R(up.querySelector(':scope > .srow')).x,
          left: k === 'working' ? R(g).x - parseFloat(getComputedStyle(g).marginLeft) : R(g).x + (R(g).width - 16) / 2, lead,   // the 16 column
          nmRight: R(nm).right, timeLeft: time(r) === null ? null : R(r).right - parseFloat(bt.right) - parseFloat(bt.width) };
      });
      const more = document.querySelector('#list li[data-more] .more-done > .txt'), t = document.createRange();
      if (more) t.selectNodeContents(more);
      const moreOf = more && document.querySelector(`#list li[data-s="${more.closest('li[data-more]').dataset.more}"] .nm`);
      return JSON.stringify({ av, avRight: av + parseFloat(face.width) / 2, agentX: R(agent).x, agentRx: R(agent).right,
        agentNm: R(agent.querySelector('.nm')).x, agentNmTop: R(agent.querySelector('.nm')).y, agentTime: time(agent), agentRight: right(agent), rows,
        more: more ? t.getBoundingClientRect().x - ink(moreOf) : null });
    })()"""

    def test_in_clean_a_task_mark_starts_on_the_line_of_its_parents_name(self):
        # the owner's line (variant A of round 7): the left edge of every task's 16 mark stands where its parent's name starts —
        # under the hub (its own card), an agent and a direction alike; the task's name 8 after the mark (24 after the line);
        # "N more done" in the column of the task names; the working dots do not reach left of the line; a long working name
        # ends in an ellipsis before the time, the time is not squeezed
        self.stand()
        for i in range(6):
            n = f"designer-old-{i}"
            self.ev("session.requested", n, session_id=f"s-{n}", cwd="/w", executor=True, raised_by="designer", about="old")
            self.ev("session.started", n, session_id=f"s-{n}")
            self.ev("session.close_requested", n, retire=True)
            self.ev("session.exited", n, why="sleep")
        long = "hub-dev-a-task-whose-name-runs-all-the-way-into-the-time"
        self.ev("session.requested", long, session_id="s-long", cwd="/w", executor=True, raised_by="hub-dev", about="long")
        self.ev("session.started", long, session_id="s-long")
        self.ev("turn.started", long, marker=None, prompt_head="x")
        r = self.clean({"eval": self.GEO}, until="!!document.querySelector('#list li[data-s=\"design-system\"] .fork-toggle')")
        geo = json.loads(r[-1]["eval"])
        rows = {x["k"]: x for x in geo["rows"] if x["up"] == "hub-dev"}
        self.assertEqual(set(rows), {"working", "waiting", "done", "stopped", "free"}, geo)
        self.assertEqual({x["up"] for x in geo["rows"]} >= {"hub", "hub-dev", "design-system"}, True, geo)
        for x in geo["rows"]:
            k = (x["f"], x["k"])
            self.assertAlmostEqual(x["left"], x["upNm"], delta=0.5, msg=(k, x))          # the mark's left edge on the parent's name line
            self.assertAlmostEqual(x["nmx"], x["upNm"] + 24, delta=0.5, msg=(k, x))      # 16 mark + 8 to the task's name
            self.assertAlmostEqual(x["x"], x["upX"] + 44, delta=0.5, msg=(k, x))         # the plate starts at the shift
            self.assertAlmostEqual(x["rx"], geo["agentRx"], delta=0.5, msg=(k, x))       # and ends at the agents' edge
            self.assertAlmostEqual(x["cy"], x["nmy"], delta=0.5, msg=(k, x))             # on the name line, not the row's middle
            if x["lead"] is not None:
                self.assertGreaterEqual(x["lead"], x["upNm"] - 0.01, (k, x))              # no working dot left of the line
            if x["timeLeft"] is not None:
                self.assertLessEqual(x["nmRight"], x["timeLeft"], (k, x))                 # the name stops before the time
        self.assertEqual(len({round(x["left"], 1) for x in geo["rows"]}), 1, geo)     # one vertical under every parent
        self.assertEqual(len({round(x["upNm"], 1) for x in geo["rows"]}), 1, geo)     # the hub, agents, directions: one name line
        self.assertAlmostEqual(geo["more"], 24, delta=0.5, msg=geo)                    # "N more done" with the task names
        for k, x in rows.items():
            self.assertAlmostEqual(x["time"], x["nmTop"] + 3, delta=0.5, msg=(k, x))
            self.assertEqual(x["h"], 48, (k, x))
            self.assertAlmostEqual(x["right"], geo["agentRight"], delta=0.5, msg=(k, x))   # the time ends at the agents' edge
        for k in ("waiting", "done", "stopped", "free"):
            self.assertEqual(rows[k]["mark"], [16, 16], rows[k])
            self.assertIn(f"status-{k}.svg", rows[k]["mask"], rows[k])
        w = rows["working"]
        # three dots of 2.67 (the wave's 3 dots scaled by 8/9), 13.33 from the first to the last, no ring
        self.assertEqual([round(v, 1) for v in w["box"] + [w["dots"][0] * 8 / 9]], [13.3, 2.7, 2.7], w)
        self.assertAlmostEqual(geo["agentTime"], geo["agentNmTop"] + 3, delta=0.5, msg=geo)
        lr = next(x for x in geo["rows"] if x["f"] == long)
        self.assertIsNotNone(lr["timeLeft"], lr)

    def clean(self, *steps, opt='{"detail":true,"avatars":true}', until="!!document.querySelector('#list li[data-s=\"hub-dev\"] .fork-toggle')", go=None):
        return self.page({"go": "about:blank", "look": None},
                         {"local": {"hub.theme": '{"id":"core:clean-light"}', "hub.opt.core:clean": opt}},
                         {"go": f"http://127.0.0.1:{self.port}/#/", **(go or {})},
                         {"until": f"document.documentElement.classList.contains('th-clean-detail') && {until}"},
                         {"sleep": 600}, {"eval": self.OPEN_ALL}, {"sleep": 800}, *steps)

    # every box that draws a picture in a row: the status mark, the avatar frame, a direction's tile icon, the core's icon node
    PICS = r"""((sel) => { const r = document.querySelector(sel), seen = (e, p) => { const s = getComputedStyle(e, p);
      return s.display !== 'none' && s.visibility !== 'hidden' && (!p || !['none', 'normal'].includes(s.content)) && parseFloat(s.width) > 0; };
      const g = r.querySelector(':scope > .glyph'), txt = r.querySelector(':scope > .txt'), nm = r.querySelector('.nm'), av = r.querySelector('.nm > .avatar');
      return [g && seen(g) && 'mark', seen(txt, '::before') && 'frame', seen(nm, '::before') && 'tile', av && seen(av) && av.getBoundingClientRect().width > 0 && 'icon'].filter(Boolean); })"""

    def test_in_clean_a_task_under_a_direction_shows_its_mark_and_no_tile(self):
        # owner report: under a direction each task row showed the direction's tile icon over its name, next to its own mark
        self.stand()
        r = self.clean({"eval": f"JSON.stringify([{self.PICS}('#list li[data-f=\"cards\"] > .srow'),"
                                f" {self.PICS}('#list li[data-s=\"design-system\"] > .srow')])"},
                       until="!!document.querySelector('#list li[data-s=\"design-system\"] .fork-toggle')")
        task, direction = json.loads(r[-1]["eval"])
        self.assertEqual(task, ["mark"], task)
        self.assertIn("tile", direction, direction)    # the direction keeps its own tile

    def test_in_clean_without_the_setting_the_working_dots_and_the_times_stand_as_they_did(self):
        # off is the list as before: the roles view's smaller dots (8/9) and its time positions (the one-line row's middle, the
        # two-line row's 11) are under the setting; the two-line row's time stays at 10, the one-line row's at 12
        self.stand(roles=False)
        probe = ("(() => { const dots = [...document.querySelectorAll('#list .srow > .glyph[data-s=\"busy\"]')].map((g) => getComputedStyle(g).transform);"
                 " const tops = [...document.querySelectorAll('#list .srow[data-clean-d]')].map((r) => [r.hasAttribute('data-clean-two'),"
                 " getComputedStyle(r, '::before').top]);"
                 " return JSON.stringify([dots, tops]); })()")
        r = self.clean({"eval": probe}, until="!!document.querySelector('#list li[data-s=\"hub-dev\"] .fork-toggle')")
        dots, tops = json.loads(r[-1]["eval"])
        self.assertTrue(dots, dots)
        self.assertEqual(set(dots), {"none"}, dots)
        self.assertEqual({top for two, top in tops if two}, {"10px"}, tops)
        self.assertEqual({top for two, top in tops if not two}, {"12px"}, tops)

    def test_in_clean_the_open_row_has_the_rounding_of_any_row(self):
        # owner report: the open row's white plate was rounder (16) than the hover plate (8); every kind of row: the hub, an
        # agent, a task, a plain session, with a preview line (the white plate) and without
        self.stand()
        for n in ("hub", "hub-dev", "notes"):
            self.ev("session.said", n, text="A last reply of " + n)
        radius = ("((n) => { const li = document.querySelector(`#list li[data-s=\"${n}\"], #list li[data-m=\"${n}\"], #list li[data-f=\"${n}\"]`);"
                  " const r = li.querySelector(':scope > .srow'); return [r.getAttribute('aria-current'), getComputedStyle(r).borderRadius]; })")
        steps = []
        for n in ("hub", "hub-dev", "hub-dev-upd-sync", "notes", "design-system"):
            steps += [{"eval": f"location.hash = '#/s/{n}', 1"}, {"until": f"main.dataset.for === '{n}'"}, {"sleep": 500},
                      {"eval": self.OPEN_ALL}, {"sleep": 300}, {"eval": f"JSON.stringify({radius}('{n}'))"}]
        r = self.clean({"eval": "JSON.stringify(" + radius + "('hub-dev'))"}, *steps)
        ev = [json.loads(g["eval"]) for g in r if isinstance(g.get("eval"), str) and g["eval"].startswith("[")]
        plain = ev[0][1]
        self.assertEqual(plain, "8px", ev)
        for cur, rad in ev[1:]:
            self.assertEqual(cur, "true", ev)
            self.assertEqual(rad, plain, ev)

    def test_off_by_default_the_list_is_as_before(self):
        self.stand(roles=False)
        groups, text, counter, workers, problems = self.shelves()
        by = {g["g"]: g for g in groups}
        self.assertEqual(by["agents"]["title"], "Specialists")
        self.assertNotIn("hub", by["agents"]["rows"])
        self.assertIn("chore", by.get("workers", {}).get("rows", []) + by.get("rest", {}).get("rows", []))
        self.assertEqual(counter, ["5"])
        self.assertEqual(problems, 0)

    def test_the_owners_groups_and_order_hold_in_both_views(self):
        layout = {"groups": [{"id": "mine", "title": "Mine"}, {"id": "agents", "title": "Specialists"},
                             {"id": "directions", "title": "Directions"}, {"id": "workers", "title": "Executors"}],
                  "place": {"notes": "mine", "designer": "mine"}, "order": {"mine": ["notes", "designer"]}}
        self.stand(layout=layout)
        on = {g["g"]: g for g in self.shelves()[0]}
        self.roles(False)
        off = {g["g"]: g for g in self.shelves()[0]}
        self.assertEqual(on["mine"]["rows"], ["notes", "designer"])
        self.assertEqual(off["mine"]["rows"], ["notes", "designer"])
        self.assertEqual(on["agents"]["title"], "Team")   # the default title, kept in the layout, follows the view
        self.assertEqual(off["agents"]["title"], "Specialists")
        self.assertEqual(self.snap()["layout"]["groups"], layout["groups"])   # the view changes no data

    def test_a_task_header_and_its_input_field(self):
        self.stand()
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/hub-dev-upd-sync"},
                        {"until": "main.dataset.for === 'hub-dev-upd-sync' && !!document.querySelector('main .head .task-of')"},
                        {"eval": "document.querySelector('main .head .task-of').textContent.trim()"},
                        {"eval": "document.querySelector('main .head .pill').textContent.trim()"},
                        {"go": f"http://127.0.0.1:{self.port}/#/s/hub-dev-result-lost"},
                        {"until": "main.dataset.for === 'hub-dev-result-lost'"}, {"sleep": 400},
                        {"eval": "document.querySelector('main .head .pill').textContent.trim()"},
                        {"eval": "document.querySelector('main').innerText"})
        ev = [g["eval"] for g in got if "eval" in g]
        self.assertTrue(ev[0].endswith("task of hub-dev"), ev[0])   # after its agent's face
        self.assertEqual(ev[1], "working")
        self.assertEqual(ev[2], "done")
        self.assertNotIn("asleep", ev[3])

    def test_in_clean_the_chip_of_a_task_wears_its_agents_head_in_colour(self):
        # the glyph in "task of hub-dev" was the agent's head as a gray mask: now the same head as in the list, in colour,
        # 14 round; light and dark, and the chip's own text is still the link
        self.stand()
        for theme in ("clean-light", "clean-dark"):
            with self.subTest(theme=theme):
                got = self.page({"go": "about:blank", "look": None},
                                {"local": {"hub.theme": '{"id":"core:%s"}' % theme}},
                                {"go": f"http://127.0.0.1:{self.port}/#/s/hub-dev-upd-sync", "look": None},
                                {"until": "main.dataset.for === 'hub-dev-upd-sync' && !!document.querySelector('main .head .task-of .chip-glyph')"},
                                {"sleep": 500},
                                {"eval": "(() => { const c = document.querySelector('main .head .task-of'), g = c.querySelector('.chip-glyph'), "
                                         "s = getComputedStyle(g), r = g.getBoundingClientRect(); return [s.backgroundImage, s.maskImage, "
                                         "Math.round(r.width), Math.round(r.height), s.borderRadius, c.textContent.trim(), c.getAttribute('href')]; })()"})
                image, mask, width, height, radius, text, href = got[-1]["eval"]
                self.assertIn("/a/clay-", image)           # a head, not the theme's picture of the emoji
                self.assertIn(mask, ("none", ""))          # in colour: not a mask over a gray fill
                self.assertEqual((width, height), (14, 14))
                self.assertIn(radius, ("50%", "7px"))
                self.assertTrue(text.endswith("task of hub-dev"), text)
                self.assertEqual(href, "#/s/hub-dev")

    def test_handed_in_tasks_past_five_fold_behind_one_row(self):
        # an agent with hundreds of handed-in tasks: the live ones and the freshest five done ones stay, the rest behind
        # "N more done"; a click shows them all and folds them back; the counter on the agent counts them all
        self.stand()
        for i in range(8):
            n = f"designer-old-{i}"
            self.ev("session.requested", n, session_id=f"s-{n}", cwd="/w", executor=True, raised_by="designer", about="old")
            self.ev("session.started", n, session_id=f"s-{n}")
            self.ev("session.close_requested", n, retire=True)
            self.ev("session.exited", n, why="sleep")
        n = "designer-live"
        self.ev("session.requested", n, session_id=f"s-{n}", cwd="/w", executor=True, raised_by="designer", about="live")
        self.ev("session.started", n, session_id=f"s-{n}")
        rows = ("[...document.querySelectorAll('#list li[data-s=\"designer\"] + li.forks li[data-f]')].map((li) => li.dataset.f)")
        more = "document.querySelector('#list li[data-more=\"designer\"] button')"
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/"},
                        {"until": "!!document.querySelector('#list li[data-s=\"designer\"] .fork-toggle')"},
                        {"eval": "document.querySelector('#list li[data-s=\"designer\"] .fork-toggle').click(), 1"},
                        {"until": f"!!{more}"}, {"eval": rows}, {"eval": f"{more}.textContent.trim()"},
                        {"eval": "document.querySelector('#list li[data-s=\"designer\"] .fork-toggle .n').textContent"},
                        {"eval": f"{more}.click(), 1"}, {"sleep": 400}, {"eval": rows}, {"eval": f"{more}.textContent.trim()"},
                        {"eval": f"{more}.click(), 1"}, {"sleep": 400}, {"eval": rows})
        ev = [g["eval"] for g in got if "eval" in g and g["eval"] != 1]
        self.assertEqual(len(ev[0]), 6, ev[0])               # the live one and five done
        self.assertIn("designer-live", ev[0])
        self.assertEqual(ev[1], "3 more done")
        self.assertEqual(ev[2], "9")
        self.assertEqual(len(ev[3]), 9)                      # all of them
        self.assertEqual(ev[4], "Hide done tasks")
        self.assertEqual(len(ev[5]), 6)                      # folded back

    def test_the_more_done_row_stays_the_same_node_across_snapshots(self):
        # a keyboard user who tabbed to "N more done" keeps the focus when a snapshot comes: reconcile.js keeps the row by its key
        self.stand()
        for i in range(8):
            n = f"designer-old-{i}"
            self.ev("session.requested", n, session_id=f"s-{n}", cwd="/w", executor=True, raised_by="designer", about="old")
            self.ev("session.started", n, session_id=f"s-{n}")
            self.ev("session.close_requested", n, retire=True)
            self.ev("session.exited", n, why="sleep")
        more = "document.querySelector('#list li[data-more=\"designer\"] button')"
        self.page({"go": f"http://127.0.0.1:{self.port}/#/"},
                  {"until": "!!document.querySelector('#list li[data-s=\"designer\"] .fork-toggle')"},
                  {"eval": "document.querySelector('#list li[data-s=\"designer\"] .fork-toggle').click(), 1"},
                  {"until": f"!!{more}"}, {"eval": f"window.__more = {more}, window.__more.focus(), 1"})
        self.ev("session.said", "notes", text="a new line moves the snapshot on")
        self.settle()
        got = self.page({"sleep": 800}, {"eval": f"[window.__more === {more}, document.activeElement === window.__more]"})
        self.assertEqual(got[-1]["eval"], [True, True])

    def test_set_role_is_not_offered_to_a_direction(self):
        # a direction has its own shelf and board: "Set role" would turn it into an agent
        self.stand()
        menu = ("(() => { document.querySelector('main .head .menu-btn').click();"
                " return [...document.querySelectorAll('.menu [role=menuitem], .menu button')].map((b) => b.textContent.trim()); })()")
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/design-system"},
                        {"until": "main.dataset.for === 'design-system' && !!document.querySelector('main .head .menu-btn')"},
                        {"eval": menu})
        self.assertTrue(got[-1]["eval"], got)
        self.assertNotIn("Set role…", got[-1]["eval"])

    def test_set_role_moves_a_session_from_sessions_to_the_team(self):
        self.stand()
        self.ev("session.gist", "notes", text="Sorted the inbox, nothing left",
                channel="session", sender="notes")   # a last reply, not a role
        menu = ("(() => { document.querySelector('main .head .menu-btn').click();"
                " return [...document.querySelectorAll('.menu [role=menuitem], .menu button')].map((b) => b.textContent.trim()); })()")
        pick = ("[...document.querySelectorAll('.menu [role=menuitem], .menu button')]"
                ".find((b) => b.textContent.trim() === 'Set role…').click(), 1")
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/notes"},
                        {"until": "main.dataset.for === 'notes' && !!document.querySelector('main .head .menu-btn')"},
                        {"eval": menu}, {"eval": pick}, {"until": "!!document.querySelector('.role-input')"},
                        {"eval": "document.querySelector('.role-input').value"})
        self.assertIn("Set role…", got[2]["eval"])
        self.assertEqual(got[-1]["eval"], "")                # without a role there is nothing to offer: the gist is no role
        self.assertEqual(self.req("POST", "/api/session/role", {"session": "notes", "about": "  "})[0], 400)
        self.assertEqual(self.req("POST", "/api/session/role", {"session": "hub-dev", "about": "x"})[0], 409)   # an agent already
        self.req("POST", "/api/session/role", {"session": "notes", "about": "Keeps   the notes"})
        (ev,) = [e for e in self.spooled() if e["type"] == "session.role_set"]
        self.assertEqual((ev["entity"], ev["data"]["role"], ev["data"]["about"], ev["data"]["owner"]),
                         ("notes", "agent", "Keeps the notes", True))   # the same fact as Telegram's "Set role"
        self.ev("session.role_set", "notes", role="agent", about="Keeps the notes", channel="web", owner=True)
        by = {g["g"]: g for g in self.shelves()[0]}
        self.assertIn("notes", by["agents"]["rows"])
        self.assertNotIn("notes", by["workers"]["rows"])


def load_tests(loader, standard, pattern):
    return unittest.TestSuite(RolesList(n) for n in RolesList.__dict__ if n.startswith("test_"))
