"""The second mind (v0.52.0): a slower, stronger model that thinks after each exchange and leaves notes for the
fast one. JARVIS_RESEARCH_INTUITION.md part D, after "Agents Thinking Fast and Slow: A Talker-Reasoner Architecture"
(Google DeepMind, 2024) and the way Claude Duet gets its judgment: the strongest model, given time, kept off
anything that has to be instant.

Why: every one of the 210 conversation turns recorded from 7 to 15 Dec ran on Haiku 5.5 with thinking off. It
answers in about a second and has no time to work out what De Wet is doing, what he will want next, or what it just
got wrong. He asked for Fusion and Arduino and it "had no recognition that I am starting a new project".

How:
- After a turn is answered, `heard()` starts a pass in the background. The turn itself never waits: latency on the
  voice path is zero. One pass at a time, at least GAP_S apart, at most DAY_MOST a day (it is the dearest model).
- The pass sends the last few exchanges, the now card (his day, his screens) and his lessons to Opus 5.5, which
  thinks (adaptive thinking is always on for it) and answers with a small JSON object.
- `note()` turns that into four short lines on the talker's now card for the next turns. Notes fade after KEEP_S.

What it is not: it never speaks, never calls a tool and never saves anything. The notes live in memory only: not on
disk, not in the log (the log gets timings and counts). It runs only right after he has spoken, so nothing leaves
the laptop while Jarvis is asleep (C23). Off the record means no pass. Setting: hub `second_mind` = opus (default),
sonnet or off.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from .logs import EventLog

log = EventLog("jarvis.core.reasoner")

MODELS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}
GAP_S = 3.0           # the least time between two passes. Was 20 s: on 19 Dec that made every note a turn late
DAY_MOST = 120        # passes a day, whatever happens (about 2 cents each on Opus 5.5, measured 18 and 19 Dec)
CONSULT_MOST = 80     # times a day the voice may ask it something in the middle of a turn (about 2 cents each)
CONSULT_TOKENS = 1200
CONSULT_EFFORT = "low"   # he is waiting: the answer has to come in a few seconds
KEEP_S = 20 * 60.0    # how long a note stays on the now card
TURNS = 8             # exchanges it is shown
MIN_WORDS = 3         # "thanks", "yes please": nothing to think about
MAX_TOKENS = 2400     # its thinking counts toward this
EFFORT = "medium"
LINE = 220            # the most one note line may hold

SYSTEM = """You are the slower, deeper half of Jarvis, De Wet Luus's personal assistant. You never speak to him. \
The fast half answers him in about a second and has no time to think; after each exchange you read what just \
happened and leave it short notes, which it reads before its next reply. Think like an excellent human assistant \
who has been in the room the whole time: what is he actually trying to get done, what will he need in the next few \
minutes, and what did the fast half just get wrong?

You are given the now card (the time, his day, what is due, his screens and windows), what he has taught Jarvis, and \
the last few exchanges, oldest first.

Answer with ONE JSON object and nothing else:
{"doing": "", "next": [], "better": "", "offer": ""}

- doing: what he is doing right now, as one plain sentence about the purpose, not the last command. "Starting a \
hardware build: a light sensor on an Arduino, with its case drawn in Fusion." Empty if it is only small talk.
- next: at most three things he is likely to ask for soon, each written as what Jarvis should DO at once when he \
does, with the specifics already worked out from the now card. "If he asks for the sketch: an Arduino sketch that \
reads a photoresistor on A0, saved in Documents, opened in the Arduino editor on the free screen." No guesses about \
facts you were not given. An empty list is fine.
- better: only if the fast half handled the LAST exchange badly (asked leave for something free, asked what it \
could have worked out, said it could not do something it can, missed what he meant, talked too much): one sentence \
saying what to do instead, as a general rule. Otherwise empty. Do not invent faults.
- offer: at most one thing worth offering him once, at a natural pause, with the default already chosen: "A folder \
for this project in Documents, named Light sensor." Only when it clearly helps what he is doing. Otherwise empty.

