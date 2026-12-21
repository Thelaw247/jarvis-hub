"""Teach Jarvis your wake word (v0.44.0). His request of 12 Dec: "train it to hear my exact speech patterns to turn him
on ... at least 50 in short bursts, at different volumes, and we will train him to hear me only". Twice that week a
video had woken Jarvis (scores 0.62 and 0.67 against the 0.5 threshold) and Jarvis had answered the video.

What it does, in about four minutes:

1. He says "hey Jarvis" 50 times in five short rounds (normal, quiet, loud, further away, offhand), then "Jarvis" on
   its own ten times. Each take is 2.2 s and is heard exactly as the background listener hears it: the same mic
   boost, then the same wake model, 80 ms at a time.
2. Thirty seconds of whatever else the room has: a video, a show, music. Other voices, through his own speakers.
3. Every take the wake word caught becomes voice prints (jarvis.voice.wake.Voice: a speaker-recognition model), from
   the same second and a half of sound the listener will have in hand when the wake word fires. They are tested
   blind: each take is judged against the prints of all the others, never its own. The level a voice has to reach
   is set just under his own weakest takes; the video is only measured against it, so he sees what it would do.
4. Saved to <Jarvis>/voice/wakeword/mine.npz. The listener picks it up the next time it listens.

It is only switched on if the blind test lets him through at least nine times in ten; otherwise the recordings are
kept and the wake word stays as it was. What it cannot do: it does not add new wake phrases (the model underneath
listens for "hey Jarvis"; the "Jarvis" round shows how often that is caught on its own), and it is a filter that
knows his voice, not a lock.

Everything stays on this laptop: recordings in <Jarvis>/voice/wake-training/<date>, never in git, and the log gets
counts only. Running it again adds to what is there and makes the prints from all of it.

    python -m jarvis.voice.wake_train            # the whole session (Teach Jarvis your wake word.bat)
    python -m jarvis.voice.wake_train --again    # make the prints again from the recordings already made
    python -m jarvis.voice.wake_train --off      # set the check aside (the wake word works as before); --on brings it back
"""
from __future__ import annotations

import argparse
import contextlib
import json
import sys
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis.voice import mic_profile, presence, wake

RATE, FRAME = 16000, 320          # 20 ms frames, as the listener's microphone gives them
TAKE_S, GAP_S = 2.2, 0.6
ROUNDS: tuple[tuple[str, int, str], ...] = (
    ("normal", 12, "Your normal voice, sitting where you usually sit."),
    ("quiet", 10, "Quietly, the way you would late at night."),
    ("loud", 8, "Louder, as if he were across the room."),
    ("far", 10, "Lean right back, or stand a few steps away from the laptop."),
    ("casual", 10, "Fast and offhand, the way it comes out mid-thought."),
)
NAME_ROUND = ("name", 10, 'Now only "Jarvis", without the "hey".')
ROOM = ("room", 30.0, "Last part: play a video, a show or a podcast out loud for 30 seconds and stay quiet yourself.")
HIT = wake.THRESHOLD              # the wake model said "hey Jarvis" from here up
STEP = wake.CHUNK * 2             # bytes of sound per look of the wake model (80 ms)
WINDOW = int(wake.WINDOW_S * RATE) * 2
MIN_TAKES, MIN_CAUGHT = 25, 0.9   # fewer usable takes, or fewer let through in the blind test: the check stays off
LOWEST, HIGHEST = 0.5, 0.72       # the level is kept inside this range whatever the recordings say


class Ear:
    """The background listener's ears: the mic boost, then the wake model, fed 20 ms at a time."""

    def __init__(self, model: Any, boost: Callable[[bytes], bytes]) -> None:
        import numpy as np  # noqa: PLC0415

        self._np, self.model, self.boost = np, model, boost
        self._buf = bytearray()

    def feed(self, pcm: bytes) -> tuple[bytes, list[float]]:
        """One frame in: the sound as the model got it, and the model's score for each 80 ms it completed."""
        np = self._np
        heard = self.boost(pcm)
        self._buf += heard
        scores = []
        while len(self._buf) >= STEP:
            chunk = np.frombuffer(bytes(self._buf[:STEP]), dtype=np.int16)
            del self._buf[:STEP]
            got = self.model.predict(chunk)
            scores.append(float(max(got.values())) if got else 0.0)
        return heard, scores

    def fresh(self) -> None:
        """As the listener does after every wake: the model starts again."""
        with contextlib.suppress(Exception):
            self.model.reset()
        self._buf.clear()


