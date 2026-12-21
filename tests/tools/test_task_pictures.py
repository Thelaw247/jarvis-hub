"""v0.47.0: pictures of what a research found, the answer first, one retry, and the agent off Jarvis's loop."""
from __future__ import annotations

import asyncio
import io
from pathlib import Path

import pytest

from jarvis.tasks import pictures, runner

RESULT = """The [Burton Cultivator](https://shop.example/cultivator) is the pick at about $420 CAD.

- Softer flex than the [Ride Agenda](https://other.example/agenda?x=1&y=2)
- A bare link https://shop.example/nothing is not a named thing
- [Insecure](http://shop.example/plain) is left out

Sources:
- [A review](https://reviews.example/boards)
"""


def test_links_are_the_named_things_and_never_the_sources():
    assert pictures.links(RESULT) == [("Burton Cultivator", "https://shop.example/cultivator"),
                                      ("Ride Agenda", "https://other.example/agenda?x=1&y=2")]
    many = " ".join(f"[Thing {i}](https://s.example/{i})" for i in range(12))
    assert len(pictures.links(many)) == pictures.MOST
    assert pictures.links("[Ab](https://s.example/a) and again [Ab](https://s.example/a)") == [("Ab", "https://s.example/a")]


@pytest.mark.parametrize(("url", "addresses", "ok"), [
    ("https://shop.example/x", ["93.184.216.34"], True),
    ("http://shop.example/x", ["93.184.216.34"], False),            # not https
    ("https://shop.example:8443/x", ["93.184.216.34"], False),      # an odd port
    ("https://user@shop.example/x", ["93.184.216.34"], False),
    ("https://127.0.0.1/x", ["127.0.0.1"], False),                  # a number, and this laptop
    ("https://printer.example/x", ["192.168.1.20"], False),         # his home network
    ("https://core.example/x", ["127.0.0.1"], False),               # a name that points back here
    ("https://mixed.example/x", ["93.184.216.34", "10.0.0.5"], False),
    ("https://meta.example/x", ["169.254.169.254"], False),
    ("https://nowhere.example/x", [], False),
])
def test_only_public_https_addresses_are_fetched(url, addresses, ok):
    def resolve(host, port, **_):
        return [(2, 1, 6, "", (a, port)) for a in addresses]

    assert pictures.public(url, resolve) is ok


def test_the_preview_picture_is_read_from_the_page():
    html = '''<head><meta name="twitter:image" content="https://cdn.example/t.jpg">
    <meta content="/img/board.jpg?w=800&amp;h=600" property="og:image"></head>'''
    assert pictures.picture_link(html, "https://shop.example/p/1") == "https://shop.example/img/board.jpg?w=800&h=600"
    assert pictures.picture_link('<meta property="og:image" content="http://plain.example/a.jpg">', "https://s.example/") is None
    assert pictures.picture_link("<p>nothing</p>", "https://s.example/") is None


def _png(w=600, h=400) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (w, h), (200, 60, 40)).save(out, "PNG")
    return out.getvalue()


def test_a_picture_is_saved_again_small_and_only_as_pixels():
    small = pictures.small_copy(_png())
    assert small and small[:2] == b"\xff\xd8"                        # a JPEG, whatever arrived
    from PIL import Image

    assert Image.open(io.BytesIO(small)).width <= pictures.WIDTH
    assert pictures.small_copy(b"<html><script>alert(1)</script></html>") is None
    assert pictures.small_copy(b"%PDF-1.4 not a picture") is None
    assert pictures.small_copy(_png(8, 8)) is None                   # a tracking dot is not a picture of anything
    assert pictures.small_copy(b'<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>') is None
    assert pictures.small_copy(b"\x89PNG\r\n\x1a\n" + b"<html>not really</html>") is None


class Reply:
    def __init__(self, status=200, kind="text/html", body=b"", location=None):
        self.status_code, self.body = status, body
        self.headers = {"content-type": kind, **({"location": location} if location else {})}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def aiter_bytes(self):
        for i in range(0, len(self.body), 65536):
            yield self.body[i:i + 65536]