Each string under 200 characters, plain words, no markdown. Never include anything he would not want read back: \
no remarks on his habits, sleep, mood or the people around him. If nothing useful can be said, return the object \
with empty values."""


CONSULT = """You are the slower, deeper half of Jarvis, De Wet Luus's personal assistant. The fast half answers him \
aloud in about a second with no time to think. Right now it is stuck: it was about to ask him to repeat, spell or \
explain himself, or to tell him it doesn't know or can't. He is waiting, so be quick. Work out what he most likely \
means and what to do about it.

Keep in mind:
- What he said reached you through speech-to-text, which garbles names. Ask yourself what real thing sounds like \
the odd word AND fits what he is doing ("Pipefort ... for machine learning" is PyTorch; "Kath version" is CUDA \
version). A confident best match beats a question.
- He hates being asked what he could have been understood to mean, and being told "can't" about something that can \
be done. If any listed tool gets him most of what he wants, that is the answer: do that part, then say plainly what \
is left for him.
- The now card shows his day, his screens and what is open. Use it.

Answer the fast half in at most three short sentences, plain text: (1) what he means, (2) exactly what to do now, \
naming the tool and what to give it, (3) what to tell him in one short line. If a question truly is the only \
sensible move, give the one question to ask with your best guess inside it ("PyTorch, sir?"). Say he cannot have \
something only if no listed tool can do any useful part of it."""


PREPARE = """You are the slower, deeper half of Jarvis, De Wet Luus's personal assistant. The fast half answers him \
aloud in about a second with no time to think. This turn is one it gets wrong too often, so it is waiting for you \
before it answers, and so is he: be quick.

{ask}

Answer the fast half in at most three short sentences, plain text: (1) what he means, naming the thing in full \
("the statics quiz on Friday"); (2) exactly what to do now, naming the tool and what to give it; (3) the one short \
line to tell him. If nothing earlier fits, say so in one sentence and give the one question to ask, with your best \
guess inside it."""


def _clip(text: Any, most: int = LINE) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= most else text[: most - 3].rstrip() + "..."


def parse(raw: str) -> dict:
    """The model's answer -> {"doing", "next", "better", "offer"}, trimmed. Anything unexpected becomes empty."""
    found = re.search(r"\{.*\}", raw or "", re.S)
    try:
        data = json.loads(found.group(0)) if found else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    nxt = data.get("next")
    return {"doing": _clip(data.get("doing")), "better": _clip(data.get("better")), "offer": _clip(data.get("offer")),
            "next": [_clip(n) for n in (nxt if isinstance(nxt, list) else []) if str(n or "").strip()][:3]}


