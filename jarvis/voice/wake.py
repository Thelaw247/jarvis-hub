""""Hey Jarvis", heard on the laptop itself (v0.13.0): openWakeWord's pretrained hey_jarvis model, ONNX on CPU.

v0.13.4: the three openWakeWord models run here directly on onnxruntime (the same steps as openWakeWord 0.6.0's
streaming path: melspectrogram -> speech embedding -> hey_jarvis), so the openwakeword package and the
scikit-learn/scipy it pulls in aren't needed (scikit-learn failed to import on Laptop A). Scores match
openWakeWord's (tests/voice/test_wake_ptt.py compares them when it's installed).

The models (hey_jarvis ~1.3 MB, plus the shared melspectrogram and embedding models) live in
<Jarvis>/voice/wakeword; setup downloads them once from openWakeWord's GitHub release. About 2 ms of CPU per 80 ms
of audio. "Hey Jane", "Alexa" and "hey Mycroft" scored at most 0.02 against the 0.5 threshold in the sandbox;
Wake word test.bat shows the live score so the threshold can be set to his voice.

v0.44.0, "train him to hear me only": after Teach Jarvis your wake word.bat (jarvis/voice/wake_train.py) there is a
second check, made from his own recordings. When the model above says "hey Jarvis", the last second and a half of
sound is turned into a voice print by a speaker-recognition model (3D-Speaker CAM++, 30 MB, from sherpa-onnx's GitHub
release, run by the sherpa-onnx already installed for hearing; about 16 ms) and compared with the prints of his own
takes in <Jarvis>/voice/wakeword/mine.npz. Not close enough to his voice: no wake. Without that file nothing changes.

Why a speaker model and not openWakeWord's own "custom verifier" (a small classifier on the wake model's features):
tried first, in the sandbox, on one synthetic voice as the owner against 60 other synthetic voices saying "hey
Jarvis". The verifier let all 60 through (it learns the phrase, not the voice). Through the real listener path,
with two different synthetic owners, the voice print let the owner through 59 times in 60 and other voices 5 times
in 100. Real voices through a real room will differ; the listener's log records every call it turns down.

    python -m jarvis.voice.wake --download      # fetch the models (setup does this)
    python -m jarvis.voice.wake --test          # say "hey Jarvis" and watch the score
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any

from jarvis.voice import mic_profile

MODEL = "hey_jarvis"
FILES = ("hey_jarvis_v0.1.onnx", "melspectrogram.onnx", "embedding_model.onnx")
RELEASE = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/"
CHUNK = 1280                 # 80 ms at 16 kHz: what the model takes
THRESHOLD = 0.5
COOLDOWN_S = 1.5             # one "hey Jarvis" wakes once
PREROLL_S = 0.2              # sent ahead of the first frame after the wake word, so no syllable is clipped
MINE = "mine.npz"            # his own voice prints, from Teach Jarvis your wake word.bat (v0.44.0)
SPEAKER = "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
SPEAKER_RELEASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
WINDOW_S = 1.5               # how much sound a voice print is made from: "hey Jarvis" and a little before it
NEAREST = 5                  # a voice is judged against the five of his takes it is most like


def folder(base: Path | None = None) -> Path:
    return (base or mic_profile.root()) / "voice" / "wakeword"


def available(base: Path | None = None) -> bool:
    try:
        import onnxruntime  # noqa: F401, PLC0415
    except ImportError:
        return False
    return all((folder(base) / f).exists() for f in FILES)


def download(base: Path | None = None) -> Path:
    target = folder(base)
    target.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        dest = target / name
        if dest.exists() and dest.stat().st_size > 0:
            continue
        part = dest.with_suffix(".part")
        with urllib.request.urlopen(RELEASE + name, timeout=60) as r, open(part, "wb") as f:  # noqa: S310 - fixed URL
            f.write(r.read())
        part.replace(dest)
    return target


class HeyJarvisModel:
    """openWakeWord 0.6.0's streaming pipeline for one model, fed exactly one 80 ms chunk at a time."""

    def __init__(self, d: Path) -> None:
        import numpy as np  # noqa: PLC0415
        import onnxruntime as ort  # noqa: PLC0415

        self._np = np
        opts = ort.SessionOptions()
        opts.inter_op_num_threads = opts.intra_op_num_threads = 1
        cpu = ["CPUExecutionProvider"]
        self._mel = ort.InferenceSession(str(d / FILES[1]), sess_options=opts, providers=cpu)
        self._emb = ort.InferenceSession(str(d / FILES[2]), sess_options=opts, providers=cpu)
        self._ww = ort.InferenceSession(str(d / FILES[0]), sess_options=opts, providers=cpu)
        self._ww_input = self._ww.get_inputs()[0].name
        self._n_features = int(self._ww.get_inputs()[0].shape[1])   # 16 embeddings
        self.reset()

    def _melspec(self, pcm):
        np = self._np
        out = self._mel.run(None, {"input": pcm.astype(np.float32)[None, :]})[0]
        return np.squeeze(out) / 10 + 2

    def _embed(self, window):
        np = self._np
        return self._emb.run(None, {"input_1": window.astype(np.float32)[None, :, :, None]})[0].squeeze()

    def reset(self) -> None:
        np = self._np
        # v0.63.1: only the last chunk and its 30 ms of context are ever read. It held 10 s (160,000 numbers) and was
        # copied into a fresh list 12 times a second; on 20 Dec, with the laptop out of memory, that copy is where the
        # background listener died (MemoryError) and nothing heard "hey Jarvis" for the rest of the evening.
        self._raw: deque[int] = deque(maxlen=CHUNK + 160 * 3)
        self._mels = np.ones((76, 32))
        noise = np.random.randint(-1000, 1000, 16000 * 4).astype(np.int16)   # openWakeWord's warm-up history
        mel = self._melspec(noise)
        self._features = np.vstack([self._embed(mel[i:i + 76]) for i in range(0, mel.shape[0] - 76 + 1, 8)])
        self._scores = 0

    def predict(self, chunk) -> dict[str, float]:
        np = self._np
        self._raw.extend(chunk.tolist())
        self._mels = np.vstack((self._mels, self._melspec(np.array(list(self._raw)[-CHUNK - 160 * 3:], dtype=np.int16))))
        self._mels = self._mels[-970:]
        self._features = np.vstack((self._features, self._embed(self._mels[-76:])))[-120:]
        feats = self._features[-self._n_features:][None].astype(np.float32)
        score = float(self._ww.run(None, {self._ww_input: feats})[0][0][0])
        self._scores += 1
        return {MODEL: score if self._scores > 5 else 0.0}   # openWakeWord zeroes its first 5


