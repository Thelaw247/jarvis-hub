"""Echo check (Echo check.bat, hearing round 1, 21 Dec 2026): how much of his own voice Jarvis still hears on this
laptop, in this room, through this speaker, and whether De Wet is heard over him.

    python -m jarvis.voice.echo_check            # the core's Python (it has the speech model)
    python -m jarvis.voice.echo_check --mic 3    # a particular mic

tools/ears.py tests all of this on a made-up room; this is the part only his laptop can answer. About 30 seconds:

1. Three seconds of quiet: the room.
2. Jarvis talks (his cached phrases) and De Wet stays quiet. Measured: how late Jarvis's voice reaches the mic (a
   Bluetooth speaker is a quarter second late or more), how loud it arrives, how much the echo canceller takes out
   (and how much in the first second, before it has settled), what the core gets after the mic boost, and whether
   the voice detector or the speech model take any of it for De Wet.
3. Twice more Jarvis talks and De Wet says a line over him ("Jarvis, stop", "Can you hear me?"). Measured: how much
   of his talking the detector caught while Jarvis's voice was playing, and how many of his words came out right.

Everything goes through the same Speaker, Mic, echo canceller and mic boost as the voice window, and the same voice
detector, turn model and speech model as the core. Close the Talk to Jarvis window and the hub's voice first, so the
mic is free. Nothing is saved but numbers: the recording stays in memory and is gone when the window closes; the
words heard are shown on screen only. The numbers go to <Jarvis>/logs/echo-check.txt and, where Claude can read
them, to OneDrive > Documents > JarvisHub > reports > echo-check.txt.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import time
from pathlib import Path
from typing import Any

from jarvis.voice import mic_profile, turn_tuning

RATE, FRAME = 16_000, 320
SCRIPT: list[tuple[str, str, float, str]] = [   # (kind, the line to say or "", seconds, prompt)
    ("quiet", "", 3.0, "Stay quiet..."),
    ("echo", "", 7.5, "Jarvis talks now. Stay quiet and let him finish."),
    ("over", "Jarvis stop", 7.5, "Jarvis talks again. Once he is talking, say over him:  Jarvis, stop."),
    ("over", "Can you hear me", 7.5, "And once more. Once he is talking, say over him:  Can you hear me?"),
    ("quiet", "", 2.0, "Done. One more moment of quiet..."),
]


def db(np: Any, x: Any) -> float:
    x = np.asarray(x, dtype=np.float64)
    rms = float(np.sqrt(np.mean(x * x))) / 32768.0 if x.size else 0.0
    return 20.0 * math.log10(rms) if rms > 0 else -120.0


def delay_ms(np: Any, played: Any, heard: Any, most_ms: float = 900.0) -> tuple[float, float]:
    """How late what was played shows up in what the mic heard: (milliseconds, how sure 0-1). Both at 16 kHz and
    lined up as the echo canceller saw them, so this is the delay the canceller has to bridge by itself."""
    n = min(len(played), len(heard))
    if n < RATE:
        return 0.0, 0.0
    a = np.asarray(played[:n], dtype=np.float64)
    b = np.asarray(heard[:n], dtype=np.float64)
    a, b = a - a.mean(), b - b.mean()
    size = 1 << (2 * n - 1).bit_length()
    corr = np.fft.irfft(np.conj(np.fft.rfft(a, size)) * np.fft.rfft(b, size), size)
    most = int(most_ms * RATE / 1000)
    lags = np.abs(corr[:most])
    peak = int(np.argmax(lags))
    floor = float(np.median(lags)) + 1e-9
    sure = 1.0 - min(1.0, 4.0 * floor / (float(lags[peak]) + 1e-9))
    return peak * 1000.0 / RATE, max(0.0, sure)


class Tap:
    """Sits where the echo canceller sits and keeps, for each 20 ms from the mic: what the mic picked up, what the
    canceller was given as "this is Jarvis", and what it left. In memory only."""

    def __init__(self, np: Any, aec: Any) -> None:
        self._np, self.aec = np, aec
        self.raw: list[Any] = []
        self.ref: list[Any] = []
        self.clean: list[Any] = []

    def played(self, pcm: bytes) -> None:
        self.aec.played(pcm)

    def process(self, pcm: bytes) -> bytes:
        np = self._np
        near = np.frombuffer(pcm, dtype=np.int16)
        ref = np.zeros(near.size, dtype=np.int16)
        far = self.aec._far[:near.size]  # noqa: SLF001 - what the canceller is about to use for this frame
        ref[:far.size] = far
        out = self.aec.process(pcm)
        self.raw.append(near)
        self.ref.append(ref)
        self.clean.append(np.frombuffer(out, dtype=np.int16))
        return out


def slots() -> list[tuple[str, str, float, float]]:
    out, t = [], 0.0
    for kind, line, secs, _ in SCRIPT:
        out.append((kind, line, t, t + secs))
        t += secs
    return out


def measure(np: Any, raw: Any, ref: Any, clean: Any, sent: Any, start_s: float, end_s: float) -> dict:
    """The canceller's numbers over one stretch where only Jarvis sounded (20 ms steps where he was playing)."""
    a, b = int(start_s * RATE), int(end_s * RATE)
    raw, ref, clean, sent = raw[a:b], ref[a:b], clean[a:b], sent[a:b]
    n = min(len(raw), len(ref), len(clean), len(sent)) // FRAME
    on = [i for i in range(n) if db(np, ref[i * FRAME:(i + 1) * FRAME]) > -60.0]
    if len(on) < 25:
        return {}

    def over(x: Any, which: list[int]) -> float:
        return db(np, np.concatenate([x[i * FRAME:(i + 1) * FRAME] for i in which])) if which else -120.0

    first, rest = on[:50], on[50:] or on
    late, sure = delay_ms(np, ref[: n * FRAME], raw[: n * FRAME])
    return {"at_mic_db": round(over(raw, rest), 1), "left_db": round(over(clean, rest), 1),
            "after_boost_db": round(over(sent, rest), 1),
            "removed_db": round(over(raw, rest) - over(clean, rest), 1),
            "first_second_removed_db": round(over(raw, first) - over(clean, first), 1),
            "delay_ms": round(late), "delay_sure": round(sure, 2)}


