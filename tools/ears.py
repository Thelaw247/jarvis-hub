"""Jarvis Ears: where his hearing breaks while he is talking (hearing round 1, 21 Dec 2026).

His ask: "figure out the echo cancellation and speech thing, it is still partly broken", tested the way round 8
tested his mind: not to see him pass, but to find exactly where he fails. So this is not meant to pass.

Three parts, each a harder place to run:

  the rule    (anywhere, a few seconds)  What Jarvis does with words said over him. The real pipeline (voice detector
              logic, barge-in, router, talker) on stand-in sound: speech is a timeline of "is talking" flags and the
              words the speech model would have by then (they lag the sound, as they do on his laptop). Cases come
              from his own logs (20 Dec: "Jarvis Jarvis", "Can you hear me?", "Sorry, I mean..." all thrown away).
  the sound   (GitHub, or his laptop; needs the voice packages)  The real echo canceller, the real voice detector
              and the real speech model on a made-up room: Jarvis's voice goes out of a simulated speaker, comes back
              into a simulated mic late, quieter, coloured and distorted, with someone talking over it. See
              tools/ears_sound.py.
  the room    (his laptop only)  His real speaker and mic: `Echo check.bat` (jarvis/voice/echo_check.py).

Every miss is put in one kind, so the report is a map of where he breaks:
  heard himself        his own voice counted as De Wet: it opened a turn, turned him down, stopped him, or became words
  ignored you          real words said over him and he carried on talking
  stopped late         he stopped, but more than a second after De Wet started
  lost your words      he stopped (or had finished), and what De Wet said was never answered
  stopped for nothing  a listener noise, a cough or the room stopped him
  answered noise       ... or was sent to Claude as if it were a question
  stayed quiet         he turned himself down for a sound and did not come back up
  echo leaked          the canceller left too much of his own voice in the mic        (the sound)
  lost your voice      the canceller or the clean-up removed De Wet's voice too       (the sound)
  misheard             the words came out wrong                                       (the sound)

    python tools/ears.py                 # the rule
    python tools/ears.py --detail        # ... with what happened in every case
    python tools/ears.py --sound         # the rule, then the sound (needs the voice packages)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

KINDS = ("heard himself", "ignored you", "stopped late", "lost your words", "stopped for nothing", "answered noise",
         "stayed quiet", "echo leaked", "lost your voice", "misheard")
LATE_MS = 1000.0      # from the moment he starts talking over Jarvis to Jarvis going silent: later than this is late
SCALE = 0.2           # the rule runs five times faster than life; every time below is in life's milliseconds
FRAME_MS = 20.0


def miss(kind: str, what: str) -> str:
    assert kind in KINDS, kind
    return f"[{kind}] {what}"


# ------------------------------------------------------------------------------------------- stand-in sound
def said(text: str, *, word_ms: float = 300.0, lag_ms: float = 600.0, start_ms: float = 200.0,
         stop_ms: float = 200.0, heard: str | None = None, gap: tuple[int, float] | None = None,
         patchy: tuple[float, float] | None = None) -> list[dict]:
    """One thing said, as 20 ms steps of what the pipeline would get: "speech" as the voice detector calls it
    (it needs start_ms of sound to say yes and holds on stop_ms after), and "partial", the words the speech model
    has so far (each word arrives lag_ms after it began: Nemotron works in 560 ms pieces). ``heard`` is what the
    speech model makes of it when that differs from what was said ("" for a cough). ``gap`` = (after word n, ms):
    a breath in the middle. ``patchy`` = (every ms, for ms): the detector loses him for a moment again and again, as
    it does while Jarvis is talking (the canceller takes part of his voice out, and the detector is stricter then)."""
    words = (text if heard is None else heard).split()
    spoken = max(1, len(text.split()))
    starts, t = [], 0.0
    for i in range(spoken):
        starts.append(t)
        t += word_ms
        if gap is not None and i == gap[0] - 1:
            t += gap[1]
    dur = t
    per = spoken / max(1, len(words)) if words else 1.0
    out = []
    for k in range(int((dur + max(lag_ms, stop_ms) + word_ms) / FRAME_MS) + 1):
        at = k * FRAME_MS
        talking = any(s <= at < s + word_ms for s in starts)
        recent = any(s + word_ms <= at < s + word_ms + stop_ms for s in starts)
        since = min((at - s for s in starts if s <= at), default=-1.0)
        begun = at >= start_ms and (talking or recent)
        lost = patchy is not None and (at % patchy[0]) >= patchy[0] - patchy[1]
        meta: dict[str, Any] = {"speech": bool(begun and since >= 0 and not lost)}
        n = sum(1 for i in range(len(words)) if starts[min(spoken - 1, int(i * per))] + lag_ms <= at)
        if n:
            meta["partial"] = " ".join(words[:n])
        if at >= dur:
            meta["final"] = " ".join(words) if words else None
        out.append(meta)
    return out


def sound(ms: float, *, heard: str = "") -> list[dict]:
    """Sound the voice detector takes for speech, with no words in it (a cough, a laugh, a chair), or with the
    words given (the television, his own echo)."""
    return said("x " * max(1, round(ms / 300.0)), heard=heard, lag_ms=600.0)


# ------------------------------------------------------------------------------------------- the rule's rig
LONG = ("Your next lab is Thursday at noon, in Engineering one B seventy one. It is the pendulum lab, so bring the "
        "report sheet from last week. After that you have statics at two thirty, and the assignment is due Friday.")
ASKS = "I found two files called lab four. Shall I open the newer one?"


@dataclass
class Told:
    """What happened in one case, in life's milliseconds from the moment he began to talk over Jarvis."""
    stopped_ms: float | None = None
    ducks: list[tuple[float, bool]] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)       # what reached Claude after he began
    routed: list[str] = field(default_factory=list)      # quick commands that fired after he began
    dropped: int = 0
    still_speaking: bool = False
    ducked_at_end: bool = False
    spoke_again: bool = False                            # Jarvis said something after being stopped
    duck_calls: int = 0                                  # how many times the window was told "quieter" / "full"

    @property
    def answered(self) -> bool:
        return bool(self.asked or self.routed)


