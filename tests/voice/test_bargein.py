"""Barge-in: his voice stops Jarvis within 150 ms, cancels the LLM stream and closes the TTS context."""
import asyncio
import time

from jarvis.voice.fakes import FakeLatencies, make_rig, utterance

BUDGET_MS = 150.0


def test_his_voice_stops_tts_within_150_ms():
    async def main():
        # real-time playback (scale 1 for audio out) so Jarvis is mid-sentence when he speaks
        lat = FakeLatencies(scale=0.05, llm_token_gap_ms=200.0)  # a slow stream: the LLM is still going
        rig = make_rig(lat=lat, reply=lambda t: "Your next lab is Thursday at noon. " * 6)
        rig.out.scale = 1.0
        tid = await rig.say(utterance("when is my next lab"))
        for _ in range(500):
            if rig.session.bot_speaking:
                break
            await asyncio.sleep(0.005)
        assert rig.session.bot_speaking, "Jarvis never started speaking"
        await asyncio.sleep(0.1)  # mid-sentence
        t_speech = time.perf_counter()
        next_tid = await rig.say(utterance("stop")[:1])  # his first speech frame
        stopped = rig.out.stops[-1] if rig.out.stops else None
        await asyncio.sleep(0.2)
        late_writes = [t for t, _ in rig.out.writes if stopped is not None and t > stopped]
        await rig.close()
        return rig, tid, next_tid, t_speech, stopped, late_writes

    rig, tid, next_tid, t_speech, stopped, late_writes = asyncio.run(main())
    assert stopped is not None
    stop_ms = (stopped - t_speech) * 1000
    print(f"barge-in: audio stopped {stop_ms:.2f} ms after his first speech frame")
    assert stop_ms < BUDGET_MS
    assert rig.session.barge_ins and max(rig.session.barge_ins) < BUDGET_MS
    assert late_writes == []                                   # not one more slice of the old answer
    assert [ctx for ctx, _ in rig.tts.cancelled] == [tid]      # the ElevenLabs context was closed
    assert rig.llm.cancelled == 1                              # the LLM stream was cancelled
    trace = next(t for t in rig.session.recorder.traces if t.turn_id == tid)
    assert trace.notes.get("interrupted") is True
    assert next_tid != tid                                     # his new words start a new turn


def test_speech_before_the_answer_plays_also_cancels_it():
    async def main():
        rig = make_rig(lat=FakeLatencies(scale=0.05, llm_first_token_ms=4000.0))  # still thinking
        tid = await rig.say(utterance("when is my next lab"))
        await asyncio.sleep(0.002)  # thinking: the LLM hasn't answered yet
        assert rig.session.responding == tid and not rig.session.bot_speaking
        await rig.say(utterance("actually never mind"))
        await asyncio.sleep(0.3)
        await rig.close()
        return rig, tid

    rig, tid = asyncio.run(main())
    assert all(ctx != tid for ctx, _ in rig.tts.sent)  # the old answer never reached TTS
    assert rig.llm.cancelled >= 1


# ---- "confirm" mode: talking over Jarvis like a person (client echo cancellation on) ---------------------------
def _speaking_rig(**cfg):
    from jarvis.voice.config import VoiceConfig

    lat = FakeLatencies(scale=0.05, llm_token_gap_ms=200.0)
    config = VoiceConfig(voice_id="fake-voice", barge_in_mode="confirm", **cfg)
    rig = make_rig(lat=lat, config=config, reply=lambda t: "Your next lab is Thursday at noon. " * 6)
    rig.out.scale = 1.0
    rig.ducks = []
    rig.out.duck = rig.ducks.append
    rig.session.duck = rig.out.duck
    return rig


async def _until_speaking(rig):
    tid = await rig.say(utterance("when is my next lab"))
    for _ in range(500):
        if rig.session.bot_speaking:
            break
        await asyncio.sleep(0.005)
    assert rig.session.bot_speaking
    await asyncio.sleep(0.1)
    return tid


def _sound(frames: int):
    """Sound the voice detector takes for speech, with no words in it (a tap, a laugh), then quiet."""
    from jarvis.voice.fakes import silence
    from jarvis.voice.frames import InputAudioRawFrame

    return [InputAudioRawFrame(meta={"speech": True}) for _ in range(frames)] + silence(14)


def test_a_short_sound_over_jarvis_does_not_stop_him_but_talking_does():
    """A tap or a short noise leaves him at full volume (v0.12.5); real talking turns him down, then stops him.
    Until hearing round 1 (21 Dec) a few words over him were ignored on purpose (v0.11.2) and only a second of
    unbroken sound stopped him: tests/voice/test_words_over_him.py has what counts now."""
    async def main():
        rig = _speaking_rig()
        tid = await _until_speaking(rig)
        await rig.say(_sound(6))                                      # 120 ms of sound, then quiet
        await asyncio.sleep(0.05)
        stopped_early = bool(rig.out.stops)
        ducked_early = True in rig.ducks
        await rig.say(utterance(" ".join(["hold"] * 20)))              # 60 frames = 1.2 s of continuous talking
        await asyncio.sleep(0.05)
        await rig.close()
        return rig, tid, stopped_early, ducked_early

    rig, tid, stopped_early, ducked_early = asyncio.run(main())
    assert not ducked_early                                          # v0.12.5: a short sound doesn't even duck him
    assert not stopped_early                                         # ... or stop him
    assert rig.out.stops                                             # talking: he stopped
    assert next(t for t in rig.session.recorder.traces if t.turn_id == tid).notes.get("interrupted") is True


def test_mm_hmm_and_his_own_echo_do_not_stop_him():
    async def main():
        rig = _speaking_rig()
        tid = await _until_speaking(rig)
        await rig.say(utterance("mm hmm"))                              # a listener noise
        await asyncio.sleep(0.05)
        await rig.say(utterance("thursday at noon"))                    # Jarvis's own words leaking back
        await asyncio.sleep(0.3)
        speaking = rig.session.bot_speaking
        await rig.close()
        return rig, tid, speaking

    rig, tid, speaking = asyncio.run(main())
    assert rig.out.stops == [] and speaking                           # he kept talking
    assert rig.ducks.count(False) >= 1                               # back to full volume after each
    answered = [t.turn_id for t in rig.session.recorder.traces if t.notes.get("dropped")]
    assert len(answered) == 2                                        # neither became a question


def test_long_sound_with_no_words_stops_him_only_after_a_good_while():
    """The fail-safe for a speech model that hears nothing: sound with no words at all still stops him, but it has
    to go on much longer than talking does (barge_unheard_ms), so a laugh doesn't."""
    async def main(frames):
        rig = _speaking_rig(barge_confirm_ms=200.0, barge_unheard_ms=400.0)
        await _until_speaking(rig)
        await rig.say(_sound(frames))
        await asyncio.sleep(0.05)
        await rig.close()
        return rig

    assert not asyncio.run(main(15)).out.stops        # 300 ms: over the old limit, under the new one
    assert asyncio.run(main(30)).out.stops            # 600 ms of unbroken sound


def test_listener_noises_never_stop_him_however_long():
    async def main():
        rig = _speaking_rig(barge_confirm_ms=200.0, barge_unheard_ms=400.0)
        await _until_speaking(rig)
        await rig.say(utterance("mm hmm mm hmm mm hmm mm hmm mm hmm mm hmm"))   # 36 frames = 720 ms of "mm hmm"
        await asyncio.sleep(0.05)
        await rig.close()
        return rig

    assert not asyncio.run(main()).out.stops
