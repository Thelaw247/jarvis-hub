"""Jarvis Ears, part 2: the sound (hearing round 1, 21 Dec 2026). Run by tools/ears.py --sound.

The real parts of his hearing on a made-up room. Real: the echo canceller (WebRTC AEC3, as the voice window wires
it: audio_io.EchoCanceller fed by playout.Playout), the mic boost, the voice detector with its echo guard (Silero),
the turn model (Smart Turn v3), the speech model (Nemotron) and the pipeline that decides. Made up: the voices
(Piper, a free speech synthesiser: one voice plays Jarvis, others play De Wet and the people around him), the room
(a speaker-to-mic path with a delay, a level, an echoing room, a speaker that distorts when loud, a Bluetooth
speaker that is late and drifts) and Claude (a fixed long answer).

What this cannot tell: how his own speaker, mic and room behave (Echo check.bat measures that on his laptop), how
his own voice and accent are heard (synthetic voices are easier than a person), and the wake word.

Groups (each case one line in the map, tools/ears.py has the kinds):
  his own echo            nobody talks; Jarvis's voice comes back through each kind of room. Is it gone? Does the
                          detector take it for De Wet? Does it turn into words?
  heard over him          De Wet says a line while Jarvis talks. After the canceller: is his voice still there, does
                          the detector hear him, are the words right?
  plain hearing           nobody else talks: voices, pace, distance, noise, music. Are the words right?
  talking over him, live  the whole loop in real time: does Jarvis stop, how soon, and is the line answered?
  the room, live          sounds that are not for him while he talks: he should carry on.

Needs: numpy, scipy, piper-tts, and Jarvis's voice packages (pipecat-ai[silero], sherpa-onnx, pywebrtc-audio).
Downloads once, to JARVIS_EARS_CACHE (default ~/.cache/jarvis-ears): the Piper voices (GitHub, about 60 MB each)
and the speech model (about 460 MB). Nothing here touches a microphone, a speaker, a key or his files.
"""
from __future__ import annotations

import asyncio
import hashlib
import math
import os
import sys
import tarfile
import tempfile
import time
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.ears import ASKS, LATE_MS, LONG, Told, grade, miss  # noqa: E402
from tools.ears import Case as RuleCase  # noqa: E402

IN, OUT = 16_000, 24_000
CACHE = Path(os.environ.get("JARVIS_EARS_CACHE") or Path.home() / ".cache" / "jarvis-ears")
STAND_IN = bool(os.environ.get("JARVIS_EARS_STAND_IN"))   # development only: no canceller, a loudness detector, no words
PIPER = "https://github.com/rhasspy/piper/releases/download/v0.0.2/voice-{}.tar.gz"
STT_NAME = "sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-int8-2026-04-25"
STT_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{STT_NAME}.tar.bz2"
VOICES = {"jarvis": "en-us-ryan-medium", "him": "en-gb-alan-low", "her": "en-us-amy-low", "friend": "en-us-danny-low",
          "tv": "en-us-lessac-medium", "kathleen": "en-us-kathleen-low", "english": "en-gb-southern_english_female-low"}
HIS_DB, JARVIS_DB, ROOM_DB = -22.0, -20.0, -50.0   # his voice at the mic (his Hearing check: about -20, 30 dB over the room)


# ------------------------------------------------------------------------------------------- downloads
def fetch(url: str, name: str) -> Path:
    """Download and unpack once. Returns the folder."""
    dest = CACHE / name
    if (dest / ".ok").exists():
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=CACHE, suffix=".part", delete=False) as tmp:
        with urllib.request.urlopen(url, timeout=120) as r:  # noqa: S310 - fixed https addresses on GitHub
            while chunk := r.read(1 << 20):
                tmp.write(chunk)
    with tarfile.open(tmp.name) as tar:
        tar.extractall(dest, filter="data")
    os.unlink(tmp.name)
    (dest / ".ok").write_text("ok", encoding="utf-8")
    return dest


def db_of(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=np.float64)
    rms = float(np.sqrt(np.mean(x * x))) if x.size else 0.0
    return 20.0 * math.log10(rms) if rms > 0 else -120.0


def to_db(x: np.ndarray, level: float) -> np.ndarray:
    """Scale so the spoken parts (the frames within 30 dB of the loudest) sit at ``level`` dBFS."""
    n = max(1, x.size // 320)
    frames = x[:n * 320].reshape(n, 320) if x.size >= 320 else x.reshape(1, -1)
    e = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1)) + 1e-9
    loud = e >= e.max() * 10 ** (-30 / 20)
    now = 20.0 * math.log10(float(np.sqrt(np.mean(e[loud] ** 2))))
    return (x * 10 ** ((level - now) / 20.0)).astype(np.float32)


