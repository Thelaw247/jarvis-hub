"""v0.54.0: the wake word warms Claude's prompt cache, so his first sentence after a pause isn't slowed by Claude
reading the persona and tools in again (Anthropic, Prompt caching: cache pre-warming with max_tokens 0)."""
import asyncio

import pytest

from jarvis.voice import talker_t1
from jarvis.voice.config import VoiceConfig
from jarvis.voice.fakes import FakeAnthropic, FakeKeyed, FakeLatencies
from jarvis.voice.talker_t1 import TalkerT1


def talker(model="claude-haiku-5-5"):
    llm = FakeAnthropic(FakeLatencies(scale=0.0))
    return TalkerT1(VoiceConfig(llm_model=model), FakeKeyed(), client_factory=llm.factory,
                    now_card=lambda: "It's 7:40 pm."), llm


def test_a_wake_after_a_pause_writes_the_cache_with_no_words_and_the_same_prefix():
    t, llm = talker()

    async def main():
        warmed = await t.warm()
        await t.stream("when is my lab", lambda d: asyncio.sleep(0))
        return warmed

    assert asyncio.run(main()) is True and t.warmups == 1
    warm, turn = llm.requests
    assert warm["max_tokens"] == 0 and "stream" not in warm
    assert warm["model"] == turn["model"] and warm.get("thinking") == turn.get("thinking")
    cached = lambda r: [b["text"] for b in r["system"] if "cache_control" in b]  # noqa: E731
    assert cached(warm) == cached(turn)              # what is warmed is exactly what the turn reads


def test_no_warm_up_while_the_cache_is_still_warm(monkeypatch):
    t, llm = talker()
    clock = {"now": 1000.0}
    monkeypatch.setattr(talker_t1.time, "monotonic", lambda: clock["now"])

    async def main():
        first = await t.warm()
        clock["now"] += 60          # woke again a minute later
        second = await t.warm()
        clock["now"] += talker_t1.WARM_AFTER_S + 1
        third = await t.warm()
        return first, second, third

    assert asyncio.run(main()) == (True, False, True) and len(llm.requests) == 2


def test_a_failed_warm_up_costs_nothing(monkeypatch):
    t, llm = talker()

    async def broken(**request):
        raise RuntimeError("offline")

    monkeypatch.setattr(llm, "create", broken)
    assert asyncio.run(t.warm()) is False and t.warmups == 0


@pytest.mark.parametrize("model", ["claude-sonnet-5-5"])
def test_other_brains_warm_too(model):
    t, llm = talker(model)
    assert asyncio.run(t.warm()) is True and llm.requests[0]["model"] == model


def test_the_wake_word_starts_a_warm_up_and_a_missing_talker_is_no_trouble(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS

    from jarvis.voice import service as svc

    calls = []

    async def warm():
        calls.append(1)
        return True

    async def main():
        v = svc.VoiceService(tmp_path, bus=None, keys=None, settings=None)
        monkeypatch.setattr(v, "_talker", lambda: NS(talker=NS(warm=warm)))
        v._warm_talker()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        monkeypatch.setattr(v, "_talker", lambda: (_ for _ in ()).throw(AttributeError("no pipeline")))
        v._warm_talker()                       # nothing raised into the message loop
        return v

    v = asyncio.run(main())
    assert calls == [1] and not v._warming