def speaker_path(base: Path | None = None) -> Path:
    return folder(base) / SPEAKER


def download_speaker(base: Path | None = None) -> Path:
    """The speaker-recognition model, once (30 MB), from sherpa-onnx's own GitHub release."""
    dest = speaker_path(base)
    if dest.exists() and dest.stat().st_size > 1_000_000:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    with urllib.request.urlopen(SPEAKER_RELEASE + SPEAKER, timeout=120) as r, open(part, "wb") as f:  # noqa: S310 - fixed URL
        while block := r.read(1 << 20):
            f.write(block)
    part.replace(dest)
    return dest


class Voice:
    """A stretch of sound in, a voice print out: 512 numbers that depend on who is speaking far more than on what is
    said. The print is scaled to length 1, so two prints are compared by multiplying them."""

    def __init__(self, model: Path) -> None:
        import numpy as np  # noqa: PLC0415
        import sherpa_onnx  # noqa: PLC0415 - already installed for hearing (Nemotron)

        self._np = np
        self._ex = sherpa_onnx.SpeakerEmbeddingExtractor(
            sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(model), num_threads=1))

    def print_of(self, pcm: bytes) -> Any:
        np = self._np
        stream = self._ex.create_stream()
        stream.accept_waveform(16000, np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0)
        stream.input_finished()
        v = np.asarray(self._ex.compute(stream), dtype=np.float32)
        return v / (float(np.linalg.norm(v)) or 1.0)


