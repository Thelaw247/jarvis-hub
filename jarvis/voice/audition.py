"""Voice audition: hear the same Jarvis lines on today's voice model and on the expressive one, and pick by ear.

    python -m jarvis.voice.audition          (or double-click "Voice audition.bat")

Four takes of each line, with the voice ID and key Jarvis already uses (Controls > Keys):

    A  today's voice            Flash v2.5, the settings Jarvis speaks with now
    B  today's voice, freer     Flash v2.5 with lower stability (more movement, less even)
    C  v4 Turbo, same words     the expressive model reading the plain line
    D  v4 Turbo, directed       the same line with performance directions in [brackets]

Nothing in Jarvis changes. It costs about 1,500 characters of ElevenLabs credit per run. The key is leased from
Credential Manager for each connection and is never printed, saved or put in the report. The clips (Jarvis's own
lines, never De Wet's voice) are kept as .wav files in <Jarvis folder>/audition so he can replay them; the report
(reports/voice-audition.txt in the JarvisHub folder) holds timings and errors only.

Why two sockets: Flash is served on the Text to Speech WebSocket, v4 Turbo only on the Text to Dialogue WebSocket
(ElevenLabs changelog, 28 Sep 2026). This script is also the first real test of that second protocol, before Jarvis
gets an adapter for it (docs: /docs/eleven-api/guides/how-to/websockets/realtime-tdd, read 28 Nov 2026).
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import time
import wave
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

RATE = 24000
FORMAT = f"pcm_{RATE}"
API = "wss://api.elevenlabs.io"
FLASH, TURBO = "eleven_flash_v2_5", "eleven_v4_turbo"
NOW = {"stability": 0.4, "similarity_boost": 0.8, "speed": 1.0}      # jarvis.voice.config.VoiceConfig.voice_settings
FREER = {"stability": 0.25, "similarity_boost": 0.8, "speed": 1.0}

# (the line as Jarvis would write it today, the same line with directions for v4). One direction per thought, from
# a butler's range: warm, dry, concerned, pleased, brisk. Nothing theatrical.
LINES: tuple[tuple[str, str], ...] = (
    ("Good evening, sir. Three things are due this week - the lab report is the one to watch.",
     "[warm] Good evening, sir. [pause] Three things are due this week - [measured] the lab report is the one to watch."),
    ("A bold plan, sir. Shall I hold Wednesday evening, just in case?",
     "[dry, faintly amused] A bold plan, sir. [pause] Shall I hold Wednesday evening - just in case?"),
    ("I'd advise against it. That leaves four hours for the report.",
     "[concerned, quietly] I'd advise against it. That leaves four hours for the report."),
    ("The one that ate Tuesday evening. What cracked it?",
     "[pleased, curious] The one that ate Tuesday evening. What cracked it?"),
    ("Done. Your headphones are connected.",
     "[brisk] Done. Your headphones are connected."),
)
# The pace round. Eleven v4 has no speed setting (only Stability and Similarity: ElevenLabs' v4 overview; and the
# first pace round of 29 Nov measured it: "speed 1.15" read the five lines in the same 20.5 s). Pace comes only from
# a direction in the text. He chose the steadier take (F) and found the brisk one (G, 17.9 s) "a touch too quick",
# so this round is four steps between them, all at F's stability. The report gives each one's seconds of speech.
STEADY = {"stability": 0.75}
PACE: dict[str, str] = {"F": "", "H": "[a touch brisk] ", "I": "[brisk] ", "G": "[brisk, matter-of-fact] "}
PACE_TAKES: tuple[tuple[str, str], ...] = (
    ("F", "steadier, as you chose"),
    ("H", "a touch brisk"),
    ("I", "brisk"),
    ("G", "brisk and matter-of-fact"),
)

TAKES: tuple[tuple[str, str], ...] = (
    ("A", "today's voice"),
    ("B", "today's voice, freer"),
    ("C", "v4 Turbo, same words"),
    ("D", "v4 Turbo, directed"),
)

Connect = Callable[[str, Mapping[str, str]], Awaitable[Any]]


@dataclass
class Clip:
    take: str
    line: int
    audio: bytes = b""
    connect_ms: float = 0.0
    first_ms: float = 0.0          # from sending the words to the first sound (what a warm socket would add to a turn)
    error: str = ""
    parts: list[str] = field(default_factory=list)

    @property
    def seconds(self) -> float:
        return len(self.audio) / 2 / RATE


async def _default_connect(url: str, headers: Mapping[str, str]) -> Any:
    import websockets  # noqa: PLC0415 - lazy: tests run without it

    return await websockets.connect(url, additional_headers=dict(headers), max_size=None, open_timeout=8)


def _why(exc: BaseException) -> str:
    """A refusal in words he can pass on. Never the key: only the type, the HTTP status and ElevenLabs' own message."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    text = str(exc).replace("\n", " ")[:200]
    return f"{type(exc).__name__}{f' (HTTP {status})' if status else ''}: {text}"