@dataclass
class Take:
    kind: str                      # the round ("normal", "quiet", ..., "name") or "room"
    sound: bytes                   # as the wake model got it (after the boost)
    scores: list[float]            # the wake model's score for each 80 ms of it

    @property
    def peak(self) -> float:
        return max(self.scores, default=0.0)

    @property
    def his(self) -> bool:
        return self.kind != "room"

    def windows(self) -> list[bytes]:
        """The sound the listener would have in hand at the moments the wake word could fire in this take: the
        second and a half up to the first yes, the surest yes and the last yes."""
        yes = [i for i, s in enumerate(self.scores) if s >= HIT]
        if not yes:
            return []
        ends = sorted({yes[0], max(yes, key=lambda i: self.scores[i]), yes[-1]})
        return [self.sound[max(0, (i + 1) * STEP - WINDOW):(i + 1) * STEP] for i in ends]

    def pieces(self, every_s: float = 0.5) -> list[bytes]:
        """For other sound: a window every half second, wherever something is actually sounding."""
        import numpy as np  # noqa: PLC0415

        out, hop = [], int(every_s * RATE) * 2
        for end in range(WINDOW, len(self.sound) + 1, hop):
            piece = self.sound[end - WINDOW:end]
            x = np.frombuffer(piece, dtype=np.int16).astype(np.float32)
            if float(np.sqrt(np.mean(x * x))) >= 150.0:        # about -47 dBFS: quieter than that is an empty room
                out.append(piece)
        return out


@dataclass
class Session:
    takes: list[Take] = field(default_factory=list)


class MicSource:
    def __init__(self, device: int | None = None) -> None:
        import sounddevice as sd  # noqa: PLC0415

        self._stream = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME, device=device)
        self._stream.start()

    def read(self) -> bytes:
        data, _overflowed = self._stream.read(FRAME)
        return bytes(data)

    def flush(self) -> None:
        """Throw away what piled up while he was reading the screen."""
        with contextlib.suppress(Exception):
            waiting = self._stream.read_available
            if waiting:
                self._stream.read(waiting)

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._stream.stop()
            self._stream.close()


def listen(source: Any, ear: Ear, seconds: float, kind: str) -> Take:
    sound, scores = bytearray(), []
    for _ in range(max(1, round(seconds * RATE / FRAME))):
        heard, new = ear.feed(source.read())
        sound += heard
        scores += new
    return Take(kind, bytes(sound), scores)


def run_session(source: Any, ear: Ear, *, say: Callable[..., None] = print, ask: Callable[[str], str] = input,
                rounds: tuple = ROUNDS, name_round: tuple | None = NAME_ROUND, room: tuple | None = ROOM,
                take_s: float = TAKE_S, gap_s: float = GAP_S) -> Session:
    out = Session()
    plan = list(rounds) + ([name_round] if name_round else [])
    for number, (kind, count, how) in enumerate(plan, 1):
        phrase = '"Jarvis"' if kind == "name" else '"hey Jarvis"'
        say(f"\nRound {number} of {len(plan)}: {how}")
        ask(f"  You will say {phrase} {count} times, once each time the line says NOW. Press Enter to begin. ")
        source.flush()
        ear.fresh()
        listen(source, ear, 0.8, "settle")                      # the boost and the model settle on the room first
        for i in range(1, count + 1):
            say(f"  {i:>2}/{count}  NOW  ", end="", flush=True)
            take = listen(source, ear, take_s, kind)
            out.takes.append(take)
            say("heard" if take.peak >= HIT else ("faint" if take.peak >= 0.15 else "missed"), f"({take.peak:.2f})")
            ear.fresh()
            listen(source, ear, gap_s, "gap")
    if room:
        kind, seconds, how = room
        say(f"\n{how}")
        ask("  Start it playing, then press Enter. ")
        source.flush()
        ear.fresh()
        for part in range(max(1, round(seconds / 5.0))):         # in 5 s pieces, so a wake inside it starts afresh
            out.takes.append(listen(source, ear, min(5.0, seconds), kind))
            ear.fresh()
            say(f"  {min(seconds, (part + 1) * 5.0):.0f} s", end=" ", flush=True)
        say(" done. You can stop it now.")
    return out


# ---- keeping and loading ------------------------------------------------------------------------------------------
def training_folder(base: Path | None = None) -> Path:
    return (base or mic_profile.root()) / "voice" / "wake-training"