class RuleRig:
    """The real pipeline on stand-in sound, run on one clock: the mic never stops (a 20 ms step every 20 ms x SCALE,
    silence unless something is said), and Jarvis speaks at a person's pace (15 letters a second)."""

    def __init__(self, reply: str = LONG, after: str = "Very good, sir.") -> None:
        from jarvis.voice.config import VoiceConfig
        from jarvis.voice.fakes import FakeLatencies, make_rig

        lat = FakeLatencies(scale=SCALE)
        # as the core sets it (service.py): confirm mode, patience, trail hold
        cfg = VoiceConfig(voice_id="fake-voice", barge_in_mode="confirm", patience=True, trail_hold=True)

        def answer(text: Any) -> str:   # the opening question gets the long answer (also when it starts on a partial)
            return reply if "when is my" in str(text).lower() else after

        self.rig = make_rig(lat=lat, config=cfg, reply=answer)
        self.rig.tts.BYTES_PER_CHAR = 3200            # 15 letters a second, not the test default's 200
        self.rig.out.scale = SCALE
        self.told = Told()
        self.t0: float | None = None
        self.rig.out.duck = self._duck
        self.rig.session.duck = self._duck
        self._steps: deque[dict] = deque()
        self._feeding: asyncio.Task | None = None
        self._stops0 = 0
        self._writes0 = 0

    def now(self) -> float:
        return time.perf_counter() / SCALE * 1000.0

    def _duck(self, on: bool) -> None:
        self.told.duck_calls += 1
        if not self.told.ducks or self.told.ducks[-1][1] != bool(on):
            self.told.ducks.append((round(self.now() - (self.t0 or self.now())), bool(on)))

    async def _feed(self) -> None:
        from jarvis.voice.frames import InputAudioRawFrame

        step = FRAME_MS * SCALE / 1000.0
        due = time.perf_counter()
        while True:
            meta = self._steps.popleft() if self._steps else {"speech": False}
            await self.rig.pipeline.queue_frame(InputAudioRawFrame(meta=dict(meta)))
            due += step
            await asyncio.sleep(max(0.0, due - time.perf_counter()))

    async def wait(self, ms: float) -> None:
        await asyncio.sleep(ms * SCALE / 1000.0)

    async def say(self, steps: list[dict], *, wait: bool = True) -> None:
        self._steps.extend(steps)
        while wait and self._steps:
            await asyncio.sleep(0.002)

    async def start(self, ask: str = "when is my next lab") -> None:
        """He asks, Jarvis starts answering."""
        self._feeding = asyncio.ensure_future(self._feed())
        await self.say(said(ask))
        for _ in range(4000):
            if self.rig.session.bot_speaking:
                return
            await asyncio.sleep(0.002)
        raise RuntimeError("Jarvis never started speaking")

    def mark(self) -> None:
        """He starts talking over Jarvis now."""
        self.t0 = self.now()
        self._stops0 = len(self.rig.out.stops)
        self._requests0 = len(self.rig.llm.requests)
        self._turns0 = {t.turn_id for t in self.rig.session.recorder.traces}

    async def finish(self, settle_ms: float = 2500.0) -> Told:
        await self.wait(settle_ms)
        rig, told = self.rig, self.told
        stops = rig.out.stops[self._stops0:]
        if stops and self.t0 is not None:
            told.stopped_ms = round(stops[0] / SCALE * 1000.0 - self.t0)
            told.spoke_again = any(t > stops[0] for t, _ in rig.out.writes)
        told.still_speaking = bool(rig.session.bot_speaking)
        # stopping him also brings his volume back (Playout.stop), so only a turn-down with no stop can stick
        told.ducked_at_end = bool(told.ducks and told.ducks[-1][1]) and told.stopped_ms is None
        spoken = False
        for t in rig.session.recorder.traces:
            if t.turn_id in self._turns0:
                continue
            if t.notes.get("dropped"):
                told.dropped += 1
            elif t.kind == "t0":
                told.routed.append(str(t.notes.get("intent")))
            elif t.kind == "t1" and t.notes.get("said_words"):
                spoken = True
        if spoken:   # Claude is also started early on half-heard words and then dropped: only a spoken answer counts
            for r in rig.llm.requests[self._requests0:]:
                last = r["messages"][-1]["content"] if r.get("messages") else ""
                if r.get("max_tokens", 1) and last:
                    told.asked.append(str(last)[:160])
        if self._feeding is not None:
            self._feeding.cancel()
        await rig.close()
        return told


