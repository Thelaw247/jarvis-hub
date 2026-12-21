"""Hearing round 1 (21 Dec 2026): the mic boost holds still while Jarvis's own voice is playing.

Measured on a made-up laptop (tools/ears.py --sound): the echo canceller left about -41 dBFS of Jarvis's voice, the
boost took that for a quiet De Wet and went to its full eight times within a second, so the leftover reached the
core at -23 dBFS (his own voice is about -22) and his first words over Jarvis arrived eight times too loud."""
import numpy as np

from jarvis.voice.audio_io import MicBoost


def frames(db: float, seconds: float, seed: int = 1):
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(int(seconds * 16_000))
    x = x / np.sqrt(np.mean(x * x)) * 32768 * 10 ** (db / 20)
    pcm = np.clip(x, -32768, 32767).astype(np.int16)
    return [pcm[i:i + 320].tobytes() for i in range(0, pcm.size - 319, 320)]


def level(out: list[bytes]) -> float:
    x = np.frombuffer(b"".join(out), dtype=np.int16).astype(np.float64)
    return 20 * np.log10(np.sqrt(np.mean(x * x)) / 32768)


def learnt() -> MicBoost:
    boost = MicBoost()
    for f in frames(-22.0, 3.0):          # his voice, at the level the Hearing check found
        boost(f)
    assert boost.gain < 1.3
    return boost


def test_leftover_echo_no_longer_turns_the_boost_all_the_way_up():
    old, new = learnt(), learnt()
    echo = frames(-41.0, 4.0, seed=2)
    was = level([old(f) for f in echo][-50:])                   # as before: nothing says Jarvis is talking
    now = level([new(f, hold=True) for f in echo][-50:])
    assert old.gain > 7.0 and was > -25.0                      # the leftover came out as loud as his own voice
    assert new.gain < 1.3 and now < -38.0                      # held: it stays where the canceller left it


def test_his_voice_over_jarvis_is_not_eight_times_too_loud():
    old, new = learnt(), learnt()
    for f in frames(-41.0, 4.0, seed=2):
        old(f)
        new(f, hold=True)
    him = frames(-22.0, 0.1, seed=3)                            # he cuts in: the first tenth of a second
    assert level([old(f, hold=True) for f in him]) > -9.0       # was: about 14 dB too loud, hard against the limit
    assert level([new(f, hold=True) for f in him]) < -19.0      # now: as he said it


def test_held_the_boost_still_comes_down_for_a_louder_voice():
    boost = MicBoost()                                          # starts at 3x, as for a quiet laptop mic
    for f in frames(-14.0, 2.0):
        boost(f, hold=True)
    assert boost.gain < 1.2


def test_not_held_it_follows_a_quiet_voice_as_before():
    boost = learnt()
    for f in frames(-36.0, 4.0, seed=4):
        boost(f)
    assert boost.gain > 4.0
