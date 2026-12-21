"""Delivery directions (v0.54.0, "Voice with life" step 3; JARVIS_RESEARCH_VOICE_EXPRESSION.md section 4).

His pick of 20 Dec: the butler with more life. The talker starts each reply with one direction in square brackets
from a short butler set ("[dry] Indeed, sir."). Eleven v4 Turbo performs it; it is never shown or remembered:

- `DirectionReader` sits on the streamed text. It takes every bracketed direction out of what is said, captioned and
  remembered (so his history, the hub and memory never see one), and hands the direction to the voice instead.
- The talker puts the direction back in front of the next piece of speech only (`tagged`).
- Flash v2.5 can't perform directions, so `strip` removes them before it speaks (it would read "dry" aloud).

Only words from PALETTE are passed to the voice. Any other short bracketed word ("[sighs]") is dropped too: nothing
theatrical (no laughing, shouting or crying), and nothing in brackets is ever read out. Pure string work, microseconds.
"""
from __future__ import annotations

import re

PALETTE = ("dry", "warm", "amused", "concerned", "brisk", "quietly")
_LONGEST = 24                       # a bracket that stays open longer than this is ordinary text, not a direction
_TAG = re.compile(r"\[\s*([a-z][a-z ,'-]{0,22})\s*\]\s?", re.I)


def pick(inside: str) -> str:
    """The palette direction a bracket holds ("Dry" -> "dry", "dry, warm" -> "dry"), or "" for anything else."""
    for word in re.split(r"[\s,]+", inside.strip().lower()):
        if word in PALETTE:
            return word
    return ""


def strip(text: str) -> str:
    """The words with every direction taken out (for Flash, captions, history and memory)."""
    out = _TAG.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", out) if out != text else out


_CONCERNED = re.compile(r"\b(?:sorry|afraid|unfortunately|bad luck|rough|that's hard|i'm sorry|condolences)\b", re.I)


def default(text: str) -> str:
    """v0.57.0: the direction for a reply that came without one (1 run in 3 of "that's everything for tonight" on
    20 Dec), so it is never read flat: "concerned" for bad news, otherwise "warm", the butler's resting voice."""
    return "concerned" if _CONCERNED.search(text or "") else "warm"


def tagged(direction: str, text: str) -> str:
    """Speech for v4 Turbo: the direction in front of the words."""
    return f"[{direction}] {text.lstrip()}" if direction else text


class DirectionReader:
    """Streamed deltas in, clean text out; `take()` hands over the newest direction once (or "").

    A bracket may arrive split over several deltas ("[" "dr" "y] In"), so an open bracket is held until it closes or
    grows past what a direction can be, and then let through as text. A bracket with digits or symbols in it
    ("[1]") was never a direction and is kept."""

    def __init__(self) -> None:
        self._open = ""          # an unclosed "[..." being held
        self._direction = ""
        self._eat_space = False  # the space right after a direction goes with it
        self.seen = 0            # directions found this reply (the Jarvis Bar counts them)

    def feed(self, delta: str) -> str:
        out: list[str] = []
        for ch in delta:
            if self._open:
                self._open += ch
                if ch == "]":
                    out.append(self._close())
                elif len(self._open) > _LONGEST or ch in "[\n":
                    held, self._open = self._open[:-1], ""
                    out.append(held)
                    if ch == "[":
                        self._open = "["
                    else:
                        out.append(ch)
                continue
            if ch == "[":
                self._open, self._eat_space = "[", False
            elif ch == " " and self._eat_space:
                self._eat_space = False
            else:
                self._eat_space = False
                out.append(ch)
        return "".join(out)

    def flush(self) -> str:
        """The end of the reply: a bracket that never closed was just text."""
        rest, self._open = self._open, ""
        return rest

    def take(self) -> str:
        found, self._direction = self._direction, ""
        return found

    def _close(self) -> str:
        whole, self._open = self._open, ""
        inside = whole[1:-1].strip()
        if not re.fullmatch(r"[A-Za-z][A-Za-z ,'-]{0,22}", inside):
            return whole                        # "[1]": ordinary text
        self.seen += 1
        found = pick(inside)
        if found:
            self._direction = found
        self._eat_space = True
        return ""
