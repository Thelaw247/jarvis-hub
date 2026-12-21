"""v0.43.0, from the recording of 10 Dec: "Uh, could you check..." was answered 0.45 s into his pause with "Mm.", and
"Uh, it's gonna." got a 38-word guess. A start that trails off is now held back; if he goes on, it is one question."""
import asyncio

from jarvis.voice import pace
from jarvis.voice.config import VoiceConfig
from jarvis.voice.fakes import make_rig, utterance

SCALE = 0.02
LIVE = dict(trail_hold=True)      # as the real service runs it


def run(coro):
    return asyncio.run(coro)


def said(rig):
    return [text for _, text in rig.tts.sent]


def test_what_trailing_off_looks_like():
    for text in ("Uh, could you check...", "Uh, it's gonna.", "Sorry, I mean...", "so I was thinking, um"):
        assert pace.trails_off(text), text
    # whole sentences from his own recordings that end on an easy word, questions, and short answers are not held
    for text in ("Uh, what are the other classes like", "Thank you", "what's the time?", "yes...", "stop", "",
                 "Open assignment four.", "is it gonna?"):
        assert not pace.trails_off(text), text


def test_a_trailed_off_pause_gets_the_mid_sentence_wait():
    assert pace.patience_ms("Uh, it's gonna.", smart_done=True) == (pace.HOLDER_MS, "holder")
    wait, why = pace.patience_ms("Uh, it's gonna.", smart_done=False)
    assert (wait, why) == (pace.MOST_MS, "unfinished")
    assert pace.patience_ms("open assignment four", smart_done=True)[1] == "clear"      # ordinary turns: as before


def test_going_on_after_trailing_off_is_answered_as_one_question():
    async def main():
        rig = make_rig(scale=SCALE, config=VoiceConfig(**LIVE), reply=lambda text: "Done.")
        rig.session.pace_scale = 0.25                       # the hold, shortened for the test (0.4 s)
        first = await rig.say(utterance("uh could you check..."))
        await asyncio.sleep(0.05)
        assert said(rig) == [] and rig.session.responding == first      # nothing said yet, not even a filler
        second = await rig.turn(utterance("when the next season comes out"), timeout=20.0)
        await rig.close()
        return rig, first, second

    rig, first, second = run(main())
    assert rig.llm.requests[-1]["messages"][-1]["content"] == "uh could you check... when the next season comes out"
    notes = {t.turn_id: t.notes for t in rig.session.recorder.traces}
    assert notes[second].get("joined") is True and notes[first].get("trail_hold_ms") == 400
    assert said(rig) == ["Done."]                           # one answer, to the whole thought


def test_a_trailed_off_start_with_nothing_more_is_still_answered_after_the_hold():
    async def main():
        rig = make_rig(scale=SCALE, config=VoiceConfig(**LIVE), reply=lambda text: "You were saying, sir?")
        rig.session.pace_scale = 0.1
        tid = await rig.turn(utterance("uh it's gonna"), timeout=20.0)
        await rig.close()
        return rig, tid

    rig, tid = run(main())
    assert said(rig) == ["You were saying, sir?"]
    assert next(t for t in rig.session.recorder.traces if t.turn_id == tid).notes["trail_hold_ms"] == 160


def test_an_ordinary_sentence_is_not_held():
    async def main():
        rig = make_rig(scale=SCALE, config=VoiceConfig(**LIVE), reply=lambda text: "Done.")
        tid = await rig.turn(utterance("open assignment four"))
        await rig.close()
        return rig, tid

    rig, tid = run(main())
    assert "trail_hold_ms" not in next(t for t in rig.session.recorder.traces if t.turn_id == tid).notes


def test_the_hold_lasts_until_the_rest_of_his_words_are_in():
    """13 Dec, 12:08:39: "Which..." was held 1.6 s. He went on ("Snowboard is better."), stopped, and the hold ran out
    at 12:08:40.72 while those words were still being written out (they arrived at 40.88). The half was answered and
    the rest became a second question."""
    from jarvis.voice.fakes import FakeLatencies

    async def main():
        rig = make_rig(lat=FakeLatencies(stt_final_ms=20000.0, scale=SCALE), config=VoiceConfig(**LIVE),
                       reply=lambda text: "The Gemini, sir.")
        rig.session.pace_scale = 0.1                        # a 0.16 s hold; his words take 0.4 s to be written out
        await rig.say(utterance("which..."))
        while rig.session.finalizing is not None:           # "Which..." is heard and held
            await asyncio.sleep(0.005)
        await rig.turn(utterance("snowboard is better"), timeout=20.0)
        await asyncio.sleep(0.3)
        await rig.close()
        return rig

    rig = run(main())
    assert rig.llm.requests[-1]["messages"][-1]["content"] == "which... snowboard is better"   # the whole thought
    assert said(rig) == ["The Gemini, sir."]


def test_a_word_cut_off_mid_way_counts_as_trailing_off():
    # 13 Dec, 13:25: "Um, could you find, uh, good snowboard bindings in Saskatoon for a-" was taken as finished
    assert pace.trails_off("could you find good snowboard bindings in Saskatoon for a-")
    assert pace.trails_off("the sun court keeps—")
    assert not pace.trails_off("open the Mid-term review")
    assert not pace.trails_off("set it to -5")
