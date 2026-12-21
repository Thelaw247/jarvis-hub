"""v0.52.0: the second mind. A slower, stronger model thinks after each exchange and leaves notes the fast voice
reads on its next turn (JARVIS_RESEARCH_INTUITION.md part D). The turn never waits for it, it never speaks or acts,
and what it writes is never logged. A stand-in client plays Claude; every word here is made up."""
import asyncio
import logging
from types import SimpleNamespace as NS

from jarvis.core import reasoner as rz
from jarvis.core.reasoner import Reasoner, parse

GOOD = ('{"doing": "Starting a hardware build: a light sensor on an Arduino.", '
        '"next": ["If he asks for the sketch: read a photoresistor on A0.", "If he asks for the case: open Fusion on the free screen."], '
        '"better": "Open what he asks for at once instead of asking leave.", "offer": "A folder for this project in Documents."}')


class Keyed:
    async def call(self, fn):
        return await fn("made-up-key")


class Client:
    def __init__(self, answers=(GOOD,), fail_on_effort=False):
        self.sent, self.answers, self.fail_on_effort = [], list(answers), fail_on_effort
        self.messages = NS(create=self.create)

    async def create(self, **request):
        self.sent.append(request)
        if self.fail_on_effort and "extra_body" in request:
            raise RuntimeError("400: output_config: Extra inputs are not permitted")
        await asyncio.sleep(0.01)
        text = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return NS(content=[NS(type="thinking", thinking="", signature="x"), NS(type="text", text=text)],
                  usage=NS(input_tokens=2100, output_tokens=900))


def mind(client, hub=None, **kw):
    return Reasoner(Keyed(), NS(hub=lambda: dict(hub or {})), situation=lambda: "# Now\nTuesday, 6:20 pm.\nFree screen: the monitor.",
                    lessons=lambda: "- windows: two apps go side by side.", client_factory=lambda key: client, gap_s=0.0, **kw)


def test_an_answer_becomes_four_short_notes_and_junk_becomes_nothing():
    notes = parse("Here you go:\n" + GOOD)
    assert notes["doing"].startswith("Starting a hardware build") and len(notes["next"]) == 2 and notes["offer"]
    assert parse("no json at all") == {"doing": "", "next": [], "better": "", "offer": ""}
    assert parse('{"doing": 7, "next": "soon"}') == {"doing": "7", "next": [], "better": "", "offer": ""}
    long = parse('{"doing": "' + "word " * 100 + '", "next": ["a", "b", "c", "d", ""]}')
    assert len(long["doing"]) <= rz.LINE and long["doing"].endswith("...") and long["next"] == ["a", "b", "c"]


def test_it_thinks_after_the_turn_and_the_talker_reads_its_notes_next_time(caplog):
    client = Client()
    m = mind(client)

    async def go():
        assert m.note() == ""
        m.heard("could you open a new project in Fusion for me", "I can open Fusion. Shall I open the app?")
        assert client.sent == [] and m.note() == ""          # the reply did not wait: nothing has been sent yet
        await m._task
    with caplog.at_level(logging.INFO, logger="jarvis.core.reasoner"):
        asyncio.run(go())
    (request,) = client.sent
    assert request["model"] == "claude-opus-5-5" and request["extra_body"] == {"output_config": {"effort": "medium"}}
    assert "temperature" not in request and "thinking" not in request and request["max_tokens"] == rz.MAX_TOKENS
    brief = request["messages"][0]["content"]
    assert "Free screen: the monitor" in brief and "two apps go side by side" in brief
    assert "De Wet: could you open a new project in Fusion for me\nJarvis: I can open Fusion. Shall I open the app?" in brief
    note = m.note()
    assert note.startswith("Your own notes (the slower half of you") and "never read them out" in note
    assert "- What he is doing: Starting a hardware build" in note and note.count("- Likely next: ") == 2
    assert "- Do better than last time: Open what he asks for at once" in note and "- Worth offering once" in note
    # the log has times and counts, never his words or the notes (C21)
    fields = [r.jv for r in caplog.records if getattr(r, "jv", None)]
    assert fields and fields[-1]["in_count"] == 2100 and fields[-1]["out_count"] == 900 and fields[-1]["notes_count"] == 5
    assert "Fusion" not in caplog.text and "hardware" not in caplog.text


def test_it_is_off_when_he_says_so_and_small_talk_is_not_thought_about():
    for hub in ({"second_mind": "off"}, {"off_record": True}):
        client = Client()
        m = mind(client, hub)

        async def go(m=m):
            m.heard("open the drawing program and the editor", "Both are open.")
            assert m._task is None and await m.think() is None
        asyncio.run(go())
        assert client.sent == []
    client = Client()
    m = mind(client, {"second_mind": "sonnet"})

    async def short():
        m.heard("thanks Jarvis", "Very good, sir.")                 # two words: kept for context, no pass
        assert m._task is None and len(m.turns) == 1
        m.heard("now open the editor as well please", "It's open.")
        await m._task
    asyncio.run(short())
    assert [r["model"] for r in client.sent] == ["claude-sonnet-5-5"] and "thanks Jarvis" in client.sent[0]["messages"][0]["content"]


def test_one_pass_at_a_time_a_cap_a_day_and_notes_that_fade(monkeypatch):
    now = [1_000_000.0]
    client = Client()
    m = mind(client, clock=lambda: now[0])

    async def go():
        m.heard("open the drawing program for me", "Open.")
        first = m._task
        await asyncio.sleep(0.004)                                  # the first pass is with Claude now
        m.heard("and put it on the monitor please", "Done.")       # while it runs: one more follows it, on the newest turns
        assert m._task is first and m._again is True
        await first
    asyncio.run(go())
    assert len(client.sent) == 2 and "put it on the monitor" in client.sent[1]["messages"][0]["content"]
    assert m.note() != ""
    now[0] += rz.KEEP_S + 1
    assert m.note() == ""                                           # twenty minutes on, it no longer speaks for the moment
    monkeypatch.setattr(rz, "DAY_MOST", 3)

    async def more():
        return [await m.think(), await m.think()]
    third, fourth = asyncio.run(more())
    assert third is not None and fourth is None and len(client.sent) == 3   # the day's cap holds


def test_an_api_that_does_not_know_effort_is_asked_again_without_it_and_a_failure_is_quiet():
    client = Client(fail_on_effort=True)
    m = mind(client)

    async def go():
        m.heard("open the drawing program for me", "Open.")
        await m._task
    asyncio.run(go())
    assert len(client.sent) == 2 and "extra_body" not in client.sent[1] and m._effort is False and m.note() != ""

    class Down:
        async def call(self, fn):
            raise ConnectionError("no network")
    m2 = Reasoner(Down(), NS(hub=dict), gap_s=0.0)

    async def down():
        m2.heard("open the drawing program for me", "Open.")
        await m2._task
    asyncio.run(down())
    assert m2.note() == "" and m2.passes == 1                       # the fast half simply carries on alone


def test_the_now_card_carries_the_notes_but_the_second_mind_reads_it_without_them():
    from jarvis.voice.service import VoiceService

    svc = object.__new__(VoiceService)
    svc.now_lines, svc.screen_note = None, lambda: "His screens right now:\n- ..."
    svc.reasoner = NS(note=lambda: "Your own notes (made up):\n- What he is doing: testing")
    with_notes, without = svc.now_card(), svc.now_card(notes=False)
    assert with_notes.endswith("- What he is doing: testing") and "Your own notes" not in without and "His screens right now" in without
    svc.reasoner = None
    assert svc.now_card() == without