class Web:
    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def stream(self, method, url):
        self.asked.append((method, url))
        return self.pages.get(url, Reply(404))


def _page(img):
    return Reply(body=f'<meta property="og:image" content="{img}">'.encode())


def test_gather_saves_copies_and_survives_every_bad_page(tmp_path: Path):
    web = Web({
        "https://shop.example/cultivator": _page("https://cdn.example/c.png"),
        "https://cdn.example/c.png": Reply(kind="image/png", body=_png()),
        "https://other.example/agenda?x=1&y=2": Reply(302, location="https://inside.example/agenda"),   # hops to his network
        "https://inside.example/agenda": _page("https://cdn.example/c.png"),
    })
    text = RESULT + ""
    ok = lambda url: "inside.example" not in url   # noqa: E731
    got = asyncio.run(pictures.gather(tmp_path, "task-131246-1", text, client=web, check=ok))
    assert got == [{"src": "/api/task-picture/task-131246-1-0.jpg", "alt": "Burton Cultivator",
                    "href": "https://shop.example/cultivator"}]
    assert all(method == "GET" for method, _ in web.asked)
    assert "https://inside.example/agenda" not in [u for _, u in web.asked]   # refused before any request
    saved = pictures.picture_path(tmp_path, "task-131246-1-0.jpg")
    assert saved and saved.read_bytes()[:2] == b"\xff\xd8"
    # keys are exact: nothing else under the folder, or outside it, can be asked for
    for bad in ("../task-131246-1-0.jpg", "task-131246-1-0.jpg/..", "task-1-0.jpg", "x.jpg", "task-131246-1-0.png", ""):
        assert pictures.picture_path(tmp_path, bad) is None
    assert asyncio.run(pictures.gather(tmp_path, "../../x", text, client=web, check=ok)) == []
    assert asyncio.run(pictures.gather(tmp_path, "task-131246-2", "No links here.", client=web, check=ok)) == []


def test_a_page_that_is_too_big_or_not_a_picture_gives_nothing(tmp_path: Path):
    web = Web({
        "https://a.example/1": _page("https://cdn.example/huge.jpg"),
        "https://cdn.example/huge.jpg": Reply(kind="image/jpeg", body=b"\xff\xd8" + b"0" * (pictures.PICTURE_BYTES + 10)),
        "https://a.example/2": _page("https://cdn.example/page.html"),
        "https://cdn.example/page.html": Reply(kind="text/html", body=b"<html>"),
        "https://a.example/3": Reply(kind="application/pdf", body=b"%PDF"),
    })
    text = "[One](https://a.example/1) [Two](https://a.example/2) [Three](https://a.example/3)"
    assert asyncio.run(pictures.gather(tmp_path, "task-131246-3", text, client=web, check=lambda u: True)) == []


def test_the_answer_comes_first_and_is_said_plainly():
    said = "I have enough to answer the question. I'm writing it up now.\n\nThe Cultivator is the pick.\n\nDetails."
    assert runner.tidy_result(said).startswith("The Cultivator is the pick.")
    assert runner.tidy_result("Here's what I found:\n\nGet the 154.") == "Get the 154."
    assert runner.tidy_result("I have enough to answer.") == "I have enough to answer."      # never left with nothing
    assert runner.tidy_result("I would pick the Cultivator.\n\nWhy.") == "I would pick the Cultivator.\n\nWhy."
    assert runner.spoken("The **[Burton Cultivator](https://shop.example/c)** at `$420`.") == "The Burton Cultivator at $420."


def test_own_loop_runs_elsewhere_and_stops_when_the_wait_stops():
    import threading

    async def main():
        seen = {}

        async def work():
            seen["thread"] = threading.current_thread()
            await asyncio.sleep(0.01)

        await runner._own_loop(work)
        assert seen["thread"] is not threading.main_thread()

        stopped = asyncio.Event()
        here = asyncio.get_running_loop()

        async def long():
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                here.call_soon_threadsafe(stopped.set)
                raise

        waiting = asyncio.create_task(runner._own_loop(long))
        await asyncio.sleep(0.1)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        await asyncio.wait_for(stopped.wait(), 2)

        async def broken():
            raise ValueError("no")

        with pytest.raises(ValueError):
            await runner._own_loop(broken)

    asyncio.run(main())