class Reasoner:
    def __init__(self, keyed: Any, settings: Any = None, *, situation: Callable[[], str] | None = None,
                 lessons: Callable[[], str] | None = None, client_factory: Any = None,
                 clock: Callable[[], float] = time.time, gap_s: float = GAP_S) -> None:
        self.keyed, self.settings, self.situation, self.lessons = keyed, settings, situation, lessons
        self._factory, self._clock, self.gap_s = client_factory, clock, gap_s
        self._clients: dict[str, Any] = {}
        self.turns: deque[tuple[str, str]] = deque(maxlen=TURNS)
        self.notes: dict | None = None
        self.at = 0.0                 # when the notes were written
        self.passes = 0               # this run
        self._day, self._today = "", 0
        self._last = 0.0              # when the last pass ended
        self.consults = 0             # this run
        self._consulted = 0           # today
        self._task: asyncio.Task | None = None
        self._again = False
        self._effort = True           # send output_config.effort until the API says it does not know it

    # -- settings --------------------------------------------------------------------------------------------------
    def model(self) -> str | None:
        """Which model thinks, or None when it is switched off or this conversation is off the record."""
        hub: dict = {}
        with contextlib.suppress(Exception):
            hub = self.settings.hub() if self.settings is not None else {}
        if hub.get("off_record"):
            return None
        return MODELS.get(str(hub.get("second_mind") or "opus"))

    def _allowed(self) -> bool:
        day = time.strftime("%Y-%m-%d", time.localtime(self._clock()))
        if day != self._day:
            self._day, self._today, self._consulted = day, 0, 0
        return self._today < DAY_MOST

    # -- in: a turn was answered -----------------------------------------------------------------------------------
    def heard(self, user: str, reply: str) -> None:
        """Look at it afterwards; the turn itself never waits. Never raises."""
        user, reply = " ".join(str(user or "").split()), " ".join(str(reply or "").split())
        if not user:
            return
        self.turns.append((user[:600], reply[:600]))
        if len(user.split()) < MIN_WORDS or self.model() is None or self.keyed is None:
            return
        if self._task is not None and not self._task.done():
            self._again = True        # one at a time: the running pass is followed by one more, on the newest turns
            return
        try:
            self._task = asyncio.get_running_loop().create_task(self._run(), name="jarvis-second-mind")
        except RuntimeError:
            self._task = None

    async def _run(self) -> None:
        while True:
            self._again = False
            wait = self.gap_s - (self._clock() - self._last)
            if wait > 0:
                await asyncio.sleep(wait)
            with contextlib.suppress(Exception):
                await self.think()
            self._last = self._clock()
            if not self._again:
                return

    # -- the pass --------------------------------------------------------------------------------------------------
    def brief(self) -> str:
        parts = []
        for name, read in (("Now", self.situation), ("What he has taught Jarvis", self.lessons)):
            text = ""
            if read is not None:
                with contextlib.suppress(Exception):
                    text = read() or ""
            if text.strip():
                parts.append(f"## {name}\n{text.strip()[:6000]}")
        said = "\n".join(f"De Wet: {u}\nJarvis: {r or '(nothing)'}" for u, r in self.turns)
        parts.append(f"## The last exchanges, oldest first\n{said}")
        return "\n\n".join(parts)

    async def _client(self, key: str) -> Any:
        if key not in self._clients:
            if self._factory is None:
                from jarvis.voice.talker_t1 import _anthropic_client  # noqa: PLC0415

                self._factory = _anthropic_client
            self._clients = {key: await asyncio.to_thread(self._factory, key)}
        return self._clients[key]

    def _asker(self, model: str, system: str, brief: str, effort: str, max_tokens: int, used: dict) -> Callable[[str], Any]:
        """One Messages call for `keyed.call`: the text of the answer; token counts go into `used`."""
        async def run(key: str) -> str:
            client = await self._client(key)
            request: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "system": system,
                                       "messages": [{"role": "user", "content": brief}]}
            if self._effort:
                request["extra_body"] = {"output_config": {"effort": effort}}
            try:
                msg = await client.messages.create(**request)
            except Exception as exc:  # noqa: BLE001 - an API that does not know "effort": once more without it
                if not self._effort or not re.search(r"output_config|effort", str(exc), re.I):
                    raise
                self._effort = False
                request.pop("extra_body", None)
                msg = await client.messages.create(**request)
            usage = getattr(msg, "usage", None)
            used["in"], used["out"] = int(getattr(usage, "input_tokens", 0) or 0), int(getattr(usage, "output_tokens", 0) or 0)
            return "".join(getattr(b, "text", "") or "" for b in getattr(msg, "content", []) or [] if getattr(b, "type", "text") == "text")
        return run

    def ready(self) -> bool:
        """Can the voice ask it something right now? (on, a key to call with, under the day's cap)"""
        if self.model() is None or self.keyed is None:
            return False
        self._allowed()
        return self._consulted < CONSULT_MOST

    async def consult(self, user: str, draft: str, tools: str = "") -> str:
        """In the middle of a turn (v0.53.0): the fast half is about to ask him to repeat or to say it can't. What
        does he mean, and what should be done? Returns a few plain sentences, or "" (off, capped, failed). The
        caller sets how long it will wait. Never raises, never logs words."""
        return await self._ask(CONSULT, user, draft or "(nothing yet)", tools, kind="consult")

    async def _ask(self, system: str, user: str, draft: str, tools: str, *, kind: str) -> str:
        model = self.model()
        if model is None or self.keyed is None:
            return ""
        self._allowed()                                  # a new day resets the counts
        if self._consulted >= CONSULT_MOST:
            return ""
        parts = [self.brief()] if self.turns else [self.brief().split("## The last exchanges")[0].strip()]
        if tools.strip():
            parts.append(f"## Tools the fast half can use right now (more can be found with its tool search)\n{tools.strip()[:5000]}")
        now = f"## What he just said (as heard)\n{' '.join(str(user).split())[:800]}"
        if draft:
            now += f"\n\n## What the fast half was about to say\n{' '.join(str(draft).split())[:600]}"
        parts.append(now)
        started, used = time.perf_counter(), {}
        self._consulted += 1
        self.consults += 1
        try:
            text = await self.keyed.call(self._asker(model, system, "\n\n".join(p for p in parts if p), CONSULT_EFFORT, CONSULT_TOKENS, used))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("reasoner.failed", error=type(exc).__name__, kind=kind, ms=(time.perf_counter() - started) * 1000)
            return ""
        log.info("reasoner.consulted", kind=model.split("-")[1], reason=kind, ms=(time.perf_counter() - started) * 1000,
                 in_count=used.get("in", 0), out_count=used.get("out", 0), day_count=self._consulted)
        return " ".join(text.split())[:900]

    async def prepare(self, user: str, kind: str, tools: str = "") -> str:
        """Before a hard turn is answered (v0.57.0, jarvis.voice.foresight): what does he mean, and what should be
        done? Same cap, model and effort as `consult`. Returns a few plain sentences, or "". Never raises."""
        from jarvis.voice.foresight import ASK  # noqa: PLC0415

        if kind not in ASK:
            return ""
        return await self._ask(PREPARE.format(ask=ASK[kind]), user, "", tools, kind="prepare")

    async def think(self) -> dict | None:
        """One pass. Returns the notes, or None when nothing ran (off, capped, no turns). Never logs words."""
        model = self.model()
        if model is None or not self.turns or not self._allowed():
            return None
        brief, started, used = self.brief(), time.perf_counter(), {}
        run = self._asker(model, SYSTEM, brief, EFFORT, MAX_TOKENS, used)

        self._today += 1
        self.passes += 1
        try:
            raw = await self.keyed.call(run)
        except Exception as exc:  # noqa: BLE001 - no key, no network: the fast half carries on alone
            log.warning("reasoner.failed", error=type(exc).__name__, kind=model.split("-")[1], ms=(time.perf_counter() - started) * 1000)
            return None
        notes = parse(raw)
        if any((notes["doing"], notes["next"], notes["better"], notes["offer"])):
            self.notes, self.at = notes, self._clock()
        log.info("reasoner.thought", kind=model.split("-")[1], ms=(time.perf_counter() - started) * 1000, in_count=used.get("in", 0),
                 out_count=used.get("out", 0), notes_count=sum(bool(notes[k]) for k in ("doing", "better", "offer")) + len(notes["next"]),
                 day_count=self._today)
        return notes

    # -- out: what the talker reads ----------------------------------------------------------------------------------
    def note(self) -> str:
        """The notes as lines for the now card, or "" when there are none or they are stale. Never raises."""
        notes = self.notes
        if not notes or self._clock() - self.at > KEEP_S:
            return ""
        lines = ["Your own notes (the slower half of you thought this over a moment ago; act on them, never read them out "
                 "and never say you have notes):"]
        if notes["doing"]:
            lines.append(f"- What he is doing: {notes['doing']}")
        lines += [f"- Likely next: {n}" for n in notes["next"]]
        if notes["better"]:
            lines.append(f"- Do better than last time: {notes['better']}")
        if notes["offer"]:
            lines.append(f"- Worth offering once, at a natural pause: {notes['offer']}")
        return "\n".join(lines) if len(lines) > 1 else ""

    async def aclose(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
