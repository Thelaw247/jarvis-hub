"""The laptop's own quick turn-down (audio_io.QuickDuck, hearing round 1): a voice over Jarvis turns him down in
about a tenth of a second, without waiting for the core; his own leftover, a click and the room do not."""
from __future__ import annotations

import numpy as np

from jarvis.voice.audio_io import QuickDuck
from jarvis.voice.playout import DUCKED, NEAR_DUCKED, Playout

RNG = np.random.default_rng(5)


def frame(db: float) -> bytes:
    """20 ms of noise at ``db`` dBFS."""
    x = RNG.standard_normal(320)
    x = x / np.sqrt(np.mean(x * x)) * 32768 * 10 ** (db / 20)
    return np.clip(x, -32768, 32767).astype(np.int16).tobytes()


def talk(q: QuickDuck, levels: list[float], sounding: bool = True, played: float = -20.0) -> list[bool]:
    """Frames of the canceller's output while Jarvis plays at ``played`` dBFS (or is silent)."""
    q._played = lambda: played if sounding else -120.0  # noqa: SLF001
    return [q(frame(db)) for db in levels]


def leftover(seconds: float, db: float = -50.0) -> list[float]:
    """What the canceller leaves of Jarvis: up and down by a few dB, like speech."""
    return [db + 4.0 * np.sin(i / 3.0) for i in range(int(seconds * 50))]


def test_a_voice_over_jarvis_turns_him_down_within_a_tenth_of_a_second_and_lets_go_after() -> None:
    calls: list[bool] = []
    q = QuickDuck(calls.append)
    assert not any(talk(q, leftover(2.0)))
    got = talk(q, [-30.0] * 30)                     # he talks for 0.6 s, 20 dB above the leftover
    assert got.index(True) <= 5                     # down within 5 frames (100 ms)
    after = talk(q, leftover(1.0))
    assert after[:15] == [True] * 15                # still down 0.3 s after he stopped
    assert not after[-1]                            # and back up within the second
    assert calls == [True, False]
    assert q.turned_down == 1


def test_his_own_leftover_a_click_and_a_quiet_voice_under_the_line_do_not() -> None:
    q = QuickDuck()
    assert not any(talk(q, leftover(6.0)))                              # only Jarvis: never
    assert not any(talk(q, [-30.0] * 2 + leftover(1.0)))                # a click, 40 ms
    assert not any(talk(q, [-40.0] * 40))                               # something only a little above his leftover


def test_never_while_jarvis_is_quiet_and_not_before_it_knows_his_leftover() -> None:
    q = QuickDuck()
    assert not any(talk(q, [-30.0] * 100, sounding=False))              # De Wet talking with Jarvis silent
    q = QuickDuck()
    assert not any(talk(q, [-30.0] * 20))                               # Jarvis's first 0.4 s: nothing learned yet


def test_his_quiet_moments_teach_it_nothing() -> None:
    """Jarvis's audio starts with half a second of near silence. Learning that as his leftover put the line at the
    floor, and his first loud syllable turned him down (the first run on GitHub: every room, at about one second)."""
    q = QuickDuck()
    talk(q, [-60.0] * 40, played=-70.0)                                 # the quiet start of his audio
    assert not any(talk(q, [-40.0] * 8 + leftover(1.0, -48.0)))         # his first loud syllable, before it knows him
    assert not any(talk(q, leftover(2.0, -48.0)))
    assert talk(q, [-28.0] * 8)[-1]                                     # then a voice well above his leftover


def test_a_loud_room_raises_the_line() -> None:
    q = QuickDuck()
    talk(q, [-36.0] * 150, sounding=False)                              # a television on while Jarvis is quiet
    talk(q, [-36.0 + 2.0 * np.sin(i) for i in range(100)])              # ... and still on while he talks
    assert not q.on
    assert q.line_db >= -30.0
    assert talk(q, [-22.0] * 10)[-1]                                    # a voice well over the television still does


def test_a_sound_that_goes_on_and_on_is_let_go_and_becomes_the_usual() -> None:
    calls: list[bool] = []
    q = QuickDuck(calls.append)
    talk(q, leftover(2.0))
    got = talk(q, [-30.0] * 400)                                        # 8 s of it, and nobody stopped Jarvis
    assert got[10]
    assert not got[int(QuickDuck.MOST_S * 50) + 10]                     # let go after MOST_S
    assert not any(got[int(QuickDuck.MOST_S * 50) + 10:])               # and not turned down again: it is the usual now
    assert calls == [True, False]


def test_playout_takes_the_lower_of_the_two_and_comes_back_when_neither_asks() -> None:
    p = Playout(24_000, keep_awake=False)
    tone = (np.ones(24_000 * 3) * 10_000).astype(np.int16)
    p.feed(tone.tobytes())

    def level() -> float:
        for _ in range(10):
            block = p.pull(240)
        return float(np.abs(block).max()) / 10_000

    assert abs(level() - 1.0) < 0.02
    p.duck(True)
    assert abs(level() - DUCKED) < 0.02
    p.duck(True, who="near")
    assert abs(level() - NEAR_DUCKED) < 0.02
    p.duck(False)                                   # the core lets go, the laptop still hears a voice
    assert abs(level() - NEAR_DUCKED) < 0.02
    p.duck(False, who="near")
    assert abs(level() - 1.0) < 0.02
    p.duck(True, who="near")
    p.stop()                                        # stopped: nothing stays turned down for the next reply
    p.feed(tone.tobytes())
    assert abs(level() - 1.0) < 0.05