# ------------------------------------------------------------------------------------------- the rule's cases
@dataclass
class Case:
    name: str
    group: str
    run: Any                      # async (RuleRig) -> None: what he does once Jarvis is talking
    want: str                     # "stop": Jarvis must go silent and what was said must be answered
    #                               "stop only": must go silent (nothing to answer: "Jarvis", "stop")
    #                               "carry on": Jarvis must keep talking at full volume, nothing sent to Claude
    #                               "answer": his answer to Jarvis's question must be taken (stopping is fine)
    words: str = ""               # what must reach Claude (a few of its words are enough)
    reply: str = LONG
    at_ms: float = 1500.0         # how long Jarvis has been talking when he starts
    note: str = ""                # why this case is here


def _over(text: str, **kw: Any):
    async def run(r: RuleRig) -> None:
        r.mark()
        await r.say(said(text, **kw))
    return run


def _noise(ms: float, heard: str = ""):
    async def run(r: RuleRig) -> None:
        r.mark()
        await r.say(sound(ms, heard=heard))
    return run


def _twice(first: list[dict], pause_ms: float, second: list[dict]):
    async def run(r: RuleRig) -> None:
        r.mark()
        await r.say(first)
        await r.wait(pause_ms)
        await r.say(second)
    return run


LOG = "his log, 20 Dec: thrown away as echo"
PATCHY = (700.0, 320.0)   # the detector loses him for 0.32 s in every 0.7 s: what talking over Jarvis is like today
CASES: list[Case] = [
    # ---- real words over him: he should stop and answer -----------------------------------------------------
    Case("says his name twice", "words over him", _over("Jarvis Jarvis", patchy=PATCHY), "stop only", note=LOG),
    Case("can you hear me", "words over him", _over("can you hear me", patchy=PATCHY), "stop", "hear me", note=LOG),
    Case("sorry I mean", "words over him", _over("sorry I mean the statics one", patchy=PATCHY), "stop", "statics", note=LOG),
    Case("the Soundcore keeps", "words over him", _over("the Soundcore keeps cutting out", patchy=PATCHY), "stop", "soundcore", note=LOG),
    Case("buy at a store", "words over him", _over("is that something I can buy at a store", patchy=PATCHY), "stop", "store", note=LOG),
    Case("atomic events", "words over him", _over("what about the atomic events", patchy=PATCHY), "stop", "atomic", note=LOG),
    Case("can you hear me, heard clearly", "words over him", _over("can you hear me"), "stop", "hear me",
         note="the same, with a detector that never loses him"),
    Case("stop", "words over him", _over("stop"), "stop only", note="one word, the plainest way to stop him"),
    Case("wait", "words over him", _over("wait"), "stop only"),
    Case("hold on", "words over him", _over("hold on"), "stop only"),
    Case("Jarvis stop", "words over him", _over("Jarvis stop"), "stop only"),
    Case("no no that's wrong", "words over him", _over("no no that's wrong"), "stop", "wrong"),
    Case("never mind", "words over him", _over("actually never mind"), "stop only"),
    Case("a quick command", "words over him", _over("what time is it"), "stop", "time",
         note="a command Jarvis answers without Claude"),
    Case("a new question, said fast", "words over him", _over("when is the statics assignment due", word_ms=200.0),
         "stop", "statics"),
    Case("a new question, said slowly", "words over him",
         _over("when is the statics assignment due", word_ms=450.0), "stop", "statics"),
    Case("a breath in the middle", "words over him", _over("Jarvis open the statics notes", gap=(1, 450.0)),
         "stop", "statics", note="a pause longer than 0.3 s starts the one-second count again"),
    Case("right as he starts", "words over him", _over("and also the physics lab"), "stop", "physics", at_ms=300.0,
         note="Jarvis began too soon: he had more to say"),
    Case("near the end of his answer", "words over him", _over("okay and what about Friday"), "stop", "friday",
         at_ms=12500.0, note="his words finish after Jarvis does"),
    Case("repeats Jarvis's words as a question", "words over him", _over("Thursday at noon"), "stop", "thursday",
         note="every word is one Jarvis just said, so it looks like echo"),
    Case("mostly Jarvis's words", "words over him", _over("not Thursday the lab is Friday"), "stop", "friday"),
    Case("heard wrong by the speech model", "words over him", _over("Jarvis stop", heard="service top"), "stop only",
         note="the speech model mangles two words said over another voice"),
    Case("words only in the final", "words over him", _over("stop talking please", lag_ms=1600.0), "stop only",
         note="the speech model is slow: nothing arrives until he has finished"),
    # ---- not meant for him: he should carry on --------------------------------------------------------------
    Case("mm-hmm", "carry on", _over("mm hmm"), "carry on"),
    Case("okay", "carry on", _over("okay"), "carry on"),
    Case("yeah right", "carry on", _over("yeah right"), "carry on"),
    Case("cool nice", "carry on", _over("cool nice"), "carry on"),
    Case("a cough", "carry on", _noise(350.0), "carry on"),
    Case("a long laugh", "carry on", _noise(1300.0), "carry on",
         note="more than a second of sound with no words in it"),
    Case("his own echo, a few words", "carry on", _noise(900.0, heard="Thursday at noon"), "carry on"),
    Case("his own echo, a whole sentence", "carry on", _noise(2400.0, heard="in Engineering one B seventy one it is the pendulum"),
         "carry on", note="the canceller lets a long stretch through (a loud speaker, a Bluetooth speaker)"),
    Case("echo and mm-hmm together", "carry on", _noise(900.0, heard="yeah Thursday at noon"), "carry on"),
    Case("three coughs in a row", "carry on",
         _twice(sound(350.0), 500.0, sound(350.0) + [{"speech": False}] * 25 + sound(350.0)), "carry on"),
    Case("the television", "carry on", _noise(2700.0, heard="and now the weather for tomorrow sunny with a high of two"),
         "carry on", note="another voice in the room, not his: only knowing his voice could tell them apart"),
    # ---- Jarvis asked, he answers before Jarvis has finished -----------------------------------------------
    Case("yes on the last word of the question", "his answer", _over("yes"), "answer", "yes", reply=ASKS, at_ms=3600.0),
    Case("no thanks, early", "his answer", _over("no thanks"), "answer", "no", reply=ASKS, at_ms=3000.0),
    Case("the older one", "his answer", _over("the older one"), "answer", "older", reply=ASKS, at_ms=3300.0),
    Case("go ahead", "his answer", _over("go ahead"), "answer", "ahead", reply=ASKS, at_ms=3700.0),
]


