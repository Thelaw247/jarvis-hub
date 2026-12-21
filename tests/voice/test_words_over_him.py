"""Hearing round 1 (21 Dec 2026): what he says over Jarvis counts while Jarvis is still talking.

His log of 19-20 Dec: "Jarvis Jarvis", "Can you hear me?", "Sorry, I mean..." and three more were thrown away as
"probably echo", because words never counted while Jarvis spoke, only a second of unbroken sound. "Stop" over him
was recognised as the stop command and he carried on talking. The break-it suite is tools/ears.py; these are the
same rules as unit tests."""
import asyncio

from jarvis.voice.config import VoiceConfig
from jarvis.voice.fakes import FakeLatencies, make_rig, silence, utterance
from jarvis.voice.frames import InputAudioRawFrame
from jarvis.voice.pipeline import answers_him, holds, meant_words

LONG = "Your next lab is Thursday at noon, in Engineering one B seventy one. It is the pendulum lab. " * 4


def _rig(reply=LONG, **cfg):
    config = VoiceConfig(voice_id="fake-voice", barge_in_mode="confirm", **cfg)
    rig = make_rig(lat=FakeLatencies(scale=0.05, llm_token_gap_ms=200.0), config=config,
                   reply=lambda t: reply if "next lab" in str(t) else "Very good, sir.")
    rig.out.scale = 1.0
    rig.ducks = []
    rig.out.duck = rig.ducks.append
    rig.session.duck = rig.out.duck
    return rig


async def _speaking(rig):
    tid = await rig.say(utterance("when is my next lab"))
    for _ in range(500):
        if rig.session.bot_speaking:
            break
        await asyncio.sleep(0.005)
    assert rig.session.bot_speaking
    await asyncio.sleep(0.1)
    return tid


def _over(words, settle=0.3, after=0.0, **cfg):
    async def main():
        rig = _rig(**cfg)
        tid = await _speaking(rig)
        await asyncio.sleep(after)
        asked = len(rig.llm.requests)
        await rig.say(utterance(words))
        await rig.say(silence(20))
        await asyncio.sleep(settle)
        speaking = rig.session.bot_speaking
        await rig.close()
        notes = {t.turn_id: t.notes for t in rig.session.recorder.traces}
        # Claude is also started early on half-heard words and then dropped: only an answer that was spoken counts
        spoken = any(n.get("said_words") for t, n in notes.items() if t != tid)
        said = [str(r["messages"][-1]["content"]) for r in rig.llm.requests[asked:]] if spoken else []
        return rig, notes, tid, said, speaking

    return asyncio.run(main())


def test_stop_said_over_him_stops_him():
    rig, notes, tid, said, _ = _over("stop")
    assert rig.out.stops and notes[tid].get("interrupted") is True
    assert said == []                                   # a quick command: nothing goes to Claude


def test_his_name_twice_stops_him_and_nothing_is_said_back():
    rig, notes, tid, said, speaking = _over("Jarvis Jarvis")
    assert rig.out.stops and notes[tid].get("cut_by") == "words"
    assert said == [] and not speaking                  # he asked for quiet: no "Yes, sir?" on top
    assert any(n.get("held") for n in notes.values())


def test_wait_and_hold_on_stop_him():
    for words in ("wait", "hold on", "hang on a second", "Jarvis wait"):
        rig, notes, tid, said, _ = _over(words)
        assert rig.out.stops, words
        assert said == [], words


def test_his_name_alone_still_gets_an_answer_when_jarvis_is_quiet():
    async def main():
        rig = _rig()
        await rig.turn(utterance("jarvis"), timeout=20.0)
        await rig.close()
        return rig

    rig = asyncio.run(main())
    assert [str(r["messages"][-1]["content"]) for r in rig.llm.requests] == ["jarvis"]


def test_a_real_sentence_stops_him_on_its_second_word_and_is_answered():
    rig, notes, tid, said, _ = _over("can you hear me")
    assert rig.out.stops and notes[tid].get("cut_by") == "words"
    assert said and said[-1] == "can you hear me"       # and it is answered, not thrown away


def test_a_quick_command_over_him_stops_him_and_its_answer_is_spoken():
    rig, notes, tid, said, _ = _over("what time is it", settle=0.6)
    assert rig.out.stops and notes[tid].get("interrupted") is True
    new = [n for t, n in notes.items() if t != tid and n.get("intent") == "time"]
    assert new and not new[0].get("unspoken")           # "It's 4:12." used to be thrown away as belonging to no turn
    assert any(text.startswith("It's") for _, text in rig.tts.sent)


def test_his_own_echo_never_stops_him_however_long():
    # (after 0.6 s: an echo can only hold words Jarvis has already said)
    rig, notes, tid, said, speaking = _over("your next lab is Thursday at noon in Engineering one B seventy one it is "
                                            "the pendulum lab your next lab is Thursday at noon", after=0.6)
    assert rig.out.stops == [] and speaking and said == []


def test_thanks_and_okay_over_him_are_listener_noises():
    for words in ("okay", "thanks", "thank you", "yeah right", "cool nice"):
        rig, notes, tid, said, speaking = _over(words)
        assert rig.out.stops == [] and said == [], words


def test_full_volume_is_asked_for_once_not_with_every_frame():
    async def main():
        rig = _rig()
        await _speaking(rig)
        await rig.say([InputAudioRawFrame(meta={"speech": True}) for _ in range(20)])   # 0.4 s of sound: turned down
        await rig.say(silence(100))                                                     # then two seconds of quiet
        await rig.close()
        return rig

    rig = asyncio.run(main())
    assert rig.ducks.count(True) == 1 and rig.ducks.count(False) <= 2   # it was one "full volume" per 20 ms frame


def test_an_answer_with_no_yes_or_no_in_it_is_still_his_answer():
    asks = "I found two files called lab four. Shall I open the newer one?"
    assert answers_him("the older one", asks)
    assert answers_him("yes", asks) and answers_him("no thanks", asks)
    assert not answers_him("the newer one", "I opened the newer one.")      # nothing was asked
    assert not answers_him("mm hmm", asks)


def test_which_words_are_his():
    said = "Your next lab is Thursday at noon, in Engineering one B seventy one. After that you have statics."
    assert meant_words("Thursday at noon", said) == 0                       # his echo: a run of his own words
    assert meant_words("yeah Thursday at noon", said) == 0
    assert meant_words("in engineering won be seventy one", said) == 0      # ... with a word or two garbled
    assert meant_words("do you hear me", said) == 4                         # "you" is one of Jarvis's words too
    assert meant_words("not Thursday the lab is Friday", said) >= 3
    assert meant_words("mm hmm okay", said) == 0
    assert holds("Jarvis") and holds("hey Jarvis") and holds("Jarvis Jarvis") and holds("wait wait")
    assert holds("hold on a second") and not holds("wait what about Friday") and not holds("stop")


def test_the_old_rule_is_one_switch_away():
    rig, notes, tid, said, speaking = _over("can you hear me", barge_words=False)
    assert rig.out.stops == [] and speaking             # v0.11.2: a few words over him are ignored