class Mine:
    """Was that him? The voice prints of his own "hey Jarvis" takes, and how close a new one has to come. Numbers
    only: no sound is kept in it, and it never leaves <Jarvis>/voice/wakeword."""

    def __init__(self, prints: Any, level: float = 0.6, facts: dict | None = None) -> None:
        import numpy as np  # noqa: PLC0415

        self._np = np
        self.prints = np.asarray(prints, dtype=np.float32).reshape(len(prints), -1)
        self.level, self.facts = float(level), dict(facts or {})

    def chance(self, voice_print: Any, prints: Any = None) -> float:
        """How much this voice is like his: the average closeness to the five of his takes it is nearest to
        (about 0.3 for a stranger, 0.7 and up for him in the sandbox trial)."""
        np = self._np
        mine = self.prints if prints is None else prints
        if not len(mine):
            return 0.0
        near = np.sort(mine @ np.asarray(voice_print, dtype=np.float32).reshape(-1))[-NEAREST:]
        return float(near.mean())

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part.npz")
        self._np.savez(part, prints=self.prints, level=self._np.array(self.level), facts=self._np.array(json.dumps(self.facts)))
        part.replace(path)
        return path

    @classmethod
    def load(cls, path: Path) -> Mine | None:
        """The saved prints, or None when there are none or the file can't be read (then the wake word works as before)."""
        try:
            import numpy as np  # noqa: PLC0415

            with np.load(path, allow_pickle=False) as f:
                return cls(f["prints"], float(f["level"]), json.loads(str(f["facts"])))
        except Exception:  # noqa: BLE001 - missing, half-written or from another version: carry on without it
            return None


def mine_path(base: Path | None = None) -> Path:
    return folder(base) / MINE


def threshold() -> float:
    with contextlib.suppress(ValueError):
        v = float(os.environ.get("JARVIS_WAKE_THRESHOLD", ""))
        if 0.1 <= v <= 0.95:
            return v
    return THRESHOLD