def _runner(agent, picture=None):
    from jarvis.tasks import TaskRunner
    from jarvis.tools import Registry, ToolContext

    events, said = [], []

    async def publish(t, d):
        events.append((t, d))

    async def announce(text, context=None):
        said.append(text)

    r = TaskRunner(Path("/tmp/jarvis-test"), Registry(), lambda origin="task": ToolContext(root=Path("."), origin=origin),
                   keyed=None, publish=publish, announce=announce, agent=agent, picture=picture)
    return r, events, said


def test_a_research_whose_process_dies_starts_again_once_by_itself():
    class ProcessError(Exception):
        pass

    calls = []

    async def agent(task, note, opts):
        calls.append(1)
        if len(calls) == 1:
            raise ProcessError("exit 1")
        return "I have enough to answer. I'm writing it up now.\n\nGet the **[Cultivator](https://shop.example/c)**.", 0.1

    async def main():
        r, events, said = _runner(agent)
        t = await r.start("research", "which board")
        await t.handle
        return t, said

    t, said = asyncio.run(main())
    assert len(calls) == 2 and t.state == "done" and "Starting again" in t.steps
    assert said == ["Get the Cultivator."]                       # the answer, said plainly; not the remark, not the link

    async def always(task, note, opts):
        calls.append(1)
        raise ProcessError("exit 1")

    async def again():
        r, _events, _said = _runner(always)
        t = await r.start("research", "which board")
        await t.handle
        return t

    before = len(calls)
    assert asyncio.run(again()).state == "failed" and len(calls) == before + 2   # twice, never a third time


def test_pictures_arrive_after_the_answer_and_fit_the_contract():
    import json

    import jsonschema

    order = []

    async def agent(task, note, opts):
        return "Get the [Cultivator](https://shop.example/c).", 0.1

    async def picture(root, task_id, text):
        order.append("pictures")
        return [{"src": f"/api/task-picture/{task_id}-0.jpg", "alt": "Cultivator", "href": "https://shop.example/c"}]

    async def main():
        r, events, said = _runner(agent, picture)
        original = r.announce

        async def announce(text, context=None):
            order.append("said")
            await original(text, context)

        r.announce = announce
        t = await r.start("research", "which board")
        await t.handle
        return t, events

    t, events = asyncio.run(main())
    assert order == ["said", "pictures"]                          # he has the answer before any shop is contacted
    last = [d["task"] for kind, d in events if kind == "task.updated"][-1]
    assert last["pictures"][0]["alt"] == "Cultivator"
    schema = json.loads(Path("contracts/agent_task.schema.json").read_text())
    store = {}
    for f in Path("contracts").glob("*.json"):
        doc = json.loads(f.read_text())
        store[doc.get("$id", f.name)] = doc
        store[f.name] = doc
    resolver = jsonschema.RefResolver(base_uri=schema.get("$id", ""), referrer=schema, store=store)
    jsonschema.validate(last, schema, resolver=resolver)
    bad = {**last, "pictures": [{"src": "https://elsewhere.example/a.jpg", "alt": "x"}]}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema, resolver=resolver)


def test_voice_models_keep_loading_until_they_are_in():
    from jarvis.core import app as core_app

    class Voice:
        def __init__(self):
            self._parts, self._load, self.tries, self.reasons = None, None, 0, ["no key yet", "no key yet", ""]

        def missing(self):
            return self.reasons.pop(0) if len(self.reasons) > 1 else self.reasons[0]

        def preload(self):
            self.tries += 1

            async def load():
                if self.tries == 1:
                    raise RuntimeError("first load fails")
                self._parts = object()

            self._load = asyncio.ensure_future(load())

    async def main():
        v = Voice()
        await asyncio.wait_for(core_app._keep_warming(v, tries=12, every_s=0.01), 2)
        return v

    v = asyncio.run(main())
    assert v._parts is not None and v.tries == 2                  # waited for the key, then tried again after a failure
