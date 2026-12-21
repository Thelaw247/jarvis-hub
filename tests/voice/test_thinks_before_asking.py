"""v0.53.0: think before asking. On 19 Dec he asked for PyTorch, speech-to-text heard "Pipefort", and the quick
model asked him to spell it twice and then opened a wrong page, while the slower half (Opus) worked out the right
answer from the same two sentences 25 seconds late. Now a reply that is about to ask him to repeat, or to say it
doesn't know or can't, is held before it is spoken and the slower half is asked first. Stand-in clients play Claude."""
import asyncio
from types import SimpleNamespace as NS

from jarvis.core.reasoner import Reasoner
from jarvis.voice.config import VoiceConfig
from jarvis.voice.talker_t1 import DOUBT, THOUGHT, TalkerT1


class Keyed:
    async def call(self, fn): return await fn("k")


def reply(*pieces, tool=None):
    content = [NS(type="text", text="".join(pieces))] if pieces else []
    if tool:
        content.append(NS(type="tool_use", id="t1", name=tool, input={"app": "Fusion"}))
    return NS(pieces=pieces, final=NS(content=content, stop_reason="tool_use" if tool else "end_turn", usage=NS(input_tokens=10, output_tokens=5)))


class Client:
    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []
        self.messages = NS(stream=self.stream)

    def stream(self, **request):
        self.sent.append(request)
        r = self.replies.pop(0)

        class Stream:
            async def __aenter__(s): return s
            async def __aexit__(s, *a): return False

            @property
            def text_stream(s):
                async def gen():
                    for p in r.pieces:
                        yield p
                return gen()

            async def get_final_message(s): return r.final
        return Stream()


def talker(client, think=None, ready=True, tools=None):
    t = TalkerT1(VoiceConfig(), Keyed(), client_factory=lambda key: client, tools=tools)
    t.think, t.can_think = think, (lambda: ready)
    return t


def run(t, text="can you open Pipefort on the web, like for machine learning"):
    said, events = [], []

    async def on_delta(d): said.append(d)
    async def on_think(): events.append("one moment")
    usage = asyncio.run(t.stream(text, on_delta, on_think=on_think, turn_id="turn-1"))
    return "".join(said), events, usage


def test_what_counts_as_a_doubt():
    for line in ("I don't know a site called Pipefort.", "I still don't have a site by that name.", "Could you spell it?",
                 "I'm not sure what you mean by sensor automation thing, sir.", "I can't move windows onto your monitor, though.",
                 "I can open Fusion for you, but I can't create a project inside it yet.", "Which one do you mean?",
                 "Moving them there from here isn't something I've been set up to do.", "Give me a word or two more and I'll pull it up."):
        assert DOUBT.search(line), line
    for line in ("PyTorch is on screen.", "Shall I keep it in Documents, in a folder named for the project?", "Twenty past six.",
                 "I couldn't find a room posted for Thursday.", "You don't have anything booked tomorrow.", "Fusion's open, sir.",
                 "I don't have anything due for you this week.", "Very good, sir."):
        assert not DOUBT.search(line), line


def test_a_doubtful_reply_is_never_said_and_the_slower_half_is_asked_first():
    asked = []

    async def think(user, draft, tools):
        asked.append((user, draft, tools))
        return "He means PyTorch, the machine learning library. Open pytorch.org with show_page. Say: PyTorch, I take it."
    client = Client(reply("I don't know a site ", "called Pipefort. ", "Could you spell it?"), reply("PyTorch, I take it. ", "It's on screen."))
    said, events, usage = run(talker(client, think))
    assert said == "PyTorch, I take it. It's on screen." and "Pipefort" not in said and "spell" not in said
    assert events == ["one moment"] and usage.thought == "used"
    assert asked[0][0].startswith("can you open Pipefort") and asked[0][1] == "I don't know a site called Pipefort. Could you spell it?"
    second = client.sent[1]
    assert second["system"][-1]["text"] == THOUGHT.format(advice="He means PyTorch, the machine learning library. Open pytorch.org with show_page. Say: PyTorch, I take it.")
    assert second["messages"] == client.sent[0]["messages"]         # the doubtful draft is not part of the conversation


