"""v0.46.0, his note of 12 Dec: a research ran in the background and "I would otherwise have had no idea". A task now
has its own window from the first second: each step as it happens, then what it found, in the same place."""

APPLY = """async (steps) => {
  const s = window.__jarvis.store, wait = (ms) => new Promise((r) => setTimeout(r, ms)), at = '2026-11-16T15:40:00';
  const ev = (type, data) => s.apply({ v: 2, type, ts: at, data });
  const task = (labels, state, extra = {}) => ({ id: 'task-snow', goal: 'Soft-flex park snowboards for sale in Saskatoon', state, started: '2026-11-16T15:39:20',
    cost_usd: 0.02, cap_usd: 0.3, files: [], asks: [], transcript: [],
    steps: labels.map((label, i) => ({ n: i + 1, label, state: state === 'running' && i === labels.length - 1 ? 'now' : 'done' })),
    ...(state === 'running' ? { step: { n: labels.length, of: labels.length, label: labels[labels.length - 1] } } : {}), ...extra });
  const read = () => { const w = document.querySelector('jv-agent-task[task-id="task-snow"]'); if (!w) return null;
    const q = (sel) => [...w.querySelectorAll(sel)].map((e) => e.textContent.trim());
    return { state: w.querySelector('article').dataset.state, trail: q('.jv-agent-task__trail li'), line: q('.jv-agent-task__line')[0], now: !!w.querySelector('.jv-agent-task__now'),
             sources: q('.jv-agent-task__site'), result: w.querySelector('.jv-agent-task__result'), kicker: w.closest('jv-window')?.getAttribute('heading') }; };
  const out = {};
  ev('task.updated', { task: task(steps.slice(0, 4), 'running') });
  ev('window.push', { id: 'w-task-snow', type: 'agent_task', ref: 'task-snow', title: 'Soft-flex park snowboards', size: '2x2' });
  await wait(300); out.first = read();
  // another window arrives: the Stage lays everything out again (the task's window is moved in the page)
  ev('window.push', { id: 'w-other', type: 'notice', title: 'A note', size: '2x1', data: { kind: 'info', heading: 'A note', text: 'Something else.' } });
  await wait(300);
  ev('task.updated', { task: task(steps, 'running') });
  await wait(300); out.later = read();
  const text = 'I found one shop.\\n\\n**Outtabounds is the one I could confirm.**\\n\\n- **Armada Tuffy:** C$499.95, a true twin.\\n- Ride Kink: on sale.\\n\\n## Other shops\\n<img src=x onerror="window.__pwned = 1"> See [the list](https://example.com/x).';
  ev('task.updated', { task: task(steps, 'done', { ended: at, cost_usd: 0.1, transcript: [{ at, who: 'claude', text }] }) });
  ev('window.push', { id: 'w-task-snow', type: 'agent_task', ref: 'task-snow', title: 'Soft-flex park snowboards', size: '3x2' });
  await wait(400); const done = read();
  out.done = { state: done.state, trail: done.trail, now: done.now, sources: done.sources, text: done.result?.textContent || '',
               strong: [...(done.result?.querySelectorAll('strong') || [])].map((e) => e.textContent), items: done.result?.querySelectorAll('li').length,
               images: done.result?.querySelectorAll('img').length, links: done.result?.querySelectorAll('a').length, pwned: window.__pwned === 1,
               focusable: done.result?.tabIndex, windows: document.querySelectorAll('jv-agent-task[task-id="task-snow"]').length };
  return out; }"""
STEPS = ["Searching: soft flex park snowboards Saskatoon", "Searching: snowboard shops Saskatoon", "Reading: outtabounds.ca", "Reading: sportchek.ca",
         "Searching: Armada Tuffy flex rating", "Reading: outtabounds.ca", "Reading: playitagainsports.com"]


def test_a_task_shows_each_step_as_it_happens_and_then_what_it_found_in_the_same_window(hub):
    page = hub.scene("stage-active", theme="night")
    got = page.evaluate(APPLY, STEPS)
    first, later, done = got["first"], got["later"], got["done"]
    # while it runs: what it has done (dim, ticked), and under it what it is doing now, with the working mark
    assert first["kicker"] == "Claude" and first["state"] == "running" and first["now"] is True
    assert first["trail"] == STEPS[:3] and first["line"].endswith("Reading: sportchek.ca · 4 of 4"), first
    assert first["sources"] == ["outtabounds.ca", "sportchek.ca"]
    # it keeps following the task after the Stage has moved its window (before v0.46.0 it froze on the old step)
    assert later["line"].endswith("Reading: playitagainsports.com · 7 of 7"), later
    assert later["trail"] == STEPS[2:6] and later["sources"] == ["outtabounds.ca", "sportchek.ca", "playitagainsports.com"]   # each site once
    # done: the result in this same window, as readable text; nothing in it is run or loaded
    assert done["state"] == "done" and done["trail"] == [] and done["now"] is False and done["windows"] == 1
    assert "I found one shop." in done["text"] and "**" not in done["text"] and "##" not in done["text"]
    assert done["strong"][:2] == ["Outtabounds is the one I could confirm.", "Armada Tuffy:"] and "Other shops" in done["strong"]
    assert done["items"] == 2 and done["images"] == 0 and done["links"] == 0 and done["pwned"] is False
    assert "<img src=x" in done["text"] and "See the list." in done["text"]            # shown as words, the link as its words
    assert done["focusable"] == 0 and len(done["sources"]) == 3
    assert hub.problems == []


