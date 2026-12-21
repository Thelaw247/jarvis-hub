"""v0.49.0 (his ask of 13 Dec, after going through Huw's reels): the research tile wall, the live log and the desk
display for a second screen, the start-up sequence, the orb's colour, and the route window."""

TASK = """(state, extra) => ({ id: 'task-131246-1', goal: 'Which soft park board', state, started: '2026-11-16T15:39:20', cost_usd: 0.1, cap_usd: 0.3,
  files: [], asks: [], transcript: [], steps: [{ n: 1, label: 'Reading: shop.example', state: state === 'running' ? 'now' : 'done' }],
  ...(state === 'running' ? { step: { n: 1, of: 1, label: 'Reading: shop.example' } } : { ended: '2026-11-16T15:40:00' }), ...extra })"""


def test_a_research_shows_as_a_wall_of_tiles_beside_its_answer(hub):
    page = hub.scene("stage-active", theme="night")
    got = page.evaluate("""async (mk) => { const task = eval(mk), s = window.__jarvis.store, ev = (type, data) => s.apply({ v: 2, type, ts: '2026-11-16T15:40:00', data });
      const board = { headline: { value: 'C$420', label: 'The pick: Burton Cultivator' },
        charts: [{ title: 'Price by board', unit: 'CAD', bars: [{ label: 'Cultivator', value: 420 }, { label: 'Agenda', value: 450 }] }],
        cards: [{ title: 'Why it wins', text: '<b onclick=alert(1)>Soft</b> and forgiving.' }] };
      ev('task.updated', { task: task('done', { board, transcript: [{ at: '2026-11-16T15:40:00', who: 'claude', text: 'Get the Cultivator.' }] }) });
      ev('window.push', { id: 'w-task-131246-1', type: 'agent_task', ref: 'task-131246-1', title: 'Which soft park board', size: '4x2' });
      await new Promise((r) => setTimeout(r, 500));
      const el = document.querySelector('jv-agent-task[task-id="task-131246-1"]'), q = (sel) => [...el.querySelectorAll(sel)].map((e) => e.textContent.trim());
      return { stat: q('.jv-agent-task__stat'), cap: q('.jv-agent-task__cap'), bars: el.querySelectorAll('.jv-mini-chart__bar').length, values: q('.jv-mini-chart__value'),
               card: q('.jv-agent-task__tile--card')[0], bold: el.querySelectorAll('.jv-agent-task__tile--card b').length, answer: q('.jv-agent-task__result')[0],
               wall: !!el.querySelector('.jv-agent-task--wall') }; }""", TASK)
    assert got["stat"] == ["C$420"] and got["cap"] == ["The pick: Burton Cultivator"] and got["wall"] is True
    assert got["bars"] == 2 and got["values"] == ["420", "450"]                         # the chart drew from the numbers
    assert "<b onclick=alert(1)>Soft</b> and forgiving." in got["card"] and got["bold"] == 0   # outside words stay words
    assert got["answer"] == "Get the Cultivator."
    assert hub.problems == []


def test_the_live_log_writes_a_line_as_each_thing_happens_and_stands_alone_on_its_screen(hub):
    page = hub.scene("log", theme="night")
    got = page.evaluate("""async (mk) => { const task = eval(mk), s = window.__jarvis.store, ev = (type, data) => s.apply({ v: 2, type, ts: '2026-11-16T15:40:00', data }), wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const read = () => [...document.querySelectorAll('.jv-log__line')].map((l) => [l.dataset.tag, l.querySelector('.jv-log__text').textContent]);
      const before = read().length;
      ev('orb.state', { state: 'thinking' }); ev('task.updated', { task: task('running', {}) });
      ev('caption.show', { text: '<i>On it.</i>', ttl_ms: 3000 }); ev('task.updated', { task: task('done', {}) });
      await wait(200);
      const chrome = getComputedStyle(document.querySelector('#chrome')).display, foot = getComputedStyle(document.querySelector('#foot')).display;
      location.hash = '#/now'; await wait(300);
      return { before, lines: read(), bare: document.documentElement.dataset.bare ?? null, chrome, foot, after: getComputedStyle(document.querySelector('#foot')).display,
               italics: document.querySelectorAll('.jv-log__text i').length }; }""", TASK)
    assert got["before"] == 0                                                  # what was there at load is not news
    assert got["chrome"] == "none" and got["foot"] == "none" and got["after"] != "none" and got["bare"] is None   # alone on its screen; the hub comes back
    assert hub.problems == []


