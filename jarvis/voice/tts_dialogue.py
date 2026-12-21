"""The expressive voice: ElevenLabs Eleven v4 Turbo over the Text to Dialogue WebSocket (v0.32.0).

De Wet's pick at the voice audition of 2026-11-28: take C, v4 Turbo reading Jarvis's words as written. On his laptop
it started speaking sooner than Flash did (first sound median 213 ms against 319 ms, five lines each).

v4 Turbo is not served on the socket `ElevenLabsTTS` uses, and this one works differently:

- No contexts. One connection is one dialogue session with one registered voice (`{"voices": [id]}` first).
- Text goes as `{"inputs": [{"text", "voice_id", "new_turn"}]}`; `{"flush": true}` speaks a short piece at once
  (the server otherwise waits for about 40 characters and 8 words).
- `{"close_socket": true}` speaks what is left, sends `is_final` and closes. Nothing else marks the end of a reply,
  and nothing cancels speech part-way.

So a connection is used for ONE reply and then thrown away, and a spare one is always being kept warm for the next
(connecting took about 280 ms on his laptop, which the turn never pays unless two replies start within that time).
Barge-in is simply closing the reply's socket. `DialogueTTS` has the same methods as `ElevenLabsTTS`, so the pipeline
does not know which one is speaking; `Speech` chooses between them by his switch and falls back to Flash by itself.

Docs read 28 Nov 2026: /docs/eleven-api/guides/how-to/websockets/realtime-tdd, /docs/api-reference/text-to-dialogue/ttd-websocket.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import itertools
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Callable, Mapping
from typing import Any

from jarvis.voice.config import VoiceConfig
from jarvis.voice.delivery import default as default_direction
from jarvis.voice.delivery import tagged

log = logging.getLogger("jarvis.voice")

TURBO = "eleven_v4_turbo"
_DIRECTED = re.compile(r"\s*\[[A-Za-z][A-Za-z ,'-]{0,22}\]")   # the reply already opens with a direction
_END = object()


async def _default_connect(url: str, headers: Mapping[str, str]) -> Any:
    import websockets  # noqa: PLC0415 - lazy: tests and the sandbox run without it

    return await websockets.connect(url, additional_headers=dict(headers), max_size=None, open_timeout=5)


class _Line:
    """One connection: one reply's worth of speech."""

    def __init__(self, ws: Any, now: float) -> None:
        self.ws = ws
        self.queue: asyncio.Queue[Any] = asyncio.Queue()
        self.task: asyncio.Task[Any] | None = None
        self.fresh = True        # the next text starts a turn
        self.dead = False
        self.last_send = now

    async def send(self, msg: Mapping[str, Any], now: float) -> None:
        await self.ws.send(json.dumps(msg))
        self.last_send = now