class Voices:
    """Piper voices, rendered once and kept (in memory and on disk)."""

    def __init__(self) -> None:
        self._loaded: dict[str, Any] = {}
        self._kept: dict[str, np.ndarray] = {}

    def _voice(self, who: str) -> Any:
        if who not in self._loaded:
            from piper_tts.voice import PiperVoice  # noqa: PLC0415

            folder = fetch(PIPER.format(VOICES[who]), "voice-" + VOICES[who])
            self._loaded[who] = PiperVoice.load(next(folder.glob("*.onnx")))
        return self._loaded[who]

    def say(self, who: str, text: str, *, rate: int = IN, db: float = HIS_DB, pace: float = 1.0) -> np.ndarray:
        """``text`` in that voice: float32 in -1..1 at ``rate``, trimmed, at ``db`` dBFS. pace > 1 is faster."""
        from scipy.signal import resample_poly  # noqa: PLC0415

        key = hashlib.sha1(f"{who}|{text}|{pace:.2f}|{rate}".encode()).hexdigest()[:16]  # noqa: S324
        if key not in self._kept:
            path = CACHE / "said" / f"{key}.npy"
            if path.exists():
                x = np.load(path)
            else:
                from piper_tts.config import SynthesisConfig  # noqa: PLC0415

                voice = self._voice(who)
                cfg = SynthesisConfig(length_scale=1.0 / pace)
                x = np.concatenate([c.audio_float_array for c in voice.synthesize(text, cfg)]).astype(np.float32)
                native = int(voice.config.sample_rate)
                if native != rate:
                    g = math.gcd(native, rate)
                    x = resample_poly(x, rate // g, native // g).astype(np.float32)
                loud = np.flatnonzero(np.abs(x) > 0.02 * float(np.abs(x).max() or 1.0))
                if loud.size:
                    x = x[max(0, loud[0] - rate // 50): loud[-1] + rate // 20]
                path.parent.mkdir(parents=True, exist_ok=True)
                np.save(path, x)
            self._kept[key] = x
        return to_db(self._kept[key], db)


# ------------------------------------------------------------------------------------------- sounds that are not speech
def pink(seconds: float, db: float, seed: int = 3) -> np.ndarray:
    n = int(seconds * IN)
    spec = np.fft.rfft(np.random.default_rng(seed).standard_normal(n))
    spec /= np.sqrt(np.maximum(1.0, np.arange(spec.size)))
    x = np.fft.irfft(spec, n)
    return (x / (np.sqrt(np.mean(x * x)) + 1e-12) * 10 ** (db / 20.0)).astype(np.float32)


def music(seconds: float, db: float) -> np.ndarray:
    """Something like a song from across the room: chords, a bass and a beat."""
    t = np.arange(int(seconds * IN)) / IN
    out = np.zeros_like(t)
    chords = [(220.0, 277.2, 329.6), (196.0, 246.9, 293.7), (174.6, 220.0, 261.6), (196.0, 246.9, 329.6)]
    for i, chord in enumerate(chords * (int(seconds // 2) + 1)):
        on = (t >= i * 0.5) & (t < i * 0.5 + 0.5)
        env = np.exp(-6.0 * (t - i * 0.5).clip(0)) * on
        for f in chord:
            out += env * (np.sin(2 * np.pi * f * t) + 0.5 * np.sin(2 * np.pi * 2 * f * t) + 0.25 * np.sin(2 * np.pi * 3 * f * t))
        out += 1.5 * env * np.sin(2 * np.pi * chord[0] / 2 * t)
    beat = (np.random.default_rng(5).standard_normal(t.size) * np.exp(-40.0 * (t % 0.25))) * 0.6
    out = out + beat
    return (out / (np.sqrt(np.mean(out * out)) + 1e-12) * 10 ** (db / 20.0)).astype(np.float32)


def burst(ms: float, db: float, seed: int = 11) -> np.ndarray:
    """A cough, a door, a chair: a short burst of noise."""
    n = int(ms * IN / 1000)
    x = np.random.default_rng(seed).standard_normal(n) * np.hanning(n)
    return (x / (np.sqrt(np.mean(x * x)) + 1e-12) * 10 ** (db / 20.0)).astype(np.float32)


# ------------------------------------------------------------------------------------------- the room
@dataclass(frozen=True)
class RoomSpec:
    name: str
    echo_db: float = -18.0      # how loud Jarvis's voice arrives at the mic (dBFS; his own voice is about -22)
    delay_ms: float = 60.0      # sound card out + air + sound card in
    rt60: float = 0.3           # how long the room rings (seconds to fall 60 dB)
    drive: float = 0.3          # how hard the speaker is pushed: 0 clean, 1 badly distorted
    drift_ppm: float = 0.0      # the speaker's clock against the mic's (a Bluetooth speaker has its own)
    lowpass_hz: float = 6500.0  # a small speaker's top end (a Bluetooth codec cuts lower)
    change_at_s: float = 0.0    # the path changes here (he turns it up, or moves the laptop): 0 = never
    change_db: float = 0.0
    note: str = ""


LAPTOP = RoomSpec("laptop speakers", drive=0.15, note="the usual: speakers a hand from the mic, as loud as his voice")
QUIET = RoomSpec("speakers turned down", echo_db=-32.0, drive=0.05, note="10 dB under his voice")
LOUD = RoomSpec("laptop speakers, loud", echo_db=-10.0, drive=0.85, note="volume up: louder than his voice, and distorting")
WONDERBOOM = RoomSpec("Bluetooth speaker", echo_db=-24.0, delay_ms=260.0, rt60=0.45, drive=0.4, drift_ppm=120.0,
                      lowpass_hz=5500.0, note="his Wonderboom: late by a quarter second, on its own clock")
HEADPHONES = RoomSpec("headphones", echo_db=-62.0, delay_ms=220.0, rt60=0.1, drive=0.0,
                      note="his Soundcore Q30: almost nothing reaches the mic")


class Room:
    """The way from the speaker to the mic, 10 ms at a time: 240 samples at 24 kHz in, 160 at 16 kHz out."""

    def __init__(self, spec: RoomSpec, seed: int = 1) -> None:
        from scipy.signal import butter, firwin, lfilter  # noqa: PLC0415

        self.spec = spec
        self._g = 1.0 + 7.0 * spec.drive
        self._lp = firwin(95, 7600.0, fs=48_000.0) * 2.0
        self._up_tail = np.zeros(self._lp.size - 1, dtype=np.float64)
        n = int(max(0.05, spec.rt60) * IN * 1.1) + 64
        rng = np.random.default_rng(seed)
        ir = rng.standard_normal(n) * np.exp(-6.9 * np.arange(n) / (max(0.05, spec.rt60) * IN)) * 0.35
        ir[:32] *= np.linspace(0.0, 1.0, 32)
        ir[0] = 1.0
        b, a = butter(2, [250.0, min(7600.0, spec.lowpass_hz)], btype="band", fs=IN)
        ir = lfilter(b, a, ir)
        self._ir = ir / np.sqrt(np.sum(ir * ir))
        self._gain = 10 ** ((spec.echo_db - JARVIS_DB) / 20.0)
        self._hist = np.zeros(self._ir.size - 1, dtype=np.float64)
        self._line = deque([0.0] * int(spec.delay_ms * IN / 1000))
        self._fifo = np.zeros(int(0.05 * IN), dtype=np.float64)   # the Bluetooth link's own buffer
        self._pos = 0.0
        self._t = 0.0

    def feed(self, block: np.ndarray) -> np.ndarray:
        s = self.spec
        x = block.astype(np.float64) / 32768.0
        if s.drive > 0:
            x = np.tanh(self._g * x) / self._g   # the speaker runs out of travel: quiet parts untouched, loud parts squashed
        up = np.zeros(x.size * 2, dtype=np.float64)
        up[::2] = x
        full = np.concatenate([self._up_tail, up])
        self._up_tail = full[-(self._lp.size - 1):]
        y = np.convolve(full, self._lp, mode="valid")[::3]                 # 48 kHz -> 16 kHz
        full = np.concatenate([self._hist, y])
        self._hist = full[-(self._ir.size - 1):]
        gain = self._gain
        if s.change_at_s and self._t >= s.change_at_s:
            gain *= 10 ** (s.change_db / 20.0)
        echo = np.convolve(full, self._ir, mode="valid") * gain
        self._t += 0.01
        self._line.extend(echo.tolist())
        late = np.array([self._line.popleft() for _ in range(echo.size)])
        if not s.drift_ppm:
            return late.astype(np.float32)
        self._fifo = np.concatenate([self._fifo, late])                    # the speaker's clock runs a little off
        step = 1.0 + s.drift_ppm * 1e-6
        at = self._pos + step * np.arange(echo.size)
        if at[-1] + 1 >= self._fifo.size:
            at = np.minimum(at, self._fifo.size - 1.001)
        i = at.astype(int)
        out = self._fifo[i] * (1 - (at - i)) + self._fifo[np.minimum(i + 1, self._fifo.size - 1)] * (at - i)
        self._pos = at[-1] + step
        drop = int(self._pos) - 1
        if drop > 0:
            self._fifo, self._pos = self._fifo[drop:], self._pos - drop
        return out.astype(np.float32)


# ------------------------------------------------------------------------------------------- the laptop
class Laptop:
    """The voice window on a made-up laptop: client.py's sound path with the real Playout, echo canceller and mic
    boost, wired the way audio_io.Speaker and audio_io.Mic wire them (the speaker hands the canceller what it plays,
    10 ms at a time; the mic hands it 20 ms frames). Also the pipeline's audio-out port (write / stop / duck)."""

    def __init__(self, spec: RoomSpec, *, seconds: float = 40.0, aec: bool = True, profile: str = "boost",
                 noise_db: float = ROOM_DB, quick: Any = None) -> None:
        """``quick``: the laptop's own quick turn-down. None = as shipped, False = off, a number = how low it goes."""
        from jarvis.voice import audio_io, mic_profile  # noqa: PLC0415
        from jarvis.voice.audio_io import EchoCanceller, MicBoost  # noqa: PLC0415
        from jarvis.voice.playout import Playout  # noqa: PLC0415

        prof = mic_profile.PROFILES[profile]
        self.room = Room(spec)
        self.play = Playout(OUT, keep_awake=True)
        self.aec = EchoCanceller(OUT, **prof["aec"]) if aec and not STAND_IN else None
        self.boost = MicBoost() if (prof["boost"] or self.aec is None) else None
        import inspect  # noqa: PLC0415

        self._holds = "hold" in inspect.signature(MicBoost.__call__).parameters   # the boost holds still (round 1 on)
        self._sounded = -10_000
        self._loud: deque[float] = deque(maxlen=60)   # audio_io.Speaker.loud: the last 0.6 s of output, in dBFS
        self.played: list[float] = []                 # ... and that, at every 20 ms frame
        self.nears: list[tuple[float, bool]] = []     # the quick turn-down: (when, on)
        self.quick = None
        quick_duck = getattr(audio_io, "QuickDuck", None)                    # hearing round 1 on
        if quick_duck is not None and self.aec is not None and quick is not False:
            self.quick = quick_duck(self._near, self._loud_now)
            if quick is not None:
                self.play.near_to = float(quick)
        self.near = np.zeros(int(seconds * IN), dtype=np.float32)          # everything in the room but Jarvis
        self.noise = pink(seconds, noise_db, seed=9)
        self.ticks = 0
        self._raw: list[np.ndarray] = []
        self.echo: list[np.ndarray] = []          # Jarvis's voice alone, as it reached the mic
        self.mic: list[np.ndarray] = []           # what the mic picked up
        self.clean: list[np.ndarray] = []         # after the canceller
        self.sent: list[np.ndarray] = []          # after the boost: what the core gets
        self.stops: list[float] = []
        self.ducks: list[tuple[float, bool]] = []
        self.duck_calls = 0
        self.wrote_ms: list[float] = []

    # -- the room side
    @property
    def ms(self) -> float:
        return self.ticks * 10.0

    def put(self, at_ms: float, x: np.ndarray) -> None:
        """A sound in the room, starting ``at_ms`` on the laptop's clock."""
        i = int(at_ms * IN / 1000)
        x = x[: max(0, self.near.size - i)]
        self.near[i:i + x.size] += x

    def tick(self) -> None:
        """10 ms of the sound card: the speaker's callback, then the air."""
        block = self.play.pull(OUT // 100)
        self._loud.append(getattr(self.play, "db", -120.0))
        if self.play.active:
            self._sounded = self.ticks
        if self.aec is not None and self.play.active:
            self.aec.played(block.tobytes())
        echo = self.room.feed(block)
        i = self.ticks * 160
        room = self.near[i:i + 160] + self.noise[i:i + 160] if i + 160 <= self.near.size else np.zeros(160, np.float32)
        self.echo.append(echo)
        self._raw.append(np.clip((echo + room) * 32768.0, -32768, 32767).astype(np.int16))
        self.ticks += 1

    def frame(self) -> bytes:
        """20 ms from the mic, as the voice window would send it."""
        raw = np.concatenate(self._raw[-2:])
        self.mic.append(raw)
        data = raw.tobytes()
        hold = self.play.active or self.ticks - self._sounded < 50   # audio_io.Speaker.sounding (HOLD_S is 0.5 s)
        if self.aec is not None:
            data = self.aec.process(data)
            if self.quick is not None:
                self.quick(data)
        self.played.append(self._loud_now())
        self.clean.append(np.frombuffer(data, dtype=np.int16))
        if self.boost is not None:
            data = self.boost(data, hold=hold) if self._holds else self.boost(data)
        self.sent.append(np.frombuffer(data, dtype=np.int16))
        return data

    def step(self) -> bytes:
        self.tick()
        self.tick()
        return self.frame()

    # -- the pipeline's side
    async def write(self, pcm: bytes) -> None:
        self.play.feed(pcm)
        self.wrote_ms.append(self.ms)
        while self.play.buffered_s > 0.3:        # as ClientAudio paces: never more than 0.3 s ahead
            await asyncio.sleep(0.005)

    def remaining(self) -> float:
        return self.play.buffered_s + 0.1 if self.play.buffered_s > 0 else 0.0

    def stop(self) -> None:
        self.stops.append(self.ms)
        self.play.stop()

    def duck(self, on: bool) -> None:
        self.duck_calls += 1
        if not self.ducks or self.ducks[-1][1] != bool(on):
            self.ducks.append((self.ms, bool(on)))
        self.play.duck(on)

    def _loud_now(self) -> float:
        if not (self.play.active or self.ticks - self._sounded < 50):
            return -120.0
        return max(-99.0, max(self._loud, default=-99.0))

    def _near(self, on: bool) -> None:
        if not self.nears or self.nears[-1][1] != bool(on):
            self.nears.append((self.ms, bool(on)))
        self.play.duck(on, who="near")

    # -- looking back
    def near_ms(self, lo_s: float, hi_s: float) -> float:
        """How long the quick turn-down was on between two moments."""
        total, since = 0.0, None
        for at, on in [*self.nears, (hi_s * 1000.0, False)]:
            at = min(max(at, lo_s * 1000.0), hi_s * 1000.0)
            if since is not None:
                total += at - since
            since = at if on else None
        return total

    def near_after(self, at_s: float) -> float | None:
        """How long after ``at_s`` the quick turn-down next came on (ms), or None."""
        for at, on in self.nears:
            if on and at >= at_s * 1000.0 - 40.0:
                return max(0.0, at - at_s * 1000.0)
        return None

    def levels(self, lo_s: float, hi_s: float, what: list[np.ndarray] | None = None) -> np.ndarray:
        """The canceller's output (or ``what``) between two moments, 20 ms at a time, in dBFS."""
        x = self.cut(self.clean if what is None else what, lo_s, hi_s, IN).astype(np.float64)
        x = x[: x.size // 320 * 320].reshape(-1, 320) / 32768.0
        return 10 * np.log10(np.mean(x * x, axis=1) + 1e-12) if x.size else np.zeros(0)

    def cut(self, what: list[np.ndarray], lo_s: float, hi_s: float, per: int) -> np.ndarray:
        x = np.concatenate(what) if what else np.zeros(0)
        return x[int(lo_s * per): int(hi_s * per)]

    def removed_db(self, lo_s: float, hi_s: float) -> tuple[float, float, float]:
        """Over a stretch where only Jarvis sounded: (how loud his voice was at the mic, what was left after the
        canceller, what the core got after the boost), all dBFS."""
        echo = db_of(self.cut(self.echo, lo_s, hi_s, IN))
        left = db_of(self.cut(self.clean, lo_s, hi_s, IN) / 32768.0)
        sent = db_of(self.cut(self.sent, lo_s, hi_s, IN) / 32768.0)
        return echo, left, sent


def play_through(lap: Laptop, jarvis: np.ndarray, seconds: float) -> None:
    """Offline: Jarvis's voice (24 kHz int16) from the start, the laptop running for ``seconds``."""
    pos = 0
    for _ in range(int(seconds * 50)):
        while lap.play.buffered_s < 0.3 and pos < jarvis.size:
            lap.play.feed(jarvis[pos:pos + 480].tobytes())
            pos += 480
        lap.step()


# ------------------------------------------------------------------------------------------- the real ears
class Ears:
    """The speech model, loaded once; and the core's detector settings as it ships them."""

    def __init__(self) -> None:
        from jarvis.voice import turn_tuning  # noqa: PLC0415

        self.settings = turn_tuning.DEFAULT
        self.stt: Any = None
        if STAND_IN:
            return
        from jarvis.voice.adapters_real import SherpaNemotronStt  # noqa: PLC0415

        folder = fetch(STT_URL, "stt")
        self.stt = SherpaNemotronStt(folder / STT_NAME, num_threads=max(2, min(4, os.cpu_count() or 2)))

    async def fresh(self) -> None:
        """Whatever the last case left in the speech model is thrown away."""
        if self.stt is not None:
            try:
                await self.stt.finalize()
            except Exception:  # noqa: BLE001, S110
                pass

    def detector(self) -> Any:
        if STAND_IN:
            return LoudnessVad()
        from jarvis.voice.adapters_real import SileroVad  # noqa: PLC0415

        return SileroVad.from_settings(self.settings)

    def turn_model(self) -> Any:
        if STAND_IN:
            from jarvis.voice.fakes import FakeTurn  # noqa: PLC0415

            return FakeTurn()
        from jarvis.voice.adapters_real import SmartTurnV3  # noqa: PLC0415

        return SmartTurnV3()


class LoudnessVad:
    """Development stand-in: anything louder than -38 dBFS for 0.2 s is speech."""

    def __init__(self) -> None:
        self.strict = False
        self._run = self._hold = 0

    async def is_speech(self, frame: Any) -> bool:
        loud = db_of(np.frombuffer(frame.audio, dtype=np.int16) / 32768.0) > (-30.0 if self.strict else -38.0)
        self._run = self._run + 1 if loud else 0
        self._hold = 10 if self._run >= 10 else max(0, self._hold - 1)
        return self._run >= 10 or self._hold > 0

    def take_near_ms(self) -> int:
        return 0


class NoStt:
    async def accept(self, frame: Any) -> str:
        return ""

    async def finalize(self) -> str:
        return ""


class Heard:
    """Wraps the speech model: keeps what it made of each turn, and when (the laptop's clock)."""

    def __init__(self, stt: Any, clock: Any) -> None:
        self.stt, self.clock = stt, clock
        self.partials: list[tuple[float, str]] = []
        self.finals: list[tuple[float, str]] = []
        if hasattr(stt, "accept_many"):
            self.accept_many = self._many

    async def accept(self, frame: Any) -> str:
        text = await self.stt.accept(frame)
        self._note(text)
        return text

    async def _many(self, frames: list) -> str:
        text = await self.stt.accept_many(frames)
        self._note(text)
        return text

    def _note(self, text: str) -> None:
        if text and (not self.partials or self.partials[-1][1] != text):
            self.partials.append((self.clock(), text))

    async def finalize(self) -> str:
        text = await self.stt.finalize()
        self.finals.append((self.clock(), text))
        return text


async def detector_says(ears: Ears, sent: list[np.ndarray], *, strict: bool) -> tuple[float, float]:
    """The voice detector over what the core got: (ms it called speech, the longest unbroken stretch in ms)."""
    from jarvis.voice.frames import InputAudioRawFrame  # noqa: PLC0415

    vad = ears.detector()
    vad.strict = strict
    total = run = longest = 0
    for f in sent:
        if await vad.is_speech(InputAudioRawFrame(audio=f.tobytes())):
            total, run = total + 1, run + 1
            longest = max(longest, run)
        else:
            run = 0
    return total * 20.0, longest * 20.0


@dataclass
class Turn:
    start_s: float
    end_s: float | None = None
    text: str = ""


async def turns_heard(ears: Ears, sent: list[np.ndarray], speaking: list[tuple[float, float]]) -> list[Turn]:
    """The core's own front end over what it got (voice detector, turn model, speech model): the turns it would
    make and their words. ``speaking``: when Jarvis was talking (the echo guard is on then). Not in real time: the
    speech model is given the time it needs after every half second of sound."""
    if STAND_IN:
        return []
    from jarvis.voice.config import VoiceConfig  # noqa: PLC0415
    from jarvis.voice.frames import (  # noqa: PLC0415
        InputAudioRawFrame,
        TranscriptionFrame,
        UserStoppedSpeakingFrame,
        VADUserStartedSpeakingFrame,
    )
    from jarvis.voice.pipeline import SttProcessor, TurnProcessor, VadProcessor  # noqa: PLC0415
    from jarvis.voice.processor import FrameProcessor  # noqa: PLC0415
    from jarvis.voice.session import VoiceSession  # noqa: PLC0415

    session = VoiceSession(VoiceConfig(voice_id="ears", vad_stop_ms=ears.settings.vad_stop_ms,
                                       core_root=Path(tempfile.mkdtemp(prefix="jarvis-ears-"))))
    now = {"s": 0.0}
    turns: dict[str, Turn] = {}

    class Capture(FrameProcessor):
        async def process_frame(self, frame: Any) -> None:
            if isinstance(frame, VADUserStartedSpeakingFrame) and frame.turn_id not in turns:
                turns[frame.turn_id] = Turn(now["s"])
            elif isinstance(frame, UserStoppedSpeakingFrame) and frame.turn_id in turns:
                turns[frame.turn_id].end_s = now["s"]
            elif isinstance(frame, TranscriptionFrame) and frame.turn_id in turns:
                turns[frame.turn_id].text = frame.text
                session.responding = None   # nothing answers here: the next turn is a fresh one

    vad = VadProcessor(session, ears.detector())
    turn = TurnProcessor(session, ears.turn_model(), incomplete_timeout_ms=ears.settings.incomplete_ms)
    stt_p = SttProcessor(session, ears.stt)
    vad.link(turn)
    turn.link(stt_p)
    stt_p.link(Capture(session))

    async def caught_up() -> None:
        for _ in range(6000):
            if stt_p._queue.empty() and (stt_p._worker is None or stt_p._worker.done()):  # noqa: SLF001
                return
            await asyncio.sleep(0.005)

    quiet = np.zeros(320, dtype=np.int16)
    frames = list(sent) + [quiet] * 100           # two seconds more, so the last turn closes
    for i, f in enumerate(frames):
        now["s"] = i * 0.02
        session.bot_speaking = any(a <= now["s"] < b for a, b in speaking)
        await vad.process_frame(InputAudioRawFrame(audio=f.tobytes()))
        if i % 25 == 24:
            await caught_up()
    await caught_up()
    await asyncio.sleep(0.05)
    await caught_up()
    return list(turns.values())


def wrong_words(ref: str, hyp: str) -> tuple[int, int]:
    from jarvis.voice.hearing_check import word_errors, words  # noqa: PLC0415

    want, got = words(ref), words(hyp)
    for w in want:                      # "sound core" for "Soundcore" is the same word heard right, not two wrong
        for i in range(len(got) - 1):
            if got[i] + got[i + 1] == w:
                got[i:i + 2] = [w]
                break
    return word_errors(" ".join(want), " ".join(got)), max(1, len(want))


# ------------------------------------------------------------------------------------------- group: his own echo
ECHO_ROOMS = [
    LAPTOP, QUIET, LOUD, WONDERBOOM, HEADPHONES,
    RoomSpec("speaker at full blast", echo_db=-6.0, drive=1.0, note="clipping at the mic"),
    RoomSpec("an echoing room", rt60=0.7, note="a bare room: his voice rings for most of a second"),
    RoomSpec("late by 120 ms", delay_ms=120.0),
    RoomSpec("late by 200 ms", delay_ms=200.0),
    RoomSpec("late by 350 ms", delay_ms=350.0, note="a slow Bluetooth link"),
    RoomSpec("late by 500 ms", delay_ms=500.0, note="the worst Bluetooth links"),
    RoomSpec("clocks apart", drift_ppm=400.0, note="the speaker's clock 0.04% fast"),
    RoomSpec("he turns the volume up", change_at_s=5.0, change_db=8.0),
    RoomSpec("he moves the laptop", change_at_s=5.0, change_db=-5.0, rt60=0.35),
]
SPEECH = ("Your next lab is Thursday at noon, in Engineering one B seventy one. It is the pendulum lab, so bring the "
          "report sheet from last week. After that you have statics at two thirty, and the assignment is due on Friday "
          "before midnight. I can open the questions for you whenever you are ready to begin.")


async def echo_case(ears: Ears, voices: Voices, spec: RoomSpec, *, noise_db: float = ROOM_DB) -> dict:
    jarvis = (voices.say("jarvis", SPEECH, rate=OUT, db=JARVIS_DB) * 32767).astype(np.int16)
    seconds = min(12.0, jarvis.size / OUT - 0.2)
    lap = Laptop(spec, seconds=seconds + 1.0, noise_db=noise_db)
    play_through(lap, jarvis, seconds)
    echo, left, sent = lap.removed_db(2.0, seconds)
    early = lap.removed_db(0.0, 1.0)
    speech_ms, longest = await detector_says(ears, lap.sent, strict=True)
    loose_ms, _ = await detector_says(ears, lap.sent, strict=False)     # what it would hear without the echo guard
    turns = await turns_heard(ears, lap.sent, [(0.0, seconds)]) if speech_ms >= 200 else []
    words = " / ".join(t.text for t in turns if getattr(t, "text", "").strip())
    misses = []
    took_out = echo - left
    audible = left > noise_db + 6.0
    if took_out < 20.0 and audible:
        misses.append(miss("echo leaked", f"only {took_out:.0f} dB of his voice removed ({left:.0f} dBFS left, "
                                           f"{sent:.0f} after the boost)"))
    if longest >= 1200.0:
        misses.append(miss("heard himself", f"the detector heard {longest / 1000:.1f} s of unbroken speech: he would stop himself"))
    elif speech_ms >= 500.0:
        misses.append(miss("heard himself", f"the detector heard speech for {speech_ms / 1000:.1f} s: he would turn himself down"))
    if words:
        misses.append(miss("heard himself", f"his own voice became words: {words[:70]}"))
    down_ms = lap.near_ms(0.0, seconds)
    if down_ms >= 300.0:
        misses.append(miss("heard himself", f"turned himself down for {down_ms / 1000:.1f} s with nobody talking"))
    return {"part": "the sound", "group": "his own echo", "name": spec.name, "ok": not misses, "misses": misses,
            "note": spec.note,
            "told": {"at_mic_db": round(echo, 1), "left_db": round(left, 1), "after_boost_db": round(sent, 1),
                     "removed_db": round(took_out, 1), "first_second_removed_db": round(early[0] - early[1], 1),
                     "detector_ms": speech_ms, "longest_ms": longest, "words": words,
                     "without_guard_ms": loose_ms, "boost": round(getattr(lap.boost, "gain", 1.0), 1),
                     "down_ms": down_ms, "downs": sum(1 for _, on in lap.nears if on)}}


# ------------------------------------------------------------------------------------------- group: heard over him
OVER_LINES = ["Jarvis stop", "wait", "can you hear me", "sorry I mean the statics one",
              "the Soundcore keeps cutting out", "what about the atomic events"]
OVER_ROOMS = [(LAPTOP, HIS_DB, ""), (LAPTOP, -32.0, "said quietly"), (QUIET, HIS_DB, ""), (LOUD, HIS_DB, ""),
              (WONDERBOOM, HIS_DB, ""), (HEADPHONES, HIS_DB, "")]


async def over_case(ears: Ears, voices: Voices, spec: RoomSpec, line: str, level: float, how: str) -> dict:
    jarvis = (voices.say("jarvis", SPEECH, rate=OUT, db=JARVIS_DB) * 32767).astype(np.int16)
    said_ = voices.say("him", line, db=level)
    at_s, seconds = 4.0, 9.0
    lap = Laptop(spec, seconds=seconds + 1.0)
    lap.put(at_s * 1000, said_)
    play_through(lap, jarvis, seconds)
    end_s = at_s + said_.size / IN
    kept = db_of(lap.cut(lap.clean, at_s, end_s, IN) / 32768.0) - db_of(said_)
    around = lap.sent[int(at_s * 50) - 10: int(end_s * 50) + 25]
    speech_ms, longest = await detector_says(ears, around, strict=True)
    loose_ms, _ = await detector_says(ears, around, strict=False)        # ... and without the echo guard
    his = lap.cut(lap.sent, at_s, end_s, IN)
    clipped = float(np.mean(np.abs(his) >= 32000)) * 100 if his.size else 0.0
    turns = await turns_heard(ears, lap.sent, [(0.0, seconds)])
    mine = [t for t in turns if t.start_s < end_s + 0.6 and (t.end_s or seconds) > at_s]
    text = " ".join(t.text for t in mine).strip()
    wrong, of = wrong_words(line, text)
    misses = []
    if not mine or speech_ms < 100:
        misses.append(miss("lost your voice", f"the detector never heard him (speech for {speech_ms:.0f} ms of "
                                               f"{said_.size / IN * 1000:.0f}; his voice {kept:+.0f} dB after the canceller)"))
    elif wrong / of > 0.34:
        misses.append(miss("misheard", f"heard \"{text[:60]}\""))
    name = f"{spec.name}: \"{line}\"" + (f" ({how})" if how else "")
    return {"part": "the sound", "group": "heard over him", "name": name, "ok": not misses, "misses": misses,
            "note": spec.note, "told": {"his_voice_db_change": round(kept, 1), "detector_ms": speech_ms,
                                        "quick_ms": lap.near_after(at_s), "room": spec.name + (" " + how if how else ""),
                                        "left_p90": round(float(np.percentile(lap.levels(1.0, at_s - 0.1), 90)), 1),
                                        "his_p50": round(float(np.percentile(lap.levels(at_s, end_s), 50)), 1),
                                        "false_down_ms": lap.near_ms(0.0, at_s - 0.1),
                                        "longest_ms": longest, "heard": text, "wrong": wrong, "of": of,
                                        "without_guard_ms": loose_ms, "clipped_pct": round(clipped, 1),
                                        "line_ms": round(said_.size / IN * 1000)}}


# ------------------------------------------------------------------------------------------- what would help (not counted)
async def try_over(ears: Ears, voices: Voices, spec: RoomSpec, line: str, *, quick: Any) -> tuple[float, float, int, int]:
    """One line said over Jarvis, with the laptop's quick turn-down off (``quick`` False) or going down to a set
    level. -> (ms of his talking the guarded detector caught, how long he talked, words wrong, words)."""
    jarvis = (voices.say("jarvis", SPEECH, rate=OUT, db=JARVIS_DB) * 32767).astype(np.int16)
    said_ = voices.say("him", line)
    at_s, seconds = 4.0, 9.0
    lap = Laptop(spec, seconds=seconds + 1.0, quick=quick)
    lap.put(at_s * 1000, said_)
    play_through(lap, jarvis, seconds)
    end_s = at_s + said_.size / IN
    speech_ms, _ = await detector_says(ears, lap.sent[int(at_s * 50) - 10: int(end_s * 50) + 25], strict=True)
    turns = await turns_heard(ears, lap.sent, [(0.0, seconds)])
    text = " ".join(t.text for t in turns if t.start_s < end_s + 0.6 and (t.end_s or seconds) > at_s).strip()
    wrong, of = wrong_words(line, text)
    return speech_ms, said_.size / IN * 1000, min(wrong, of), of


async def what_helps(ears: Ears, voices: Voices, detail: bool) -> list[str]:
    out = ["said over him, by room and by how far the quick turn-down takes Jarvis down: how much of his talking the "
           "detector caught, words right",
           "  (off = Jarvis stays at full volume, as before this round; 0.3 = to a third; 0.15 and 0.08 = lower)"]
    for spec in (LAPTOP, QUIET, LOUD, WONDERBOOM, HEADPHONES):
        cells = []
        for label, quick in (("off", False), ("to 0.3", 0.3), ("to 0.15", 0.15), ("to 0.08", 0.08)):
            got = line_ms = wrong = of = 0.0
            for line in OVER_LINES:
                await ears.fresh()
                try:
                    a, b, c, d = await asyncio.wait_for(try_over(ears, voices, spec, line, quick=quick), 120.0)
                except Exception as exc:  # noqa: BLE001
                    if detail:
                        print(f"  (experiment broke: {type(exc).__name__}: {str(exc)[:120]})", flush=True)
                    continue
                got, line_ms, wrong, of = got + a, line_ms + b, wrong + c, of + d
            cells.append(f"{label}: caught {min(1.0, got / max(1.0, line_ms)):.0%}, words {int(of - wrong)}/{int(of)}")
        out.append(f"  {spec.name}: " + "; ".join(cells))
        if detail:
            print(out[-1], flush=True)
    return out


# ------------------------------------------------------------------------------------------- group: plain hearing
PLAIN_LINES = ["When is my next chemistry lab due", "Open my lecture notes for engineering design",
               "Remind me to start the physics assignment tonight", "Pull up the statics assignment for Friday",
               "What is on my calendar tomorrow morning", "Connect to my Soundcore headphones",
               "Start a twenty five minute timer", "How long until the pendulum lab report is due"]
PLAIN = [  # (name, voice, pace, level dBFS, what else is in the room)
    ("his usual voice", "him", 1.0, HIS_DB, ""),
    ("said fast", "him", 1.35, HIS_DB, ""),
    ("said slowly", "him", 0.75, HIS_DB, ""),
    ("from across the room", "him", 1.0, -36.0, ""),
    ("a fan running", "him", 1.0, HIS_DB, "fan"),
    ("a loud fan", "him", 1.0, HIS_DB, "loud fan"),
    ("music playing", "him", 1.0, HIS_DB, "music"),
    ("the television on", "him", 1.0, HIS_DB, "tv"),
    ("another voice: a woman", "her", 1.0, HIS_DB, ""),
    ("another voice: a man", "friend", 1.0, HIS_DB, ""),
    ("another voice: English", "english", 1.0, HIS_DB, ""),
]


def bed(kind: str, seconds: float, voices: Voices) -> np.ndarray:
    if kind == "fan":
        return pink(seconds, -38.0)
    if kind == "loud fan":
        return pink(seconds, -28.0)
    if kind == "music":
        return music(seconds, -32.0)
    if kind == "tv":
        tv = voices.say("tv", "And now the weather for tomorrow. Sunny in the morning with a high of two, clouding over "
                              "by the afternoon, and a chance of light snow toward the evening.", db=-36.0)
        return np.tile(tv, int(seconds * IN / tv.size) + 1)[: int(seconds * IN)]
    return np.zeros(int(seconds * IN), dtype=np.float32)


async def plain_case(ears: Ears, voices: Voices, name: str, who: str, pace: float, level: float, room: str) -> dict:
    lines = PLAIN_LINES if who == "him" and not room and pace == 1.0 and level == HIS_DB else PLAIN_LINES[:4]
    wrong_all = of_all = lost = 0
    worst = ""
    for n, line in enumerate(lines):
        said_ = voices.say(who, line, db=level, pace=pace)
        seconds = said_.size / IN + 3.0
        lap = Laptop(HEADPHONES, seconds=seconds + 0.5)
        lap.put(0, bed(room, seconds, voices))
        lap.put(1000.0, said_)
        for _ in range(int(seconds * 50)):
            lap.step()
        turns = await turns_heard(ears, lap.sent, [])
        text = " ".join(t.text for t in turns).strip()
        wrong, of = wrong_words(line, text)
        if not text:
            lost += 1
        wrong_all, of_all = wrong_all + wrong, of_all + of
        if wrong and (not worst or n == 0):
            worst = f"\"{line}\" heard as \"{text[:60]}\""
    misses = []
    if lost:
        misses.append(miss("lost your voice", f"{lost} of {len(lines)} lines were not heard at all"))
    if wrong_all / max(1, of_all) > 0.15:
        misses.append(miss("misheard", f"{wrong_all} of {of_all} words wrong, e.g. {worst}"))
    return {"part": "the sound", "group": "plain hearing", "name": name, "ok": not misses, "misses": misses, "note": "",
            "told": {"wrong": wrong_all, "of": of_all, "lost": lost, "lines": len(lines), "worst": worst}}


LAST_LINES = [*PLAIN_LINES, "Jarvis stop", "can you hear me", "what time is it", "open the statics one",
              "sorry I mean the lab due on Friday", "wait", "yes please", "the older one"]


async def last_words(ears: Ears, voices: Voices) -> list[str]:
    """Is the last word of what he says lost? The same lines with the speech model's end-of-turn padding as it
    is (0.3 s) and with three times as much. Numbers only, not counted."""
    if STAND_IN or not hasattr(ears.stt, "TAIL_S"):
        return []
    from jarvis.voice.hearing_check import words  # noqa: PLC0415

    out, now_s = [], ears.stt.TAIL_S
    for tail in (now_s, 0.9):
        ears.stt.TAIL_S = tail
        lost = wrong_all = of_all = 0
        eg = ""
        for line in LAST_LINES:
            said_ = voices.say("him", line)
            seconds = said_.size / IN + 3.0
            lap = Laptop(HEADPHONES, seconds=seconds + 0.5)
            lap.put(1000.0, said_)
            for _ in range(int(seconds * 50)):
                lap.step()
            await ears.fresh()
            turns = await turns_heard(ears, lap.sent, [])
            text = " ".join(t.text for t in turns).strip()
            wrong, of = wrong_words(line, text)
            wrong_all, of_all = wrong_all + wrong, of_all + of
            got = words(text)
            if not got or got[-1] != words(line)[-1]:
                lost += 1
                eg = eg or f"\"{line}\" heard as \"{text[:50]}\""
        out.append(f"  end-of-turn padding {tail:.1f} s: the last word lost in {lost} of {len(LAST_LINES)} lines; "
                   f"{of_all - wrong_all} of {of_all} words right" + (f"; e.g. {eg}" if eg else ""))
    ears.stt.TAIL_S = now_s
    return ["the last word of what he says (quiet room, nobody else talking):", *out]


# ------------------------------------------------------------------------------------------- the live loop
class SimTts:
    """The voice service stand-in: Jarvis's words in the Piper voice, first sound after 180 ms."""

    def __init__(self, voices: Voices) -> None:
        from jarvis.voice.fakes import FakeLatencies, FakeTts  # noqa: PLC0415

        outer = self

        class Tts(FakeTts):
            async def _worker(self, ctx: str) -> None:
                work, out = self._work[ctx], self._queues[ctx]
                first = True
                while True:
                    item = await work.get()
                    if item is None:
                        out.put_nowait(None)
                        return
                    if first:
                        await asyncio.sleep(0.18)
                        first = False
                    out.put_nowait(await asyncio.to_thread(outer.render, item))

        self.voices = voices
        self.port = Tts(FakeLatencies())

    def render(self, text: str) -> bytes:
        from jarvis.voice.delivery import strip  # noqa: PLC0415

        words = strip(text).strip()
        if not words:
            return b""
        x = self.voices.say("jarvis", words, rate=OUT, db=JARVIS_DB)
        gap = np.zeros(OUT // 8, dtype=np.float32)
        return (np.concatenate([x, gap]) * 32767).astype(np.int16).tobytes()


@dataclass
class Live:
    """One live case: the pipeline as the core builds it (confirm mode, patience, the echo guard), on a Laptop."""
    ears: Ears
    voices: Voices
    spec: RoomSpec
    reply: str = LONG
    lap: Laptop = field(init=False)
    told: Told = field(default_factory=Told)

    def __post_init__(self) -> None:
        from datetime import datetime  # noqa: PLC0415

        from jarvis.voice.config import VoiceConfig  # noqa: PLC0415
        from jarvis.voice.fakes import (  # noqa: PLC0415
            FakeAnthropic,
            FakeApprovals,
            FakeCommands,
            FakeEvents,
            FakeKeyed,
            FakeLatencies,
        )
        from jarvis.voice.pipeline import build_pipeline  # noqa: PLC0415
        from jarvis.voice.router_t0 import RouterT0  # noqa: PLC0415
        from jarvis.voice.session import VoiceSession  # noqa: PLC0415
        from jarvis.voice.talker_t1 import TalkerT1  # noqa: PLC0415

        self.lap = Laptop(self.spec, seconds=60.0)
        self.root = tempfile.mkdtemp(prefix="jarvis-ears-")
        cfg = VoiceConfig(voice_id="ears", barge_in_mode="confirm", patience=True, trail_hold=True,
                          vad_stop_ms=self.ears.settings.vad_stop_ms, core_root=Path(self.root))
        self.session = VoiceSession(cfg, events=FakeEvents())
        self.over = False

        def answer(_text: Any) -> str:
            return "Very good, sir." if self.over else self.reply

        self.llm = FakeAnthropic(FakeLatencies(), answer)
        self.tts = SimTts(self.voices)
        self.heard = Heard(NoStt() if STAND_IN else self.ears.stt, lambda: self.lap.ms)
        talker = TalkerT1(cfg, FakeKeyed(), client_factory=self.llm.factory)
        router = RouterT0(now=lambda: datetime(2026, 12, 21, 16, 12), clock=self.session.clock,
                          approvals=FakeApprovals(), approval_window_s=cfg.approval_window_s)
        self.pipeline = build_pipeline(self.session, vad=self.ears.detector(), turn=self.ears.turn_model(),
                                       stt=self.heard, router=router, talker=talker, tts=self.tts.port,
                                       audio_out=self.lap, commands=FakeCommands(),
                                       incomplete_ms=self.ears.settings.incomplete_ms)
        self._run: asyncio.Task | None = None
        self.t0_ms: float | None = None

    async def _mic(self) -> None:
        from jarvis.voice.frames import InputAudioRawFrame  # noqa: PLC0415

        t0, n = time.perf_counter(), 0
        while True:
            await self.pipeline.queue_frame(InputAudioRawFrame(audio=self.lap.step()))
            n += 1
            await asyncio.sleep(max(0.0, t0 + n * 0.02 - time.perf_counter()))

    async def until(self, what: Any, seconds: float) -> bool:
        end = self.lap.ms + seconds * 1000
        while self.lap.ms < end:
            if what():
                return True
            await asyncio.sleep(0.01)
        return False

    async def wait(self, ms: float) -> None:
        end = self.lap.ms + ms
        while self.lap.ms < end:
            await asyncio.sleep(0.005)

    async def start(self) -> None:
        """He asks his question out loud; Jarvis starts to answer."""
        self._run = asyncio.ensure_future(self._mic())
        await self.wait(600)
        self.lap.put(self.lap.ms + 40, self.voices.say("him", "When is my next lab"))
        if not await self.until(lambda: self.session.bot_speaking, 14.0):
            raise RuntimeError(f"Jarvis never started speaking (heard: {self.heard.finals!r})")

    def mark(self) -> None:
        self.t0_ms = self.lap.ms
        self.over = True
        self._stops0 = len(self.lap.stops)
        self._ducks0 = len(self.lap.ducks)
        self._requests0 = len(self.llm.requests)
        self._turns0 = {t.turn_id for t in self.session.recorder.traces}
        self._finals0 = len(self.heard.finals)

    def say(self, who: str, text: str, *, db: float = HIS_DB, pace: float = 1.0) -> float:
        """Somebody says it now. Returns how long it takes (ms)."""
        x = self.voices.say(who, text, db=db, pace=pace)
        self.lap.put(self.lap.ms + 20, x)
        return x.size / IN * 1000

    async def finish(self, settle_ms: float) -> Told:
        await self.wait(settle_ms)
        told, lap = self.told, self.lap
        t0 = self.t0_ms or 0.0
        stops = lap.stops[self._stops0:]
        if stops:
            told.stopped_ms = round(stops[0] - t0)
            told.spoke_again = any(w > stops[0] for w in lap.wrote_ms)
        told.ducks = [(round(t - t0), on) for t, on in lap.ducks[self._ducks0:]]
        told.duck_calls = lap.duck_calls
        told.still_speaking = bool(self.session.bot_speaking)
        told.ducked_at_end = bool(told.ducks and told.ducks[-1][1]) and told.stopped_ms is None
        spoken = False
        for t in self.session.recorder.traces:
            if t.turn_id in self._turns0:
                continue
            if t.notes.get("dropped"):
                told.dropped += 1
            elif t.kind == "t0":
                told.routed.append(str(t.notes.get("intent")))
            elif t.kind == "t1" and t.notes.get("said_words"):
                spoken = True
        if spoken:
            for r in self.llm.requests[self._requests0:]:
                last = r["messages"][-1]["content"] if r.get("messages") else ""
                if r.get("max_tokens", 1) and last:
                    told.asked.append(str(last)[:160])
        self.finals = [text for _, text in self.heard.finals[self._finals0:]]
        if self._run is not None:
            self._run.cancel()
        try:
            await asyncio.wait_for(self.session.settled(), 3.0)
            await asyncio.wait_for(self.pipeline.stop(), 3.0)
            await self.tts.port.aclose()
        except Exception:  # noqa: BLE001, S110 - the case is over either way
            pass
        return told


@dataclass
class LiveCase:
    name: str
    group: str
    spec: RoomSpec
    want: str                    # as tools/ears.py: stop / stop only / carry on / answer
    line: str = ""               # what he says ("" = nobody talks)
    words: str = ""
    who: str = "him"
    db: float = HIS_DB
    pace: float = 1.0
    at_ms: float = 2500.0        # how long Jarvis has been talking when it starts
    room: str = ""               # a sound in the room instead of (or besides) the line: tv / music / fan / cough
    reply: str = LONG
    note: str = ""


LIVE: list[LiveCase] = [
    LiveCase("Jarvis stop", "talking over him, live", LAPTOP, "stop only", "Jarvis stop"),
    LiveCase("wait", "talking over him, live", LAPTOP, "stop only", "wait"),
    LiveCase("can you hear me", "talking over him, live", LAPTOP, "stop", "can you hear me", "hear"),
    LiveCase("sorry I mean", "talking over him, live", LAPTOP, "stop", "sorry I mean the statics one", "statics"),
    LiveCase("what time is it", "talking over him, live", LAPTOP, "stop", "what time is it", "time"),
    LiveCase("Jarvis stop, said quietly", "talking over him, live", LAPTOP, "stop only", "Jarvis stop", db=-32.0),
    LiveCase("a new question, another voice", "talking over him, live", LAPTOP, "stop",
             "when is the statics assignment due", "statics", who="her"),
    LiveCase("right as he starts", "talking over him, live", LAPTOP, "stop", "and also the physics lab", "physics",
             at_ms=300.0),
    LiveCase("loud speakers: Jarvis stop", "talking over him, live", LOUD, "stop only", "Jarvis stop"),
    LiveCase("loud speakers: can you hear me", "talking over him, live", LOUD, "stop", "can you hear me", "hear"),
    LiveCase("Bluetooth speaker: Jarvis stop", "talking over him, live", WONDERBOOM, "stop only", "Jarvis stop"),
    LiveCase("Bluetooth speaker: the Soundcore keeps", "talking over him, live", WONDERBOOM, "stop",
             "the Soundcore keeps cutting out", "soundcore cutting"),
    LiveCase("speakers turned down: Jarvis stop", "talking over him, live", QUIET, "stop only", "Jarvis stop"),
    LiveCase("speakers turned down: can you hear me", "talking over him, live", QUIET, "stop", "can you hear me", "hear"),
    LiveCase("headphones: Jarvis stop", "talking over him, live", HEADPHONES, "stop only", "Jarvis stop"),
    LiveCase("headphones: a new question", "talking over him, live", HEADPHONES, "stop",
             "when is the statics assignment due", "statics"),
    LiveCase("yes, on the end of his question", "talking over him, live", LAPTOP, "answer", "yes", "yes", reply=ASKS,
             at_ms=3300.0),
    LiveCase("nobody talks", "the room, live", LAPTOP, "carry on", note="his own echo, the whole answer"),
    LiveCase("nobody talks, loud speakers", "the room, live", LOUD, "carry on", note="his own echo"),
    LiveCase("nobody talks, Bluetooth speaker", "the room, live", WONDERBOOM, "carry on", note="his own echo"),
    LiveCase("mm-hmm", "the room, live", LAPTOP, "carry on", "mm hmm"),
    LiveCase("okay", "the room, live", LAPTOP, "carry on", "okay"),
    LiveCase("a cough", "the room, live", LAPTOP, "carry on", room="cough"),
    LiveCase("music playing", "the room, live", LAPTOP, "carry on", room="music"),
    LiveCase("the television on", "the room, live", LAPTOP, "carry on", room="tv",
             note="another voice in the room, not his"),
]


async def live_case(ears: Ears, voices: Voices, case: LiveCase) -> dict:
    live = Live(ears, voices, case.spec, reply=case.reply)
    await live.start()
    await live.wait(case.at_ms)
    live.mark()
    mark_ms = live.lap.ms
    length = 0.0
    if case.room == "cough":
        live.lap.put(live.lap.ms + 20, burst(350.0, -20.0))
        length = 350.0
    elif case.room:
        live.lap.put(live.lap.ms + 20, bed(case.room, 6.0, voices) * (2.0 if case.room != "tv" else 1.6))
        length = 6000.0
    if case.line:
        length = live.say(case.who, case.line, db=case.db, pace=case.pace)
    told = await live.finish(length + (3500.0 if case.want != "carry on" else 2500.0))
    rule = RuleCase(case.name, case.group, None, case.want, case.words, at_ms=case.at_ms)
    if case.want == "carry on" and not case.line and not case.room:
        rule.name = "his own echo"       # so a miss is filed as "heard himself"
    misses = grade(rule, told)
    return {"part": "the sound", "group": case.group, "name": case.name, "want": case.want, "ok": not misses,
            "misses": misses, "note": case.note or case.spec.note,
            "told": {"stopped_ms": told.stopped_ms, "ducks": told.ducks, "asked": told.asked, "routed": told.routed,
                     "dropped": told.dropped, "duck_calls": told.duck_calls, "heard": live.finals,
                     "quick": [(round(t - mark_ms), on) for t, on in live.lap.nears]}}


# ------------------------------------------------------------------------------------------- run
def _show(row: dict) -> None:
    print(f"  {'pass' if row['ok'] else 'MISS'}  {row['group']}: {row['name']}", flush=True)
    for m in row["misses"]:
        print(f"          {m}")
    print(f"          {row['told']}", flush=True)


async def _run(detail: bool, only: str) -> tuple[list[dict], list[str]]:
    want = only.lower()
    tried: list[str] = []

    def on(group: str, name: str) -> bool:
        return not want or want in name.lower() or want == group or want in group

    voices, ears = Voices(), Ears()
    rows: list[dict] = []

    async def take(coro: Any, group: str, name: str, seconds: float) -> None:
        t = time.perf_counter()
        await ears.fresh()
        try:
            row = await asyncio.wait_for(coro, seconds)
        except Exception as exc:  # noqa: BLE001 - a broken case is a finding too
            row = {"part": "the sound", "group": group, "name": name, "ok": False, "note": "", "told": {},
                   "misses": [f"[broke] {type(exc).__name__}: {str(exc)[:160]}"]}
        row["took_s"] = round(time.perf_counter() - t, 1)
        rows.append(row)
        if detail:
            _show(row)

    for spec in ECHO_ROOMS:
        if on("his own echo", spec.name):
            await take(echo_case(ears, voices, spec), "his own echo", spec.name, 180.0)
    for spec, level, how in OVER_ROOMS:
        for line in OVER_LINES:
            name = f"{spec.name}: \"{line}\"" + (f" ({how})" if how else "")
            if on("heard over him", name):
                await take(over_case(ears, voices, spec, line, level, how), "heard over him", name, 180.0)
    if not STAND_IN and (not want or want in "what would help"):
        tried = await what_helps(ears, voices, detail)
    if not STAND_IN and (not want or want in "plain hearing last word"):
        try:
            tried += await asyncio.wait_for(last_words(ears, voices), 600.0)
        except Exception as exc:  # noqa: BLE001
            tried.append(f"(the last-word check broke: {type(exc).__name__}: {str(exc)[:120]})")
    for name, who, pace, level, room in PLAIN:
        if on("plain hearing", name):
            await take(plain_case(ears, voices, name, who, pace, level, room), "plain hearing", name, 400.0)
    if any(on(c.group, c.name) for c in LIVE):   # once, ungraded: Jarvis's sentences rendered before timing matters
        try:
            await asyncio.wait_for(live_case(ears, voices, LiveCase("warm-up", "", LAPTOP, "carry on")), 120.0)
        except Exception as exc:  # noqa: BLE001
            print(f"  (warm-up failed: {type(exc).__name__}: {str(exc)[:200]})", flush=True)
    for case in LIVE:
        if on(case.group, case.name):
            await take(live_case(ears, voices, case), case.group, case.name, 90.0)
    return rows, tried


def numbers(rows: list[dict]) -> list[str]:
    out = []
    echo = [r for r in rows if r["group"] == "his own echo" and r["told"]]
    if echo:
        out.append("his own voice at the mic -> left after the canceller -> after the boost (dBFS), and what the detector made of it:")
        for r in echo:
            t = r["told"]
            out.append(f"  {r['name']}: {t['at_mic_db']:.0f} -> {t['left_db']:.0f} -> {t['after_boost_db']:.0f} "
                       f"({t['removed_db']:.0f} dB removed; first second {t['first_second_removed_db']:.0f}; boost x"
                       f"{t['boost']}); detector {t['detector_ms'] / 1000:.1f} s, longest {t['longest_ms'] / 1000:.1f} s"
                       f" (without the echo guard {t['without_guard_ms'] / 1000:.1f} s); turned himself down "
                       f"{t.get('downs', 0)} times, {t.get('down_ms', 0.0) / 1000:.1f} s")
    over = [r for r in rows if r["group"] == "heard over him" and r["told"]]
    if over:
        w, n = sum(r["told"]["wrong"] for r in over), sum(r["told"]["of"] for r in over)
        got = sum(r["told"]["detector_ms"] for r in over) / max(1, sum(r["told"]["line_ms"] for r in over))
        loose = sum(r["told"]["without_guard_ms"] for r in over) / max(1, sum(r["told"]["line_ms"] for r in over))
        out.append(f"said over him: {n - w} of {n} words came through right; the detector caught {got:.0%} of his "
                   f"talking ({loose:.0%} without the echo guard); {np.mean([r['told']['clipped_pct'] for r in over]):.1f}% "
                   f"of his voice arrived clipped")
        out.append("  by room: his own leftover (loud end) and De Wet's voice after the canceller (middle), dBFS; how soon "
                   "the quick turn-down came after he began")
        rooms: dict[str, list[dict]] = {}
        for r in over:
            rooms.setdefault(r["told"].get("room", "?"), []).append(r["told"])
        for room, ts in rooms.items():
            came = [t["quick_ms"] for t in ts if t.get("quick_ms") is not None]
            when = f"{min(came):.0f} to {max(came):.0f} ms, {len(came)} of {len(ts)} lines" if came else "never"
            out.append(f"    {room}: leftover {np.mean([t.get('left_p90', 0) for t in ts]):.0f}, his voice "
                       f"{min(t.get('his_p50', 0) for t in ts):.0f} to {max(t.get('his_p50', 0) for t in ts):.0f}; "
                       f"turned down: {when}; turned down before he spoke: "
                       f"{sum(t.get('false_down_ms', 0) for t in ts) / 1000:.1f} s")
    plain = [r for r in rows if r["group"] == "plain hearing" and r["told"]]
    if plain:
        w, n = sum(r["told"]["wrong"] for r in plain), sum(r["told"]["of"] for r in plain)
        out.append(f"plain hearing: {n - w} of {n} words right")
    live = [r["told"]["stopped_ms"] for r in rows if "live" in r["group"] and r.get("want", "").startswith("stop")
            and r["told"].get("stopped_ms") is not None]
    if live:
        out.append(f"live, when he did stop: {min(live) / 1000:.1f} to {max(live) / 1000:.1f} s after De Wet began "
                   f"(late is over {LATE_MS / 1000:.0f} s)")
    return out


def run(detail: bool = False, only: str = "") -> list[dict]:
    rows, tried = asyncio.run(_run(detail, only))
    return [{"part": "the sound", "rows": rows, "numbers": numbers(rows) + tried}]


# ------------------------------------------------------------------------------------------- traces (for tuning)
def trace() -> None:
    """Numbers only, for tuning the quick turn-down away from GitHub: the canceller's output level, 20 ms at a
    time, with the quick turn-down off. One line per run: name | when De Wet talks (frames) | levels in dBFS."""
    voices = Voices()
    jarvis = (voices.say("jarvis", SPEECH, rate=OUT, db=JARVIS_DB) * 32767).astype(np.int16)

    def show(name: str, lap: Laptop, seconds: float, lo: int, hi: int) -> None:
        levels = lap.levels(0.0, seconds)
        print(f"TRACE {name} | {lo} {hi} | " + " ".join(str(int(round(x))) for x in levels) + " | "
              + " ".join(str(int(round(x))) for x in lap.played[: levels.size]) + " | "
              + " ".join(str(int(round(x))) for x in lap.levels(0.0, seconds, lap.mic)), flush=True)

    for spec in ECHO_ROOMS:
        seconds = min(12.0, jarvis.size / OUT - 0.2)
        lap = Laptop(spec, seconds=seconds + 1.0, quick=False)
        play_through(lap, jarvis, seconds)
        show(f"echo: {spec.name}", lap, seconds, 0, 0)
    for spec, level, how in OVER_ROOMS:
        for line in OVER_LINES:
            said_ = voices.say("him", line, db=level)
            at_s, seconds = 4.0, 9.0
            lap = Laptop(spec, seconds=seconds + 1.0, quick=False)
            lap.put(at_s * 1000, said_)
            play_through(lap, jarvis, seconds)
            show(f"over: {spec.name} {how}: {line}", lap, seconds, int(at_s * 50), int((at_s + said_.size / IN) * 50))


if __name__ == "__main__":
    trace()
