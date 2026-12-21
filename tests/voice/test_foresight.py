"""v0.57.0 foresight: on 20 Dec the Jarvis Bar's steadiest miss was "make me a study plan for it" three turns after
he named his statics quiz; the quick model took "it" to mean his exams in general, one run in three. Now "it" from a
few turns back, and a request for a plan, go to the slower half before the quick one answers. Also: a reply that
comes with no delivery direction is given one, so it is never read flat. Stand-in clients play Claude."""
import asyncio
from types import SimpleNamespace as NS

from jarvis.core.reasoner import PREPARE, Reasoner
from jarvis.voice import delivery
from jarvis.voice.config import VoiceConfig
from jarvis.voice.foresight import AHEAD, ASK, hard
from jarvis.voice.talker_t1 import TalkerT1

from .test_thinks_before_asking import Client, Keyed, reply

TWO = [{"role": "user", "content": "I've got a statics quiz on Friday"}, {"role": "assistant", "content": "Noted."},
       {"role": "user", "content": "what's the weather like tomorrow"}, {"role": "assistant", "content": "Minus eighteen."}]


def test_which_turns_are_hard():
    assert hard("make me a study plan for it", TWO) == "plan"
    assert hard("help me plan my week") == "plan" and hard("plan out tomorrow for me") == "plan"
    for line in ("open what I need for it", "remind me about it tonight", "open that for me", "can you send them to Sam"):
        assert hard(line, TWO) == "it", line
    # "it" with only the line before it behind: the quick half has never missed that one
    assert hard("open what I need for it", TWO[:2]) == ""
    # not hard: "it" as a plain word, "that" before a noun, judgment calls (they pass 3 in 3), short lines
    for line in ("what time is it", "is it cold out", "is it worth it", "tell me about that quiz", "open that file for me",
                 "should I go to the top-up tomorrow", "can I go to the gym at seven tonight",
                 "what should I work on tonight", "cancel it", "thanks"):
        assert hard(line, TWO) == "", line


def talker(client, prepare, *, ready=True, history=TWO):
    t = TalkerT1(VoiceConfig(), Keyed(), client_factory=lambda key: client)
    t.prepare, t.can_think, t.history = prepare, (lambda: ready), list(history)
    return t


def run(t, text):
    said, events = [], []

    async def on_delta(d): said.append(d)
    async def on_think(): events.append("one moment")
    usage = asyncio.run(t.stream(text, on_delta, on_think=on_think, turn_id="turn-1"))
    return "".join(said), events, usage


def test_a_hard_turn_is_thought_over_first_and_the_quick_half_answers_with_it():
    asked = []

    async def prepare(user, kind, tools):
        asked.append((user, kind))
        return "He means the statics quiz on Friday. Start a study plan for the statics quiz on Friday."
    client = Client(reply("[brisk] A plan for Friday's statics quiz, coming up."))
    t = talker(client, prepare)
    said, events, usage = run(t, "make me a study plan for it")
    assert asked == [("make me a study plan for it", "plan")] and events == ["one moment"]
    assert client.sent[0]["system"][-1]["text"] == AHEAD.format(advice="He means the statics quiz on Friday. Start a "
                                                                       "study plan for the statics quiz on Friday.")
    assert "statics" in said and usage.thought == "ahead" and t.foresights == 1


def test_an_easy_turn_never_waits_and_nothing_is_asked():
    async def prepare(*a): raise AssertionError("not a hard turn")
    client = Client(reply("Twenty to eight."))
    said, events, usage = run(talker(client, prepare), "what time is it")
    assert said == "Twenty to eight." and events == [] and usage.thought == ""


def test_off_slow_or_empty_means_the_quick_half_answers_alone():
    async def nothing(*a): return ""
    async def broken(*a): raise ConnectionError("no network")
    for prepare in (nothing, broken):
        client = Client(reply("Which one, sir?"))
        said, events, usage = run(talker(client, prepare), "make me a study plan for it")
        assert said == "Which one, sir?" and events == ["one moment"] and usage.thought == "none"
        assert all("slower half of you thought this turn over" not in b["text"] for b in client.sent[0]["system"])
    # switched off, or over its day's cap: no wait at all
    client = Client(reply("Which one, sir?"))
    said, events, _ = run(talker(client, broken, ready=False), "make me a study plan for it")
    assert events == [] and said == "Which one, sir?"


def test_the_doubt_gate_is_not_asked_a_second_time_in_the_same_turn():
    calls = []

    async def prepare(*a):
        calls.append("prepare")
        return "He means the quiz."

    async def think(*a):
        calls.append("think")
        return "unused"
    client = Client(reply("I'm not sure which you mean."))
    t = talker(client, prepare)
    t.think = think
    run(t, "make me a study plan for it")
    assert calls == ["prepare"]


def test_the_second_mind_prepares_with_its_own_prompt_and_the_last_exchanges():
    sent = []

    class Claude:
        def __init__(self): self.messages = NS(create=self.create)

        async def create(self, **request):
            sent.append(request)
            return NS(content=[NS(type="text", text="He means the statics quiz on Friday.")], usage=NS(input_tokens=900, output_tokens=40))
    m = Reasoner(Keyed(), NS(hub=dict), situation=lambda: "# Now\nSunday, 7:40 pm.", lessons=lambda: "",
                 client_factory=lambda key: Claude())
    m.turns.extend([("I've got a statics quiz on Friday", "Noted."), ("ok thanks", "Very good.")])
    got = asyncio.run(m.prepare("make me a study plan for it", "plan", "- start_task: starts slow work"))
    assert got == "He means the statics quiz on Friday."
    assert sent[0]["system"] == PREPARE.format(ask=ASK["plan"]) and sent[0]["model"] == "claude-opus-5-5"
    brief = sent[0]["messages"][0]["content"]
    assert "statics quiz on Friday" in brief and "make me a study plan for it" in brief and "start_task" in brief
    assert "What the fast half was about to say" not in brief
    assert m.consults == 1 and asyncio.run(m.prepare("x y z", "nonsense")) == "" and m.consults == 1


def test_a_reply_with_no_direction_is_not_read_flat():
    assert delivery.default("Very good, sir.") == "warm"
    assert delivery.default("I'm sorry, that's rough.") == "concerned"