DONE = """async () => {
  const s = window.__jarvis.store, wait = (ms) => new Promise((r) => setTimeout(r, ms)), at = '2026-11-16T15:40:00';
  const ev = (type, data) => s.apply({ v: 2, type, ts: at, data });
  const text = 'The **Burton Cultivator** is the pick.\\n\\n| Board | Flex | Price |\\n|---|---|---|\\n| [Burton Cultivator](https://shop.example/c) | Soft | C$420 |\\n| Ride Agenda | **Soft** | C$450 |\\n\\nSources:\\n- [A review](https://r.example/x)';
  const task = (pictures) => ({ id: 'task-131246-1', goal: 'Which soft park board', state: 'done', started: '2026-11-16T15:39:20', ended: at,
    cost_usd: 0.1, cap_usd: 0.3, files: [], asks: [], steps: [{ n: 1, label: 'Reading: shop.example', state: 'done' }],
    transcript: [{ at, who: 'claude', text }], ...(pictures ? { pictures } : {}) });
  ev('task.updated', { task: task() });
  ev('window.push', { id: 'w-task-131246-1', type: 'agent_task', ref: 'task-131246-1', title: 'Which soft park board', size: '3x2' });
  await wait(300);
  const w = () => document.querySelector('jv-agent-task[task-id="task-131246-1"]');
  const before = { pics: w().querySelectorAll('.jv-agent-task__tile--pic img').length, line: w().querySelector('.jv-agent-task__line')?.textContent || null };
  ev('task.updated', { task: task([
    { src: '/api/task-picture/task-131246-1-0.jpg', alt: 'Burton Cultivator', href: 'https://shop.example/c' },
    { src: 'https://elsewhere.example/a.jpg', alt: 'From somewhere else' },
    { src: '/api/task-picture/task-131246-1-1.jpg', alt: 'Ride Agenda' }]) });
  await wait(500);
  const el = w(), t = el.querySelector('.jv-agent-task__table table');
  return { before, pics: [...el.querySelectorAll('.jv-agent-task__tile--pic img')].map((i) => [i.getAttribute('src'), i.naturalWidth > 0]),
           names: [...el.querySelectorAll('.jv-agent-task__tile--pic figcaption')].map((e) => e.textContent),
           head: [...t.querySelectorAll('th')].map((e) => e.textContent), cells: [...t.querySelectorAll('tbody tr')].map((r) => [...r.cells].map((c) => c.textContent)),
           bars: el.querySelector('.jv-agent-task__result').textContent.includes('|'), links: el.querySelectorAll('.jv-agent-task__result a').length,
           above: el.querySelector('.jv-agent-task__wall').getBoundingClientRect().top <= el.querySelector('.jv-agent-task__result').getBoundingClientRect().top }; }"""


def test_a_finished_research_shows_its_pictures_and_tables_and_no_line_that_only_says_finished(hub):
    import base64

    jpeg = base64.b64decode("/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAAA//EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AN//Z")
    page = hub.scene("stage-active", theme="night")
    page.route("**/api/task-picture/**", lambda route: route.fulfill(status=200, content_type="image/jpeg", body=jpeg))
    got = page.evaluate(DONE)
    assert got["before"] == {"pics": 0, "line": None}                 # the answer is its own "finished"
    # only pictures Jarvis saved himself are shown; an address from anywhere else never reaches an <img>
    assert [src for src, _ in got["pics"]] == ["/api/task-picture/task-131246-1-0.jpg", "/api/task-picture/task-131246-1-1.jpg"]
    assert all(loaded for _, loaded in got["pics"]) and got["names"] == ["Burton Cultivator", "Ride Agenda"]
    assert got["head"] == ["Board", "Flex", "Price"]
    assert got["cells"] == [["Burton Cultivator", "Soft", "C$420"], ["Ride Agenda", "Soft", "C$450"]]
    assert got["bars"] is False and got["links"] == 0 and got["above"] is True
    assert hub.problems == []