def test_an_ordinary_reply_is_said_as_it_comes_and_nobody_is_asked():
    async def think(*a): raise AssertionError("not a doubt")
    client = Client(reply("Twenty past six, sir. ", "You have physics at nine."))
    said, events, usage = run(talker(client, think), "what time is it")
    assert said == "Twenty past six, sir. You have physics at nine." and events == [] and usage.thought == "" and len(client.sent) == 1
    # with no second mind there to ask (off, or its cap is reached) nothing is held at all
    client = Client(reply("I don't know a site called Pipefort."))
    said, events, _ = run(talker(client, think, ready=False))
    assert said == "I don't know a site called Pipefort." and events == []


def test_when_the_slower_half_has_nothing_his_own_words_are_said():
    async def nothing(*a): return ""
    async def broken(*a): raise ConnectionError("no network")
    for think in (nothing, broken):
        client = Client(reply("I'm not sure what you mean by that, sir."))
        said, events, usage = run(talker(client, think), "to sensor automation thing")
        assert said == "I'm not sure what you mean by that, sir." and events == ["one moment"] and usage.thought == "none" and len(client.sent) == 1


def test_it_is_asked_once_a_turn_and_what_was_already_said_stays_said():
    calls = []

    async def think(user, draft, tools):
        calls.append(draft)
        return "Ask him one thing: PyTorch, sir?"
    # the doubt comes in the second sentence: the first was said before it, and is not said twice
    client = Client(reply("Arduino's open, sir. ", "I can't move windows onto your monitor, though."), reply("I still can't say which you mean. PyTorch, sir?"))
    said, events, _ = run(talker(client, think), "put it on the monitor and open Arduino as well")
    assert said == "Arduino's open, sir. I still can't say which you mean. PyTorch, sir?"      # the second doubt is said: one ask a turn
    assert calls == ["I can't move windows onto your monitor, though."] and events == ["one moment"]


def test_the_second_mind_answers_a_stuck_turn_quickly_and_within_its_cap(monkeypatch):
    from jarvis.core import reasoner as rz

    sent = []

    class Claude:
        def __init__(self): self.messages = NS(create=self.create)

        async def create(self, **request):
            sent.append(request)
            return NS(content=[NS(type="thinking", thinking=""), NS(type="text", text="He means PyTorch.\nOpen pytorch.org with show_page.")],
                      usage=NS(input_tokens=1800, output_tokens=140))
    m = Reasoner(Keyed(), NS(hub=dict), situation=lambda: "# Now\nSaturday, 12:35 pm.", lessons=lambda: "", client_factory=lambda key: Claude())
    m.turns.append(("open the editor", "It's open."))

    async def go():
        return await m.consult("can you open Pipefort on the web, like for machine learning", "I don't know a site called Pipefort.", "- show_page: puts web pages on his screen")
    advice = asyncio.run(go())
    assert advice == "He means PyTorch. Open pytorch.org with show_page." and m.ready()
    (request,) = sent
    assert request["model"] == "claude-opus-5-5" and request["extra_body"] == {"output_config": {"effort": "low"}} and request["system"] == rz.CONSULT
    brief = request["messages"][0]["content"]
    assert "Saturday, 12:35 pm." in brief and "- show_page: puts web pages" in brief and "De Wet: open the editor" in brief
    assert "## What he just said (as heard)\ncan you open Pipefort" in brief and "## What the fast half was about to say\nI don't know a site called Pipefort." in brief
    monkeypatch.setattr(rz, "CONSULT_MOST", 1)
    assert m.ready() is False and asyncio.run(go()) == "" and len(sent) == 1                  # the day's cap
    off = Reasoner(Keyed(), NS(hub=lambda: {"second_mind": "off"}))
    assert off.ready() is False and asyncio.run(off.consult("x y z", "I can't.")) == ""
    assert rz.GAP_S <= 5                                                                       # its notes keep pace with a quick exchange