async def flash(key: str, voice_id: str, text: str, settings: Mapping[str, Any], clip: Clip, connect: Connect) -> None:
    """Flash v2.5 on the Text to Speech WebSocket (one line, one socket)."""
    url = f"{API}/v1/text-to-speech/{voice_id}/stream-input?model_id={FLASH}&output_format={FORMAT}"
    t0 = time.monotonic()
    ws = await connect(url, {"xi-api-key": key})
    clip.connect_ms = (time.monotonic() - t0) * 1000
    try:
        await ws.send(json.dumps({"text": " ", "voice_settings": dict(settings)}))
        sent = time.monotonic()
        await ws.send(json.dumps({"text": text + " ", "flush": True}))
        await ws.send(json.dumps({"text": ""}))                       # end of input
        await _collect(ws, clip, sent, done="isFinal")
    finally:
        await _close(ws)


async def turbo(key: str, voice_id: str, text: str, clip: Clip, connect: Connect,
                settings: Mapping[str, Any] | None = None) -> None:
    """Eleven v4 Turbo on the Text to Dialogue WebSocket: register the one voice, send the line, ask it to finish."""
    url = f"{API}/v1/text-to-dialogue/stream-input?model_id={TURBO}&output_format={FORMAT}"
    t0 = time.monotonic()
    ws = await connect(url, {"xi-api-key": key})
    clip.connect_ms = (time.monotonic() - t0) * 1000
    try:
        await ws.send(json.dumps({"voices": [voice_id], **({"voice_settings": dict(settings)} if settings else {})}))
        sent = time.monotonic()
        await ws.send(json.dumps({"inputs": [{"text": text + " ", "voice_id": voice_id, "new_turn": True}]}))
        await ws.send(json.dumps({"close_socket": True}))             # flush what is buffered, send it, then is_final
        await _collect(ws, clip, sent, done="is_final")
    finally:
        await _close(ws)


async def _collect(ws: Any, clip: Clip, sent: float, *, done: str, timeout_s: float = 20.0) -> None:
    chunks: list[bytes] = []
    while True:
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout_s)
        except TimeoutError:
            if not chunks:
                raise RuntimeError("no sound came back within 20 s") from None
            break
        except Exception as exc:  # noqa: BLE001 - the server closing after the last chunk is the normal ending
            if not chunks:
                raise RuntimeError(f"closed before any sound: {_why(exc)}") from None
            break
        msg = json.loads(raw)
        if msg.get("error") or (msg.get("message") and not msg.get("audio")):
            raise RuntimeError(str(msg.get("error") or msg.get("message"))[:240])
        if msg.get("audio"):
            if not chunks:
                clip.first_ms = (time.monotonic() - sent) * 1000
            chunks.append(base64.b64decode(msg["audio"]))
        if msg.get(done):
            break
    clip.audio = b"".join(chunks)


async def _close(ws: Any) -> None:
    try:
        await asyncio.wait_for(ws.close(), 2.0)
    except Exception:  # noqa: BLE001
        pass


async def render(keyed: Any, voice_id: str, line: int, take: str, *, connect: Connect = _default_connect) -> Clip:
    """One take of one line. A refusal is kept on the clip (and in the report), never raised: the others still play."""
    plain, directed = LINES[line]
    clip = Clip(take, line)
    try:
        if take == "A":
            await keyed.call(lambda key: flash(key, voice_id, plain, NOW, clip, connect))
        elif take == "B":
            await keyed.call(lambda key: flash(key, voice_id, plain, FREER, clip, connect))
        elif take == "C":
            await keyed.call(lambda key: turbo(key, voice_id, plain, clip, connect))
        elif take in PACE:
            await keyed.call(lambda key: turbo(key, voice_id, PACE[take] + plain, clip, connect, STEADY))
        else:
            await keyed.call(lambda key: turbo(key, voice_id, directed, clip, connect))
    except Exception as exc:  # noqa: BLE001
        clip.error = _why(exc)
    return clip


def save(clip: Clip, folder: Path) -> Path | None:
    if not clip.audio:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"line{clip.line + 1}-{clip.take}.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(clip.audio)
    return path