def grade(case: Case, told: Told) -> list[str]:
    out: list[str] = []
    got = " | ".join(told.asked).lower()
    if case.want in ("stop", "stop only"):
        if told.stopped_ms is None:
            if told.still_speaking or not told.answered:
                out.append(miss("ignored you", "Jarvis carried on talking"))
            elif case.at_ms < 12000:
                out.append(miss("ignored you", "Jarvis finished his answer first, then took it"))
        elif told.stopped_ms > LATE_MS:
            out.append(miss("stopped late", f"silent {told.stopped_ms / 1000:.1f} s after he began"))
        if case.want == "stop" and (told.stopped_ms is not None or case.at_ms >= 12000):
            heard = any(w in got for w in case.words.lower().split()) or (bool(told.routed) and not told.asked)
            if not heard:
                out.append(miss("lost your words", f"what he said never reached Claude ({got[:60] or 'nothing did'})"))
    elif case.want == "carry on":
        echo = "echo" in case.name
        if told.stopped_ms is not None:
            out.append(miss("heard himself" if echo else "stopped for nothing", "Jarvis stopped talking"))
        if told.answered:
            out.append(miss("heard himself" if echo else "answered noise",
                            f"sent to Claude as a question ({(got or ', '.join(told.routed))[:60]})"))
        if told.ducked_at_end:
            out.append(miss("stayed quiet", "turned himself down and stayed down"))
    elif case.want == "answer":
        if not any(w in got for w in case.words.lower().split()) and not told.routed:
            out.append(miss("lost your words", "his answer to Jarvis's question was thrown away"))
    return out