class DialogueTTS:
    def __init__(self, config: VoiceConfig, keyed: Any, *, connect: Any = None, model: str = TURBO) -> None:
        self.config, self.keyed, self.model = config, keyed, model
        self._connect = connect or _default_connect
        self._spare: _Line | None = None
        self._lines: dict[str, _Line] = {}
        self._lock = asyncio.Lock()
        self._keep: asyncio.Task[Any] | None = None
        self._warming: set[asyncio.Task[Any]] = set()
        self._ids = itertools.count(1)
        self.connects = 0

    @property
    def url(self) -> str:
        c = self.config
        return f"{c.tts_url}/v1/text-to-dialogue/stream-input?model_id={self.model}&output_format={c.tts_output_format}"

    # ------------------------------------------------------------------ connections
    async def _new_line(self) -> _Line:
        if not self.config.voice_id:
            raise RuntimeError("No voice id set: pick the designed Jarvis voice first (build plan 0.4).")
        url = self.url
        try:
            ws = await self.keyed.call(lambda key: self._connect(url, {"xi-api-key": key}))
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", "")
            log.warning("voice.tts_connect_failed", extra={"error": type(exc).__name__, "status": str(status), "code": self.model})
            raise
        loop = asyncio.get_running_loop()
        line = _Line(ws, loop.time())
        settings = dict(getattr(self.config, "expressive_settings", None) or {})
        await line.send({"voices": [self.config.voice_id], **({"voice_settings": settings} if settings else {})}, loop.time())
        line.task = asyncio.create_task(self._receive(line))
        self.connects += 1
        if self._keep is None or self._keep.done():
            self._keep = asyncio.create_task(self._keepalive())
        return line

    async def start(self) -> None:
        """Have a spare connection ready, so the next reply doesn't pay for the handshake."""
        async with self._lock:
            if self._spare is None or self._spare.dead:
                self._spare = await self._new_line()

    def _warm_later(self) -> None:
        async def warm() -> None:
            with contextlib.suppress(Exception):
                await self.start()

        task = asyncio.create_task(warm())
        self._warming.add(task)
        task.add_done_callback(self._warming.discard)

    async def reconnect(self) -> None:
        """Re-open with the current key (K1 calls this after a key swap). Replies already speaking are left alone."""
        async with self._lock:
            spare, self._spare = self._spare, None
        if spare is not None:
            await self._drop(spare)
        await self.start()

    # ------------------------------------------------------------------ the pipeline's interface
    async def open(self, context_id: str) -> None:
        """T1. Take the warm connection for this reply (or make one now), and start warming the next."""
        async with self._lock:
            line, self._spare = self._spare, None
        if line is None or line.dead:
            line = await self._new_line()
        self._lines[context_id] = line
        self._warm_later()

    async def send(self, context_id: str, text: str) -> None:
        line = self._lines.get(context_id)
        if line is None or line.dead or not text.strip():
            return
        now = asyncio.get_running_loop().time()
        if (line.fresh and not context_id.startswith("render-") and not _DIRECTED.match(text)
                and not getattr(self.config, "expressive_direction", "")):
            text = tagged(default_direction(text), text)   # v0.57.0: a reply that came with no direction is not read flat
        text = str(getattr(self.config, "expressive_direction", "") or "") + text   # a pace direction, if he picked one
        await line.send({"inputs": [{"text": text if text.endswith(" ") else text + " ",
                                     "voice_id": self.config.voice_id, "new_turn": line.fresh}]}, now)
        line.fresh = False
        await line.send({"flush": True}, now)

    async def flush(self, context_id: str) -> None:
        """End of the reply: speak what is left; the server then says is_final and closes."""
        line = self._lines.get(context_id)
        if line is None or line.dead:
            return
        with contextlib.suppress(Exception):
            await line.send({"close_socket": True}, asyncio.get_running_loop().time())

    async def cancel(self, context_id: str) -> None:
        """Barge-in. This protocol has no "stop", so the reply's connection is closed; the spare is untouched."""
        line = self._lines.pop(context_id, None)
        if line is not None:
            line.queue.put_nowait(_END)
            await self._drop(line)

    async def audio(self, context_id: str) -> AsyncIterator[bytes]:
        line = self._lines.get(context_id)
        if line is None:
            return
        try:
            while True:
                item = await line.queue.get()
                if item is _END:
                    return
                yield item
        finally:
            if self._lines.get(context_id) is line:
                self._lines.pop(context_id, None)
                await self._drop(line)

    async def synthesize(self, text: str) -> bytes:
        """T2. Render a whole line (phrase cache) on a connection of its own."""
        ctx = f"render-{next(self._ids)}"
        await self.open(ctx)
        await self.send(ctx, text)
        await self.flush(ctx)
        return b"".join([chunk async for chunk in self.audio(ctx)])

    # ------------------------------------------------------------------ plumbing
    async def _receive(self, line: _Line) -> None:
        try:
            while True:
                msg = json.loads(await line.ws.recv())
                if (msg.get("error") or msg.get("message")) and not msg.get("audio"):
                    err = str(msg.get("error") or msg.get("message"))
                    log.warning("voice.tts_error", extra={"code": err.replace(" ", "_")[:60], "reason": err})
                if msg.get("audio"):
                    line.queue.put_nowait(base64.b64decode(msg["audio"]))
                if msg.get("is_final") or msg.get("isFinal"):
                    break
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the server closing after the last sound is the ordinary ending
            pass
        line.dead = True
        line.queue.put_nowait(_END)

    async def _keepalive(self) -> None:
        """The server closes a connection that hears nothing for 20 s: nudge the spare and any reply waiting on the
        model. Unlike the Flash socket this one has a message for it, so the spare really does stay warm."""
        loop = asyncio.get_running_loop()
        every = self.config.tts_keepalive_s
        while True:
            await asyncio.sleep(every / 2)
            for line in [self._spare, *self._lines.values()]:
                if line is None or line.dead or loop.time() - line.last_send < every:
                    continue
                try:
                    await line.send({"keep_alive": True}, loop.time())
                except Exception:  # noqa: BLE001
                    line.dead = True

    async def _drop(self, line: _Line) -> None:
        line.dead = True
        if line.task is not None and line.task is not asyncio.current_task():
            line.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await line.task
        with contextlib.suppress(Exception):
            await asyncio.wait_for(line.ws.close(), 2.0)

    async def aclose(self) -> None:
        for task in [self._keep, *self._warming]:
            if task is not None:
                task.cancel()
        self._keep = None
        lines = [x for x in [self._spare, *self._lines.values()] if x is not None]
        self._spare, self._lines = None, {}
        for line in lines:
            line.queue.put_nowait(_END)
            await self._drop(line)