def play(audio: bytes, device: Any = None) -> None:
    import sounddevice as sd  # noqa: PLC0415

    with sd.RawOutputStream(samplerate=RATE, channels=1, dtype="int16", device=device) as out:
        out.write(audio + bytes(RATE // 2))   # a quarter second of quiet so the last word isn't clipped


def report(clips: list[Clip], heard: str = "", takes: tuple[tuple[str, str], ...] = TAKES) -> str:
    lines = [f"Voice audition, {datetime.now():%Y-%m-%d %H:%M}", f"format {FORMAT}; A/B {FLASH}; C/D {TURBO}", ""]
    for take, name in takes:
        mine = [c for c in clips if c.take == take]
        good = [c for c in mine if not c.error and c.audio]
        row = f"{take}  {name:22} {len(good)}/{len(mine)} played"
        if good:
            row += f"; {sum(c.seconds for c in good):.1f} s of speech"   # how fast it reads: the same words in less time
            firsts = sorted(c.first_ms for c in good)
            row += (f"; first sound median {firsts[len(firsts) // 2]:.0f} ms (best {firsts[0]:.0f}, worst {firsts[-1]:.0f})"
                    f"; connect median {sorted(c.connect_ms for c in good)[len(good) // 2]:.0f} ms")
        lines.append(row)
        for c in mine:
            if c.error:
                lines.append(f"     line {c.line + 1}: {c.error}")
            elif not c.audio:
                lines.append(f"     line {c.line + 1}: no sound")
    if heard:
        lines += ["", f"His pick: {heard}"]
    return "\n".join(lines) + "\n"


def reports_folder() -> Path:
    hub = Path(os.environ.get("OneDrive") or Path.home() / "OneDrive") / "Documents" / "JarvisHub"
    return (hub if hub.is_dir() else Path.cwd()) / "reports"


async def run(root: Path, *, ask: Callable[[str], str] = input, speak: Callable[[bytes], None] = play,
              connect: Connect = _default_connect, keyed: Any = None, voice_id: str | None = None,
              out: Callable[[str], None] = print, reports: Path | None = None,
              takes: tuple[tuple[str, str], ...] = TAKES) -> int:
    if voice_id is None:
        from jarvis.core.settings import CoreSettings  # noqa: PLC0415

        voice_id = CoreSettings(root / "data" / "settings.json").voice_id()
    if not voice_id:
        out("No voice yet: paste the ElevenLabs voice ID in Controls > Keys > Voice, then run this again.")
        return 1
    if keyed is None:
        from jarvis.voice.talk import keyed_clients  # noqa: PLC0415

        keyed = keyed_clients(root)[1]
    out("Voice audition: five lines, four takes each. Nothing in Jarvis changes.")
    for take, name in takes:
        out(f"  {take}  {name}")
    out("If Jarvis is talking through these speakers, let him finish first.\n")
    clips: list[Clip] = []
    for line in range(len(LINES)):
        out(f"Line {line + 1} of {len(LINES)}: making the four takes...")
        made = [await render(keyed, voice_id, line, take, connect=connect) for take, _ in takes]
        clips += made
        for clip in made:
            save(clip, root / "audition")
        while True:
            for clip, (take, name) in zip(made, takes, strict=True):
                if clip.error or not clip.audio:
                    out(f"  {take}  {name}: could not be made ({clip.error or 'no sound'})")
                    continue
                out(f"  {take}  {name}   (first sound after {clip.first_ms:.0f} ms)")
                await asyncio.to_thread(speak, clip.audio)
                await asyncio.sleep(0.4)
            again = ask("Enter for the next line, or r then Enter to hear these again: ").strip().lower()
            if again != "r":
                break
    letters = ", ".join(t for t, _ in takes[:-1]) + f" or {takes[-1][0]}"
    heard = ask(f"\nWhich did you like best overall, {letters}? (Enter to skip) ").strip()[:60]
    text = report(clips, heard, takes)
    folder = reports if reports is not None else reports_folder()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ("voice-audition.txt" if takes is TAKES else "voice-audition-pace.txt")).write_text(text, encoding="utf-8")
    out("\n" + text)
    out(f"The clips are in {root / 'audition'} if you want to hear one again. Tell Claude which you picked.")
    return 0


def main() -> int:
    from jarvis.core.config import Config  # noqa: PLC0415

    try:
        return asyncio.run(run(Config.from_env().root, takes=PACE_TAKES if "--pace" in sys.argv else TAKES))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