async def run_case(case: Case) -> tuple[Told, list[str]]:
    rig = RuleRig(reply=case.reply)
    await rig.start()
    await rig.wait(case.at_ms)
    await case.run(rig)
    told = await rig.finish(3200.0 if case.want != "carry on" else 1800.0)
    return told, grade(case, told)


async def run_rule(detail: bool = False, only: str = "") -> dict:
    rows = []
    for case in CASES:
        if only and only.lower() not in case.name.lower() and only.lower() != case.group:
            continue
        try:
            told, misses = await asyncio.wait_for(run_case(case), 60.0)
        except Exception as exc:  # noqa: BLE001 - a broken case is a finding too
            told, misses = Told(), [f"[broke] {type(exc).__name__}: {exc}"]
        rows.append({"part": "the rule", "group": case.group, "name": case.name, "want": case.want, "ok": not misses,
                     "misses": misses, "note": case.note,
                     "told": {"stopped_ms": told.stopped_ms, "ducks": told.ducks, "asked": told.asked,
                              "routed": told.routed, "dropped": told.dropped, "duck_calls": told.duck_calls}})
        if detail:
            mark = "pass" if not misses else "MISS"
            print(f"  {mark}  {case.group}: {case.name}")
            for m in misses:
                print(f"          {m}")
            print(f"          stopped {told.stopped_ms} ms, turned down {told.ducks} ({told.duck_calls} messages), "
                  f"to Claude {told.asked}, commands {told.routed}, dropped {told.dropped}")
    return {"part": "the rule", "rows": rows}