async def detector_ms(settings: Any, frames: list[bytes], strict: bool) -> float:
    from jarvis.voice.adapters_real import SileroVad
    from jarvis.voice.frames import InputAudioRawFrame

    vad = SileroVad.from_settings(turn_tuning.guarded(settings))
    vad.strict = strict
    total = 0
    for f in frames:
        total += bool(await vad.is_speech(InputAudioRawFrame(audio=f)))
    return total * 20.0


async def record(np: Any, device: Any, profile: dict, voice: Any) -> tuple[Tap, Any, list[tuple[float, float]]]:
    """The voice window's own sound path, with a tap on the echo canceller."""
    import asyncio

    from jarvis.voice.audio_io import EchoCanceller, Mic, Speaker

    tap = Tap(np, EchoCanceller(24_000, **profile["aec"]))
    speaker = Speaker(24_000, None, aec=tap)
    mic = Mic(asyncio.get_running_loop(), device, aec=tap, boost=profile["boost"])
    mic.hold = speaker.sounding
    frames: list[bytes] = []
    speaking: list[tuple[float, float]] = []

    async def collect() -> None:
        while True:
            frames.append(await mic.frames.get())

    async def play(start_s: float) -> None:
        chunk = int(0.1 * 24000)
        for i in range(0, len(voice), chunk):
            await speaker.write(voice[i:i + chunk].tobytes())
            await asyncio.sleep(0.095)
        speaking.append((start_s, start_s + len(voice) / 24000 + 0.3))

    task = asyncio.create_task(collect())
    t0, until = time.monotonic(), 0.0
    try:
        for kind, _line, secs, prompt in SCRIPT:
            print(f"\n  {prompt}", flush=True)
            if kind in ("echo", "over"):
                await asyncio.sleep(0.4)
                await play(len(frames) * FRAME / RATE)
            until += secs
            while time.monotonic() - t0 < until:
                await asyncio.sleep(0.05)
    finally:
        task.cancel()
        mic.close()
        speaker.close()
    return tap, np.frombuffer(b"".join(frames), dtype=np.int16), speaking