def test_the_log_lines_read_in_order_with_their_tags(hub):
    page = hub.scene("log", theme="night")
    lines = page.evaluate("""async (mk) => { const task = eval(mk), s = window.__jarvis.store, ev = (type, data) => s.apply({ v: 2, type, ts: '2026-11-16T15:40:00', data });
      ev('orb.state', { state: 'thinking' }); ev('task.updated', { task: task('running', {}) });
      ev('caption.show', { text: '<i>On it.</i>', ttl_ms: 3000 }); ev('task.updated', { task: task('done', {}) });
      await new Promise((r) => setTimeout(r, 200));
      return [...document.querySelectorAll('.jv-log__line')].map((l) => [l.dataset.tag, l.querySelector('.jv-log__text').textContent]); }""", TASK)
    assert lines == [["THINKS", "Thinking"], ["TASK", "Started: Which soft park board"], ["TASK", "Which soft park board › Reading: shop.example"],
                     ["SAID", "<i>On it.</i>"], ["TASK", "Which soft park board: finished · $0.10"]]


def test_the_desk_display_says_alert_in_big_letters_and_shows_the_work_in_progress(hub):
    page = hub.scene("desk-working", theme="night")
    work = page.evaluate("[document.querySelector('.jv-desk__word')?.textContent, document.querySelector('.jv-desk__work b')?.textContent, getComputedStyle(document.querySelector('#chrome')).display]")
    assert work == ["Thinking", "Soft-flex park snowboards in Saskatoon", "none"]
    page = hub.scene("desk-alert", theme="night")
    big = page.evaluate("[document.querySelector('.jv-desk__big')?.textContent, document.querySelector('.jv-desk').dataset.big, document.querySelector('.jv-desk jv-orb').getAttribute('alert'), parseFloat(getComputedStyle(document.querySelector('.jv-desk__big')).fontSize)]")
    assert big[:3] == ["ALERT", "alert", "crit"] and big[3] >= 80
    assert hub.problems == []


def test_start_up_lines_are_real_and_the_sequence_gets_out_of_the_way(hub):
    hub.page.emulate_media(reduced_motion="no-preference")
    page = hub.scene("startup", theme="night", motion="full")
    first = page.evaluate("""(() => { const b = document.querySelector('.jv-startup'); return b && { lines: b.querySelector('pre').textContent.trim().split('\\n'), clicks: getComputedStyle(b).pointerEvents, hidden: b.getAttribute('aria-hidden') }; })()""")
    assert first and first["lines"][0].startswith("JARVIS HUB") and first["lines"][-1] == "READY" and first["clicks"] == "none" and first["hidden"] == "true"
    assert any(x.startswith("LIFE MAP") and "BRANCHES" in x for x in first["lines"]) and any(x.startswith("MICROPHONE") for x in first["lines"])
    page.wait_for_timeout(1500)                                                # under a second in all (v0.50.1)
    assert page.evaluate("document.querySelector('.jv-startup')") is None
    pure = page.evaluate("""import('/core/startup.js').then((m) => [m.wantsStartUp({ settings: {}, size: 'laptop', still: false, stage: false, scene: '' }),
      m.wantsStartUp({ settings: { startup: false }, size: 'laptop' }), m.wantsStartUp({ settings: {}, size: 'laptop', still: true }), m.wantsStartUp({ settings: {}, size: 'strip' }),
      m.wantsStartUp({ settings: {}, size: 'laptop', stage: true }), m.wantsStartUp({ settings: {}, size: 'laptop', scene: 'now' }),
      m.wantsStartUp({ settings: {}, size: 'laptop', woke: true }),
      m.startUpLines({ settings: { muted: true }, approvals: [{ status: 'pending' }], tasks: [], branches: [] }, '0.49.0')])""")
    assert pure[:7] == [True, False, False, False, False, False, False]         # his switch, still screens, the strip, the Stage, scenes, and a voice wake skip it
    assert pure[7] == ["JARVIS HUB 0.49.0", "CORE .......... CONNECTED", "MICROPHONE .... OFF", "WAITING ....... 1 FOR YOUR YES", "READY"]
    assert hub.problems == []