# ------------------------------------------------------------------------------------------- the report
def report(parts: list[dict]) -> str:
    lines = ["Jarvis Ears: where his hearing breaks while he talks", ""]
    kinds: Counter[str] = Counter()
    total = passed = 0
    for part in parts:
        rows = part["rows"]
        if not rows:
            lines.extend(f"  {extra}" for extra in part.get("numbers", []))
            continue
        ok = sum(1 for r in rows if r["ok"])
        total, passed = total + len(rows), passed + ok
        lines.append(f"{part['part']}: {ok} of {len(rows)} pass")
        groups: dict[str, list[dict]] = {}
        for r in rows:
            groups.setdefault(r["group"], []).append(r)
        for g, rs in groups.items():
            lines.append(f"  {g}: {sum(1 for r in rs if r['ok'])} of {len(rs)}")
            for r in rs:
                if r["ok"]:
                    continue
                for m in r["misses"]:
                    kinds[m[1:m.index("]")]] += 1
                    lines.append(f"    {r['name']}: {m}")
        for extra in part.get("numbers", []):
            lines.append(f"  {extra}")
        lines.append("")
    lines.append(f"All parts: {passed} of {total} pass")
    lines.append("Where he breaks, by kind:")
    for k in (*KINDS, "broke"):
        if kinds.get(k):
            lines.append(f"  {k}: {kinds[k]}")
    if not kinds:
        lines.append("  nothing missed")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python tools/ears.py", description="Where Jarvis's hearing breaks")
    p.add_argument("--detail", action="store_true", help="what happened in every case")
    p.add_argument("--only", default="", help="cases whose name contains this, or one group")
    p.add_argument("--sound", action="store_true", help="also the sound part (needs the voice packages)")
    p.add_argument("--sound-only", action="store_true", help="only the sound part")
    p.add_argument("--json", default="", help="also write every case's result to this file")
    args = p.parse_args(argv)
    parts: list[dict] = []
    if not args.sound_only:
        parts.append(asyncio.run(run_rule(args.detail, args.only)))
    if args.sound or args.sound_only:
        from tools import ears_sound  # noqa: PLC0415

        parts.extend(ears_sound.run(detail=args.detail, only=args.only))
    text = report(parts)
    print()
    print(text)
    root = Path(os.environ.get("JARVIS_ROOT") or r"C:\Jarvis") / "logs"
    try:
        root.mkdir(parents=True, exist_ok=True)
        (root / "jarvis-ears.txt").write_text(text + "\n", encoding="utf-8")
    except OSError:
        pass
    if args.json:
        Path(args.json).write_text(json.dumps(parts, indent=1), encoding="utf-8")
    return 0 if all(r["ok"] for part in parts for r in part["rows"]) else 2


if __name__ == "__main__":
    sys.exit(main())