def stand_in_voice(np: Any) -> Any:
    """No cached phrases yet: six seconds of speech-shaped noise in bursts (enough for the canceller's numbers; the
    voice detector won't take it for speech, so those lines say less)."""
    rng = np.random.default_rng(4)
    n = 6 * 24000
    spec = np.fft.rfft(rng.standard_normal(n))
    hz = np.fft.rfftfreq(n, 1 / 24000)
    spec *= (hz > 150) / np.maximum(1.0, hz / 500.0)
    x = np.fft.irfft(spec, n)
    x *= (np.sin(2 * np.pi * 3.0 * np.arange(n) / 24000) > -0.3)
    return (x / np.abs(x).max() * 9000).astype(np.int16)


def verdicts(m: dict, room_db: float, own_ms: float, own_words: str, overs: list[dict]) -> list[str]:
    """What the numbers mean, in plain words (the report's last lines)."""
    out = []
    if not m:
        return ["Jarvis's voice never reached the canceller: no result."]
    if m["delay_ms"] >= 150 and m["delay_sure"] >= 0.3:
        out.append(f"His voice reaches the mic {m['delay_ms']} ms late: that is a Bluetooth speaker or a slow sound "
                   "card. The canceller needs longer to settle at every reply.")
    if m["at_mic_db"] < room_db + 6:
        out.append("Almost none of his voice reaches the mic (headphones?): there is nothing to cancel.")
    elif m["left_db"] > room_db + 10 and m["removed_db"] < 20:
        out.append(f"The canceller leaves his voice {m['left_db'] - room_db:.0f} dB over the room: that is audible to "
                   "the detector. A lower speaker volume, or the speaker further from the mic, helps most.")
    else:
        out.append("The canceller takes his voice down to about the room's own noise: good.")
    if m["first_second_removed_db"] < m["removed_db"] - 8:
        out.append("In the first second of a reply much more of his voice gets through than later.")
    if own_ms >= 500 or own_words:
        out.append("Jarvis hears himself here: the detector or the speech model took his own voice for you.")
    for o in overs:
        if o["caught"] < 0.4:
            out.append(f"\"{o['line']}\": the detector caught only {o['caught']:.0%} of your talking over him "
                       f"({o['loose']:.0%} without the echo guard).")
        elif o["wrong"]:
            out.append(f"\"{o['line']}\": heard, but {o['wrong']} of {o['of']} words came out wrong.")
        else:
            out.append(f"\"{o['line']}\": heard over him, every word right.")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jarvis.voice.echo_check")
    parser.add_argument("--mic", type=int, help="microphone number (python -m jarvis.voice.talk --devices)")
    args = parser.parse_args(argv)

    import asyncio

    import numpy as np

    from jarvis.voice import turn_check
    from jarvis.voice.adapters_real import SherpaNemotronStt
    from jarvis.voice.audio_io import EchoCanceller
    from jarvis.voice.hearing_check import word_errors, words
    from jarvis.voice.talk import stt_dir

    root = mic_profile.root()
    if not EchoCanceller.available():
        print("The echo canceller isn't installed on this laptop (run setup-voice.bat): without it Jarvis ignores "
              "the mic while he talks.")
        return 1
    models = stt_dir(root)
    if not (models / "encoder.int8.onnx").exists():
        print(f"The speech model isn't here ({models}). Run setup-voice.bat first.")
        return 1
    print("Echo check: how much of his own voice does Jarvis hear here, and does he hear you over it?")
    print("Close the Talk to Jarvis window and the hub's voice first. Speaker volume where you usually have it.\n")
    print("Loading the speech model...", flush=True)
    stt = SherpaNemotronStt(models, num_threads=4)
    cal = mic_profile.load()
    profile = mic_profile.PROFILES[cal["profile"]]
    settings = turn_tuning.load(root)
    voice = turn_check.jarvis_voice(np, root)
    real_voice = voice is not None
    if voice is None:
        voice = stand_in_voice(np)
        print("(Jarvis hasn't cached any phrases yet, so a stand-in sound plays instead of his voice.)")
    total = sum(x[2] for x in SCRIPT)
    input(f"When you press Enter, follow the prompts as they appear (about {total:.0f} seconds). ")
    loop = asyncio.new_event_loop()
    tap, sent, speaking = loop.run_until_complete(record(np, args.mic, profile, voice))
    print("\nGot it. Working it out...", flush=True)
    raw, ref, clean = (np.concatenate(x) if x else np.zeros(0, np.int16) for x in (tap.raw, tap.ref, tap.clean))
    parts = slots()
    quiet = parts[0]
    room_db = db(np, clean[int(quiet[2] * RATE) + RATE // 2: int(quiet[3] * RATE)])
    echo = next(p for p in parts if p[0] == "echo")
    m = measure(np, raw, ref, clean, sent, echo[2], echo[3])
    frames = [sent[i:i + FRAME].tobytes() for i in range(0, len(sent) - FRAME + 1, FRAME)]
    span = frames[int(echo[2] * 50): int(echo[3] * 50)]
    own_ms = loop.run_until_complete(detector_ms(settings, span, True))
    turns = loop.run_until_complete(turn_check.run_turns(np, sent, turn_tuning.guarded(settings), stt, speaking))
    own_words = " / ".join(t.text for t in turns if echo[2] <= t.start_s < echo[3] and t.text.strip())
    overs = []
    for kind, line, start, end in parts:
        if kind != "over":
            continue
        span = frames[int(start * 50): int(end * 50)]
        strict = loop.run_until_complete(detector_ms(settings, span, True))
        loose = loop.run_until_complete(detector_ms(settings, span, False))
        text = " ".join(t.text for t in turns if start <= t.start_s < end).strip()
        said_ms = max(400.0, 320.0 * len(words(line)))
        overs.append({"line": line, "heard": text, "wrong": word_errors(line, text), "of": len(words(line)),
                      "caught": min(1.0, strict / said_ms), "loose": min(1.0, loose / said_ms)})
    loop.close()

    lines = [f"Echo check · {time.strftime('%A %d %B %Y, %I:%M %p')} · {os.environ.get('COMPUTERNAME', '')} · "
             f"mic profile {cal['profile']}" + ("" if real_voice else " · stand-in sound, not his voice"),
             f"room when quiet: {room_db:.0f} dBFS"]
    if m:
        lines += [f"his voice reaches the mic {m['delay_ms']} ms late (sure {m['delay_sure']:.0%})",
                  f"his voice at the mic {m['at_mic_db']:.0f} dBFS -> after the canceller {m['left_db']:.0f} -> after "
                  f"the boost {m['after_boost_db']:.0f} ({m['removed_db']:.0f} dB removed; first second "
                  f"{m['first_second_removed_db']:.0f})",
                  f"the detector took his own voice for speech for {own_ms / 1000:.1f} s; words made of it: "
                  f"{len(own_words.split())}"]
    for o in overs:
        lines.append(f"said over him, {o['of']} words: detector caught {o['caught']:.0%} ({o['loose']:.0%} without "
                     f"the echo guard), words wrong {o['wrong']}")
    said = verdicts(m, room_db, own_ms, own_words, overs)
    print("\n" + "\n".join(lines))
    if own_words:
        print(f"  (his own voice was heard as: {own_words[:120]})")
    for o in overs:
        print(f"  (you said \"{o['line']}\", heard: \"{o['heard'][:80]}\")")
    print("\nWhat it means:")
    for line in said:
        print(f"  - {line}")
    report = "\n".join(lines + ["what it means:"] + [f"  - {x}" for x in said]) + "\n"
    try:
        (root / "logs").mkdir(parents=True, exist_ok=True)
        with (root / "logs" / "echo-check.txt").open("a", encoding="utf-8") as log:   # numbers only
            log.write(report + "\n")
        hub = Path(os.environ.get("OneDrive") or Path.home() / "OneDrive") / "Documents" / "JarvisHub"
        if hub.is_dir():
            (hub / "reports").mkdir(parents=True, exist_ok=True)
            (hub / "reports" / "echo-check.txt").write_text(report, encoding="utf-8")
            print(f"\nSaved (numbers only) to {hub / 'reports' / 'echo-check.txt'}")
    except OSError as exc:
        print(f"\n(Could not save the report: {type(exc).__name__})")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