class Speech:
    """Which voice speaks: the expressive one (v4 Turbo) when his switch is on, else Flash. Chosen per reply.

    If the expressive voice can't be reached as a reply starts, that reply is spoken by Flash and the expressive
    voice rests for a minute, so a bad connection costs one late start and never a silent Jarvis. The same shape as
    `jarvis.voice.stt_cloud.Hearing`."""

    def __init__(self, plain: Any, expressive: Any, *, on: bool = False, clock: Callable[[], float] = time.monotonic,
                 rest_s: float = 60.0) -> None:
        self.plain, self.expressive, self.on = plain, expressive, bool(on)
        self._clock, self._rest_s, self._rest_until = clock, rest_s, 0.0
        self._where: dict[str, Any] = {}
        self.fallbacks = 0

    @property
    def connects(self) -> int:
        return self.plain.connects + self.expressive.connects

    @property
    def expressive_now(self) -> bool:
        return self.on and self._clock() >= self._rest_until

    def _failed(self, exc: BaseException) -> None:
        self.fallbacks += 1
        self._rest_until = self._clock() + self._rest_s
        log.warning("voice.expressive_failed", extra={"error": type(exc).__name__})

    async def start(self) -> None:
        await self.plain.start()
        if self.on:
            with contextlib.suppress(Exception):
                await self.expressive.start()

    async def reconnect(self) -> None:
        await self.plain.reconnect()
        if self.on:
            with contextlib.suppress(Exception):
                await self.expressive.reconnect()

    async def set_on(self, on: bool) -> None:
        self.on, self._rest_until = bool(on), 0.0
        if self.on:
            with contextlib.suppress(Exception):
                await self.expressive.start()
        else:
            await self.expressive.aclose()   # no idle connection held open while it is off

    async def open(self, context_id: str) -> None:
        if self.expressive_now:
            try:
                await self.expressive.open(context_id)
                self._where[context_id] = self.expressive
                return
            except Exception as exc:  # noqa: BLE001
                self._failed(exc)
        await self.plain.open(context_id)
        self._where[context_id] = self.plain

    async def send(self, context_id: str, text: str) -> None:
        await self._where.get(context_id, self.plain).send(context_id, text)

    async def flush(self, context_id: str) -> None:
        await self._where.get(context_id, self.plain).flush(context_id)

    async def cancel(self, context_id: str) -> None:
        await self._where.pop(context_id, self.plain).cancel(context_id)

    async def audio(self, context_id: str) -> AsyncIterator[bytes]:
        voice = self._where.get(context_id, self.plain)
        try:
            async for chunk in voice.audio(context_id):
                yield chunk
        finally:
            self._where.pop(context_id, None)

    async def synthesize(self, text: str) -> bytes:
        if self.expressive_now:
            try:
                return await self.expressive.synthesize(text)
            except Exception as exc:  # noqa: BLE001
                self._failed(exc)
        return await self.plain.synthesize(text)

    async def aclose(self) -> None:
        await self.plain.aclose()
        await self.expressive.aclose()


class SwitchedPhrases:
    """The ready-made phrases ("Mm.", "One moment.") in whichever voice is speaking, so a filler never sounds like
    a different Jarvis from the reply after it. Two caches, one per voice model; everything else is passed through."""

    def __init__(self, plain: Any, expressive: Any, speech: Speech) -> None:
        self._plain, self._expressive, self._speech = plain, expressive, speech

    def __getattr__(self, name: str) -> Any:
        return getattr(self._expressive if self._speech.expressive_now else self._plain, name)