def keep(session: Session, base: Path | None = None, stamp: str | None = None) -> Path:
    """Each take as sound, and takes.json with its round and the wake model's scores (numbers), so the prints can
    be made again later, or made a better way, without him recording again."""
    target = training_folder(base) / (stamp or time.strftime("%Y%m%d-%H%M%S"))
    target.mkdir(parents=True, exist_ok=True)
    listing = []
    for n, take in enumerate(session.takes, 1):
        name = f"{n:03d}-{take.kind}.wav"
        with wave.open(str(target / name), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(take.sound)
        listing.append({"file": name, "kind": take.kind, "scores": [round(s, 3) for s in take.scores]})
    (target / "takes.json").write_text(json.dumps(listing), encoding="utf-8")
    return target


def everything(base: Path | None = None) -> list[Take]:
    """Every take from every session kept so far."""
    out: list[Take] = []
    for listing in sorted(training_folder(base).glob("*/takes.json")):
        with contextlib.suppress(Exception):
            for item in json.loads(listing.read_text(encoding="utf-8")):
                with wave.open(str(listing.parent / item["file"]), "rb") as w:
                    out.append(Take(str(item["kind"]), w.readframes(w.getnframes()), [float(s) for s in item["scores"]]))
    return out


# ---- making his prints --------------------------------------------------------------------------------------------
def train(takes: list[Take], voice: Any) -> tuple[wake.Mine | None, dict[str, Any]]:
    """His voice prints, the level a voice must reach, and an honest test of both."""
    import numpy as np  # noqa: PLC0415

    said = [t for t in takes if t.his and t.kind != "name"]
    named = [t for t in takes if t.kind == "name"]
    rounds = list(dict.fromkeys(t.kind for t in said + named))
    report: dict[str, Any] = {
        "takes": len(said), "usable": sum(t.peak >= HIT for t in said),
        "name_takes": len(named), "name_heard": sum(t.peak >= HIT for t in named),
        "by_round": {k: [sum(t.peak >= HIT for t in said + named if t.kind == k),
                         sum(1 for t in said + named if t.kind == k)] for k in rounds},
    }
    his = [np.array([voice.print_of(w) for w in t.windows()], dtype=np.float32) for t in said + named if t.peak >= HIT]
    if len(his) < MIN_TAKES:
        return None, report | {"why": f"the wake word caught only {len(his)} of your takes, and it needs {MIN_TAKES}"}
    whole = wake.Mine(np.concatenate(his))
    # the blind test: each take against the prints of every other take, never its own
    blind = np.array([max(whole.chance(p, np.concatenate(his[:i] + his[i + 1:])) for p in mine)
                      for i, mine in enumerate(his)])
    # just under his weakest takes (all but the odd fluffed one): being shut out is worse than a stray wake.
    # The video is not used to push the level up: in the sandbox trial that cost a second synthetic owner 3 wakes in 30,
    # and a margin of 0.03 under the 2% mark still cost him 2. At 0.06: 29 and 30 of 30, other voices 1 and 4 of 50.
    level = float(min(HIGHEST, max(LOWEST, np.quantile(blind, 0.02) - 0.06)))
    room = [t for t in takes if t.kind == "room"]
    other = np.array([whole.chance(voice.print_of(p)) for t in room for p in t.pieces()])
    caught = float((blind >= level).mean())
    report |= {"level": round(level, 2), "caught": round(caught, 3), "caught_n": int((blind >= level).sum()),
               "tested": len(his), "weakest": round(float(blind.min()), 2), "typical": round(float(np.median(blind)), 2),
               "room_pieces": len(other), "room_through": int((other >= level).sum()) if len(other) else 0,
               "room_typical": round(float(np.median(other)), 2) if len(other) else None,
               "room_wakes": sum(sum(1 for a, b in zip([0.0, *t.scores], t.scores, strict=False) if a < HIT <= b) for t in room)}
    if caught < MIN_CAUGHT:
        return None, report | {"why": "it would shut you out too often"}
    whole.level = level
    whole.facts = {"made": time.strftime("%Y-%m-%d %H:%M"),
                   **{k: report[k] for k in ("takes", "usable", "caught", "level", "room_pieces", "room_through")}}
    return whole, report


# ---- the program ----------------------------------------------------------------------------------------------------
def set_aside(base: Path | None, on: bool) -> str:
    path, aside = wake.mine_path(base), wake.mine_path(base).with_suffix(".npz.off")
    src, dst = (aside, path) if on else (path, aside)
    if not src.exists():
        return "Your wake-word check is already on." if on and path.exists() else (
            "There is no wake-word check to bring back." if on else "There is no wake-word check to set aside.")
    src.replace(dst)
    return ("Your wake-word check is back on." if on else
            'Set aside. "Hey Jarvis" works as it did before, for any voice. Run this with --on to bring it back.')


def tell(report: dict[str, Any], mine: wake.Mine | None, say: Callable[..., None] = print) -> None:
    say("")
    if report.get("takes"):
        say(f'  The wake word itself caught {report["usable"]} of your {report["takes"]} "hey Jarvis" takes.')
        for kind, (hit, total) in report.get("by_round", {}).items():
            say(f"    {kind:<7} {hit} of {total}")
    if report.get("name_takes"):
        say(f'  "Jarvis" on its own: {report["name_heard"]} of {report["name_takes"]} (it is built for "hey Jarvis").')
    if "caught" in report:
        say(f'  Blind test of your voice: let through {report["caught_n"]} times out of {report["tested"]}'
            f' (your takes score {report["weakest"]} to about {report["typical"]}; the level is {report["level"]}).')
        if report["room_pieces"]:
            say(f'  The video: let through {report["room_through"]} of {report["room_pieces"]} moments'
                f' (it scores about {report["room_typical"]}), and it set off the wake word {report["room_wakes"]} times.')
        else:
            say("  Nothing was playing in the last part, so the level is set from your own voice alone.")
    if mine is None:
        say(f'\n  Not switched on: {report.get("why", "not enough to go on")}. Your recordings are kept; run this again')
        say("  (closer to the laptop, a little clearer) and it will use both sessions.")
    else:
        say('\n  Switched on. From now on "hey Jarvis" has to be in your voice. If it ever shuts you out, run this file')
        say("  again to add takes, or run it with --off to go back to how it was.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jarvis.voice.wake_train", description="Teach Jarvis your wake word")
    parser.add_argument("--mic", type=int, help="microphone number")
    parser.add_argument("--again", action="store_true", help="make the prints again from the recordings already made")
    parser.add_argument("--off", action="store_true", help="set the check aside")
    parser.add_argument("--on", action="store_true", help="bring the check back")
    parser.add_argument("--quick", action="store_true", help="a short session (3 takes a round), to try it out")
    args = parser.parse_args(argv)
    if args.off or args.on:
        print(set_aside(None, on=args.on))
        return 0
    if not wake.available():
        print("The wake word isn't set up on this laptop yet. Run Run Jarvis on this laptop.bat first.")
        return 1
    try:
        if not wake.speaker_path().exists():
            print("Fetching the voice model (30 MB, this once)...", flush=True)
        voice = wake.Voice(wake.download_speaker())
    except ImportError:
        print("This needs Jarvis's hearing set up on this laptop. Run Run Jarvis on this laptop.bat first.")
        return 1
    except Exception as exc:  # noqa: BLE001 - no internet, the download was cut short, or an old hearing package
        print(f"Couldn't set up the voice model ({type(exc).__name__}). Check the internet and run this again;")
        print("if it says the same, run Run Jarvis on this laptop.bat once and then this.")
        return 1
    if not args.again:
        mark = presence.hold(presence.HUB)      # while this runs the background listener rests, as if the hub were open
        if mark is None:
            print("Jarvis is open. Close the Jarvis window first, then run this again.")
            return 1
        try:
            from jarvis.voice.audio_io import MicBoost  # noqa: PLC0415

            print("Teach Jarvis your wake word: about four minutes. Sit where you normally sit and say it the way you")
            print("really would. Each time the line says NOW, say it once. The recordings stay on this laptop.")
            source = MicSource(args.mic)
            try:
                ear = Ear(wake.HeyJarvisModel(wake.folder()), MicBoost())
                short = args.quick
                session = run_session(
                    source, ear, rounds=tuple((k, 3, how) for k, _n, how in ROUNDS) if short else ROUNDS,
                    name_round=(NAME_ROUND[0], 3, NAME_ROUND[2]) if short else NAME_ROUND,
                    room=(ROOM[0], 10.0, ROOM[2]) if short else ROOM)
            finally:
                source.close()
            print(f"\n  Kept in {keep(session)}")
        finally:
            mark.close()
    mine, report = train(everything(), voice)
    if mine is not None:
        mine.save(wake.mine_path())
    tell(report, mine)
    with contextlib.suppress(Exception):
        from jarvis.voice.listener import note  # noqa: PLC0415

        note("taught", takes=report.get("takes", 0), usable=report.get("usable", 0), caught=report.get("caught", "-"),
             level=report.get("level", "-"), room=f'{report.get("room_through", "-")}/{report.get("room_pieces", "-")}',
             on="yes" if mine else "no")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