class WakeWord:
    def __init__(self, base: Path | None = None, *, level: float | None = None, model=None, clock=time.monotonic,
                 voice: Any = None):
        import numpy as np  # noqa: PLC0415

        self._np = np
        self.level = level if level is not None else threshold()
        self.clock = clock
        self._model = model if model is not None else HeyJarvisModel(folder(base))
        self._buf = bytearray()
        self._last = -1e9
        self.score = 0.0
        self.recent: deque[bytes] = deque(maxlen=int(PREROLL_S * 1000 / 20))   # 20 ms frames
        # v0.44.0: his own check. JARVIS_WAKE_MINE=off runs without it (to compare, or if it ever shuts him out).
        self._mine_file = mine_path(base) if os.environ.get("JARVIS_WAKE_MINE", "").lower() != "off" else None
        self._mine_seen: float | None = None
        self.mine: Mine | None = None
        self._base = base
        self._voice, self._voice_tried = voice, voice is not None      # the speaker model: loaded at the first call
        self._tail: deque[bytes] = deque(maxlen=int(WINDOW_S * 1000 / 20))   # the sound a voice print is made from
        self.him = 1.0                 # how much the last "hey Jarvis" sounded like him (1.0 when there is no check)
        self.refused: tuple[float, float] | None = None   # (score, him) of a "hey Jarvis" that was not his voice
        self.refresh()

    def refresh(self) -> None:
        """Pick up a check that was just made (or remade) without restarting: called whenever listening resumes."""
        if self._mine_file is None:
            return
        try:
            seen = self._mine_file.stat().st_mtime
        except OSError:
            self.mine, self._mine_seen = None, None
            return
        if seen != self._mine_seen:
            self.mine, self._mine_seen = Mine.load(self._mine_file), seen

    def _his_voice(self) -> float:
        """How much the sound just heard is like him, or 1.0 when that can't be judged (no prints, no speaker model,
        under half a second of sound): the check only ever turns a wake down on evidence."""
        if self.mine is None or len(self._tail) < 25:
            return 1.0
        if not self._voice_tried:
            self._voice_tried = True
            with contextlib.suppress(Exception):       # no sherpa-onnx or no model file: the wake word as before
                self._voice = Voice(speaker_path(self._base))
        if self._voice is None:
            return 1.0
        try:
            return self.mine.chance(self._voice.print_of(b"".join(self._tail)))
        except Exception:  # noqa: BLE001 - never let the check itself cost him a wake
            return 1.0

    def feed(self, pcm: bytes) -> bool:
        """One 20 ms frame of 16 kHz mono PCM. True once when "hey Jarvis" was just said (and, once he has taught
        it his voice, said by him)."""
        self.recent.append(pcm)
        self._tail.append(pcm)
        self._buf += pcm
        heard = False
        while len(self._buf) >= CHUNK * 2:
            chunk = self._np.frombuffer(bytes(self._buf[:CHUNK * 2]), dtype=self._np.int16)
            del self._buf[:CHUNK * 2]
            scores = self._model.predict(chunk)
            self.score = float(max(scores.values())) if scores else 0.0
            now = self.clock()
            if self.score >= self.level and now - self._last >= COOLDOWN_S:
                self.him = self._his_voice()
                if self.mine is not None and self.him < self.mine.level:
                    # the words were there, the voice was not his. No cool-down: the next 80 ms of the same
                    # "hey Jarvis" gets its own look, so one doubtful instant never costs him the whole call
                    self.refused = (self.score, self.him)
                    continue
                self._last = now
                self.refused = None
                heard = True
        if heard:
            with contextlib.suppress(Exception):
                self._model.reset()   # a fresh start for the next one
        return heard

    def preroll(self) -> list[bytes]:
        out = list(self.recent)
        self.recent.clear()
        return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jarvis.voice.wake")
    parser.add_argument("--download", action="store_true", help="fetch the wake-word models")
    parser.add_argument("--test", action="store_true", help="say 'hey Jarvis' and watch the score")
    parser.add_argument("--mic", type=int, help="microphone number")
    args = parser.parse_args(argv)
    if args.download:
        print(f"Wake-word models in {download()}")
        return 0
    if not available():
        print("The wake word isn't set up yet: run the setup again (it downloads the model).")
        return 1
    import sounddevice as sd  # noqa: PLC0415

    wake = WakeWord()
    print(f"Say \"hey Jarvis\" a few times, and some other things too. It fires at {wake.level:.2f}. Ctrl+C to stop.")
    peak, shown = 0.0, time.monotonic()
    with sd.RawInputStream(samplerate=16000, channels=1, dtype="int16", blocksize=320, device=args.mic) as stream:
        while True:
            data, _ = stream.read(320)
            if wake.feed(bytes(data)):
                mine = f", your voice {wake.him:.2f}" if wake.mine is not None else ""
                print(f"  HEARD  (score {wake.score:.2f}{mine})", flush=True)
            elif wake.refused is not None:
                print(f"  not your voice  (score {wake.refused[0]:.2f}, your voice {wake.refused[1]:.2f})", flush=True)
                wake.refused = None
            peak = max(peak, wake.score)
            if time.monotonic() - shown >= 1.0:
                bar = "#" * int(peak * 40)
                print(f"  {peak:4.2f} {bar}", flush=True)
                peak, shown = 0.0, time.monotonic()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
