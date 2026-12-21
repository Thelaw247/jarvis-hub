"""Echo check.bat (hearing round 1): the arithmetic, without a microphone or a speaker."""
import numpy as np

from jarvis.voice import echo_check as ec


def voice(seconds=5.0, seed=1):
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(int(seconds * ec.RATE)) * (np.sin(2 * np.pi * 3 * np.arange(int(seconds * ec.RATE)) / ec.RATE) > -0.3)
    return (x * 3000).astype(np.int16)


def late(x, ms, gain):
    n = int(ms * ec.RATE / 1000)
    return (np.concatenate([np.zeros(n), x[: len(x) - n]]) * gain).astype(np.int16)


def test_how_late_his_voice_reaches_the_mic():
    ref = voice()
    rng = np.random.default_rng(2)
    for ms in (40, 260, 480):
        heard = late(ref, ms, 0.3) + (rng.standard_normal(ref.size) * 30).astype(np.int16)
        got, sure = ec.delay_ms(np, ref, heard)
        assert abs(got - ms) <= 2 and sure > 0.5, (ms, got, sure)
    got, sure = ec.delay_ms(np, ref, (rng.standard_normal(ref.size) * 30).astype(np.int16))
    assert sure < 0.5                                         # nothing of his voice in the mic: not sure of anything


def test_the_cancellers_numbers_over_the_stretch_where_he_spoke():
    ref = voice(6.0)
    raw = late(ref, 60, 0.4)
    clean = (raw * 0.05).astype(np.int16)                      # 26 dB removed
    clean[: ec.RATE] = (raw[: ec.RATE] * 0.5).astype(np.int16)  # ... but only 6 dB in the first second
    sent = (clean * 2.0).astype(np.int16)                      # the boost: +6 dB
    m = ec.measure(np, raw, ref, clean, sent, 0.0, 6.0)
    assert abs(m["removed_db"] - 26.0) < 1.5 and abs(m["first_second_removed_db"] - 6.0) < 2.5
    assert abs(m["after_boost_db"] - m["left_db"] - 6.0) < 0.5 and abs(m["delay_ms"] - 60) <= 2
    assert ec.measure(np, raw, np.zeros_like(ref), clean, sent, 0.0, 6.0) == {}   # he never played: no numbers


def test_the_tap_keeps_what_the_canceller_saw():
    class Aec:
        def __init__(self):
            self._far = np.arange(500, dtype=np.int16)

        def played(self, pcm):
            self.heard = pcm

        def process(self, pcm):
            self._far = self._far[320:]
            return bytes(len(pcm))

    tap = ec.Tap(np, Aec())
    tap.played(b"\x01\x00")
    out = tap.process(np.full(320, 7, dtype=np.int16).tobytes())
    tap.process(np.full(320, 9, dtype=np.int16).tobytes())
    assert len(out) == 640 and tap.aec.heard == b"\x01\x00"
    assert tap.raw[0][0] == 7 and tap.raw[1][0] == 9 and not tap.clean[0].any()
    assert list(tap.ref[0][:3]) == [0, 1, 2] and tap.ref[1][0] == 320 and tap.ref[1][-1] == 0   # padded where it ran out


def test_what_it_means_in_plain_words():
    blue = {"delay_ms": 260, "delay_sure": 0.8, "at_mic_db": -27.0, "left_db": -40.0, "after_boost_db": -38.0,
            "removed_db": 13.0, "first_second_removed_db": 3.0}
    said = " ".join(ec.verdicts(blue, -52.0, 700.0, "", [{"line": "Jarvis stop", "caught": 0.1, "loose": 0.8, "wrong": 2, "of": 2}]))
    assert "Bluetooth" in said and "first second" in said and "hears himself" in said and "only 10%" in said
    good = {"delay_ms": 45, "delay_sure": 0.9, "at_mic_db": -20.0, "left_db": -50.0, "after_boost_db": -48.0,
            "removed_db": 30.0, "first_second_removed_db": 26.0}
    said = " ".join(ec.verdicts(good, -52.0, 0.0, "", [{"line": "Jarvis stop", "caught": 0.9, "loose": 1.0, "wrong": 0, "of": 2}]))
    assert "good" in said and "every word right" in said and "Bluetooth" not in said
    assert "headphones" in " ".join(ec.verdicts({**good, "at_mic_db": -50.0}, -52.0, 0.0, "", []))
    assert sum(s[3] - s[2] for s in ec.slots()) == sum(x[2] for x in ec.SCRIPT)