def test_the_orb_takes_his_colour_and_alerts_keep_theirs(hub):
    page = hub.scene("orb-speaking", theme="night")
    got = page.evaluate("""async () => { const s = window.__jarvis.store, root = document.documentElement, stop = () => getComputedStyle(document.querySelector('.jv-orb__stop-beam')).stopColor,
        crit = () => getComputedStyle(root).getPropertyValue('--crit').trim(), set = (accent) => s.apply({ v: 2, type: 'settings.updated', ts: '2026-11-16T15:40:00', data: { ...s.state.settings, accent } });
      const out = { blue: [stop(), root.dataset.accent ?? null, crit()] };
      for (const a of ['cyan', 'rose', 'blue']) { set(a); await new Promise((r) => setTimeout(r, 80)); out['to_' + a] = [stop(), root.dataset.accent ?? null, crit()]; }
      return out; }""")
    assert got["blue"][1] is None and got["to_cyan"][1] == "cyan" and got["to_rose"][1] == "rose" and got["to_blue"][1] is None
    assert len({got["blue"][0], got["to_cyan"][0], got["to_rose"][0]}) == 3 and got["to_blue"][0] == got["blue"][0]
    assert got["blue"][2] == got["to_cyan"][2] == got["to_rose"][2]              # red stays the alert's own
    assert hub.problems == []


def test_the_route_window_draws_its_line_from_numbers_only(hub):
    page = hub.scene("stage-active", theme="night")
    got = page.evaluate("""async () => { const m = await import('/components/route/route.js'), s = window.__jarvis.store;
      const win = structuredClone(m.SAMPLE_ROUTE); win.data.line.push(['<svg onload=alert(1)>', 5], [2000, -40]); win.data.to.name = '<b>Wanuskewin</b>';
      s.apply({ v: 2, type: 'window.push', ts: '2026-11-16T15:40:00', data: win }); await new Promise((r) => setTimeout(r, 500));
      const el = document.querySelector('jv-route'); const d = el.querySelector('.jv-route__line').getAttribute('d');
      return { d, hero: el.querySelector('.jv-route__hero').textContent.split(/\\s+/).filter(Boolean).join(' '), to: el.querySelector('.jv-route__ends b').textContent, bold: el.querySelectorAll('.jv-route__ends b b').length,
               button: el.querySelector('[data-open]')?.textContent.trim(), bad: m.routePath([['x', 1], [5, 5]]).d, kicker: el.closest('jv-window')?.getAttribute('heading') }; }""")
    assert got["d"].startswith("M120 980 L150 900") and got["d"].endswith("L1000 0") and "<" not in got["d"]    # numbers only, kept inside the box
    assert got["hero"] == "17.4 km · 19 min" and got["to"] == "<b>Wanuskewin</b>" and got["bold"] == 0
    assert got["button"].startswith("Open the map") and got["bad"] == "M5 5" and got["kicker"] == "Route"
    assert hub.problems == []


