"""v0.63.0, his report of 21 Dec: with the hub open he said "Jarvis" and waited, and nothing was said; twice. Now his
bare name gets a short line at once, from the phrase cache: no Claude, no network, never over him or an answer."""
import asyncio

from jarvis.voice.fakes import make_rig, utterance
from jarvis.voice.talker_t1 import NAME_LINES, TalkerProcessor


def test_his_bare_name_is_answered_from_the_cache_and_never_the_same_line_twice_running(tmp_path):
    async def main():
        rig = make_rig(scale=0.05, phrase_dir=tmp_path)
        await rig.phrases.warm(NAME_LINES)
        rig.tts.synthesized.clear()
        rig.session.attentive = True
        proc = rig.pipeline.get(TalkerProcessor)
        said = []
        for _ in range(3):
            assert await proc.answer_name() is True
            said.append(rig.session.speaking_text)
            await rig.session.wait_turn(rig.session.responding, 5.0)
        await rig.close()
        return rig, said

    rig, said = asyncio.run(main())
    assert all(line in NAME_LINES for line in said) and said[0] != said[1] and said[1] != said[2]
    assert rig.llm.requests == [] and rig.tts.sent == [] and rig.tts.synthesized == []   # no Claude, no live voice
    assert rig.session.spend.cached_phrase_plays == 3


def test_never_over_him_or_over_an_answer_or_while_asleep(tmp_path):
    async def main():
        rig = make_rig(scale=0.05, phrase_dir=tmp_path)
        proc = rig.pipeline.get(TalkerProcessor)
        asleep = await proc.answer_name()                    # the window isn't awake
        rig.session.attentive = True
        frames = utterance("what time is it")
        for f in frames[:4]:                                 # he's already talking
            await rig.pipeline.queue_frame(f)
            await asyncio.sleep(0.002)
        talking = await proc.answer_name()
        for f in frames[4:]:
            await rig.pipeline.queue_frame(f)
            await asyncio.sleep(0.002)
        tid = rig.session.user_turn or rig.session.responding
        answering = rig.session.responding is not None and await proc.answer_name()
        if tid:
            await rig.session.wait_turn(tid, 5.0)
        await rig.close()
        return asleep, talking, answering

    assert asyncio.run(main()) == (False, False, False)