BOARD = """async (card) => { const s = window.__jarvis.store, wait = (ms) => new Promise((r) => setTimeout(r, ms)), at = '2026-11-16T15:40:00';
  const ev = (type, data) => s.apply({ v: 2, type, ts: at, data });
  for (const w of [...s.state.windows]) ev('window.close', { id: w.id });
  s.set({ now_card: card === 'none' ? null : card === 'done' ? { ...s.state.now_card, next_up: null, flag: null, day: { done: 6, total: 6 } } : s.state.now_card, tasks: [] });
  await wait(250);
  const task = (labels, state, extra = {}) => ({ id: 'task-131246-2', goal: 'Good snowboard bindings available to buy in Saskatoon', state, started: '2026-11-16T15:39:40', cost_usd: 0.03, cap_usd: 0.3,
    files: [], asks: [], transcript: [], steps: labels.map((label, i) => ({ n: i + 1, label, state: state === 'running' && i === labels.length - 1 ? 'now' : 'done' })),
    ...(state === 'running' ? { step: { n: labels.length, of: labels.length, label: labels[labels.length - 1] } } : { ended: at }), ...extra });
  const steps = ['Searching: snowboard bindings Saskatoon shops', 'Searching: Saskatoon snowboard shop bindings', 'Searching: snowboard shop Saskatoon SK local', 'Reading: shopmidtown.ca', 'Reading: outtabounds.ca'];
  ev('task.updated', { task: task(steps.slice(0, 1), 'running') });
  ev('window.push', { id: 'w-task-131246-2', type: 'agent_task', ref: 'task-131246-2', title: 'Good snowboard bindings', size: '2x2' });
  await wait(500);
  const now = () => document.querySelector('.jv-now__card'), win = () => document.querySelector('jv-window:has(jv-agent-task)');
  const shown = (n) => !!n && !n.hasAttribute('hidden') && getComputedStyle(n).display !== 'none';
  const over = () => { if (!shown(now())) return 0; const a = win().getBoundingClientRect(), b = now().getBoundingClientRect();
    return Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)); };
  const out = { nowShown: shown(now()), first: over(), h0: win().offsetHeight };
  now()?.querySelector('details')?.setAttribute('open', '');                      // he opens "Why?"
  for (let i = 2; i <= steps.length; i++) { ev('task.updated', { task: task(steps.slice(0, i), 'running') }); await wait(120); }
  await wait(500); out.running = over(); out.h1 = win().offsetHeight;
  const text = Array.from({ length: 14 }, (_, i) => `Paragraph ${i + 1} of the answer, long enough to wrap onto a second line in a narrow window.`).join('\\n\\n');
  ev('task.updated', { task: task(steps, 'done', { transcript: [{ at, who: 'claude', text }] }) });
  ev('window.push', { id: 'w-task-131246-2', type: 'agent_task', ref: 'task-131246-2', title: 'Good snowboard bindings', size: '3x2' });
  await wait(900); out.done = over(); out.h2 = win().offsetHeight;
  return out; }"""


def test_with_nothing_booked_there_is_no_now_window_at_all(hub):
    for card in ("none", "done"):
        got = hub.scene("now-active", theme="night").evaluate(BOARD, card)
        assert got["nowShown"] is False, (card, got)           # no "Nothing booked", no "6 / 6 done today": just the work
    assert hub.problems == []


def test_a_task_window_that_grows_never_ends_up_lying_over_the_now_window(hub):
    got = hub.scene("now-active", theme="night").evaluate(BOARD, "next")
    # v0.63.0 (his report of 21 Dec): with Jarvis's own windows up, the Now window makes way, even with something next
    assert got["nowShown"] is False
    assert abs(got["h1"] - got["h0"]) <= 36, got                # while it works it keeps its height (room for the trail from the start)
    assert got["h2"] > got["h1"] + 40, got                      # the answer makes it much taller ...
    assert got["first"] < 400 and got["running"] < 400 and got["done"] < 400, got   # ... and the two never overlap (px², a hairline at most)
    assert hub.problems == []
